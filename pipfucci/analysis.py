"""Population (bulk) and single-cell outputs computed from the per-cell-per-frame table.

Statistics are summarised to the well first; conditions are mean +/- SEM across wells.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .experiment import Experiment

PH = ["G1", "S", "G2M"]
CALLS = ["G1", "S", "G2M", "Colourless"]
CL_SPLIT = ["CL_trans", "CL_none"]  # colourless in a transition / no reporter (they add up to Colourless)
CL_SPLIT_NAMES = {"CL_trans": "Colourless, in transition", "CL_none": "Colourless, no reporter"}


def _call_col(c: pd.DataFrame) -> str:
    return "call" if "call" in c else "phase"


def _real(c: pd.DataFrame) -> pd.DataFrame:
    return c[~c["interp"]] if "interp" in c else c


def _active(exp: Experiment) -> pd.DataFrame:
    """Cells used in results: not in an excluded track, well or field, nor in a single image
    that was left out."""
    c = exp.cells
    ex = exp.excluded_tracks()
    if ex:
        c = c[~c["track"].isin(ex)]
    fm = exp.frame_excluded_mask(c)
    if fm.any():
        c = c[~fm]
    rm = exp.removed_rows(c)
    if rm.any():
        c = c[~rm]
    return c


def _conditions(exp: Experiment):
    s = exp.settings
    out = []
    present = set(exp.index["wells"]) - exp.excluded_wells()
    for cnd in s.conditions:
        wells = [w for w, cid in s.wells.items() if cid == cnd["id"] and w in present and w != s.parental_well]
        wells.sort(key=lambda w: (w[0], int(w[1:])))
        if wells:
            out.append({**cnd, "wells": wells})
    assigned = set(s.wells)
    rest = [w for w in exp.index["wells"] if w not in assigned and w != s.parental_well and w in present]
    if rest:
        out.append({"id": "_unassigned", "name": "Unassigned", "color": "#A0A8B2", "wells": rest})
    return out


def no_reporter(exp: Experiment, pct: float | None = None, min_h: float | None = None) -> np.ndarray:
    """Per row of the cells table: True for cells that never show the reporter.

    A track shows the reporter when it is coloured (G1, S or G2/M) for more than (100 - pct)% of
    the time it is followed. Having the reporter is inherited, so a cell whose mother or daughters
    (or any relative) show it has it too: its colourless time is a transition (just after
    division, at the G1/S switch, or a stretch too dim to call). Only cells whose whole family
    stays colourless, and is followed for at least min_h hours in all, count as having no
    reporter; a shorter colourless stretch looks the same as a transition."""
    c = exp.cells
    s = exp.settings
    pct = float(s.no_reporter_pct if pct is None else pct)
    min_h = float(s.no_reporter_min_h if min_h is None else min_h)
    if c is None or not len(c):
        return np.zeros(0, bool)
    key = (round(pct, 4), round(min_h, 4), id(c), len(c), getattr(exp, "class_ver", 0), s.smoothing_frames,
           s.interval_min, id(exp.tracks), len(exp.tracks) if exp.tracks is not None else 0)
    if getattr(exp, "_nr_key", None) == key:
        return exp._nr_val
    out = np.zeros(len(c), bool)
    if "call" in c:
        cl = c["call"].values == 3
        codes, uniq = pd.factorize(c["track"].values)
        ok = codes >= 0
        n = np.bincount(codes[ok], minlength=len(uniq))
        ncl = np.bincount(codes[ok], weights=cl[ok].astype(float), minlength=len(uniq))
        coloured = ncl / np.maximum(n, 1) < pct / 100.0 - 1e-9
        # families: union of each track with its mother
        root = {k: k for k in uniq}

        def find(k):
            while root.get(k, k) != k:
                root[k] = root.get(root[k], root[k])
                k = root[k]
            return k

        t = exp.tracks
        if t is not None and "parent" in t:
            for k, par in zip(t.index, t["parent"].values):
                if par and k in root:
                    root.setdefault(par, par)
                    a, b = find(k), find(par)
                    if a != b:
                        root[a] = b
        fam_col, fam_n = {}, {}
        for k, col, nk in zip(uniq, coloured, n):
            r = find(k)
            fam_col[r] = fam_col.get(r, False) or bool(col)
            fam_n[r] = fam_n.get(r, 0) + int(nk)
        long_enough = lambda r: fam_n[r] * s.interval_h >= min_h - 1e-9  # noqa: E731
        none_track = np.array([not fam_col[r] and long_enough(r) for r in (find(k) for k in uniq)], bool)
        out[ok] = none_track[codes[ok]]
    exp._nr_key, exp._nr_val = key, out
    return out


def well_series(exp: Experiment, no_reporter_pct: float | None = None, no_reporter_min_h: float | None = None) -> dict:
    """Per well and frame: counts by phase, total, confluence (mean over fields), and the
    colourless cells split into those in a transition and those with no reporter (frac_cl)."""
    c = _active(exp)
    n_frames = len(exp.index["times_min"])
    out = {}
    col = _call_col(c)
    exf = exp.excluded_frames()
    nr_all = no_reporter(exp, no_reporter_pct, no_reporter_min_h)
    pos = exp.cells.index.get_indexer(c.index) if len(c) else np.zeros(0, int)
    nr = pd.Series(nr_all[pos] if len(nr_all) else np.zeros(len(c), bool), index=c.index)
    for well, sub in c.groupby("well", sort=False):
        counts = np.zeros((n_frames, 4))
        tab = sub.groupby(["frame", col]).size()
        for (f, p), v in tab.items():
            if 0 <= f < n_frames and 0 <= p < 4:
                counts[f, p] = v
        split = np.zeros((n_frames, 2))  # colourless: in a transition, no reporter
        is_cl = sub[col].values == 3
        if is_cl.any():
            fr = sub["frame"].values[is_cl].astype(int)
            none = nr.loc[sub.index[is_cl]].values.astype(bool)
            inside = (fr >= 0) & (fr < n_frames)
            np.add.at(split[:, 0], fr[inside & ~none], 1)
            np.add.at(split[:, 1], fr[inside & none], 1)
        total = counts.sum(axis=1)
        # single images left out: scale the cell count of that time point by the fields that remain,
        # and leave a gap where none remain
        keys = [k for k, m in exp.meta.get("movies", {}).items()
                if m["well"] == well and not exp.movie_excluded(m["well"], m["field"])]
        incl = np.full(n_frames, float(max(1, len(keys))))
        for k in keys:
            for f in exf.get(k, ()):
                if 0 <= f < n_frames:
                    incl[f] -= 1
        gone = incl <= 0
        if exf:
            with np.errstate(divide="ignore", invalid="ignore"):
                total = np.where(gone, np.nan, total * max(1, len(keys)) / np.maximum(incl, 1))
            counts = counts.copy()
            counts[gone] = np.nan
            split[gone] = np.nan
        conf = np.full(n_frames, np.nan)
        col_n = np.full(n_frames, np.nan)
        col_a = np.full(n_frames, np.nan)
        confs, ns, areas = [], [], []
        for m in exp.meta.get("movies", {}).values():
            if m["well"] == well and not exp.movie_excluded(m["well"], m["field"]):
                arrs = [np.full(n_frames, np.nan) for _ in range(3)]
                skip = exf.get(f"{m['well']}_{m['field']}", set())
                for f, v, n, a in zip(m["frames"], m["confluence"], m.get("colonies") or [None] * len(m["frames"]),
                                      m.get("colony_area") or [None] * len(m["frames"])):
                    if 0 <= f < n_frames and f not in skip:
                        arrs[0][f] = np.nan if v is None else v
                        arrs[1][f] = np.nan if n is None else n
                        arrs[2][f] = np.nan if a is None else a
                confs.append(arrs[0])
                ns.append(arrs[1])
                areas.append(arrs[2])
        if confs:
            import warnings

            with np.errstate(all="ignore"), warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                conf = np.nanmean(np.vstack(confs), axis=0) * 100
                n_st, a_st = np.vstack(ns), np.vstack(areas)
                col_n = np.nanmean(n_st, axis=0)  # colonies per image (field)
                tot = np.nansum(np.where(np.isfinite(a_st) & np.isfinite(n_st), a_st * n_st, 0), axis=0)
                cnt = np.nansum(np.where(np.isfinite(a_st), n_st, 0), axis=0)
                col_a = np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)  # mean over all colonies
        with np.errstate(divide="ignore", invalid="ignore"):
            frac = counts / np.nansum(counts, axis=1)[:, None] * 100
            frac_cl = split / np.nansum(counts, axis=1)[:, None] * 100
            t0 = next((v for v in total if np.isfinite(v) and v > 0), None)  # first image kept
            norm = total / t0 if t0 else np.full(n_frames, np.nan)
        out[well] = {"counts": counts, "total": total, "frac": frac, "frac_cl": frac_cl, "count_norm": norm,
                     "confluence": conf, "colonies": col_n, "colony_area": col_a}
    return out


def _mean_sem(stack: np.ndarray):
    import warnings

    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        m = np.nanmean(stack, axis=0)
        n = np.sum(np.isfinite(stack), axis=0)
        sd = np.nanstd(stack, axis=0, ddof=1) if stack.shape[0] > 1 else np.zeros(stack.shape[1])
        sem = np.where(n > 1, sd / np.sqrt(np.maximum(n, 1)), 0.0)
    return m, sem


def _clean(a):
    return [None if (v is None or not np.isfinite(v)) else round(float(v), 4) for v in a]


def population(exp: Experiment) -> dict:
    ws = well_series(exp)
    hours = exp.frame_hours()
    conds = []
    for cnd in _conditions(exp):
        wells = [w for w in cnd["wells"] if w in ws]
        if not wells:
            continue
        entry = {"id": cnd["id"], "name": cnd["name"], "color": cnd["color"], "wells": wells}
        for i, p in enumerate(CALLS):
            m, s = _mean_sem(np.vstack([ws[w]["frac"][:, i] for w in wells]))
            entry[p] = {"mean": _clean(m), "sem": _clean(s)}
        for i, p in enumerate(CL_SPLIT):
            m, s = _mean_sem(np.vstack([ws[w]["frac_cl"][:, i] for w in wells]))
            entry[p] = {"mean": _clean(m), "sem": _clean(s)}
        for key in ("count_norm", "confluence", "total", "colonies", "colony_area"):
            m, s = _mean_sem(np.vstack([ws[w][key] for w in wells]))
            entry[key] = {"mean": _clean(m), "sem": _clean(s)}
        conds.append(entry)
    return {"hours": [round(h, 3) for h in hours], "conditions": conds}


def scatter(exp: Experiment, frame: int, well: str | None = None, field: int | None = None,
            condition: str | None = None, max_points: int = 3000) -> dict:
    if well:  # the viewer's own field: shown even when the field is excluded from results
        flagged = {k for k, v in exp.flags.items() if v.get("excluded")} | exp.removal_hits()[1]
        c = exp.cells[~exp.cells["track"].isin(flagged)] if flagged else exp.cells
        rm = exp.removed_rows(c)
        c = _real(c[~rm] if rm.any() else c)
    else:
        c = _real(_active(exp))
    sub = c[c["frame"] == frame]
    if well:
        sub = sub[sub["well"] == well]
    if field is not None:
        sub = sub[sub["field"] == field]
    if condition:
        wells = next((x["wells"] for x in _conditions(exp) if x["id"] == condition), [])
        sub = sub[sub["well"].isin(wells)]
    n = len(sub)
    counts = np.bincount(sub["raw"].values.astype(int), minlength=4)
    if n > max_points:
        sub = sub.sample(max_points, random_state=0)
    raw = sub["raw"].values.astype(int)
    return {
        "r": [round(float(v), 4) for v in sub["r_n"].values],
        "g": [round(float(v), 4) for v in sub["g_n"].values],
        "raw": raw.tolist(),
        "n": int(n),
        "counts": counts[:4].tolist(),
        "gate_green": exp.settings.gate_green,
        "gate_red": exp.settings.gate_red,
        "floor": exp.meta.get("floor"),
        **_gating(exp, sub, n),
    }


def _gating(exp: Experiment, sub, n: int) -> dict:
    """For the scatter: how the phases are called, and with clusters, where each group wins, the
    groups' outlines and how many nuclei here are unsure (no group above 80%)."""
    s = exp.settings
    out = {"mode": exp.meta.get("gating", "lines"), "wanted": s.gate_mode, "note": exp.meta.get("gmm_note")}
    if out["mode"] == "clusters" and s.gmm:
        from . import phases as ph

        out["regions"] = ph.gmm_regions(s.gmm)
        out["ellipses"] = ph.gmm_ellipses(s.gmm)
        out["n_fit"] = s.gmm.get("n")
        if len(sub):
            p = ph.gmm_posteriors(s.gmm, sub["r_n"].values, sub["g_n"].values)
            out["unsure"] = int(round((p.max(axis=1) < 0.8).mean() * n))
    return out


