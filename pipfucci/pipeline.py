"""Processing in two stages, both able to run in worker processes.

1. ``segment_chunk``: a few consecutive frames of one movie: load, top-hat background removal,
   nuclear segmentation, quantification, whole-cell mask (phase contrast), frame-to-frame drift.
   Chunks of every movie are spread over all cores, so even a single long movie is parallel.
2. ``track_job``: one movie: registration, tracking (gap closing, divisions, colourless
   stretches), and intensity measurements for the filled-in colourless positions.
"""

from __future__ import annotations

import io as _io
import time
import zipfile
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from . import io_incucyte as io
from .focus import score as focus_score
from . import segment as seg
from .ai_passes import ai_dir_for, links_for, load_labels
from .track import track_movie

DET_KEYS = ("frame", "label", "x", "y", "area", "red", "green", "red_med", "green_med", "edge")


def display_range(img: np.ndarray | None):
    if img is None:
        return None
    lo, hi = np.percentile(img[::4, ::4], [0.5, 99.8])
    if hi <= lo:
        hi = lo + 1
    return [float(lo), float(hi)]


def _put(zf, name, arr):
    buf = _io.BytesIO()
    np.save(buf, arr)
    zf.writestr(name, buf.getvalue())


class MovieMasks:
    """Labels and whole-cell masks of one movie, stored as chunk files of lazily loaded arrays."""

    def __init__(self, path: Path):
        self.files = {}
        path = Path(path)
        if path.is_dir():
            sources = sorted(path.glob("chunk_*.npz"))
        elif path.with_suffix(".npz").exists():  # results from before chunking
            sources = [path.with_suffix(".npz")]
        else:
            sources = []
        self._open = {}
        for src in sources:
            try:
                with zipfile.ZipFile(src) as z:
                    for name in z.namelist():
                        self.files[name[:-4]] = src
            except Exception:
                continue

    def _get(self, key):
        src = self.files.get(key)
        if src is None:
            return None
        z = self._open.get(src)
        if z is None:
            z = self._open[src] = np.load(src)
        return z[key]

    def labels(self, frame: int):
        return self._get(f"f{frame}")

    def cells(self, frame: int):
        m = self._get(f"c{frame}")
        return None if m is None else m.astype(bool)


