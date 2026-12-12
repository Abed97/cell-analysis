"""Western blot densitometry: band volumes per lane, normalised to a loading control.

An analysis is a small spec, saved as "blot.json" in "<first image's name> blot analysis/" next to the image:
  images      [{path, rotation (degrees, + = anticlockwise), invert ("auto" | true | false)}]
  lanes       number of lanes; names [...]; reference (index of the lane set to 1.0)
  rows        [{name, role ("target" | "loading"), image (index into images), rect [x0, y0, x1, y1]}]
              rect: a box around one row of bands across all lanes, in the straightened image's pixels
  background  "baseline" | "edges" | "none";  lane_width (0.4-1.0 of each lane's share);  center (bool)

How a band is measured (as ImageJ's gel analyser does, the usual method in papers):
  signal: the image turned so that more protein is a higher number (dark bands on a light background
          are inverted against the image's full scale; the offset this adds is removed with the background);
  each lane's box is the row's box cut into equal lanes (optionally moved onto each band's centre),
  lane_width wide; its profile is the sum of each pixel row across the lane;
  "baseline": a straight line between the profile's two ends (the mean of the top and bottom 8% of
              rows, where there is no band) is the background; the band's volume is the profile's area
              above that line;
  "edges":    the median of the box's top and bottom two pixel rows is every pixel's background;
  "none":     the plain sum, for images the imager already background-corrected.
Normalisation: target volume / loading-control volume in the same lane, divided by that ratio in the
reference lane, so the reference lane is 1.0.
"""
from __future__ import annotations

import csv
import json
import math
import time
from pathlib import Path

import numpy as np

IMAGE_EXT = (".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp")
PROPRIETARY = {".scn": "Bio-Rad Image Lab", ".1sc": "Bio-Rad Quantity One", ".sgd": "Syngene GeneTools",
               ".gel": "Molecular Dynamics", ".lsm": "Zeiss"}
ROW_COLORS = ["#7AB0FF", "#C59BFF", "#5FD4C4", "#F27FB2", "#B8C46A"]
LOADING_COLOR = "#F59E5B"
PREVIEW_MAX = 1400  # longest side of the picture shown in the window

_RAW: dict = {}  # (path, mtime) -> (array, info)
_ROT: dict = {}  # (path, mtime, rotation) -> array