def _segments(states: np.ndarray, frames: np.ndarray):
    segs = []
    if len(states) == 0:
        return segs
    start = 0
    for i in range(1, len(states) + 1):
        if i == len(states) or states[i] != states[start]:
            segs.append((int(states[start]), int(frames[start]), int(frames[i - 1])))
            start = i
    return segs


def track_phases(exp: Experiment, key: str):
    c = exp.cells
    sub = c[c["track"] == key].sort_values("frame")
    return sub


def phase_durations(exp: Experiment, key: str, sub: pd.DataFrame | None = None) -> dict:
    t = exp.tracks.loc[key]
    if sub is None:
        sub = track_phases(exp, key)
    segs = _segments(sub["phase"].values, sub["frame"].values)
    ih = exp.settings.interval_h
    out = []
    for i, (p, a, b) in enumerate(segs):
        start_ok = i > 0 or bool(t["start_known"])
        end_ok = i < len(segs) - 1 or bool(t["end_known"])
        out.append({"phase": PH[p], "start": a, "end": b, "hours": round((b - a + 1) * ih, 3),
                    "observed": bool(start_ok and end_ok)})
    cycle = None
    if t["start_known"] and t["end_known"]:
        cycle = round((int(t["end"]) - int(t["start"]) + 1) * ih, 3)
    return {"segments": out, "cycle_h": cycle}


