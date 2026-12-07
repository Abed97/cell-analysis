"""The AI steps of an analysis, run before the normal pipeline uses their results.

Cellpose-SAM (nuclei and/or whole cells in phase contrast) and Trackastra run in the vision add-on, one
model in memory on the Mac's GPU, image after image. Their output is saved in the results folder:
  ai/<movie>/n<frame>.npz   nucleus labels (Cellpose-SAM on the red + green image; kept between runs)
  ai/<movie>/p<frame>.npz   cell labels in phase contrast (Cellpose-SAM)
  masks/<movie>/trackastra.json   links between nuclei: [[frame, label, frame, label], ...]
The normal segmentation and tracking read them; nothing else changes.
"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import numpy as np

from . import io_incucyte as io
from . import segment as seg
from .addons import AddonError, Worker, require


def uses_ai(sd: dict) -> tuple[bool, bool, bool]:
    return (sd.get("method") == "cellpose", sd.get("cells_method") == "cellpose",
            sd.get("track_method") == "trackastra")


def nuclear_image(paths: dict, bg_r: float):
    """The red + green image the built-in segmentation works on: background removed, each channel
    scaled to its bright nuclei, added."""
    r = seg.bg_subtract(io.read_channel(paths.get("red")), bg_r)
    g = seg.bg_subtract(io.read_channel(paths.get("green")), bg_r)
    chans = [c for c in (r, g) if c is not None]
    if not chans:
        return None
    return sum(np.clip(c, 0, None) / seg.robust_scale(c) for c in chans).astype(np.float32)


def _save_labels(path: Path, lab: np.ndarray, key: str = ""):
    lab = np.asarray(lab)
    np.savez_compressed(path, labels=lab.astype(np.uint16 if lab.max() < 65535 else np.uint32), key=np.array(key))


def _done(path: Path, key: str) -> bool:
    """Already outlined with the same image and settings (so a stopped run picks up where it was)."""
    try:
        with np.load(path) as z:
            return "key" in z and str(z["key"]) == key
    except (OSError, ValueError, KeyError):
        return False


def cellpose_diameter(nucleus_px: float):
    """Cellpose-SAM works at any size from about 7.5 px; it scales an image by 30 / diameter. Scaling small
    nuclei up to 15 px helps it; scaling every image to 30 px would make it 4-9x slower for nothing."""
    return 2.0 * nucleus_px if nucleus_px < 15 else None


def load_labels(path: Path):
    if not Path(path).exists():
        return None
    with np.load(path) as z:
        return z["labels"]


def segment_all(movie_info: dict, sd: dict, out_root: Path, progress, cancel) -> None:
    """Cellpose-SAM on every image that needs it, before the normal segmentation."""
    nuclei, cells, _ = uses_ai(sd)
    if not (nuclei or cells):
        return
    require("vision")
    bg_r = sd.get("bg_radius_px", sd["nucleus_px"])
    todo = [(mv, f) for mv, info in movie_info.items() for f in info["frames"]]
    per = int(nuclei) + int(cells)
    total = len(todo) * per
    done, t0 = 0, time.time()
    what = " and ".join([w for w, on in (("nuclei", nuclei), ("cells", cells)) if on])

    def tick():
        el = time.time() - t0
        frac = done / max(1, total)
        progress(stage=f"Cellpose-SAM: outlining {what}", done=done, total=total, unit="images",
                 fraction=frac, eta_s=(el / frac - el) if frac > 0.02 else None)

    tick()
    with tempfile.TemporaryDirectory(prefix="mitosight-ai-") as tmp, Worker("vision") as w:
        tmp = Path(tmp)
        for mv, f in todo:
            info = movie_info[mv]
            d = ai_dir_for(info["mask_dir"])
            d.mkdir(parents=True, exist_ok=True)
            paths = info["paths"][f]
            if nuclei:
                diam = cellpose_diameter(sd["nucleus_px"])
                key = f"nuclei|{diam}|{bg_r}|{paths.get('red')}|{paths.get('green')}"
                if not _done(d / f"n{f}.npz", key):
                    img = nuclear_image(paths, bg_r)
                    if img is not None:
                        np.save(tmp / "in.npy", img)
                        w.call({"cmd": "segment", "input": str(tmp / "in.npy"), "output": str(tmp / "out.npy"),
                                "diameter": diam, "kind": "nuclei"}, cancel=cancel)
                        _save_labels(d / f"n{f}.npz", np.load(tmp / "out.npy"), key)
                done += 1
                tick()
            if cells:
                key = f"cells|{paths.get('phase')}"
                if not _done(d / f"p{f}.npz", key):
                    ph = io.read_channel(paths.get("phase"))
                    if ph is not None:
                        np.save(tmp / "in.npy", ph.astype(np.float32))
                        w.call({"cmd": "segment", "input": str(tmp / "in.npy"), "output": str(tmp / "out.npy"),
                                "diameter": None, "kind": "cells"}, cancel=cancel)
                        _save_labels(d / f"p{f}.npz", np.load(tmp / "out.npy"), key)
                done += 1
                tick()


def ai_dir_for(mask_dir: str | Path) -> Path:
    """Cellpose-SAM outlines of a movie: <results>/ai/<movie>, next to masks/ rather than inside it, so they
    survive a stopped or repeated run (masks.new is thrown away) and slow AI work is never done twice."""
    mask_dir = Path(mask_dir)
    return mask_dir.parent.parent / "ai" / mask_dir.name


def track_all(movie_info: dict, sd: dict, mask_root: Path, progress, cancel) -> None:
    """Trackastra on every movie, after segmentation: its links are saved for the tracking step."""
    from .pipeline import MovieMasks

    require("vision")
    bg_r = sd.get("bg_radius_px", sd["nucleus_px"])
    movies = list(movie_info)
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="mitosight-trk-") as tmp, Worker("vision") as w:
        tmp = Path(tmp)
        for k, mv in enumerate(movies):
            info = movie_info[mv]
            frames = info["frames"]
            masks = MovieMasks(Path(info["mask_dir"]))
            first = masks.labels(frames[0])
            if first is None:
                continue
            H, W = first.shape
            # big movies are tracked at half size (positions only; nuclei stay many pixels across)
            step = 2 if H * W * len(frames) > 60_000_000 else 1
            h, wd = (H + step - 1) // step, (W + step - 1) // step
            imgs = np.lib.format.open_memmap(tmp / "imgs.npy", mode="w+", dtype=np.float32, shape=(len(frames), h, wd))
            labs = np.lib.format.open_memmap(tmp / "masks.npy", mode="w+", dtype=np.int32, shape=(len(frames), h, wd))
            for t, f in enumerate(frames):
                if cancel is not None and cancel.is_set():
                    from .experiment import Cancelled

                    raise Cancelled()
                lab = masks.labels(f)
                img = nuclear_image(info["paths"][f], bg_r)
                labs[t] = 0 if lab is None else lab[::step, ::step]
                imgs[t] = 0 if img is None else img[::step, ::step]
                progress(stage=f"Trackastra: preparing field {k + 1} of {len(movies)}",
                         done=k, total=len(movies), unit="fields",
                         fraction=(k + 0.5 * (t + 1) / len(frames)) / len(movies), eta_s=None)
            imgs.flush()
            labs.flush()
            del imgs, labs
            out = tmp / "links.json"
            w.call({"cmd": "track", "imgs": str(tmp / "imgs.npy"), "masks": str(tmp / "masks.npy"),
                    "out": str(out), "mode": "greedy"}, cancel=cancel,
                   report=lambda fr, msg=None: progress(stage=f"Trackastra: field {k + 1} of {len(movies)}",
                                                        done=k, total=len(movies), unit="fields",
                                                        fraction=(k + 0.5 + 0.5 * fr) / len(movies), eta_s=None))
            raw = json.loads(out.read_text())
            # time index -> frame number
            links = [[frames[a], la, frames[b], lb] for a, la, b, lb in raw
                     if 0 <= a < len(frames) and 0 <= b < len(frames)]
            Path(info["mask_dir"]).mkdir(parents=True, exist_ok=True)
            (Path(info["mask_dir"]) / "trackastra.json").write_text(json.dumps(links))
            el = time.time() - t0
            progress(stage=f"Trackastra: field {k + 1} of {len(movies)} done", done=k + 1, total=len(movies),
                     unit="fields", fraction=(k + 1) / len(movies),
                     eta_s=el / (k + 1) * (len(movies) - k - 1))


def links_for(det: dict, mask_dir: str | Path) -> list | None:
    """Trackastra links of one movie as detection-index pairs, or None when there are none."""
    p = Path(mask_dir) / "trackastra.json"
    if not p.exists():
        return None
    raw = json.loads(p.read_text())
    idx = {(int(f), int(lab)): i for i, (f, lab) in enumerate(zip(det["frame"], det["label"]))}
    out = []
    for fa, la, fb, lb in raw:
        i, j = idx.get((int(fa), int(la))), idx.get((int(fb), int(lb)))
        if i is not None and j is not None:
            out.append((i, j))
    return out