def segment_chunk(job: dict) -> dict:
    """job: movie, frames [f...], paths {f: {channel: path}}, prev {channel: path} | None,
    settings, mask_path, conf_thr, progress_q."""
    t0 = time.time()
    s = job["settings"]
    nucleus_px = s["nucleus_px"]
    bg_r = s.get("bg_radius_px", nucleus_px)
    det = {k: [] for k in DET_KEYS}
    steps, conf, sharp, cells = {}, {}, {}, {}
    ranges = {}
    shape = None
    mask_path = Path(job["mask_path"])
    mask_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = mask_path.with_suffix(".tmp")
    zf = zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1)

    def reg_image(paths):
        ph = io.read_channel(paths.get("phase"))
        if ph is not None:
            return ph
        r = seg.bg_subtract(io.read_channel(paths.get("red")), bg_r)
        g = seg.bg_subtract(io.read_channel(paths.get("green")), bg_r)
        return np.nan_to_num(r if g is None else (g if r is None else r + g))

    prev_reg = reg_image(job["prev"]) if job.get("prev") else None
    for k, f in enumerate(job["frames"]):
        paths = job["paths"][f]
        red = io.read_channel(paths.get("red"))
        green = io.read_channel(paths.get("green"))
        phase = io.read_channel(paths.get("phase"))
        if red is None and green is None:
            raise ValueError(f"Frame {f} of {job['movie'][0]} field {job['movie'][1]} has no red or green image")
        r_bg = seg.bg_subtract(red, bg_r)
        g_bg = seg.bg_subtract(green, bg_r)
        if k == 0:
            for name, im in (("red", r_bg), ("green", g_bg), ("phase", phase)):
                rr = display_range(im)
                if rr is not None:
                    ranges[name] = rr
        ai = ai_dir_for(mask_path.parent)
        labels = load_labels(ai / f"n{f}.npz") if s.get("method") == "cellpose" else None
        if labels is None:
            labels = seg.segment_classic(r_bg, g_bg, nucleus_px, s.get("sensitivity", 0.5))
        shape = labels.shape
        q = seg.quantify(labels, r_bg, g_bg, s["edge_margin_px"])
        nq = len(q["label"])
        det["frame"].append(np.full(nq, f, dtype=np.int32))
        for key in DET_KEYS[1:]:
            det[key].append(np.asarray(q[key]))
        cell_lab = load_labels(ai / f"p{f}.npz") if s.get("cells_method") == "cellpose" else None
        if cell_lab is not None:
            # Cellpose-SAM outlined every cell in phase contrast: the confluence mask is those cells
            # (at half size, like the built-in mask), and cells with no coloured nucleus are counted
            cmask = (cell_lab[::2, ::2] > 0) | (labels[::2, ::2] > 0)
            c = float(cmask.mean())
            cells[f] = cell_counts(cell_lab, labels, nucleus_px)
        else:
            c, _, cmask = seg.confluence(phase, nucleus_px, job.get("conf_ref"), nuclei=labels, **conf_kw(s))
        conf[f] = c
        sharp[f] = focus_score(phase if phase is not None else (red if red is not None else green))  # blur check
        reg = phase if phase is not None else np.nan_to_num(r_bg if g_bg is None else (g_bg if r_bg is None else r_bg + g_bg))
        if prev_reg is not None:
            steps[f] = seg.drift(prev_reg, reg)
        prev_reg = reg
        _put(zf, f"f{f}.npy", labels.astype(np.uint16 if labels.max() < 65535 else np.uint32))
        if cmask is not None:
            _put(zf, f"c{f}.npy", cmask.astype(np.uint8))
        q_ = job.get("progress_q")
        if q_ is not None:
            try:
                q_.put(1)
            except Exception:
                pass
    zf.close()
    tmp.replace(mask_path)
    cat = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in det.items()}
    return {"movie": job["movie"], "frames": list(job["frames"]), "det": cat, "steps": steps, "conf": conf,
            "focus": sharp, "cells": cells, "ranges": ranges, "shape": list(shape) if shape else None,
            "seconds": time.time() - t0}


def cell_counts(cell_lab: np.ndarray, nuclei: np.ndarray, nucleus_px: float) -> list[int]:
    """[cells, cells without a coloured nucleus] in one image: a cell outlined in phase contrast with
    (almost) no detected green or red nucleus inside it has no colour. Specks smaller than a fifth of a
    nucleus are not counted as cells."""
    n = int(cell_lab.max())
    if n == 0:
        return [0, 0]
    area = np.bincount(cell_lab.ravel(), minlength=n + 1)
    inside = np.bincount(cell_lab[nuclei > 0].ravel(), minlength=n + 1)
    min_area = 0.2 * np.pi * (nucleus_px / 2) ** 2
    real = area[1:] >= min_area
    coloured = inside[1:] >= 0.25 * np.pi * (nucleus_px / 2) ** 2 * 0.5
    return [int(real.sum()), int((real & ~coloured).sum())]