def tracks_overview(exp: Experiment, condition: str | None = None, well: str | None = None,
                    sort: str = "division", min_frames: int = 3, limit: int = 400) -> dict:
    t = exp.tracks
    sel = t[t["n"] >= min_frames]
    hidden = exp.tracks_in_excluded()  # excluded wells/fields: not listed at all
    if hidden:
        sel = sel[~sel.index.isin(hidden)]
    if well:
        sel = sel[sel["well"] == well]
    elif condition:
        wells = next((x["wells"] for x in _conditions(exp) if x["id"] == condition), [])
        sel = sel[sel["well"].isin(wells)]
    ex = exp.excluded_tracks()
    c = exp.cells
    sub = c[c["track"].isin(sel.index)]
    g1 = sub[sub["phase"] == 0].groupby("track").size()
    sel = sel.assign(g1_frames=g1.reindex(sel.index).fillna(0).values)
    if sort == "g1":
        sel = sel.sort_values(["g1_frames", "start"], ascending=[False, True])
    elif sort == "start":
        sel = sel.sort_values(["start", "end"])
    else:
        div = np.where(sel["divided"], sel["end"], 10 ** 6)
        sel = sel.assign(_d=div).sort_values(["_d", "g1_frames"], ascending=[True, False])
    total = len(sel)
    sel = sel.head(limit)
    n_frames = len(exp.index["times_min"])
    col = _call_col(c)
    sub = c[c["track"].isin(sel.index)][["track", "frame", col]]
    states = {k: [-1] * n_frames for k in sel.index}
    for k, f, p in zip(sub["track"].values, sub["frame"].values, sub[col].values):
        if 0 <= f < n_frames:
            states[k][f] = int(p)
    flags = exp.flags
    rows = []
    for k, r in sel.iterrows():
        rows.append({
            "key": k, "label": f"{r['well']}·{r['field']}·{int(r['tid'])}", "states": states[k],
            "fate": r["fate"], "parent": r["parent"], "low_conf": bool(r["low_conf"]),
            "excluded": k in ex, "reviewed": bool(flags.get(k, {}).get("reviewed")),
        })
    return {"rows": rows, "total": int(total), "n_frames": n_frames, "hours": exp.frame_hours()}


