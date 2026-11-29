"""How long cells stay in each phase, counting the cells cut off by the movie (Kaplan–Meier).

The box plots of phase durations use only phases seen from start to end. Long phases are more
often cut off by the end of the movie (or the cell is lost), so leaving them out makes durations
look shorter than they are, and more so for the conditions with the longest phases. Kaplan–Meier
uses every phase whose start was seen: a phase still going when the movie ended (or the cell was
lost) tells us it lasted at least that long. The curve is the share of cells still in the phase
after a given time; its median is the time by which half have left it.

Phases whose start was not seen (already going in the first image) are left out: how long they had
lasted is not known. Cells from one well are not independent, so the log-rank tests between
conditions describe the cells; replicate-level statistics stay with the box plots.
"""
from __future__ import annotations

import csv
import io

import numpy as np
from scipy import stats as ss

PH = ["G1", "S", "G2M"]
PH_NAME = {"G1": "G1", "S": "S", "G2M": "G2/M"}
Z95 = 1.959963984540054


# ------------------------------------------------------------ the estimator
def km(t, e) -> dict:
    """Kaplan–Meier with Greenwood's variance and log-log 95% intervals (as lifelines and R's
    survival with conf.type="log-log"). t: durations; e: True when the end was seen."""
    t = np.asarray(t, float)
    e = np.asarray(e, bool)
    if not len(t):
        return {"t": [], "s": [], "lo": [], "hi": [], "n_risk": [], "d": [], "c": [], "n": 0, "events": 0}
    times = np.unique(t)
    n_risk = np.array([(t >= x).sum() for x in times], float)
    d = np.array([((t == x) & e).sum() for x in times], float)
    c = np.array([((t == x) & ~e).sum() for x in times], float)
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.cumprod(1 - d / n_risk)
        gw = np.cumsum(np.where(n_risk > d, d / (n_risk * (n_risk - d)), 0.0))
        ls = np.log(s)
        se = np.sqrt(gw) / np.abs(ls)
        lo = np.exp(-np.exp(np.log(-ls) + Z95 * se))
        hi = np.exp(-np.exp(np.log(-ls) - Z95 * se))
    lo = np.where(s >= 1, 1.0, np.where(s <= 0, 0.0, lo))
    hi = np.where(s >= 1, 1.0, np.where(s <= 0, 0.0, hi))
    return {"t": times.tolist(), "s": s.tolist(), "lo": np.nan_to_num(lo).tolist(), "hi": np.nan_to_num(hi, nan=1.0).tolist(),
            "n_risk": n_risk.astype(int).tolist(), "d": d.astype(int).tolist(), "c": c.astype(int).tolist(),
            "n": int(len(t)), "events": int(e.sum())}


def _first_below(times, curve, q=0.5):
    for x, v in zip(times, curve):
        if v <= q + 1e-12:
            return float(x)
    return None


def median(k: dict) -> tuple:
    """Median time in the phase and its 95% CI (where the interval's bounds cross 50%); None when the
    curve (or a bound) never falls to 50%: more than half were still in the phase at the end."""
    return (_first_below(k["t"], k["s"]), _first_below(k["t"], k["lo"]), _first_below(k["t"], k["hi"]))


def logrank(samples: list[tuple]) -> dict:
    """k-sample log-rank test. samples: [(durations, ended), ...]."""
    groups = [(np.asarray(t, float), np.asarray(e, bool)) for t, e in samples]
    k = len(groups)
    allt = np.concatenate([g[0] for g in groups])
    alle = np.concatenate([g[1] for g in groups])
    ev_times = np.unique(allt[alle])
    O, E = np.zeros(k), np.zeros(k)
    V = np.zeros((k, k))
    for x in ev_times:
        n_j = np.array([(g[0] >= x).sum() for g in groups], float)
        d_j = np.array([((g[0] == x) & g[1]).sum() for g in groups], float)
        n, d = n_j.sum(), d_j.sum()
        if n < 1:
            continue
        O += d_j
        E += n_j * d / n
        if n > 1:
            f = d * (n - d) / (n - 1) / n
            V += f * (np.diag(n_j) - np.outer(n_j, n_j) / n)
    oe = (O - E)[:-1]
    try:
        chi = float(oe @ np.linalg.solve(V[:-1, :-1], oe))
    except np.linalg.LinAlgError:
        chi = float("nan")
    df = k - 1
    p = float(ss.chi2.sf(chi, df)) if np.isfinite(chi) else float("nan")
    return {"chi2": chi, "df": df, "p": p, "observed": O.tolist(), "expected": E.tolist()}


def _holm(ps):
    from .stats import holm

    return holm(ps)


