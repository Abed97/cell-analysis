"""Finding blurry images.

Each image gets a sharpness score: how much fine detail its phase-contrast image has (the energy
of a band-pass filter, relative to the brightness, so it does not change with the lamp). Cells
growing in make a field sharper over time, so an image is judged against its own field just
before and after it: one that is much less sharp than the images around it (by default under 60%
of their median) is suggested as blurry. Suggestions are only suggestions: she leaves them out
(as with the X key) or marks them as fine.

The scores are measured during the analysis; for experiments analysed before, "Find blurry images"
reads the phase images once (a minute or two).
"""
from __future__ import annotations

import time

import numpy as np
from scipy import ndimage as ndi

WINDOW = 5  # images on each side to compare with


def score(img: np.ndarray | None) -> float | None:
    """Sharpness of one image (larger is sharper)."""
    if img is None:
        return None
    a = np.asarray(img, np.float32)
    if a.ndim == 3:
        a = a.mean(axis=2)
    if a.shape[0] > 700:  # the detail that blur removes is still there at half size; twice as fast
        a = a[: a.shape[0] // 2 * 2, : a.shape[1] // 2 * 2].reshape(a.shape[0] // 2, 2, a.shape[1] // 2, 2).mean(axis=(1, 3))
    m = float(np.mean(a))
    if not np.isfinite(m) or m <= 0:
        return None
    band = ndi.gaussian_filter(a, 1.0) - ndi.gaussian_filter(a, 3.0)
    return float(np.mean(band * band) / (m * m) * 1e6)


def relative(scores: list) -> list:
    """Each image's sharpness as a share of the median of its neighbours in the same field (None
    where it has no score)."""
    v = np.array([np.nan if s is None else float(s) for s in scores])
    out = []
    for i in range(len(v)):
        if not np.isfinite(v[i]):
            out.append(None)
            continue
        lo, hi = max(0, i - WINDOW), min(len(v), i + WINDOW + 1)
        nb = np.r_[v[lo:i], v[i + 1:hi]]
        nb = nb[np.isfinite(nb)]
        if len(nb) < 2:
            out.append(None)
            continue
        ref = float(np.median(nb))
        out.append(round(v[i] / ref, 3) if ref > 0 else None)
    return out


def measured(exp) -> bool:
    mv = (exp.meta or {}).get("movies", {})
    return bool(mv) and all(m.get("focus") for m in mv.values())


def measure(exp, progress=None, cancel=None) -> None:
    """Score every image from its phase contrast (for experiments analysed before the scores were
    kept), a few images at a time; saved with the results."""
    from concurrent.futures import ThreadPoolExecutor

    from . import io_incucyte as io
    from .experiment import Cancelled, movie_key

    mf = exp.movie_files()
    jobs = []
    for mv in mf.movies():
        key = movie_key(*mv)
        m = exp.meta.get("movies", {}).get(key)
        if m is None:
            continue
        for f in m["frames"]:
            p = mf.path(mv, f, "phase") or mf.path(mv, f, "green") or mf.path(mv, f, "red")
            jobs.append((key, f, p))
    scores: dict = {}
    t0 = time.time()

    def one(job):
        key, f, p = job
        if cancel is not None and cancel.is_set():
            return key, f, None
        try:
            return key, f, score(io.read_channel(p) if p else None)
        except Exception:  # noqa: BLE001 - an unreadable image is simply not scored
            return key, f, None

    with ThreadPoolExecutor(max_workers=4) as ex:
        for i, (key, f, sc) in enumerate(ex.map(one, jobs), 1):
            scores.setdefault(key, {})[f] = sc
            if progress and (i % 20 == 0 or i == len(jobs)):
                el = time.time() - t0
                progress(stage="Checking the images for blur", fraction=i / max(1, len(jobs)), done=i, total=len(jobs),
                         unit="images", eta_s=el / i * (len(jobs) - i))
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    with exp.lock:
        for key, m in exp.meta.get("movies", {}).items():
            if key in scores:
                m["focus"] = [scores[key].get(f) for f in m["frames"]]
        exp._save_meta()


def suggestions(exp) -> list[dict]:
    """Images much less sharp than the ones around them, not yet left out or marked as fine."""
    s = exp.settings
    thr = float(s.focus_threshold)
    excluded = set(s.excluded)
    ok = set(s.focus_ok)
    hours = exp.frame_hours()
    out = []
    for key, m in sorted((exp.meta or {}).get("movies", {}).items()):
        sc = m.get("focus")
        if not sc:
            continue
        well = m["well"]
        if well in excluded or key in excluded:
            continue
        for f, r in zip(m["frames"], relative(sc)):
            tag = f"{key}@{f}"
            if r is None or r >= thr or tag in excluded or tag in ok:
                continue
            out.append({"tag": tag, "movie": key, "well": well, "field": int(m["field"]), "frame": int(f),
                        "hours": round(hours[f], 2) if f < len(hours) else None, "sharpness": r})
    return out


def summary(exp) -> dict:
    return {"measured": measured(exp), "threshold": float(exp.settings.focus_threshold),
            "suggestions": suggestions(exp), "dismissed": len(exp.settings.focus_ok),
            "n_images": sum(len(m.get("frames", [])) for m in (exp.meta or {}).get("movies", {}).values())}