def track_detail(exp: Experiment, key: str) -> dict:
    t = exp.tracks.loc[key]
    sub = track_phases(exp, key)
    d = phase_durations(exp, key, sub)
    hours = exp.frame_hours()
    parents = exp.meta.get("parents", {})
    children = [k for k, p in parents.items() if p == key]
    flags = []
    if t["low_conf"]:
        flags.append("Low-confidence parentage: review")
    if not t["start_known"]:
        flags.append("Start censored" + (" (present at first frame)" if t["founder"] else ""))
    if not t["end_known"]:
        flags.append("End censored")
    if t["start_edge"] or t["end_edge"]:
        flags.append("At the field edge: excluded from durations")
    f = exp.flags.get(key, {})
    return {
        "key": key, "well": t["well"], "field": int(t["field"]), "tid": int(t["tid"]),
        "condition": (exp.settings.condition_of(t["well"]) or {}).get("name", "Unassigned"),  # current name
        "parent": t["parent"], "children": children,
        "start": int(t["start"]), "end": int(t["end"]), "fate": t["fate"],
        "frames": sub["frame"].astype(int).tolist(),
        "hours": [round(hours[int(fr)], 3) if int(fr) < len(hours) else None for fr in sub["frame"].values],
        "r": [round(float(v), 4) for v in sub["r_n"].values],
        "g": [round(float(v), 4) for v in sub["g_n"].values],
        "raw": sub["raw"].astype(int).tolist(),
        "phase": sub["phase"].astype(int).tolist(),
        "call": sub[_call_col(sub)].astype(int).tolist(),
        "interp": (sub["interp"].astype(bool).tolist() if "interp" in sub else [False] * len(sub)),
        "x": [round(float(v), 1) for v in sub["x"].values],
        "y": [round(float(v), 1) for v in sub["y"].values],
        "durations": d, "flags": flags,
        "excluded": bool(f.get("excluded")), "reviewed": bool(f.get("reviewed")),
        "precision_h": exp.settings.interval_h,
    }