# ------------------------------------------------------------ the experiments
def samples(exps) -> dict:
    """Per phase: per condition (merged by name across experiments, in the Figures order), the
    duration of every phase whose start was seen and whether its end was seen."""
    from . import analysis as A
    from .compare import groups

    out = {p: [] for p in PH}
    for grp in groups(exps, include_hidden=True):
        per = {p: ([], []) for p in PH}
        for e, wells in grp["members"]:
            sg = A._segments_in(e, wells)
            sg = sg[sg["start_obs"].values]
            for k, p in enumerate(PH):
                m = sg["phase"].values == k
                per[p][0].extend(sg["hours"].values[m].tolist())
                per[p][1].extend(sg["end_obs"].values[m].tolist())
        for p in PH:
            out[p].append({"id": grp["key"], "name": grp["name"], "color": grp["color"], "dashed": grp["dashed"],
                           "hidden": grp["hidden"], "t": per[p][0], "e": per[p][1]})
    return out


def km_figure(exps, phase: str | None = None) -> dict:
    """Curves, medians and tests for the Figures page (and its table and CSV)."""
    opts = {"control": None, **(exps[0].settings.stats_opts or {})} if exps else {}
    data = samples(exps)
    phases = []
    for p in ([phase] if phase in PH else PH):
        conds = []
        for g in data[p]:
            k = km(g["t"], g["e"])
            med, lo, hi = median(k)
            conds.append({"id": g["id"], "name": g["name"], "color": g["color"], "dashed": g["dashed"],
                          "hidden": g["hidden"], **k, "censored": k["n"] - k["events"],
                          "median": med, "median_lo": lo, "median_hi": hi})
        shown = [(c, g) for c, g in zip(conds, data[p]) if not c["hidden"] and c["n"] >= 5]
        test = None
        if len(shown) >= 2 and sum(c["events"] for c, _ in shown) > 0:
            test = logrank([(g["t"], g["e"]) for _, g in shown])
            idx = list(range(len(shown)))
            ctrl = next((i for i, (c, _) in enumerate(shown) if c["id"] == opts.get("control")), None)
            pairs = [(ctrl, j) for j in idx if j != ctrl] if ctrl is not None else \
                [(i, j) for i in idx for j in idx if i < j]
            raw = [logrank([(shown[i][1]["t"], shown[i][1]["e"]), (shown[j][1]["t"], shown[j][1]["e"])])["p"]
                   for i, j in pairs]
            raw = [1.0 if not np.isfinite(x) else x for x in raw]
            test["pairs"] = [{"a": shown[i][0]["id"], "b": shown[j][0]["id"], "a_name": shown[i][0]["name"],
                              "b_name": shown[j][0]["name"], "p": pa}
                             for (i, j), pa in zip(pairs, _holm(raw) if len(raw) > 1 else raw)]
            test["post"] = ("each vs the control" if ctrl is not None else "all pairs") + (", Holm-adjusted" if len(raw) > 1 else "")
        phases.append({"phase": p, "label": PH_NAME[p], "conditions": conds, "test": test})
    interval = exps[0].settings.interval_h if exps else 1.0
    return {"phases": phases, "interval_h": interval, "methods": methods(interval)}


def methods(interval_h: float) -> str:
    return ("Time spent in each phase was estimated with the Kaplan–Meier method, including phases still in "
            "progress when the movie ended or the cell was lost (right-censored); phases already in progress in the "
            "first image were excluded because their start was not observed. Durations are in frame intervals "
            f"({interval_h:g} h). 95% confidence intervals use Greenwood's variance on the log(−log) scale; the median "
            "is the first time the curve reaches 50% and its interval where the confidence bounds do. Conditions were "
            "compared with the log-rank test and pairwise log-rank tests with Holm's adjustment. Cells from the same "
            "well are not independent, so these tests describe the cells observed rather than replicate experiments.")


def to_csv(res: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Kaplan–Meier: time in each phase, counting phases cut off by the movie"])
    w.writerow([])
    w.writerow(["phase", "condition", "phases (start seen)", "ended in the movie", "cut off", "median h",
                "median 95% CI low", "median 95% CI high"])
    for ph in res["phases"]:
        for c in ph["conditions"]:
            if c["hidden"]:
                continue
            w.writerow([ph["label"], c["name"], c["n"], c["events"], c["censored"], c["median"], c["median_lo"],
                        c["median_hi"]])
    w.writerow([])
    w.writerow(["phase", "test", "chi-square", "df", "p"])
    for ph in res["phases"]:
        t = ph["test"]
        if t:
            w.writerow([ph["label"], "log-rank, all conditions", round(t["chi2"], 4), t["df"], t["p"]])
            for pr in t.get("pairs", []):
                w.writerow([ph["label"], f"{pr['a_name']} vs {pr['b_name']} ({t['post']})", "", "", pr["p"]])
    w.writerow([])
    w.writerow(["phase", "condition", "hours", "at risk", "ended", "cut off", "still in phase", "95% CI low",
                "95% CI high"])
    for ph in res["phases"]:
        for c in ph["conditions"]:
            if c["hidden"]:
                continue
            for row in zip(c["t"], c["n_risk"], c["d"], c["c"], c["s"], c["lo"], c["hi"]):
                w.writerow([ph["label"], c["name"], *[round(v, 5) if isinstance(v, float) else v for v in row]])
    w.writerow([])
    w.writerow(["Methods"])
    w.writerow([res["methods"]])
    return buf.getvalue()
