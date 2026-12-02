"""Find and parse Incucyte image exports.

Incucyte exports one image per channel per timepoint per well and field, named like
``Prefix_B2_1_02d04h30m.tif`` or ``Prefix_B2_1_2026y11m19d_14h30m.tif``; TIFF (raw, 16-bit)
or PNG (often the 8-bit display image, sometimes tinted in the channel's colour). The channel is
usually in a folder name or in the prefix ("Phase", "Green", "Red"). Files are grouped by
everything that is not well/field/time, and each group is mapped to a channel.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

RESULTS_DIRNAME = "PIP-FUCCI results"

_TIME_REL = r"(?P<dd>\d{1,3})d(?P<hh>\d{1,2})h(?P<mm>\d{1,2})m"
_TIME_ABS = r"(?P<Y>\d{4})y(?P<Mo>\d{1,2})m(?P<D>\d{1,2})d_(?P<h>\d{1,2})h(?P<mi>\d{1,2})m"
_PATTERN = re.compile(
    r"(?:^|[_\-\s.])(?P<well>[A-Pa-p]0?(?:[1-9]|1[0-9]|2[0-4]))[_\-](?P<field>\d{1,3})[_\-](?:" + _TIME_ABS + "|" + _TIME_REL + ")"
)

CHANNEL_WORDS = {
    "phase": {"phase", "ph", "pc", "bright", "brightfield", "bf", "phasecontrast", "p"},
    "green": {"green", "gfp", "grn", "venus", "mvenus", "yfp", "g", "pip"},
    "red": {"red", "rfp", "mcherry", "mch", "cherry", "r", "geminin", "gem"},
}

TIFF_EXT = {".tif", ".tiff"}
PNG_EXT = {".png"}
IMAGE_EXT = TIFF_EXT | PNG_EXT


@dataclass
class ImageRecord:
    path: str
    well: str
    field: int
    minutes: float
    group: str  # channel group key


def _norm_well(w: str) -> str:
    w = w.upper()
    return w[0] + str(int(w[1:]))


def parse_name(name: str):
    m = None
    for m in _PATTERN.finditer(name):
        pass  # keep the last match (prefix may contain look-alikes)
    if m is None:
        return None
    if m.group("dd") is not None:
        minutes = int(m.group("dd")) * 1440 + int(m.group("hh")) * 60 + int(m.group("mm"))
        absolute = None
    else:
        absolute = datetime(int(m.group("Y")), int(m.group("Mo")), int(m.group("D")), int(m.group("h")), int(m.group("mi")))
        minutes = None
    rest = (name[: m.start()] + "|" + name[m.end():]).strip("_- .|")
    return _norm_well(m.group("well")), int(m.group("field")), minutes, absolute, rest


def guess_channel(group_key: str) -> str | None:
    tokens = [t for t in re.split(r"[^A-Za-z0-9]+", group_key.lower()) if t]
    hits = set()
    for ch, words in CHANNEL_WORDS.items():
        if any(t in words for t in tokens):
            hits.add(ch)
    # single-letter tokens are weak evidence; only trust them when unique
    if len(hits) == 1:
        return hits.pop()
    strong = set()
    for ch, words in CHANNEL_WORDS.items():
        if any(t in words and len(t) > 1 for t in tokens):
            strong.add(ch)
    return strong.pop() if len(strong) == 1 else None


def scan_folder(folder: str | Path, max_files: int = 400000) -> dict:
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")
    records: list[ImageRecord] = []
    absolute_times = []
    unparsed = []
    n = 0
    paths = [p for p in sorted(folder.rglob("*"))
             if RESULTS_DIRNAME not in p.parts and p.suffix.lower() in IMAGE_EXT and not p.name.startswith("._")]
    # the same image exported twice (TIFF and PNG next to each other): read the TIFF, which is raw
    tiffs = {(p.parent, p.stem.lower()) for p in paths if p.suffix.lower() in TIFF_EXT}
    twins = 0
    for p in paths:
        if p.suffix.lower() in PNG_EXT and (p.parent, p.stem.lower()) in tiffs:
            twins += 1
            continue
        n += 1
        if n > max_files:
            break
        parsed = parse_name(p.stem)
        if parsed is None:
            if len(unparsed) < 10:
                unparsed.append(str(p.relative_to(folder)))
            continue
        well, fld, minutes, absolute, rest = parsed
        rel_parent = str(p.parent.relative_to(folder)) if p.parent != folder else ""
        group = (rel_parent + "/" if rel_parent else "") + (rest or "(no prefix)")
        records.append(ImageRecord(str(p), well, fld, minutes if minutes is not None else -1, group))
        absolute_times.append(absolute)

    if any(a is not None for a in absolute_times):
        t0 = min(a for a in absolute_times if a is not None)
        for r, a in zip(records, absolute_times):
            if a is not None:
                r.minutes = (a - t0).total_seconds() / 60.0

    return build_index(folder, records, unparsed, twins)


def build_index(folder: Path, records: list[ImageRecord], unparsed: list[str], twins: int = 0) -> dict:
    groups = defaultdict(int)
    for r in records:
        groups[r.group] += 1
    group_info = [{"key": g, "count": c, "guess": guess_channel(g)} for g, c in sorted(groups.items())]

    times = sorted({round(r.minutes, 3) for r in records})
    wells = sorted({r.well for r in records}, key=lambda w: (w[0], int(w[1:])))
    fields = defaultdict(set)
    for r in records:
        fields[r.well].add(r.field)
    interval = None
    if len(times) > 1:
        interval = float(np.median(np.diff(times)))

    image_info = {}
    issues = []
    if records:
        # one image per channel group: a PNG export can be grey for phase and tinted for the colours
        first = {}
        for r in records:
            first.setdefault(r.group, r.path)
        probes = [probe_image(p) for p in first.values()]
        image_info = dict(next((q for q in probes if "error" not in q), probes[0]))
        kinds = {q.get("colour") for q in probes if q.get("colour")}
        image_info["rgb"] = any(q.get("rgb") for q in probes)  # merged colour (several colours in one image)
        image_info["colour"] = "merged" if image_info["rgb"] else "tinted" if "tinted" in kinds else "grey" if kinds else None
        image_info["formats"] = sorted({"PNG" if Path(r.path).suffix.lower() in PNG_EXT else "TIFF" for r in records})
        if image_info["rgb"]:
            issues.append(
                "These look like merged colour exports. Export raw single-channel images (Phase, Green, Red) "
                "from the Incucyte instead; merged colour images lose intensity information."
            )
        if any(q.get("dtype") == "uint8" for q in probes):
            if "PNG" in image_info["formats"]:
                issues.append("These PNGs are 8-bit display images. The analysis works on them, but raw 16-bit TIFF "
                              "exports keep dim cells separable from background and measure brightness more exactly.")
            else:
                issues.append("Images are 8-bit. 16-bit, unscaled exports keep dim cells separable from background.")
    if twins:
        issues.append(f"{twins} PNG files have a TIFF copy with the same name next to them; the TIFFs are used.")
    if unparsed:
        issues.append(
            "Some TIFF or PNG files did not match the Incucyte naming pattern (Prefix_Well_Field_00d00h00m.tif) "
            "and were skipped."
        )
    if not records:
        issues.append("No Incucyte TIFF or PNG images were found in this folder.")

    return {
        "folder": str(folder),
        "n_files": len(records),
        "groups": group_info,
        "wells": wells,
        "fields": {w: sorted(f) for w, f in fields.items()},
        "n_frames": len(times),
        "times_min": times,
        "suggested_interval_min": interval,
        "image": image_info,
        "issues": issues,
        "unparsed_examples": unparsed,
        "records": [r.__dict__ for r in records],
    }


def probe_image(path: str) -> dict:
    """Size, bit depth and colour of one image. colour: None (one channel), "grey" (stored as RGB but
    grey), "tinted" (one channel shown in a colour, e.g. a green display export) or "merged" (several
    channels mixed in one picture); rgb is True only for merged."""
    try:
        if Path(path).suffix.lower() in PNG_EXT:
            img = patiently(lambda: _read_png(path))
            shape, dtype = img.shape, str(img.dtype)
            colour = img.ndim == 3 and shape[-1] in (3, 4)
        else:
            import tifffile

            img = None
            with tifffile.TiffFile(path) as tf:
                page = tf.pages[0]
                shape = page.shape
                dtype = str(page.dtype)
                spp = getattr(page, "samplesperpixel", 1)
            colour = (len(shape) == 3 and shape[-1] in (3, 4)) or spp >= 3
            if colour:
                img = patiently(lambda: _read_tiff(path))
    except Exception as e:  # pragma: no cover
        return {"error": str(e)}
    h, w = shape[:2]
    kind = colour_kind(img) if colour else None
    return {"width": int(w), "height": int(h), "dtype": dtype, "rgb": kind == "merged", "colour": kind}


def colour_kind(img) -> str:
    """'grey', 'tinted' (every bright pixel the same hue: one channel in a colour) or 'merged'."""
    a = np.asarray(img)
    if a.ndim != 3 or a.shape[-1] < 3:
        return "grey"
    a = a[::2, ::2, :3].reshape(-1, 3).astype(np.float64)
    if np.array_equal(a[:, 0], a[:, 1]) and np.array_equal(a[:, 1], a[:, 2]):
        return "grey"
    n = np.linalg.norm(a, axis=1)
    top = np.percentile(n, 99.5)
    bright = n > max(0.2 * top, 1e-9)
    if bright.sum() < 50:
        return "tinted"
    u = a[bright] / n[bright, None]
    m = np.median(u, axis=0)
    m /= np.linalg.norm(m) or 1.0
    same = (u @ m) > np.cos(np.radians(12))  # a scale bar or time stamp in white is a few pixels at most
    if same.mean() < 0.9:
        return "merged"
    return "grey" if m @ (np.ones(3) / np.sqrt(3)) > 0.999 else "tinted"


def default_channel_map(index: dict) -> dict:
    cmap = {}
    used = set()
    for g in index["groups"]:
        guess = g["guess"]
        if guess and guess not in used:
            cmap[g["key"]] = guess
            used.add(guess)
        else:
            cmap[g["key"]] = "ignore"
    # Incucyte often names phase images with no channel word ("Plate_B2_1_..." next to
    # "Green Plate_B2_1_..." and "Red Plate_B2_1_..."): one unnamed group left -> the missing channel
    unknown = [g["key"] for g in index["groups"] if cmap[g["key"]] == "ignore" and not g["guess"]]
    missing = [c for c in ("phase", "green", "red") if c not in used]
    if len(unknown) == 1 and len(missing) == 1:
        cmap[unknown[0]] = missing[0]
    # merged colour exports: one group holds everything
    if len(index["groups"]) == 1 and index.get("image", {}).get("rgb"):
        cmap[index["groups"][0]["key"]] = "rgb"
    return cmap


class MovieFiles:
    """Lookup of file paths for one (well, field): frame -> channel -> path."""

    def __init__(self, index: dict, channel_map: dict):
        self.times = index["times_min"]
        tpos = {t: i for i, t in enumerate(self.times)}
        self.files = defaultdict(lambda: defaultdict(dict))
        for r in index["records"]:
            ch = channel_map.get(r["group"], "ignore")
            if ch == "ignore":
                continue
            f = tpos.get(round(r["minutes"], 3))
            if f is None:
                continue
            if ch == "rgb":
                for c in ("red", "green", "phase"):
                    self.files[(r["well"], r["field"])][f][c] = r["path"] + "#" + c
            else:
                self.files[(r["well"], r["field"])][f][ch] = r["path"]

    def movies(self):
        return sorted(self.files.keys(), key=lambda k: (k[0][0], int(k[0][1:]), k[1]))

    def frames(self, movie):
        return sorted(self.files[movie].keys())

    def path(self, movie, frame, channel):
        return self.files[movie].get(frame, {}).get(channel)


def _read_png(path: str) -> np.ndarray:
    """imagecodecs first (keeps 16 bits per channel, which Pillow cuts to 8 for colour PNGs); Pillow as a
    fallback decoder."""
    try:
        import imagecodecs

        with open(path, "rb") as fh:
            data = fh.read()
        return np.asarray(imagecodecs.png_decode(data))
    except OSError:
        raise
    except Exception as first:
        try:
            from PIL import Image

            with Image.open(path) as im:
                if im.mode == "P":
                    im = im.convert("RGBA" if "transparency" in im.info else "RGB")
                elif im.mode == "1":
                    im = im.convert("L")
                return np.asarray(im)
        except Exception:
            raise first from None


def _read_image(path: str) -> np.ndarray:
    return _read_png(path) if Path(path).suffix.lower() in PNG_EXT else _read_tiff(path)


def _read_tiff(path: str) -> np.ndarray:
    """tifffile first (handles LZW etc. through imagecodecs); Pillow as a fallback decoder."""
    import tifffile

    try:
        return np.asarray(tifffile.imread(path))
    except Exception as first:
        try:
            from PIL import Image

            with Image.open(path) as im:
                im.seek(0)
                return np.asarray(im)
        except Exception:
            raise first from None


SLOW_ERRNOS = {60, 35, 4, 11, 110}  # timed out, try again, interrupted (macOS and Linux numbers)


def patiently(fn, waits=(1, 2, 4, 8, 15, 30)):
    """Run fn, retrying while the file system says it timed out: a file only in the cloud (OneDrive,
    iCloud) is downloaded when it is opened, and macOS gives up on a slow download with "Operation
    timed out" although the next try usually works."""
    for i in range(len(waits) + 1):
        try:
            return fn()
        except OSError as e:
            slow = getattr(e, "errno", None) in SLOW_ERRNOS or "timed out" in str(e).lower()
            if not slow or i == len(waits):
                raise
            time.sleep(waits[i])


def read_channel(path: str | None) -> np.ndarray | None:
    if not path:
        return None
    sub = None
    if "#" in path:
        path, sub = path.rsplit("#", 1)
    try:
        img = patiently(lambda: _read_image(path))
    except Exception as e:
        raise RuntimeError(f"Could not read image {Path(path).name}: {e}") from None
    if img.ndim == 3 and img.shape[-1] in (3, 4):
        if sub == "red":
            img = img[..., 0]
        elif sub == "green":
            img = img[..., 1]
        elif sub is None and path.lower().endswith(".png"):
            # one channel shown in a colour (a green or red display export) or grey: the brightest of the
            # three is the channel at full 8-bit range (an average would divide a green image by 3)
            img = img[..., :3].max(axis=-1)
        else:
            img = img[..., :3].mean(axis=-1)
    elif img.ndim == 3 and img.shape[-1] == 2 and img.shape[0] > 4:  # grey + transparency
        img = img[..., 0]
    elif img.ndim == 3:
        img = img[0]
    return img.astype(np.float32, copy=False)