def segment_table(exp: Experiment) -> pd.DataFrame:
    """Every phase segment of every track in the results, in one vectorised pass (cached until the
    results change): track, well, phase (0 G1, 1 S, 2 G2/M), first and last frame, hours, its place
    in the track (i of n), and whether its start and its end were seen (start_obs, end_obs)."""
    from .cache import exp_version

    key = exp_version(exp)
    if getattr(exp, "_seg_key", None) == key:
        return exp._seg_val
    c = _active(exp)[["track", "frame", "phase"]].sort_values(["track", "frame"], kind="stable")
    t = exp.tracks
    if not len(c):
        out = pd.DataFrame(columns=["track", "well", "phase", "a", "b", "hours", "i", "n", "start_obs", "end_obs"])
    else:
        tr = c["track"].values
        ph = c["phase"].values.astype(np.int8)
        fr = c["frame"].values.astype(np.int64)
        first = np.ones(len(c), bool)
        first[1:] = (tr[1:] != tr[:-1]) | (ph[1:] != ph[:-1])
        starts = np.flatnonzero(first)
        ends = np.r_[starts[1:] - 1, len(c) - 1]
        seg_tr = tr[starts]
        new_track = np.ones(len(starts), bool)
        new_track[1:] = seg_tr[1:] != seg_tr[:-1]
        tstart = np.flatnonzero(new_track)
        grp = np.cumsum(new_track) - 1
        i = np.arange(len(starts)) - tstart[grp]
        n = np.diff(np.r_[tstart, len(starts)])[grp]
        sk = t["start_known"].reindex(seg_tr).fillna(False).values.astype(bool)
        ek = t["end_known"].reindex(seg_tr).fillna(False).values.astype(bool)
        a, b = fr[starts], fr[ends]
        out = pd.DataFrame({"track": seg_tr, "well": t["well"].reindex(seg_tr).values, "phase": ph[starts],
                            "a": a, "b": b, "hours": np.round((b - a + 1) * exp.settings.interval_h, 3),
                            "i": i, "n": n, "start_obs": (i > 0) | sk, "end_obs": (i < n - 1) | ek})
    exp._seg_key, exp._seg_val = key, out
    return out


