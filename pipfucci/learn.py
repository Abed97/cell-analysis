"""Learning from her hand removals: suggesting more objects like the ones she removed.

Every object she removes in Segment & gate (debris, a bright speck, a dead cell) is an example of
what is not a cell; everything she leaves is, mostly, an example of what is. A small model learns
the difference from how each object looks and behaves: its size, how bright it is in each channel,
whether its brightness is concentrated in a speck (mean far above median), and, over its whole
track, how long it is followed, how far it moves, whether it ever changes phase and how much its
size varies (debris tends to sit still, never cycle and stay the same size).

The model is a logistic regression on those measures and their squares (so "too small or too
big" can count), with the removed and kept objects weighted equally whatever their numbers. It
is checked by leaving whole tracks out in turn (five-fold): how many of her removals it would
have found among objects it never saw, and how many other objects it would have flagged.

Suggestions are whole tracks (an object followed over time), scored as the mean over its images;
she removes them, or marks them "not debris", which teaches the model too.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_POS = 8          # removals needed before anything is learned
MAX_NEG = 30000      # kept objects used for learning (a random sample beyond this)
KEPT_WEIGHT = 5.0    # an object she marked "not debris" counts as much as five unremarked ones
FOLDS = 5
NAMES = ["size", "red", "green", "red (normalised)", "green (normalised)", "red speck", "green speck",
         "track length", "movement", "straightness", "size change", "phases", "colourless share", "at the edge"]


def _track_features(exp, c: pd.DataFrame) -> pd.DataFrame:
    """Per track, over its real detections."""
    ih = exp.settings.interval_h
    um = exp.settings.pixel_um
    c = c.sort_values(["track", "frame"], kind="stable")
    tr = c["track"].values
    x, y, f = c["x"].values.astype(float), c["y"].values.astype(float), c["frame"].values.astype(float)
    same = np.r_[False, tr[1:] == tr[:-1]]
    dx, dy, dt = np.r_[0, np.diff(x)], np.r_[0, np.diff(y)], np.r_[1, np.diff(f)]
    step = np.where(same, np.hypot(dx, dy) * um / np.maximum(dt, 1) / ih, np.nan)
    g = pd.DataFrame({"track": tr, "step": step, "x": x, "y": y, "area": c["area"].values.astype(float),
                      "phase": c["phase"].values, "cl": (c["call"].values == 3) if "call" in c else False,
                      "edge": c["edge"].values.astype(float)}).groupby("track", sort=False)
    first, last = g[["x", "y"]].first(), g[["x", "y"]].last()
    path = g["step"].sum() * ih
    net = np.hypot(last["x"] - first["x"], last["y"] - first["y"]) * um
    out = pd.DataFrame({
        "n": np.log1p(g.size()),
        "speed": np.log1p(g["step"].median().fillna(0)),
        "straight": (net / path.replace(0, np.nan)).clip(0, 1).fillna(0),
        "area_cv": (g["area"].std() / g["area"].mean()).fillna(0),
        "phases": g["phase"].nunique(),
        "cl": g["cl"].mean().astype(float),
        "edge": g["edge"].mean(),
    })
    return out


def rows(exp) -> pd.DataFrame:
    """Rows used for learning and suggesting: real detections in FUCCI wells."""
    c = exp.cells
    m = ~c["interp"].values.astype(bool) if "interp" in c else np.ones(len(c), bool)
    m &= np.isfinite(c["area"].values.astype(float)) & (c["area"].values.astype(float) > 0)
    if exp.settings.parental_well:
        m &= (c["well"] != exp.settings.parental_well).values
    return c[m]


def features(exp, c: pd.DataFrame | None = None) -> tuple[pd.DataFrame, np.ndarray]:
    """Those rows and their features."""
    c = rows(exp) if c is None else c
    px2 = exp.settings.pixel_um ** 2
    eps = 1.0
    red, green = c["red"].values.astype(float), c["green"].values.astype(float)
    rows = np.column_stack([
        np.log(c["area"].values.astype(float) * px2),
        np.log(np.clip(red, 0, None) + eps), np.log(np.clip(green, 0, None) + eps),
        np.clip(c["r_n"].values.astype(float), 0, 3), np.clip(c["g_n"].values.astype(float), 0, 3),
        np.log((np.clip(red, 0, None) + eps) / (np.clip(c["red_med"].values.astype(float), 0, None) + eps)),
        np.log((np.clip(green, 0, None) + eps) / (np.clip(c["green_med"].values.astype(float), 0, None) + eps)),
    ])
    tf = _track_features(exp, c).reindex(c["track"].values).values
    X = np.nan_to_num(np.column_stack([rows, tf]), nan=0.0, posinf=0.0, neginf=0.0)
    return c, X


def _expand(X: np.ndarray, mu: np.ndarray, sd: np.ndarray) -> np.ndarray:
    Z = np.clip((X - mu) / sd, -6, 6)
    return np.column_stack([Z, Z * Z])


def _logreg(X: np.ndarray, y: np.ndarray, w: np.ndarray, lam: float = 1.0, iters: int = 60) -> np.ndarray:
    """Weighted, L2-penalised logistic regression by Newton's method (IRLS)."""
    n, d = X.shape
    Xb = np.column_stack([np.ones(n), X])
    beta = np.zeros(d + 1)
    R = np.eye(d + 1) * lam
    R[0, 0] = 0.0
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-np.clip(Xb @ beta, -30, 30)))
        g = Xb.T @ (w * (p - y)) + R @ beta
        H = (Xb.T * (w * p * (1 - p))) @ Xb + R + np.eye(d + 1) * 1e-8
        step = np.linalg.solve(H, g)
        beta -= step
        if np.max(np.abs(step)) < 1e-7:
            break
    return beta