# ---------------------------------------------------------------- reading
def _read(path: str) -> tuple[np.ndarray, dict]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in PROPRIETARY:
        raise ValueError(f"{p.name} is in {PROPRIETARY[ext]}'s own format. Export it from that software as a "
                         "16-bit TIFF without adjustments (in Image Lab: File › Export › Export for Analysis) "
                         "and open the TIFF.")
    if ext not in IMAGE_EXT:
        raise ValueError(f"{p.name}: open a TIFF (best), PNG or JPEG image of the blot.")
    from .io_incucyte import patiently

    def load():
        if ext in (".tif", ".tiff"):
            import tifffile

            try:
                with tifffile.TiffFile(path) as tf:
                    pages = len(tf.pages)
                    return np.asarray(tf.pages[0].asarray()), pages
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
    elif img.ndim == 3:  # channels first (a stack): the first image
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
    # Clipping: many pixels at exactly the top (or bottom) value. 16-bit images have tens of thousands of
    # levels, so a plateau of 20+ pixels at the very top is a cut-off even below 65,535 (12-bit cameras).
    n_hi, n_lo = int((a >= hi).sum()), int((a <= lo).sum())
    if bits == 16:
        sat_hi = hi if (hi >= full or n_hi >= 20) else None
        sat_lo = lo if (lo <= 0 or n_lo >= 20) else None
    elif bits == 8:
        sat_hi = 255.0 if hi >= 255 else None
        sat_lo = 0.0 if lo <= 0 else None
    else:
        sat_hi = sat_lo = None
    p1, p999, med = (float(v) for v in np.percentile(a[:: max(1, a.shape[0] // 512), :: max(1, a.shape[1] // 512)],
                                                     [1, 99.9, 50]))
    light_bg = med > (p1 + p999) / 2
    info = {"name": p.name, "width": int(a.shape[1]), "height": int(a.shape[0]), "bits": bits, "full": full,
            "lossy": ext in (".jpg", ".jpeg"), "colour": colour, "pages": int(pages), "light_background": bool(light_bg),
            "sat_hi": sat_hi, "sat_lo": sat_lo}
    return a, info


def load(path: str) -> tuple[np.ndarray, dict]:
    key = (str(path), Path(path).stat().st_mtime_ns)
    if key not in _RAW:
        if len(_RAW) > 6:
            _RAW.clear()
            _ROT.clear()
        _RAW[key] = _read(path)
    return _RAW[key]


def straightened(path: str, rotation: float) -> tuple[np.ndarray, dict]:
    a, info = load(path)
    rotation = round(float(rotation or 0), 2)
    if not rotation:
        return a, info
    key = (str(path), Path(path).stat().st_mtime_ns, rotation)
    if key not in _ROT:
        from scipy import ndimage as ndi

        _ROT[key] = ndi.rotate(a, rotation, reshape=False, order=1, mode="nearest")
    return _ROT[key], info


def inverted(info: dict, invert) -> bool:
    return info["light_background"] if invert in (None, "auto") else bool(invert)


def preview_png(path: str, rotation: float) -> tuple[bytes, int]:
    """The straightened image for the window: contrast stretched (for display only), at most PREVIEW_MAX
    pixels long, reduced by a whole factor f (image pixel = preview pixel x f)."""
    import io

    from PIL import Image

    a, _ = straightened(path, rotation)
    f = max(1, math.ceil(max(a.shape) / PREVIEW_MAX))
    small = a[:: max(1, f // 2), :: max(1, f // 2)]
    lo, hi = np.percentile(small, [0.3, 99.8])
    u8 = np.clip((a - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)
    im = Image.fromarray(u8)
    if f > 1:
        im = im.reduce(f)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue(), f


# ---------------------------------------------------------------- measuring
def lane_boxes(sig: np.ndarray, rect, n: int, width: float = 0.8, center: bool = True) -> list[tuple[int, int]]:
    """x ranges of the n lanes inside rect: equal shares, `width` of each wide, moved onto the band's
    centre (at most a quarter lane) when `center`."""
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
    """(volume, touches) of one lane's box; touches: the band's peak lies in the box's top or bottom
    eighth, so part of it may be outside."""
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


def default_spec(path: str) -> dict:
    return {"version": 1, "images": [{"path": str(path), "rotation": 0.0, "invert": "auto"}], "lanes": 6,
            "names": [str(i + 1) for i in range(6)], "reference": 0,
            "rows": [{"name": "Target protein", "role": "target", "image": 0, "rect": None},
                     {"name": "Loading control", "role": "loading", "image": 0, "rect": None}],
            "background": "baseline", "lane_width": 0.8, "center": True}


def clean(spec: dict) -> dict:
    n = max(1, min(40, int(spec.get("lanes") or 6)))
    names = [str(x)[:40] for x in (spec.get("names") or [])][:n]
    names += [str(i + 1) for i in range(len(names), n)]
    images = [{"path": str(im["path"]), "rotation": max(-45.0, min(45.0, float(im.get("rotation") or 0))),
               "invert": im.get("invert", "auto") if im.get("invert", "auto") in ("auto", True, False) else "auto"}
              for im in spec.get("images") or []]
    if not images:
        raise ValueError("Open a blot image first.")
    rows = []
    for r in (spec.get("rows") or [])[:8]:
        rect = r.get("rect")
        rows.append({"name": str(r.get("name") or "Protein")[:60], "role": "loading" if r.get("role") == "loading" else "target",
                     "image": max(0, min(len(images) - 1, int(r.get("image") or 0))),
                     "rect": [float(v) for v in rect] if rect and len(rect) == 4 else None})
    return {"version": 1, "images": images, "lanes": n, "names": names,
            "reference": max(0, min(n - 1, int(spec.get("reference") or 0))), "rows": rows,
            "background": spec.get("background") if spec.get("background") in ("baseline", "edges", "none") else "baseline",
            "lane_width": max(0.4, min(1.0, float(spec.get("lane_width") or 0.8))), "center": bool(spec.get("center", True))}


def analyze(spec: dict) -> dict:
    """Every row's band volumes, and each target normalised to the loading control."""
    spec = clean(spec)
    n, warnings = spec["lanes"], []
    imgs = []
    for i, im in enumerate(spec["images"]):
        a, info = straightened(im["path"], im["rotation"])
        inv = inverted(info, im["invert"])
        imgs.append((a, info, inv))
        tag = f"{info['name']}: " if len(spec["images"]) > 1 else ""
        if info["lossy"]:
            warnings.append(f"{tag}JPEG compression changes pixel values; measure the original TIFF from the imager.")
        if info["bits"] == 8:
            warnings.append(f"{tag}8-bit image (256 grey levels): faint and strong bands can't both be measured well. "
                            "A 16-bit TIFF from the imager is better.")
        if info["colour"]:
            warnings.append(f"{tag}a colour image, measured as grey. Export a grey (single-channel) TIFF if you can.")
        if info["pages"] > 1:
            warnings.append(f"{tag}has {info['pages']} images inside; the first one is measured.")
    rows_out = []
    for r in spec["rows"]:
        a, info, inv = imgs[r["image"]]
        out = {"name": r["name"], "role": r["role"], "image": r["image"], "rect": None, "lanes": None}
        if r["rect"]:
            x0, y0, x1, y1 = _clip_rect(r["rect"], info["width"], info["height"])
            if x1 - x0 >= n * 2 and y1 - y0 >= 4:
                sig = (info["full"] - a) if inv else a
                boxes = lane_boxes(sig, (x0, y0, x1, y1), n, spec["lane_width"], spec["center"])
                lanes = []
                for bx0, bx1 in boxes:
                    vol, touch = band_volume(sig, y0, y1, bx0, bx1, spec["background"])
                    raw = a[y0:y1, bx0:bx1]
                    tol = 0.002 * info["full"]
                    lvl = info["sat_lo"] if inv else info["sat_hi"]
                    sat = 0 if lvl is None else int(((raw <= lvl + tol) if inv else (raw >= lvl - tol)).sum())
                    lanes.append({"x0": bx0, "x1": bx1, "volume": vol, "saturated": sat, "touches": touch})
                out.update(rect=[x0, y0, x1, y1], lanes=lanes)
        rows_out.append(out)
    names = spec["names"]
    loading = [r for r in rows_out if r["role"] == "loading" and r["lanes"]]
    lc = loading[0] if loading else None
    if len([r for r in rows_out if r["role"] == "loading"]) > 1:
        warnings.append("More than one loading control: the first one is used.")
    for r in rows_out:
        if not r["lanes"]:
            continue
        sat = [names[i] for i, ln in enumerate(r["lanes"]) if ln["saturated"] >= 3]
        if sat:
            warnings.append(f"{r['name']}: saturated pixels in lane {', '.join(sat)}. Saturated bands read too low; "
                            "use a shorter exposure in which no band is saturated.")
        touch = [names[i] for i, ln in enumerate(r["lanes"]) if ln["touches"]]
        if touch:
            warnings.append(f"{r['name']}: the band touches the top or bottom of the box in lane {', '.join(touch)}. "
                            "Make the box taller so it has a little empty membrane above and below the bands.")
    if lc:
        v = np.array([ln["volume"] for ln in lc["lanes"]], dtype=float)
        if v.mean() > 0 and v.std() / v.mean() > 0.25:
            warnings.append(f"Loading varies a lot between lanes ({v.std() / v.mean() * 100:.0f}% CV of the loading "
                            "control). Normalisation corrects for it, but check equal loading next time.")
    ref = spec["reference"]
    results = []
    for r in rows_out:
        if r["role"] != "target" or not r["lanes"]:
            continue
        lanes = []
        for i, ln in enumerate(r["lanes"]):
            lv = lc["lanes"][i]["volume"] if lc else None
            ratio = ln["volume"] / lv if lc and lv and lv > 0 else (None if lc else ln["volume"])
            lanes.append({"lane": i, "name": names[i], "target": ln["volume"], "loading": lv, "ratio": ratio})
        base = lanes[ref]["ratio"]
        for x in lanes:
            x["relative"] = x["ratio"] / base if base and x["ratio"] is not None else None
        if base is not None and base <= 0:
            warnings.append(f"{r['name']}: no band measured in the reference lane ({names[ref]}), so nothing can be "
                            "shown relative to it. Pick another reference lane.")
        results.append({"name": r["name"], "normalised": bool(lc), "lanes": lanes})
    if results and not lc:
        warnings.append("No loading control box yet: values are not normalised for loading.")
    images = [{**{k: info[k] for k in ("name", "width", "height", "bits", "lossy", "colour", "pages", "light_background")},
               "path": im["path"], "inverted": inv, "factor": max(1, math.ceil(max(info["width"], info["height"]) / PREVIEW_MAX))}
              for im, (_, info, inv) in zip(spec["images"], imgs)]
    return {"spec": spec, "images": images, "rows": rows_out, "results": results, "warnings": warnings}


# ---------------------------------------------------------------- files
def folder_for(spec: dict) -> Path:
    p = Path(spec["images"][0]["path"])
    return p.parent / f"{p.stem} blot analysis"


def open_spec(path: str) -> dict:
    """The saved analysis of this image, if it was opened before, else a new one."""
    load(path)  # fails early with a clear message for a file that can't be measured
    f = Path(path).parent / f"{Path(path).stem} blot analysis" / "blot.json"
    if f.exists():
        try:
            spec = clean(json.loads(f.read_text()))
            if all(Path(im["path"]).exists() for im in spec["images"]):
                return spec
        except Exception:  # noqa: BLE001
            pass
    return default_spec(path)


def save_spec(spec: dict) -> Path:
    d = folder_for(spec)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "blot.json"
    f.write_text(json.dumps({**spec, "saved": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=1))
    return f


def export_csv(res: dict) -> Path:
    spec = res["spec"]
    d = folder_for(spec)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{Path(spec['images'][0]['path']).stem} band intensities.csv"
    bg = {"baseline": "lane baseline (ImageJ-style)", "edges": "median of the box's top and bottom edges",
          "none": "none"}[spec["background"]]
    with p.open("w", newline="") as fh:
        w = csv.writer(fh)
        head = ["lane", "lane name"]
        for t in res["results"]:
            head += [f"{t['name']} volume", "loading control volume", f"{t['name']} / loading control",
                     f"relative to lane {spec['names'][spec['reference']]}"]
        w.writerow(head)
        for i in range(spec["lanes"]):
            row = [i + 1, spec["names"][i]]
            for t in res["results"]:
                x = t["lanes"][i]
                row += [round(x["target"], 2), "" if x["loading"] is None else round(x["loading"], 2),
                        "" if x["ratio"] is None else f"{x['ratio']:.6g}", "" if x["relative"] is None else f"{x['relative']:.4f}"]
            w.writerow(row)
        w.writerow([])
        for im in res["images"]:
            w.writerow([f"Image: {im['name']} ({im['bits']}-bit, {im['width']}×{im['height']}), "
                        f"{'dark bands on a light background (inverted)' if im['inverted'] else 'light bands on a dark background'}"])
        w.writerow([f"Background: {bg}; lane width {round(spec['lane_width'] * 100)}% of each lane; "
                    f"{'lanes centred on their bands' if spec['center'] else 'equal lanes'}. Volume = integrated "
                    "intensity of the band above background. Measured with Mitosight."])
        for x in res["warnings"]:
            w.writerow([f"Note: {x}"])
    return p


# ---------------------------------------------------------------- a blot with known amounts (tests, demo)
def synthetic(path: str, amounts=(1.0, 0.5, 2.0, 1.5, 0.25, 1.0), loading=(1.0, 0.8, 1.2, 1.0, 0.9, 1.1),
              light_background: bool = False, bits: int = 16, rotation: float = 0.0, peak: float = 20000,
              seed: int = 0) -> dict:
    """A chemiluminescence-like blot: a target row (amount x loading per lane) and a loading-control row,
    on an uneven background with noise. Returns the true volumes."""
    import tifffile

    rng = np.random.default_rng(seed)
    n = len(amounts)
    H, W = 420, 90 * n + 60
    yy, xx = np.mgrid[:H, :W].astype(np.float64)
    img = 1500 + 800 * xx / W + 400 * yy / H  # uneven background
    truth = {"target": [], "loading": []}
    for row, (yc, sig_y, amp) in {"target": (130, 5.0, 1.0), "loading": (300, 4.0, 0.7)}.items():
        for i in range(n):
            xc = 60 + i * 90 + 15 + rng.normal(0, 3)
            a = peak * amp * (amounts[i] if row == "target" else 1.0) * loading[i]
            band = a * np.exp(-((yy - yc - rng.normal(0, 2)) ** 2) / (2 * sig_y ** 2)) * \
                1 / (1 + np.exp(-(xx - (xc - 26)) / 2.0)) / (1 + np.exp((xx - (xc + 26)) / 2.0))
            img += band
            truth[row].append(float(band.sum()))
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
    return {"truth": truth, "rects": {"target": [30, 95, W - 30, 165], "loading": [30, 270, W - 30, 330]}, "lanes": n}