def _segments_in(exp: Experiment, wells: list[str]) -> pd.DataFrame:
    sg = segment_table(exp)
    ex = exp.excluded_tracks()
    m = sg["well"].isin(wells)
    if ex:
        m &= ~sg["track"].isin(ex)
    return sg[m]


def durations_for(exp: Experiment, wells: list[str]) -> dict:
    """Fully observed phase durations (h) and full cycles for the tracks in these wells."""
    t = exp.tracks
    ex = exp.excluded_tracks()
    ih = exp.settings.interval_h
    sel = t[t["well"].isin(wells) & ~t.index.isin(ex)]
    sg = _segments_in(exp, wells)
    ok = sg["start_obs"].values & sg["end_obs"].values
    vals, keys, censored = {}, {}, {}
    for k, p in enumerate(PH):
        m = sg["phase"].values == k
        vals[p] = sg["hours"].values[m & ok].tolist()
        keys[p] = sg["track"].values[m & ok].tolist()
        censored[p] = int((m & ~ok).sum())
    whole = sel[sel["start_known"].astype(bool) & sel["end_known"].astype(bool)]
    whole = whole[whole.index.isin(set(sg["track"]))]  # tracks with cells left in the results
    cycles = np.round((whole["end"].values.astype(int) - whole["start"].values.astype(int) + 1) * ih, 3).tolist()
    return {"values": vals, "keys": keys, "cycle": cycles, "censored": censored, "n_tracks": int(len(sel)),
            "precision_h": ih}


def g1_arrest_for(exp: Experiment, wells: list[str], cutoff_h: float) -> dict:
    """Cells in G1 for at least cutoff_h hours (G1 arrest), among the cells whose G1 can be judged:
    arrested = seen in G1 for >= cutoff (even if G1 started before the movie or was still going
    at its end); not arrested = G1 seen from start to end and shorter; the rest (G1 cut off by
    the movie, or the cell lost, before the cutoff) cannot be judged and is left out."""
    sg = _segments_in(exp, wells)
    g1 = sg[sg["phase"].values == 0]
    long_ = g1["hours"].values >= cutoff_h - 1e-9
    whole = g1["start_obs"].values & g1["end_obs"].values
    keys = g1["track"].values
    return {"arrested": keys[long_].tolist(), "not": keys[~long_ & whole].tolist(),
            "unknown": keys[~long_ & ~whole].tolist()}


def durations_by_condition(exp: Experiment) -> dict:
    out = []
    for cnd in _conditions(exp):
        d = durations_for(exp, cnd["wells"])
        med = {p: (float(np.median(v)) if v else None) for p, v in d["values"].items()}
        out.append({"id": cnd["id"], "name": cnd["name"], "color": cnd["color"], "values": d["values"], "keys": d["keys"],
                    "cycle": d["cycle"], "median": med,
                    "median_cycle": float(np.median(d["cycle"])) if d["cycle"] else None,
                    "censored": d["censored"], "n_tracks": d["n_tracks"]})
    return {"conditions": out, "precision_h": exp.settings.interval_h}