def _predict(beta: np.ndarray, X: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(beta[0] + X @ beta[1:], -30, 30)))


def _auc(y: np.ndarray, p: np.ndarray) -> float | None:
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return None
    from scipy.stats import rankdata

    r = rankdata(np.r_[pos, neg])
    return float((r[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def labels(exp, c: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """1 for removed objects (single nuclei and whole tracks), 0 for the rest; and which rows she
    marked "not debris"."""
    rows, tracks, _ = exp.removal_hits()
    y = (np.asarray(c.index.isin(list(rows))) | c["track"].isin(tracks).values).astype(float)
    kept = np.zeros(len(c), bool)
    if exp.settings.kept:
        kt = set()
        for r in exp.settings.kept:
            w, _, f = r["movie"].rpartition("_")
            lbl = exp.nearest_cell(w, int(f), r["frame"], r["x"], r["y"])
            if lbl is not None:
                kt.add(exp.cells.at[lbl, "track"])
        kept = c["track"].isin(kt).values & (y == 0)
    return y, kept


def fit(exp) -> dict:
    """The model and its check, cached until the removals or the results change."""
    key = (repr(exp.settings.removed), repr(exp.settings.kept), id(exp.cells), len(exp.cells) if exp.cells is not None else 0,
           getattr(exp, "class_ver", 0), getattr(exp, "data_ver", 0))
    if getattr(exp, "_learn_key", None) == key:
        return exp._learn_val
    c = rows(exp)
    y, kept = labels(exp, c)
    hit_rows, hit_tracks, _ = exp.removal_hits()
    n_removed = len(hit_rows) + len(hit_tracks)  # what she removed: single nuclei and whole tracks
    X = features(exp, c)[1] if n_removed >= MIN_POS else None  # nothing to learn yet: skip the measuring
    res = {"ready": False, "n_pos": n_removed, "n_pos_tracks": n_removed,
           "n_kept": int(c.loc[kept, "track"].nunique()), "need": MIN_POS}
    if n_removed >= MIN_POS and y.sum() >= MIN_POS and (y == 0).sum() >= 20:
        rng = np.random.default_rng(0)
        neg = np.flatnonzero(y == 0)
        keep_neg = np.flatnonzero(kept)
        if len(neg) > MAX_NEG:
            neg = np.union1d(rng.choice(neg, MAX_NEG, replace=False), keep_neg)
        idx = np.r_[np.flatnonzero(y == 1), neg]
        Xt, yt = X[idx], y[idx]
        w = np.where(yt == 1, 0.5 / yt.mean(), 0.5 / (1 - yt.mean())) * np.where(kept[idx], KEPT_WEIGHT, 1.0)
        mu, sd = Xt.mean(0), Xt.std(0) + 1e-6
        # the check: whole tracks left out in turn
        tr = c["track"].values[idx]
        fold = pd.util.hash_array(tr.astype(object)) % FOLDS
        oof = np.full(len(idx), np.nan)
        for k in range(FOLDS):
            tr_m, te_m = fold != k, fold == k
            if yt[tr_m].sum() < 3 or not te_m.any():
                continue
            b = _logreg(_expand(Xt[tr_m], mu, sd), yt[tr_m], w[tr_m])
            oof[te_m] = _predict(b, _expand(Xt[te_m], mu, sd))
        ok = np.isfinite(oof)
        beta = _logreg(_expand(Xt, mu, sd), yt, w)
        res.update({"ready": True, "beta": beta, "mu": mu, "sd": sd, "oof": oof[ok], "oof_y": yt[ok],
                    "auc": _auc(yt[ok], oof[ok])})
        # which measures weigh most (for the window: what it learned)
        lin = np.abs(beta[1:1 + X.shape[1]]) + np.abs(beta[1 + X.shape[1]:])
        res["top"] = [NAMES[i] for i in np.argsort(-lin)[:3]]
        p = _predict(beta, _expand(X, mu, sd))
        res["scores"] = pd.Series(p, index=c.index)
        res["track_scores"] = pd.Series(p).groupby(c["track"].values).mean()
    exp._learn_key, exp._learn_val = key, res
    return res


def check(res: dict, thr: float) -> dict:
    """How the model did on tracks it never saw, at this threshold."""
    oof, y = res["oof"], res["oof_y"]
    return {"auc": res["auc"], "threshold": thr,
            "recall": float((oof[y == 1] >= thr).mean()) if (y == 1).any() else None,
            "flagged": float((oof[y == 0] >= thr).mean()) if (y == 0).any() else None,
            "n_pos": int((y == 1).sum())}


def suggestions(exp) -> list[dict]:
    """Tracks the model thinks are debris (score at least the threshold), not yet removed, kept or
    excluded, most likely first (cached until anything changes)."""
    from .cache import exp_version

    key = exp_version(exp)
    if getattr(exp, "_sugg_key", None) == key:
        return exp._sugg_val
    val = _suggestions(exp)
    exp._sugg_key, exp._sugg_val = key, val
    return val


def _suggestions(exp) -> list[dict]:
    res = fit(exp)
    if not res.get("ready"):
        return []
    thr = float(exp.settings.debris_threshold)
    ts = res["track_scores"]
    _, removed_tracks, _ = exp.removal_hits()
    rows, _, _ = exp.removal_hits()
    removed_row_tracks = set(exp.cells.loc[list(rows), "track"]) if rows else set()
    ex = exp.excluded_tracks()
    kept = set()
    for r in exp.settings.kept:
        w, _, f = r["movie"].rpartition("_")
        lbl = exp.nearest_cell(w, int(f), r["frame"], r["x"], r["y"])
        if lbl is not None:
            kept.add(exp.cells.at[lbl, "track"])
    cand = ts[(ts >= thr)]
    cand = cand[~cand.index.isin(removed_tracks | removed_row_tracks | ex | kept)].sort_values(ascending=False)
    if not len(cand):
        return []
    c = exp.cells
    real = c[c["track"].isin(cand.index) & ~c["interp"].values.astype(bool)] if "interp" in c else c[c["track"].isin(cand.index)]
    # shown at the image where it looks most like debris (a track can start as a cell and end as a speck)
    real = real.assign(_p=res["scores"].reindex(real.index).fillna(0).values)
    first = real.sort_values(["_p", "frame"], ascending=[False, True]).groupby("track").head(1).set_index("track")
    n = real.groupby("track").size()
    out = []
    for k, sc in cand.items():
        if k not in first.index:
            continue
        r = first.loc[k]
        out.append({"key": k, "well": r["well"], "field": int(r["field"]), "frame": int(r["frame"]),
                    "x": round(float(r["x"]), 1), "y": round(float(r["y"]), 1), "score": round(float(sc), 3),
                    "n": int(n.get(k, 0))})
    return out


def summary(exp) -> dict:
    res = fit(exp)
    sug = suggestions(exp)
    out = {k: res[k] for k in ("ready", "n_pos", "n_pos_tracks", "n_kept", "need")}
    out.update({"threshold": float(exp.settings.debris_threshold), "total": len(sug), "suggestions": sug[:3000]})
    if res.get("ready"):
        out["cv"] = check(res, float(exp.settings.debris_threshold))
        out["top"] = res["top"]
    return out


def track_score_map(exp) -> dict:
    """Track -> score, for the tracks suggested now (the viewer marks them)."""
    return {s["key"]: s["score"] for s in suggestions(exp)}