class PhaseFollower:
    """Follows colourless cells from one phase-contrast image to the next by their look: the patch
    around the cell is matched (normalised cross-correlation) within the distance a cell can move.
    A weak match leaves it where it was and counts as a miss (two in a row end the stretch); a cell
    at the edge of the image is leaving the field.
    Positions are registered (drift-corrected) coordinates, like the tracker's."""

    MIN_SCORE = 0.5  # correlation needed to say it is the same cell

    def __init__(self, phase_paths: dict, shifts: dict, nucleus_px: float, step_px: float):
        self.paths, self.sh = phase_paths, shifts
        self.h = max(4, int(round(0.8 * nucleus_px)))  # half size of the patch: the cell and a little around it
        self.r = max(2, int(round(step_px)))  # how far it may move between two images
        self.cache: dict = {}

    def image(self, t):
        if t not in self.cache:
            p = self.paths.get(t)
            try:
                self.cache[t] = io.read_channel(p).astype(np.float32) if p else None
            except Exception:  # noqa: BLE001 - an unreadable image just means: keep the cell where it was
                self.cache[t] = None
            while len(self.cache) > 4:
                self.cache.pop(next(iter(self.cache)))
        return self.cache[t]

    def __call__(self, t0, t1, pts):
        """(x, y, True) where each cell went; (old x, old y, False) when nothing matches well (the
        tracker counts that frame as a miss); None when it is leaving the field."""
        a, b = self.image(t0), self.image(t1)
        if a is None or b is None:
            return list(pts)
        from skimage.feature import match_template

        h, r = self.h, self.r
        H, W = a.shape
        y0s, x0s = self.sh.get(t0, (0.0, 0.0))
        y1s, x1s = self.sh.get(t1, (0.0, 0.0))
        edge = 0.5 * h
        out = []
        for x, y in pts:
            X0, Y0 = int(round(x + x0s)), int(round(y + y0s))
            X1, Y1 = int(round(x + x1s)), int(round(y + y1s))
            if not (edge <= X1 < W - edge and edge <= Y1 < H - edge):
                out.append(None)  # at the edge of the image: leaving the field
                continue
            tpl = _patch(a, Y0, X0, h)
            if tpl.std() < 1e-6 * (abs(tpl.mean()) + 1):
                out.append((x, y, False))  # flat: nothing there to follow
                continue
            cc = match_template(_patch(b, Y1, X1, h + r), tpl)
            iy, ix = np.unravel_index(int(np.argmax(cc)), cc.shape)
            out.append((x + ix - r, y + iy - r, True) if cc[iy, ix] >= self.MIN_SCORE else (x, y, False))
        return out


def _patch(img: np.ndarray, y: int, x: int, h: int) -> np.ndarray:
    """img[y-h:y+h+1, x-h:x+h+1], mirrored where it runs off the image."""
    H, W = img.shape
    if h <= y < H - h and h <= x < W - h:
        return img[y - h:y + h + 1, x - h:x + h + 1]
    ys = np.clip(np.abs(np.arange(y - h, y + h + 1)), 0, None)
    xs = np.clip(np.abs(np.arange(x - h, x + h + 1)), 0, None)
    ys = np.where(ys >= H, 2 * (H - 1) - ys, ys).clip(0, H - 1)
    xs = np.where(xs >= W, 2 * (W - 1) - xs, xs).clip(0, W - 1)
    return img[np.ix_(ys, xs)]


class NucleusCover:
    """Is a spot taken by a detected nucleus? A colourless cell cannot sit where segmentation found a
    green or red nucleus (it would be that nucleus, or on top of it). Uses the saved nucleus labels.
    Positions are registered coordinates; shifts turn them into image coordinates."""

    MAX_COVER = 0.2  # share of the circle that may overlap nuclei (their edges, a touching neighbour)

    def __init__(self, masks, shifts: dict, nucleus_px: float):
        self.masks, self.sh = masks, shifts
        self.r = 0.5 * nucleus_px
        self.cache: dict = {}
        R = int(np.ceil(self.r))
        yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
        self.R, self.disc = R, (xx * xx + yy * yy) <= self.r * self.r

    def labels(self, t):
        if t not in self.cache:
            try:
                self.cache[t] = self.masks.labels(t)
            except Exception:  # noqa: BLE001 - no labels: nothing to check against
                self.cache[t] = None
            while len(self.cache) > 6:
                self.cache.pop(next(iter(self.cache)))
        return self.cache[t]

    def cover(self, t, x, y) -> float:
        lab = self.labels(t)
        if lab is None:
            return 0.0
        ys, xs = self.sh.get(t, (0.0, 0.0))
        xi, yi = int(round(x + xs)), int(round(y + ys))
        R = self.R
        H, W = lab.shape
        y0, y1, x0, x1 = yi - R, yi + R + 1, xi - R, xi + R + 1
        if y0 < 0 or x0 < 0 or y1 > H or x1 > W:
            cy0, cx0 = max(0, -y0), max(0, -x0)
            win = lab[max(0, y0):min(H, y1), max(0, x0):min(W, x1)]
            d = self.disc[cy0:cy0 + win.shape[0], cx0:cx0 + win.shape[1]]
        else:
            win, d = lab[y0:y1, x0:x1], self.disc
        n = int(d.sum())
        return float(((win > 0) & d).sum()) / n if n else 0.0

    def __call__(self, t, x, y) -> bool:
        return self.cover(t, x, y) > self.MAX_COVER