def colourless_context(exp: Experiment, well: str, field: int, frame: int, sub=None) -> dict:
    """For each colourless (followed on phase contrast) cell in one image: how long ago its track last
    had a coloured nucleus and in which phase, and how long until it is coloured again, if it is."""
    c = exp.cells
    if c is None or "interp" not in c:
        return {}
    if sub is None:
        sub = c[(c["well"] == well) & (c["field"] == field) & (c["frame"] == frame)]
    keys = set(sub.loc[sub["interp"].values.astype(bool), "track"])
    if not keys:
        return {}
    mv = c[(c["well"] == well) & (c["field"] == field) & c["track"].isin(keys) & ~c["interp"].values.astype(bool)]
    hours = exp.frame_hours()
    col = _call_col(mv) if len(mv) else "phase"
    h = lambda f: hours[int(f)] if 0 <= int(f) < len(hours) else float(f)  # noqa: E731
    out = {}
    for k, g in mv.groupby("track"):
        g = g.sort_values("frame")
        before, after = g[g["frame"] < frame], g[g["frame"] > frame]
        d = {}
        if len(before):
            d["cl_since_h"] = round(h(frame) - h(before["frame"].iloc[-1]), 1)
            d["cl_was"] = int(before[col].iloc[-1])
        if len(after):
            d["cl_until_h"] = round(h(after["frame"].iloc[0]) - h(frame), 1)
        out[k] = d
    return out


def frame_cells(exp: Experiment, well: str, field: int, frame: int) -> dict:
    """Every cell in one image, for the numbered overlay in the viewer."""
    c = exp.cells
    sub = c[(c["well"] == well) & (c["field"] == field) & (c["frame"] == frame)]
    ex = exp.excluded_tracks()
    rows, tracks, which = exp.removal_hits()
    col = _call_col(sub)
    try:
        from .learn import track_score_map

        debris = track_score_map(exp)  # suggested as debris by what was learned from her removals
    except Exception:  # noqa: BLE001 - suggestions never stop the viewer
        debris = {}
    cl = colourless_context(exp, well, field, frame, sub)
    is_cl = colourless_rows(sub)
    cells = []
    for lbl, k, t, x, y, p, i, ic in zip(sub.index, sub["track"], sub["tid"], sub["x"], sub["y"], sub[col],
                                         sub["interp"] if "interp" in sub else [False] * len(sub), is_cl):
        rm = "object" if lbl in rows else "track" if k in tracks else None
        cells.append({"key": k, "id": int(t), "x": round(float(x), 1), "y": round(float(y), 1), "call": int(p),
                      "interp": bool(i), "cl": bool(ic), "excluded": k in ex, "removed": rm,
                      "rid": which.get(lbl if rm == "object" else k, -1) if rm else -1,
                      "debris": debris.get(k) if not rm and not i else None, **(cl.get(k, {}) if i else {})})
    mv = f"{well}_{int(field)}"
    patches = [{"x": r["x"], "y": r["y"], "every": r["frame"] < 0, "rid": i}
               for i, r in enumerate(exp.settings.removed)
               if r["what"] == "patch" and r["movie"] == mv and r["frame"] in (-1, int(frame))]
    return {"cells": cells, "patches": patches}


def lineage(exp: Experiment, key: str) -> dict:
    """The family tree that `key` belongs to: from its oldest ancestor down to every descendant."""
    parents = exp.meta.get("parents", {})
    root = key
    seen = set()
    while root in parents and root not in seen:
        seen.add(root)
        root = parents[root]
    children = {}
    for ch, p in parents.items():
        children.setdefault(p, []).append(ch)
    order, stack = [], [root]
    while stack:
        k = stack.pop()
        if k in order:
            continue
        order.append(k)
        stack.extend(sorted(children.get(k, []), reverse=True))
    t = exp.tracks
    c = exp.cells
    col = _call_col(c)
    sub = c[c["track"].isin(order)][["track", "frame", col]]
    states = {k: {} for k in order}
    for k, f, p in zip(sub["track"].values, sub["frame"].values, sub[col].values):
        states[k][int(f)] = int(p)
    nodes = []
    for k in order:
        if k not in t.index:
            continue
        r = t.loc[k]
        nodes.append({"key": k, "id": int(r["tid"]), "parent": parents.get(k, ""), "children": children.get(k, []),
                      "start": int(r["start"]), "end": int(r["end"]), "fate": r["fate"],
                      "low_conf": bool(r["low_conf"]),
                      "states": [[f, s] for f, s in sorted(states[k].items())]})
    return {"root": root, "nodes": nodes, "hours": exp.frame_hours()}


