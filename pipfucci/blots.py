"""Western blot experiments: replicates of band intensities, normalised to a loading control, averaged,
with a publication figure.

An experiment is a folder in the western blots folder (~/Documents/Mitosight western blots/<name>/):
  experiment.json   the setup and every box and mark (below)
  images/           copies of the images added (originals are never changed)
  Figures/          saved figures and CSV files

experiment.json:
  name; lanes (count), names [...], reference (lane set to 1.0)
  replicates  ["Replicate 1", ...]
  proteins    [{id, name, role: "target" | "loading"}]   (the first "loading" one normalises the targets)
  settings    {background: "baseline" | "edges" | "none", center: bool, lane_width: 0.4-1}
  data        {"<replicate index>": {"<protein id>": entry}}
     entry: chemi {file} (the chemiluminescence image, measured), color {file} (the colorimetric image with
            the prestained ladder, for molecular weight), rotation (degrees, both images), invert
            ("auto" | true | false), rect [x0, y0, x1, y1] around the row of bands, lanes [[x0, x1], ...] or
            null (custom lane edges; else equal lanes), marks [{y, kda}] (ladder bands)
            All coordinates are pixels of the straightened chemiluminescence image.
  figure      {pick: {protein id: replicate}, strength: {protein id: contrast}, error: "sd" | "sem",
               points: bool, stats: "none" | "ttest", ladder: name}

How a band is measured (as ImageJ's gel analyser, the usual method in papers): the image is turned so
that more protein is a higher number (dark bands on a light background are inverted); each lane's profile
is the sum of each pixel row across the lane; "baseline" draws a straight line under the band between the
profile's two ends (the mean of the top and bottom 8% of rows: empty membrane) and the band's volume is the
area above it; "edges" uses the median of the box's top and bottom pixel rows; "none" the plain sum.
Normalisation: target volume / loading-control volume in the same lane and replicate, divided by that ratio
in the reference lane (so the reference lane is 1.0). Across replicates: mean and SD (or SEM) of those
relative values; the optional test is a one-sample t-test of log2(relative) against 0 (no change), per lane.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import shutil
import time
from pathlib import Path

import numpy as np

IMAGE_EXT = (".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp")
PROPRIETARY = {".scn": "Bio-Rad Image Lab", ".1sc": "Bio-Rad Quantity One", ".sgd": "Syngene GeneTools",
               ".gel": "Molecular Dynamics", ".lsm": "Zeiss"}
PREVIEW_MAX = 1400  # longest side of the picture shown in the window
LADDERS = {"Precision Plus Protein Dual Color (Bio-Rad)": [250, 150, 100, 75, 50, 37, 25, 20, 15, 10],
           "Precision Plus Protein All Blue (Bio-Rad)": [250, 150, 100, 75, 50, 37, 25, 20, 15, 10],
           "PageRuler Plus Prestained (Thermo)": [250, 130, 100, 70, 55, 35, 25, 15, 10],
           "PageRuler Prestained (Thermo)": [180, 130, 100, 70, 55, 40, 35, 25, 15, 10],
           "Spectra Multicolor Broad Range (Thermo)": [260, 140, 100, 70, 50, 40, 35, 25, 15, 10],
           "Chameleon Duo (LI-COR)": [260, 125, 90, 70, 50, 38, 33, 24, 17, 10],
           "Novex Sharp Pre-stained (Invitrogen)": [260, 160, 110, 80, 60, 50, 40, 30, 20, 15, 10, 3.5]}

_RAW: dict = {}  # (path, mtime) -> (array, info)
_ROT: dict = {}  # (path, mtime, rotation) -> array


def root() -> Path:
    return Path(os.environ.get("PIPFUCCI_BLOTS_DIR") or Path.home() / "Documents" / "Mitosight western blots")


# ---------------------------------------------------------------- reading images
def _read(path: str) -> tuple[np.ndarray, dict]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in PROPRIETARY:
        raise ValueError(f"{p.name} is in {PROPRIETARY[ext]}'s own format. Export it from that software as a "
                         "16-bit TIFF without adjustments (in Image Lab: File › Export › Export for Analysis) "
                         "and add the TIFF.")
    if ext not in IMAGE_EXT:
        raise ValueError(f"{p.name}: add a TIFF (best), PNG or JPEG image of the blot.")
    from .io_incucyte import patiently

    def load():
        if ext in (".tif", ".tiff"):
            import tifffile

            try:
                with tifffile.TiffFile(path) as tf:
                    return np.asarray(tf.pages[0].asarray()), len(tf.pages)
            except Exception:
                pass
        from PIL import Image

        with Image.open(path) as im:
            pages = getattr(im, "n_frames", 1)
            im.seek(0)
            if im.mode in ("I;16", "I;16B", "I;16L", "I"):
                return np.asarray(im), pages
            return np.asarray(im.convert("RGB") if im.mode not in ("L", "RGB", "RGBA") else im), pages

    try:
        img, pages = patiently(load)
    except ValueError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Could not read {p.name}: {e}") from None
    colour = False
    if img.ndim == 3 and img.shape[-1] in (3, 4):
        rgb = img[..., :3].astype(np.float64)
        if np.allclose(rgb[..., 0], rgb[..., 1], atol=1) and np.allclose(rgb[..., 0], rgb[..., 2], atol=1):
            img = img[..., 0]  # grey stored as colour
        else:
            colour = True
            img = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(img.dtype)
    elif img.ndim == 3:
        pages = max(pages, img.shape[0])
        img = img[0]
    if img.ndim != 2:
        raise ValueError(f"{p.name}: not a single grey or colour picture.")
    dt = img.dtype
    if dt == np.uint8:
        full, bits = 255.0, 8
    elif dt == np.uint16:
        full, bits = 65535.0, 16
    elif np.issubdtype(dt, np.integer):
        full, bits = float(img.max() or 1), int(dt.itemsize * 8)
    else:
        full, bits = float(np.nanmax(img) or 1), 32
    a = img.astype(np.float32)
    lo, hi = float(a.min()), float(a.max())
    # clipping: 20+ pixels at exactly the top (or bottom) value of a 16-bit image is a cut-off, even below
    # 65,535 (12-bit cameras); 8-bit images are clipped at 0 and 255
    n_hi, n_lo = int((a >= hi).sum()), int((a <= lo).sum())
    if bits == 16:
        sat_hi = hi if (hi >= full or n_hi >= 20) else None
        sat_lo = lo if (lo <= 0 or n_lo >= 20) else None
    elif bits == 8:
        sat_hi = 255.0 if hi >= 255 else None
        sat_lo = 0.0 if lo <= 0 else None
    else:
        sat_hi = sat_lo = None
    sub = a[:: max(1, a.shape[0] // 512), :: max(1, a.shape[1] // 512)]
    p1, p999, med = (float(v) for v in np.percentile(sub, [1, 99.9, 50]))
    info = {"name": p.name, "width": int(a.shape[1]), "height": int(a.shape[0]), "bits": bits, "full": full,
            "lossy": ext in (".jpg", ".jpeg"), "colour": colour, "pages": int(pages),
            "light_background": bool(med > (p1 + p999) / 2), "sat_hi": sat_hi, "sat_lo": sat_lo}
    return a, info


def load(path) -> tuple[np.ndarray, dict]:
    key = (str(path), Path(path).stat().st_mtime_ns)
    if key not in _RAW:
        if len(_RAW) > 12:
            _RAW.clear()
            _ROT.clear()
        _RAW[key] = _read(str(path))
    return _RAW[key]


def straightened(path, rotation: float) -> tuple[np.ndarray, dict]:
    a, info = load(path)
    rotation = round(float(rotation or 0), 2)
    if not rotation:
        return a, info
    key = (str(path), Path(path).stat().st_mtime_ns, rotation)
    if key not in _ROT:
        from scipy import ndimage as ndi

        if len(_ROT) > 12:
            _ROT.clear()
        _ROT[key] = ndi.rotate(a, rotation, reshape=False, order=1, mode="nearest")
    return _ROT[key], info


def inverted(info: dict, invert) -> bool:
    return info["light_background"] if invert in (None, "auto") else bool(invert)


def _png(arr_or_im) -> bytes:
    from PIL import Image

    im = arr_or_im if isinstance(arr_or_im, Image.Image) else Image.fromarray(arr_or_im)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def preview_factor(w: int, h: int) -> int:
    return max(1, math.ceil(max(w, h) / PREVIEW_MAX))


def preview_chemi(path, rotation: float, invert="auto") -> bytes:
    """The straightened chemiluminescence image for the window, always dark bands on a light background,
    contrast stretched (display only) and reduced by a whole factor (image pixel = preview pixel x f)."""
    from PIL import Image

    a, info = straightened(path, rotation)
    sig = (info["full"] - a) if inverted(info, invert) else a
    f = preview_factor(*a.shape[::-1])
    lo, hi = np.percentile(sig[:: max(1, f // 2), :: max(1, f // 2)], [0.5, 99.8])
    u8 = (255 - np.clip((sig - lo) / max(hi - lo, 1e-6) * 255, 0, 255)).astype(np.uint8)
    im = Image.fromarray(u8)
    return _png(im.reduce(f) if f > 1 else im)


def preview_color(path, rotation: float, size: tuple[int, int]) -> bytes:
    """The colorimetric (ladder) image, straightened, at the chemiluminescence image's preview size."""
    from PIL import Image

    from .io_incucyte import patiently

    def opened():
        with Image.open(path) as im:
            im.seek(0)
            if im.mode in ("I;16", "I;16B", "I;16L", "I"):
                a = np.asarray(im).astype(np.float32)
                lo, hi = np.percentile(a, [0.5, 99.8])
                return Image.fromarray(np.clip((a - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)).convert("RGB")
            return im.convert("RGB")

    im = patiently(opened)
    if rotation:
        im = im.rotate(float(rotation), resample=Image.BILINEAR, fillcolor=(255, 255, 255))
    return _png(im.resize(size, Image.BILINEAR))


def crop_png(path, rotation: float, invert, box, strength: float = 1.0, max_w: int = 1600, levels=None) -> bytes:
    """A strip for the figure: the box of the straightened image, dark bands on white, one linear contrast
    for the whole strip (auto: background to the strongest band; strength > 1 darkens). `levels`: another box
    whose contrast is used, so an uncropped blot looks exactly like the strip cut from it."""
    from PIL import Image

    a, info = straightened(path, rotation)
    x0, y0, x1, y1 = _clip_rect(box, info["width"], info["height"])
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise ValueError("The strip is empty.")
    inv = inverted(info, invert)
    sig = (info["full"] - a[y0:y1, x0:x1]) if inv else a[y0:y1, x0:x1]
    ref = sig
    if levels is not None:
        lx0, ly0, lx1, ly1 = _clip_rect(levels, info["width"], info["height"])
        if lx1 - lx0 >= 2 and ly1 - ly0 >= 2:
            ref = (info["full"] - a[ly0:ly1, lx0:lx1]) if inv else a[ly0:ly1, lx0:lx1]
    lo, hi = np.percentile(ref, [2, 99.9])
    hi = lo + (hi - lo) / max(0.2, float(strength or 1))
    u8 = (255 - np.clip((sig - lo) / max(hi - lo, 1e-6) * 255, 0, 255)).astype(np.uint8)
    im = Image.fromarray(u8)
    if im.width > max_w:
        im = im.resize((max_w, max(1, round(im.height * max_w / im.width))), Image.LANCZOS)
    return _png(im)


# ---------------------------------------------------------------- measuring
def lane_boxes(sig: np.ndarray, rect, n: int, width: float = 0.8, center: bool = True) -> list[tuple[int, int]]:
    """x ranges of n equal lanes inside rect, `width` of each lane's share, moved onto each band's centre
    (at most a quarter lane) when `center`."""
    x0, y0, x1, y1 = rect
    pitch = (x1 - x0) / n
    w = max(1.0, width * pitch)
    cols = sig[y0:y1, x0:x1].sum(axis=0) if center else None
    out = []
    for i in range(n):
        c = x0 + (i + 0.5) * pitch
        if center and cols is not None:
            a, b = int(round(i * pitch)), int(round((i + 1) * pitch))
            seg = cols[a:b].astype(np.float64)
            if seg.size > 2:
                wts = np.clip(seg - np.percentile(seg, 20), 0, None)
                if wts.sum() > 0 and wts.max() > 3 * (np.median(np.abs(np.diff(seg))) + 1e-9):
                    cc = x0 + a + float((wts * np.arange(seg.size)).sum() / wts.sum()) + 0.5
                    c = min(max(cc, c - pitch / 4), c + pitch / 4)
        out.append((int(round(max(x0, c - w / 2))), int(round(min(x1, c + w / 2)))))
    return out


def band_volume(sig: np.ndarray, y0: int, y1: int, bx0: int, bx1: int, method: str = "baseline") -> tuple[float, bool]:
    """(volume, touches) of one lane; touches: the band's peak is in the box's top or bottom eighth."""
    sub = sig[y0:y1, bx0:bx1].astype(np.float64)
    if sub.size == 0:
        return 0.0, False
    prof = sub.sum(axis=1)
    k = max(1, int(round(0.08 * len(prof))))
    if method == "none":
        return float(prof.sum()), False
    if method == "edges":
        bg = float(np.median(np.concatenate([sub[:2].ravel(), sub[-2:].ravel()])))
        net = prof - bg * sub.shape[1]
    else:
        a, b = prof[:k].mean(), prof[-k:].mean()
        ia, ib = (k - 1) / 2, len(prof) - 1 - (k - 1) / 2
        t = (np.arange(len(prof)) - ia) / max(ib - ia, 1e-9)
        net = prof - (a + (b - a) * t)
    peak = int(np.argmax(net))
    touches = len(prof) >= 8 and (peak < k or peak >= len(prof) - k) and net[peak] > 0
    return max(0.0, float(net.sum())), bool(touches)


def _clip_rect(rect, w, h):
    x0, y0, x1, y1 = (int(round(v)) for v in rect)
    x0, x1 = sorted((min(max(x0, 0), w), min(max(x1, 0), w)))
    y0, y1 = sorted((min(max(y0, 0), h), min(max(y1, 0), h)))
    return x0, y0, x1, y1


def measure(path, ent: dict, n: int, st: dict) -> dict:
    """One protein image of one replicate: every lane's band volume."""
    a, info = straightened(path, ent.get("rotation", 0))
    inv = inverted(info, ent.get("invert", "auto"))
    out = {"inverted": inv, "image": {k: info[k] for k in ("name", "width", "height", "bits", "lossy", "colour", "pages")},
           "factor": preview_factor(info["width"], info["height"]), "rect": None, "lanes": None, "custom": False}
    if not ent.get("rect"):
        return out
    x0, y0, x1, y1 = _clip_rect(ent["rect"], info["width"], info["height"])
    if x1 - x0 < n * 2 or y1 - y0 < 4:
        return out
    sig = (info["full"] - a) if inv else a
    custom = ent.get("lanes")
    if custom and len(custom) == n:
        boxes = [(max(x0, int(round(min(l, r)))), min(x1, int(round(max(l, r))))) for l, r in custom]
    else:
        boxes = lane_boxes(sig, (x0, y0, x1, y1), n, st["lane_width"], st["center"])
    lanes = []
    tol = 0.002 * info["full"]
    lvl = info["sat_lo"] if inv else info["sat_hi"]
    for bx0, bx1 in boxes:
        vol, touch = band_volume(sig, y0, y1, bx0, bx1, st["background"]) if bx1 > bx0 else (0.0, False)
        raw = a[y0:y1, bx0:bx1]
        sat = 0 if lvl is None or raw.size == 0 else int(((raw <= lvl + tol) if inv else (raw >= lvl - tol)).sum())
        lanes.append({"x0": bx0, "x1": bx1, "volume": vol, "saturated": sat, "touches": touch})
    out.update(rect=[x0, y0, x1, y1], lanes=lanes, custom=bool(custom and len(custom) == n))
    return out


# ---------------------------------------------------------------- experiments
def _slug(name: str) -> str:
    """A folder or file name: the name without the characters file systems refuse."""
    s = re.sub(r'[/\\:*?"<>|\x00-\x1f]+', "_", str(name)).strip(" .")
    return s[:80] or "Experiment"


def folder(name: str) -> Path:
    return root() / _slug(name)


def new_experiment(name: str) -> dict:
    name = str(name or "").strip() or time.strftime("Western blot %Y-%m-%d")
    if (folder(name) / "experiment.json").exists():
        raise ValueError(f"There is already an experiment called “{name}”.")
    return save_exp(clean_exp({"name": name}))


def _pid(existing: set) -> str:
    i = 1
    while f"p{i}" in existing:
        i += 1
    return f"p{i}"


def clean_exp(e: dict) -> dict:
    n = max(1, min(40, int(e.get("lanes") or 6)))
    names = [str(x)[:40] for x in (e.get("names") or [])][:n]
    names += [str(i + 1) for i in range(len(names), n)]
    reps = [str(r)[:40] or f"Replicate {i + 1}" for i, r in enumerate(e.get("replicates") or [])][:8]
    if not reps:
        reps = ["Replicate 1", "Replicate 2", "Replicate 3"]
    proteins, ids = [], set()
    for p in (e.get("proteins") or [])[:12]:
        pid = str(p.get("id") or "")
        if not re.fullmatch(r"p\d{1,3}", pid) or pid in ids:
            pid = _pid(ids)
        ids.add(pid)
        proteins.append({"id": pid, "name": str(p.get("name") or "Protein")[:60].strip() or "Protein",
                         "role": "loading" if p.get("role") == "loading" else "target"})
    if not proteins and "proteins" not in e:
        proteins = [{"id": "p1", "name": "Target protein", "role": "target"},
                    {"id": "p2", "name": "Loading control", "role": "loading"}]
    st = e.get("settings") or {}
    settings = {"background": st.get("background") if st.get("background") in ("baseline", "edges", "none") else "baseline",
                "center": bool(st.get("center", True)),
                "lane_width": max(0.4, min(1.0, float(st.get("lane_width") or 0.8)))}
    data = {}
    for r in range(len(reps)):
        src = (e.get("data") or {}).get(str(r)) or {}
        row = {}
        for p in proteins:
            ent = src.get(p["id"])
            if not ent:
                continue
            c = {"chemi": {"file": str(ent["chemi"]["file"])} if (ent.get("chemi") or {}).get("file") else None,
                 "color": {"file": str(ent["color"]["file"])} if (ent.get("color") or {}).get("file") else None,
                 "rotation": max(-45.0, min(45.0, float(ent.get("rotation") or 0))),
                 "invert": ent.get("invert", "auto") if ent.get("invert", "auto") in ("auto", True, False) else "auto",
                 "rect": [float(v) for v in ent["rect"]] if ent.get("rect") and len(ent["rect"]) == 4 else None,
                 "lanes": [[float(a), float(b)] for a, b in ent["lanes"]] if ent.get("lanes") and len(ent["lanes"]) == n else None,
                 "marks": sorted(({"y": float(m["y"]), "kda": float(m["kda"])} for m in (ent.get("marks") or [])[:24]
                                  if m.get("kda") not in (None, "") and float(m["kda"]) > 0), key=lambda m: m["y"])}
            if c["chemi"] or c["color"]:
                row[p["id"]] = c
        if row:
            data[str(r)] = row
    fig = e.get("figure") or {}
    pids = {p["id"] for p in proteins}
    figure = {"pick": {k: int(v) for k, v in (fig.get("pick") or {}).items() if k in pids and 0 <= int(v) < len(reps)},
              "strength": {k: max(0.3, min(4.0, float(v))) for k, v in (fig.get("strength") or {}).items() if k in pids},
              "error": "sem" if fig.get("error") == "sem" else "sd", "points": bool(fig.get("points", True)),
              "stats": "ttest" if fig.get("stats") == "ttest" else "none",
              "ladder": fig.get("ladder") if fig.get("ladder") in LADDERS else next(iter(LADDERS)),
              "dpi": 600 if fig.get("dpi") == 600 else 300}
    return {"version": 2, "name": str(e.get("name") or "Western blot")[:80].strip() or "Western blot", "lanes": n,
            "names": names, "reference": max(0, min(n - 1, int(e.get("reference") or 0))), "replicates": reps,
            "proteins": proteins, "settings": settings, "data": data, "figure": figure}


def load_exp(name: str) -> dict:
    f = folder(name) / "experiment.json"
    if not f.exists():
        raise ValueError(f"No experiment called “{name}”.")
    return clean_exp(json.loads(f.read_text()))


def save_exp(e: dict) -> dict:
    e = clean_exp(e)
    d = folder(e["name"])
    (d / "images").mkdir(parents=True, exist_ok=True)
    tmp = d / "experiment.json.tmp"
    tmp.write_text(json.dumps({**e, "saved": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=1, ensure_ascii=False))
    os.replace(tmp, d / "experiment.json")
    return e


def list_experiments() -> list[dict]:
    out = []
    if not root().is_dir():
        return out
    for f in sorted(root().glob("*/experiment.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            e = clean_exp(json.loads(f.read_text()))
        except Exception:  # noqa: BLE001
            continue
        ck = checklist(e)
        out.append({"name": e["name"], "proteins": [p["name"] for p in e["proteins"]], "replicates": len(e["replicates"]),
                    "lanes": e["lanes"], "done": ck["done"], "total": ck["total"],
                    "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime))})
    return out


def image_path(e: dict, file: str) -> Path:
    p = folder(e["name"]) / "images" / Path(file).name
    if not p.exists():
        raise ValueError(f"The image {Path(file).name} is missing from the experiment's images folder.")
    return p


def add_image(e: dict, rep: int, pid: str, kind: str, src: str) -> dict:
    """Copy an image into the experiment and attach it to a protein of a replicate."""
    e = clean_exp(e)
    if kind not in ("chemi", "color") or not (0 <= rep < len(e["replicates"])):
        raise ValueError("Unknown image slot.")
    prot = next((p for p in e["proteins"] if p["id"] == pid), None)
    if not prot:
        raise ValueError("Unknown protein.")
    if kind == "chemi":
        load(src)  # fails early, with a clear message, for files that can't be measured
    elif Path(src).suffix.lower() not in IMAGE_EXT:
        raise ValueError(f"{Path(src).name}: add a TIFF, PNG or JPEG of the colorimetric (ladder) image.")
    d = folder(e["name"]) / "images"
    d.mkdir(parents=True, exist_ok=True)
    stem = _slug(f"{e['replicates'][rep]} {prot['name']} {'chemiluminescence' if kind == 'chemi' else 'colorimetric'}")
    ext = Path(src).suffix.lower()
    dest, k = d / f"{stem}{ext}", 2
    while dest.exists():
        dest, k = d / f"{stem} ({k}){ext}", k + 1
    shutil.copy2(src, dest)
    ent = e["data"].setdefault(str(rep), {}).setdefault(pid, {"chemi": None, "color": None, "rotation": 0.0,
                                                              "invert": "auto", "rect": None, "lanes": None, "marks": []})
    old = ent.get(kind)
    ent[kind] = {"file": dest.name}
    if kind == "chemi" and old:  # a different picture: its box and lanes don't fit it any more
        ent.update(rect=None, lanes=None)
    if old and old.get("file") != dest.name:
        try:
            (d / old["file"]).unlink()
        except OSError:
            pass
    return save_exp(e)


def remove_image(e: dict, rep: int, pid: str, kind: str) -> dict:
    e = clean_exp(e)
    ent = (e["data"].get(str(rep)) or {}).get(pid)
    if ent and ent.get(kind):
        try:
            (folder(e["name"]) / "images" / ent[kind]["file"]).unlink()
        except OSError:
            pass
        ent[kind] = None
        if kind == "chemi":
            ent.update(rect=None, lanes=None)
    return save_exp(e)


def figure_picks(e: dict) -> dict:
    """The replicate whose picture each protein shows in the final figure: the one chosen, else the first
    with an image and a box."""
    out = {}
    for p in e["proteins"]:
        ok = [r for r in range(len(e["replicates"]))
              if (((e["data"].get(str(r)) or {}).get(p["id"]) or {}).get("rect")
                  and ((e["data"].get(str(r)) or {}).get(p["id"]) or {}).get("chemi"))]
        want = e["figure"]["pick"].get(p["id"])
        if want in ok:
            out[p["id"]] = want
        elif ok:
            out[p["id"]] = ok[0]
    return out


def checklist(e: dict) -> dict:
    """What is still missing: per replicate and protein, the chemiluminescence image, the colorimetric
    (ladder) image and the box around the bands; per protein, kDa marks on the image picked for the final
    figure; and a loading control."""
    cells, missing, done, total = [], [], 0, 0
    pick = figure_picks(e)
    for r, rname in enumerate(e["replicates"]):
        row = []
        for p in e["proteins"]:
            ent = (e["data"].get(str(r)) or {}).get(p["id"]) or {}
            c = {"chemi": bool(ent.get("chemi")), "color": bool(ent.get("color")),
                 "box": bool(ent.get("chemi") and ent.get("rect"))}
            row.append(c)
            for k, what in (("chemi", "chemiluminescence image"), ("color", "colorimetric (ladder) image"),
                            ("box", "box around the bands")):
                total += 1
                done += c[k]
                if not c[k] and not (k == "box" and not c["chemi"]):
                    missing.append({"rep": r, "pid": p["id"], "text": f"{rname} · {p['name']}: {what}"})
        cells.append(row)
    kda = {}
    for p in e["proteins"]:
        r = pick.get(p["id"])
        ent = (e["data"].get(str(r)) or {}).get(p["id"]) if r is not None else None
        kda[p["id"]] = bool(ent and ent.get("marks"))
        total += 1
        done += kda[p["id"]]
        if r is not None and not kda[p["id"]]:
            missing.append({"rep": r, "pid": p["id"],
                            "text": f"Final figure · {p['name']}: kDa marks on {e['replicates'][r]}’s image (click the ladder bands)"})
    has_lc = any(p["role"] == "loading" for p in e["proteins"])
    has_t = any(p["role"] == "target" for p in e["proteins"])
    total += 2
    done += has_lc + has_t
    if not has_t:
        missing.insert(0, {"rep": None, "pid": None, "text": "Add a protein to measure"})
    if not has_lc:
        missing.insert(0, {"rep": None, "pid": None, "text": "Set one protein as the loading control"})
    return {"cells": cells, "kda": kda, "done": done, "total": total, "missing": missing}


def analyze(e: dict) -> dict:
    """Every replicate measured and normalised, the average across replicates, the checklist and what the
    final figure needs."""
    e = clean_exp(e)
    n, names, ref, st = e["lanes"], e["names"], e["reference"], e["settings"]
    loading = next((p for p in e["proteins"] if p["role"] == "loading"), None)
    targets = [p for p in e["proteins"] if p["role"] == "target"]
    reps = []
    for r, rname in enumerate(e["replicates"]):
        rows, warnings = {}, []
        for p in e["proteins"]:
            ent = (e["data"].get(str(r)) or {}).get(p["id"])
            if not ent or not ent.get("chemi"):
                continue
            try:
                m = measure(image_path(e, ent["chemi"]["file"]), ent, n, st)
            except (ValueError, OSError) as err:
                warnings.append(f"{p['name']}: {err}")
                continue
            rows[p["id"]] = m
            im = m["image"]
            if im["lossy"]:
                warnings.append(f"{p['name']}: a JPEG; compression changes pixel values. Use the 16-bit TIFF from the imager.")
            elif im["bits"] == 8:
                warnings.append(f"{p['name']}: an 8-bit image (256 grey levels). A 16-bit TIFF from the imager is better.")
            if im["colour"]:
                warnings.append(f"{p['name']}: a colour image, measured as grey. Export the chemiluminescence as a grey TIFF.")
            if m["lanes"]:
                sat = [names[i] for i, ln in enumerate(m["lanes"]) if ln["saturated"] >= 3]
                if sat:
                    warnings.append(f"{p['name']}: saturated pixels in lane {', '.join(sat)}; saturated bands read too low. "
                                    "Use a shorter exposure in which no band is saturated.")
                touch = [names[i] for i, ln in enumerate(m["lanes"]) if ln["touches"]]
                if touch:
                    warnings.append(f"{p['name']}: the band touches the top or bottom of the box in lane {', '.join(touch)}; "
                                    "make the box taller.")
        lc = rows.get(loading["id"]) if loading else None
        lc_ok = bool(lc and lc["lanes"])
        if lc_ok:
            v = np.array([ln["volume"] for ln in lc["lanes"]], dtype=float)
            if v.mean() > 0 and v.std() / v.mean() > 0.25:
                warnings.append(f"{loading['name']}: loading varies a lot between lanes ({v.std() / v.mean() * 100:.0f}% CV). "
                                "Normalisation corrects for it, but check equal loading next time.")
        results = []
        for p in targets:
            m = rows.get(p["id"])
            if not m or not m["lanes"]:
                continue
            lanes = []
            for i, ln in enumerate(m["lanes"]):
                lv = lc["lanes"][i]["volume"] if lc_ok else None
                ratio = (ln["volume"] / lv if lv and lv > 0 else None) if lc_ok else ln["volume"]
                lanes.append({"lane": i, "name": names[i], "target": ln["volume"], "loading": lv, "ratio": ratio})
            base = lanes[ref]["ratio"]
            for x in lanes:
                x["relative"] = x["ratio"] / base if base and x["ratio"] is not None else None
            if not base:
                warnings.append(f"{p['name']}: no band in the reference lane ({names[ref]}); pick another reference lane.")
            results.append({"id": p["id"], "name": p["name"], "normalised": lc_ok, "lanes": lanes})
        if results and not lc_ok:
            warnings.append("No loading control measured in this replicate yet: values are not normalised for loading.")
        reps.append({"name": rname, "rows": rows, "results": results, "warnings": warnings})
    summary = []
    for p in targets:
        lanes = []
        for i in range(n):
            vals, by = [], []
            for r, rep in enumerate(reps):
                t = next((x for x in rep["results"] if x["id"] == p["id"]), None)
                v = t["lanes"][i]["relative"] if t and t["normalised"] else None
                if v is not None:
                    vals.append(v)
                    by.append(r)
            k = len(vals)
            sd = float(np.std(vals, ddof=1)) if k > 1 else None
            pval = None
            if k >= 2 and i != ref and all(v > 0 for v in vals):
                lg = np.log2(vals)
                if np.std(lg) > 0:
                    from scipy import stats

                    pval = float(stats.ttest_1samp(lg, 0.0).pvalue)
            lanes.append({"lane": i, "name": names[i], "values": vals, "replicates": by, "n": k,
                          "mean": float(np.mean(vals)) if k else None, "sd": sd,
                          "sem": sd / math.sqrt(k) if sd is not None else None, "p": pval})
        summary.append({"id": p["id"], "name": p["name"], "lanes": lanes, "n": max((x["n"] for x in lanes), default=0)})
    picks = figure_picks(e)
    fig = []
    for p in e["proteins"]:
        r = picks.get(p["id"])
        m = reps[r]["rows"].get(p["id"]) if r is not None else None
        if not m or not m["lanes"]:
            continue
        ent = e["data"][str(r)][p["id"]]
        fig.append({"id": p["id"], "name": p["name"], "role": p["role"], "replicate": r, "rect": m["rect"],
                    "centers": [(ln["x0"] + ln["x1"]) / 2 for ln in m["lanes"]], "marks": ent["marks"],
                    "strength": e["figure"]["strength"].get(p["id"], 1.0),
                    "choices": [k for k in range(len(e["replicates"])) if (reps[k]["rows"].get(p["id"]) or {}).get("lanes")]})
    return {"exp": e, "replicates": reps, "summary": summary, "checklist": checklist(e), "figure": fig,
            "ladders": LADDERS, "folder": str(folder(e["name"]))}


def _f(v, digits=4):
    if v is None:
        return ""
    return f"{v:.{digits}g}" if digits > 4 else f"{v:.{digits}f}"


def export_csv(an: dict) -> Path:
    e = an["exp"]
    d = folder(e["name"]) / "Figures"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{_slug(e['name'])} band intensities.csv"
    ref = e["names"][e["reference"]]
    bg = {"baseline": "lane baseline (ImageJ-style)", "edges": "median of the box's top and bottom edges",
          "none": "none"}[e["settings"]["background"]]
    lc = next((x["name"] for x in e["proteins"] if x["role"] == "loading"), "none")
    with p.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow([f"Experiment: {e['name']}. Loading control: {lc}. Values relative to lane {ref} (= 1)."])
        w.writerow([])
        w.writerow(["Average across replicates"])
        w.writerow(["protein", "lane", "lane name", "n", "mean", "SD", "SEM", "p (one-sample t-test of log2 vs 0)"]
                   + list(e["replicates"]))
        for t in an["summary"]:
            for x in t["lanes"]:
                per = dict(zip(x["replicates"], x["values"]))
                w.writerow([t["name"], x["lane"] + 1, x["name"], x["n"], _f(x["mean"]), _f(x["sd"]), _f(x["sem"]),
                            _f(x["p"], 4)] + [_f(per.get(r)) for r in range(len(e["replicates"]))])
        w.writerow([])
        w.writerow(["Each replicate"])
        w.writerow(["replicate", "protein", "lane", "lane name", "protein volume", "loading control volume", "ratio",
                    f"relative to {ref}"])
        for rep in an["replicates"]:
            for t in rep["results"]:
                for x in t["lanes"]:
                    w.writerow([rep["name"], t["name"], x["lane"] + 1, x["name"], round(x["target"], 2),
                                "" if x["loading"] is None else round(x["loading"], 2), _f(x["ratio"], 6), _f(x["relative"])])
        w.writerow([])
        w.writerow([f"Volume: integrated intensity of the band above background ({bg}); lane width "
                    f"{round(e['settings']['lane_width'] * 100)}% of each lane. Measured with Mitosight."])
        for rep in an["replicates"]:
            for x in rep["warnings"]:
                w.writerow([f"Note ({rep['name']}): {x}"])
    return p


# ---------------------------------------------------------------- an example with known amounts
def _ladder_y(kda: float, H: int) -> float:
    return 40 + (math.log10(250) - math.log10(kda)) * (H - 80) / (math.log10(250) - math.log10(10))


def synthetic_image(path: str, amounts, kda: float = 50, seed: int = 0, light_background: bool = False,
                    rotation: float = 0.0, peak: float = 20000, bits: int = 16) -> dict:
    """A chemiluminescence-like image of one protein: a band at `kda` in each lane (amount x peak high) on
    an uneven background with noise. Returns the true band sums and a box around them."""
    import tifffile

    rng = np.random.default_rng(seed)
    n = len(amounts)
    H, W = 420, 90 * n + 110
    yy, xx = np.mgrid[:H, :W].astype(np.float64)
    img = 1500 + 800 * xx / W + 400 * yy / H
    yc = _ladder_y(kda, H)
    truth = []
    for i in range(n):
        xc = 80 + (i + 0.5) * 90 + rng.normal(0, 3)
        band = peak * amounts[i] * np.exp(-((yy - yc - rng.normal(0, 2)) ** 2) / (2 * 4.5 ** 2)) \
            / (1 + np.exp(-(xx - (xc - 26)) / 2.0)) / (1 + np.exp((xx - (xc + 26)) / 2.0))
        img += band
        truth.append(float(band.sum()))
    img += rng.normal(0, 60, img.shape)
    if rotation:
        from scipy import ndimage as ndi

        img = ndi.rotate(img, rotation, reshape=False, order=1, mode="nearest")
    full = 65535 if bits == 16 else 255
    if bits == 8:
        img = img / img.max() * 255
    out = np.clip(img, 0, full)
    if light_background:
        out = full - out
    out = out.astype(np.uint16 if bits == 16 else np.uint8)
    if path.lower().endswith((".tif", ".tiff")):
        tifffile.imwrite(path, out)
    else:
        from PIL import Image

        Image.fromarray(out).save(path)
    return {"truth": truth, "rect": [80, round(yc - 32), 80 + 90 * n, round(yc + 32)], "lanes": n, "size": (W, H)}


def synthetic_ladder(path: str, size: tuple[int, int], ladder=(250, 150, 100, 75, 50, 37, 25, 20, 15, 10)) -> list[dict]:
    """The colorimetric image: a pale membrane with a prestained ladder (blue; 75 and 25 kDa pink) at the
    left. Returns the ladder bands as marks."""
    from PIL import Image, ImageDraw

    W, H = size
    im = Image.new("RGB", (W, H), (236, 233, 226))
    dr = ImageDraw.Draw(im)
    marks = []
    for k in ladder:
        y = _ladder_y(k, H)
        dr.rectangle([22, y - 3, 58, y + 3], fill=(214, 60, 110) if k in (75, 25) else (52, 78, 170))
        marks.append({"y": round(y, 1), "kda": float(k)})
    im.save(path)
    return marks


def example(name: str = "Example – p21 and cyclin B1") -> dict:
    """A made-up experiment with known amounts: 3 replicates of p21, cyclin B1 and β-actin, boxes drawn,
    kDa marks on replicate 1, and one colorimetric image left out so the checklist shows something."""
    d = folder(name)
    if d.exists():
        shutil.rmtree(d)
    e = save_exp(clean_exp({"name": name, "lanes": 6, "names": ["DMSO", "0.1 µM", "0.5 µM", "1 µM", "5 µM", "10 µM"],
                            "proteins": [{"id": "p1", "name": "p21", "role": "target"},
                                         {"id": "p2", "name": "Cyclin B1", "role": "target"},
                                         {"id": "p3", "name": "β-actin", "role": "loading"}]}))
    base = {"p1": ([1, 1.8, 3.2, 4.0, 2.2, 1.1], 21), "p2": ([1, 0.7, 0.4, 0.25, 0.6, 0.95], 55), "p3": ([1] * 6, 42)}
    load_var = [1.0, 0.85, 1.15, 1.0, 0.9, 1.1]
    tmp = d / "_src"
    tmp.mkdir(parents=True, exist_ok=True)
    for r in range(3):
        rng = np.random.default_rng(100 + r)
        for pid, (amts, kda) in base.items():
            noise = 1 + rng.normal(0, 0.08, 6) if pid != "p3" else np.ones(6)
            a = [x * l * z for x, l, z in zip(amts, load_var, noise)]
            src = tmp / f"{pid}-{r}.tif"
            meta = synthetic_image(str(src), a, kda, seed=10 * r + int(pid[1:]), light_background=True, peak=12000)
            e = add_image(e, r, pid, "chemi", str(src))
            marks = []
            if not (r == 2 and pid == "p2"):
                lad = tmp / f"{pid}-{r}-ladder.png"
                marks = synthetic_ladder(str(lad), meta["size"])
                e = add_image(e, r, pid, "color", str(lad))
            ent = e["data"][str(r)][pid]
            ent["rect"] = meta["rect"]
            mid = (meta["rect"][1] + meta["rect"][3]) / 2
            ent["marks"] = [m for m in marks if abs(m["y"] - mid) < 90] if r == 0 else []
    shutil.rmtree(tmp, ignore_errors=True)
    return save_exp(e)