def _one_per_spot(virt: list, real_frames: dict, nucleus_px: float) -> list:
    """Two colourless circles on the same spot in one image are one cell at most: keep the one whose
    track was coloured closest in time (the best supported), drop the others."""
    by_f: dict = {}
    for v in virt:
        by_f.setdefault(int(v[1]), []).append(v)
    keep = []
    lim = 0.8 * nucleus_px
    for f, pts in by_f.items():
        def age(v):
            fs = real_frames.get(v[0])
            return int(np.min(np.abs(fs - f))) if fs is not None and len(fs) else 10 ** 6
        pts = sorted(pts, key=age)
        taken = []
        for v in pts:
            if all((v[2] - a) ** 2 + (v[3] - b) ** 2 >= lim * lim for a, b in taken):
                keep.append(v)
                taken.append((v[2], v[3]))
    return keep


def _disc_mean(img: np.ndarray | None, x: float, y: float, r: float) -> float:
    """Mean of a background-subtracted image in a nucleus-sized disc: the same measure as a detected
    nucleus (mean inside its outline), so the phase gates read filled-in positions on the same scale."""
    if img is None:
        return np.nan
    h, w = img.shape
    R = int(np.ceil(r))
    xi, yi = int(round(x)), int(round(y))
    x0, x1, y0, y1 = max(0, xi - R), min(w, xi + R + 1), max(0, yi - R), min(h, yi + R + 1)
    if x0 >= x1 or y0 >= y1:
        return np.nan
    yy, xx = np.ogrid[y0:y1, x0:x1]
    v = img[y0:y1, x0:x1][(xx - x) ** 2 + (yy - y) ** 2 <= r * r]
    return float(v.mean()) if v.size else np.nan


def object_filter(mask: np.ndarray, min_px: float):
    """Split a cell mask into separate objects (colonies; touching cells are one object) and mark
    those at least min_px pixels big. Returns (labels, sizes, keep) with index 0 = background."""
    lab, n = ndi.label(mask, structure=np.ones((3, 3), bool))
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    sizes[0] = 0
    keep = sizes >= max(1.0, float(min_px))
    keep[0] = False
    return lab, sizes, keep


def drop_patches(lab: np.ndarray, keep: np.ndarray, points) -> np.ndarray:
    """Stop counting the objects of `lab` under the given points (x, y in the same pixels), each
    taken out by hand; a point just off an object takes the nearest one within 4 pixels."""
    if not points:
        return keep
    keep = keep.copy()
    h, w = lab.shape
    for x, y in points:
        xi, yi = int(round(x)), int(round(y))
        if not (0 <= yi < h and 0 <= xi < w):
            continue
        lbl = int(lab[yi, xi])
        if lbl == 0:
            y0, x0 = max(0, yi - 4), max(0, xi - 4)
            win = lab[y0:yi + 5, x0:xi + 5]
            nz = np.argwhere(win > 0)
            if len(nz):
                d = ((nz - [yi - y0, xi - x0]) ** 2).sum(axis=1)
                lbl = int(win[tuple(nz[int(d.argmin())])])
        if 0 < lbl < len(keep):
            keep[lbl] = False
    return keep