def cohort_paths(exp: Experiment, wells: list[str], min_frames: int = 3) -> list[np.ndarray]:
    """One path per cell present at the first frame (a founder), followed through divisions into
    the daughter that is tracked longest, like following one cell by hand. Each path is the call
    at every frame (0 G1, 1 S, 2 G2/M, 3 Colourless, -1 not followed = unclassified)."""
    c = _active(exp)
    t = exp.tracks
    ex = exp.excluded_tracks()
    parents = exp.meta.get("parents", {})
    children = {}
    for ch, p in parents.items():
        if ch not in ex:
            children.setdefault(p, []).append(ch)
    col = _call_col(c)
    n_frames = len(exp.index["times_min"])
    sub = c[c["well"].isin(wells)]
    calls = {}
    for k, g in sub.groupby("track", sort=False):
        calls[k] = (g["frame"].values, g[col].values)
    paths = []
    exf = exp.excluded_frames()
    founders = t[(t["well"].isin(wells)) & (t["founder"]) & (t["n"] >= min_frames) & (~t.index.isin(ex))]
    for k in founders.index:
        arr = np.full(n_frames, -1, dtype=np.int8)
        gaps = [f for f in exf.get(f"{t.loc[k, 'well']}_{int(t.loc[k, 'field'])}", ()) if 0 <= f < n_frames]
        cur = k
        guard = 0
        while cur is not None and guard < 100:
            guard += 1
            if cur in calls:
                fr, cl = calls[cur]
                ok = (fr >= 0) & (fr < n_frames)
                arr[fr[ok]] = cl[ok]
            kids = [x for x in children.get(cur, []) if x in t.index]
            cur = max(kids, key=lambda x: (int(t.loc[x, "n"]), x)) if kids else None
        if gaps:
            arr[gaps] = -2  # image left out: not counted at that time point
        paths.append(arr)
    return paths


def colourless_rows(sub) -> np.ndarray:
    """Filled-in positions that are colourless cells: followed on phase contrast and read as Dim by the
    gates. A filled-in position where the gates see green or red is a faint cell that segmentation
    did not outline, not a colourless one: it stays in its track but is not drawn or counted as such."""
    if "interp" not in sub:
        return np.zeros(len(sub), bool)
    out = sub["interp"].values.astype(bool)
    if "call" in sub:
        out = out & (sub["call"].values == 3)
    return out


def detection_stats(exp: Experiment, well: str, field: int, frame: int) -> dict:
    c = exp.cells
    sub = c[(c["well"] == well) & (c["field"] == field) & (c["frame"] == frame)]
    _, tracks, _ = exp.removal_hits()
    gone = exp.removed_rows(sub) | sub["track"].isin(tracks).values  # removed by hand: not counted
    n_removed = int(gone.sum())
    sub = sub[~gone]
    n_interp = int(colourless_rows(sub).sum())
    sub = sub[~sub["interp"]] if "interp" in sub else sub
    conf = ncol = acol = pc = pn = None
    m = exp.meta.get("movies", {}).get(f"{well}_{field}")
    if m and frame in m["frames"]:
        i = m["frames"].index(frame)
        conf = m["confluence"][i]
        ncol = (m.get("colonies") or [None] * (i + 1))[i]
        acol = (m.get("colony_area") or [None] * (i + 1))[i]
        pc = (m.get("phase_cells") or [None] * (i + 1))[i]  # cells outlined by Cellpose-SAM
        pn = (m.get("phase_nocolour") or [None] * (i + 1))[i]
    out = {"detected": int(len(sub)), "colourless": n_interp, "removed": n_removed,
           "confluence": None if conf is None else round(conf * 100, 1),
           "colonies": ncol, "colony_area": None if acol is None else round(acol)}
    if pc is not None:
        out.update({"phase_cells": pc, "phase_nocolour": pn})
    return out