def patch_points(removed, frame) -> list:
    """Points (half-resolution pixels) of confluence areas taken out by hand at `frame`."""
    if not removed:
        return []
    return list(removed.get(int(frame), [])) + list(removed.get(-1, []))


def measure_movie(mask_dir, frames, min_halfpx: float, halfpx_um2: float, progress_q=None,
                  removed: dict | None = None, merge: bool = False) -> dict:
    """Confluence, colony number and mean colony area per frame from the stored cell masks
    (half resolution), ignoring objects smaller than the debris size and areas taken out by hand
    (removed: {frame or -1 for every frame: [(x, y) at half resolution]}). merge: update only
    these frames in the saved colony sizes."""
    masks = MovieMasks(mask_dir)
    out = {"confluence": [], "colonies": [], "colony_area": []}
    each = {}
    for f in frames:
        m = masks.cells(f)
        if m is None:
            for k in out:
                out[k].append(None)
        else:
            lab, sizes, keep = object_filter(m.astype(bool), min_halfpx)
            keep = drop_patches(lab, keep, patch_points(removed, f))
            k = int(keep.sum())
            tot = float(sizes[keep].sum())
            out["confluence"].append(tot / m.size)
            out["colonies"].append(k)
            out["colony_area"].append(tot * halfpx_um2 / k if k else None)
            each[f"f{int(f)}"] = np.round(sizes[keep] * halfpx_um2).astype(np.int32)
        if progress_q is not None:
            try:
                progress_q.put(1)
            except Exception:
                pass
    if merge:
        each = {**{f"f{k}": v for k, v in load_colony_sizes(mask_dir).items()}, **each}
    save_colony_sizes(mask_dir, each)
    return out


def save_colony_sizes(mask_dir, each: dict) -> None:
    """Area (µm²) of every colony in every frame, for box plots: colony_sizes.npz next to the masks."""
    d = Path(mask_dir)
    if not d.is_dir():
        return
    tmp = d / "colony_sizes.tmp.npz"
    np.savez_compressed(tmp, **each)
    tmp.replace(d / "colony_sizes.npz")


def load_colony_sizes(mask_dir) -> dict:
    p = Path(mask_dir) / "colony_sizes.npz"
    if not p.exists():
        return {}
    with np.load(p) as z:
        return {int(k[1:]): z[k] for k in z.files}


def conf_kw(s: dict) -> dict:
    """Confluence-mask options from the job settings."""
    c = s.get("conf") or {}
    return {"sensitivity": c.get("sens", 0.5), "bridge_px": c.get("bridge_px"), "adjust_px": c.get("adjust_px", 0.0)}


def threshold_job(job: dict):
    """Background texture (level, spread) of a field's first phase image (the middle one if the first
    is missing): used for images too confluent to show any background of their own."""
    ref = None
    for p in job["paths"]:
        img = io.read_channel(p) if p else None
        if img is not None:
            sd = seg.texture(img, job["nucleus_px"])
            level, spread, _ = seg.background_stats(sd)
            ref = (float(level), float(spread))
            break
    q_ = job.get("progress_q")
    if q_ is not None:
        try:
            q_.put(1)
        except Exception:
            pass
    return ref


def remask_job(job: dict) -> dict:
    """New confluence masks for one chunk of saved masks, from the phase images, keeping the
    nuclei. job: movie, chunk (npz path), phase {frame: path}, ref, settings, progress_q."""
    s = job["settings"]
    path = Path(job["chunk"])
    with np.load(path) as z:
        arrays = {k: z[k] for k in z.files}
    frames = sorted(int(k[1:]) for k in arrays if k.startswith("f"))
    for f in frames:
        img = io.read_channel(job["phase"].get(f)) if job["phase"].get(f) else None
        _, _, cm = seg.confluence(img, s["nucleus_px"], job.get("ref"), nuclei=arrays[f"f{f}"], **conf_kw(s))
        if cm is not None:
            arrays[f"c{f}"] = cm.astype(np.uint8)
        q_ = job.get("progress_q")
        if q_ is not None:
            try:
                q_.put(1)
            except Exception:
                pass
    tmp = path.with_suffix(".tmp")
    zf = zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1)
    for k, v in arrays.items():
        _put(zf, f"{k}.npy", v)
    zf.close()
    tmp.replace(path)
    return {"movie": job["movie"], "frames": frames}


def measure_job(job: dict) -> dict:
    s = job["settings"]
    return {"movie": job["movie"], **measure_movie(job["mask_dir"], job["frames"], s["min_object_halfpx"],
                                                     s["halfpx_um2"], job.get("progress_q"), job.get("removed"))}


def track_job(job: dict) -> dict:
    """job: movie, frames, det (arrays), steps {f: (dy, dx)}, conf {f: c}, shape, settings,
    mask_dir, paths {f: {channel: path}}, ranges."""
    t0 = time.time()
    s = job["settings"]
    nucleus_px = s["nucleus_px"]
    frames = sorted(job["frames"])
    shape = job["shape"]
    cat = job["det"]
    # cumulative drift; drop implausible jumps (failed registration)
    sh = {frames[0]: (0.0, 0.0)}
    cy = cx = 0.0
    lim = 0.25 * min(shape) if shape else 1e9
    for f in frames[1:]:
        dy, dx = job["steps"].get(f, (0.0, 0.0))
        if np.hypot(dy, dx) > lim:
            dy = dx = 0.0
        cy, cx = cy + dy, cx + dx
        sh[f] = (cy, cx)
    shy = np.array([sh[int(f)][0] for f in cat["frame"]]) if cat["frame"].size else np.zeros(0)
    shx = np.array([sh[int(f)][1] for f in cat["frame"]]) if cat["frame"].size else np.zeros(0)
    xr = cat["x"] - shx
    yr = cat["y"] - shy

    masks = MovieMasks(job["mask_dir"])
    cache = {}

    def present(t, x, y):
        m = cache.get(t)
        if m is None:
            m = masks.cells(t)
            cache[t] = m if m is not None else False
        if m is False or m is None:
            return False
        ys, xs = sh.get(t, (0.0, 0.0))
        xi, yi = int((x + xs) / 2), int((y + ys) / 2)
        if 0 <= yi < m.shape[0] and 0 <= xi < m.shape[1]:
            return bool(m[yi, xi])
        return False

    has_cells = any(k.startswith("c") for k in masks.files)
    phase = {f: p.get("phase") for f, p in job["paths"].items() if p.get("phase")}
    follow = PhaseFollower(phase, sh, nucleus_px, min(s["search_radius_px"], 1.5 * nucleus_px)) \
        if has_cells and phase and s.get("follow_phase", True) else None
    cover = NucleusCover(masks, sh, nucleus_px)
    links = links_for(cat, job["mask_dir"]) if s.get("track_method") == "trackastra" else None
    tr = track_movie(cat["frame"].astype(np.int64), np.stack([xr, yr], axis=1) if xr.size else np.zeros((0, 2)),
                     cat["red"], cat["green"], cat["area"], s["search_radius_px"], s["max_gap_frames"],
                     s["daughter_radius_px"], nucleus_px, s.get("min_cycle_frames", 4),
                     colourless_frames=s.get("colourless_frames", 0) if has_cells else 0,
                     present=present if has_cells else None, last_frame=frames[-1], follow=follow,
                     links=links)

    # a colourless cell cannot be where a nucleus was detected, and one spot holds one cell. Positions
    # that fail are dropped, not the stretch: a cell often passes a neighbour and carries on (on the
    # synthetic data, stopping there lost a quarter of the real colourless cells and caught nothing more)
    virt = [v for v in tr["virtual"] if not cover(int(v[1]), v[2], v[3])]
    if virt:
        tids = np.asarray(tr["track_id"])
        fr_all = cat["frame"].astype(np.int64)
        real_frames = {sid: fr_all[tids == sid] for sid in {v[0] for v in virt}}
        virt = _one_per_spot(virt, real_frames, nucleus_px)

    # measure them like nuclei: mean of the background-subtracted images in a nucleus-sized disc
    bg_r = s.get("bg_radius_px", nucleus_px)
    vrows = {k: [] for k in DET_KEYS}
    vtid, vxr, vyr = [], [], []
    if virt:
        by_f = {}
        for sid, f, x, y in virt:
            by_f.setdefault(int(f), []).append((sid, x, y))
        h, w = shape
        margin = s["edge_margin_px"]
        for f, pts in sorted(by_f.items()):
            paths = job["paths"].get(f, {})
            red = seg.bg_subtract(io.read_channel(paths.get("red")), bg_r)
            green = seg.bg_subtract(io.read_channel(paths.get("green")), bg_r)
            ys, xs = sh.get(f, (0.0, 0.0))
            for sid, x, y in pts:
                xi, yi = x + xs, y + ys
                vrows["frame"].append(f)
                vrows["label"].append(0)
                vrows["x"].append(xi)
                vrows["y"].append(yi)
                vrows["area"].append(np.nan)
                rv = _disc_mean(red, xi, yi, nucleus_px / 2)
                gv = _disc_mean(green, xi, yi, nucleus_px / 2)
                vrows["red"].append(rv)
                vrows["green"].append(gv)
                vrows["red_med"].append(rv)
                vrows["green_med"].append(gv)
                vrows["edge"].append(xi < margin or yi < margin or xi > w - 1 - margin or yi > h - 1 - margin)
                vtid.append(sid)
                vxr.append(x)
                vyr.append(y)
    conf = [job["conf"].get(f) for f in frames]
    meas = {"colonies": [None] * len(frames), "colony_area": [None] * len(frames)}
    if has_cells and "min_object_halfpx" in s:
        meas = measure_movie(job["mask_dir"], frames, s["min_object_halfpx"], s["halfpx_um2"],
                             removed=job.get("removed"))
        conf = [m if m is not None else c for m, c in zip(meas["confluence"], conf)]
    q_ = job.get("progress_q")
    if q_ is not None:
        try:
            q_.put(1)  # one movie tracked
        except Exception:
            pass
    n_real = len(cat["frame"])
    out = {}
    for k in DET_KEYS:
        v = np.asarray(vrows[k]) if vrows[k] else np.zeros(0)
        out[k] = np.concatenate([np.asarray(cat[k]), v.astype(np.asarray(cat[k]).dtype if cat[k].size else v.dtype)])
    interp = np.concatenate([np.zeros(n_real, bool), np.ones(len(vtid), bool)])
    return {
        "movie": job["movie"],
        "det": out,
        "interp": interp,
        "x_reg": np.concatenate([xr, np.asarray(vxr, dtype=float)]).astype(np.float32),
        "y_reg": np.concatenate([yr, np.asarray(vyr, dtype=float)]).astype(np.float32),
        "track_id": np.concatenate([tr["track_id"], np.asarray(vtid, dtype=np.int64)]),
        "parent": tr["parent"],
        "low_conf": sorted(tr["low_conf"]),
        "frames": frames,
        "confluence": conf,
        "colonies": meas["colonies"],
        "colony_area": meas["colony_area"],
        "focus": [(job.get("focus") or {}).get(f) for f in frames],
        "cells": [(job.get("cells") or {}).get(f) for f in frames],
        "shifts": [list(sh[f]) for f in frames],
        "ranges": job["ranges"],
        "shape": shape,
        "seconds": time.time() - t0,
    }


def retrack(det_frame, x_reg, y_reg, red, green, area, s: dict, nucleus_px: float):
    return track_movie(np.asarray(det_frame, dtype=np.int64), np.stack([x_reg, y_reg], axis=1), red, green, area,
                       s["search_radius_px"], s["max_gap_frames"], s["daughter_radius_px"], nucleus_px,
                       s.get("min_cycle_frames", 4))
