"""Blurry images, debris learned from hand removals, Kaplan–Meier durations, and the caches that keep
pages fast."""
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipfucci import analysis, focus, learn, stats, survival  # noqa: E402
from pipfucci.cache import Memo, exp_version  # noqa: E402
from pipfucci.demo import make_demo  # noqa: E402
from pipfucci.experiment import Experiment  # noqa: E402

BLUR = [("B2", 1, 8), ("B2", 2, 20), ("C2", 1, 14)]


@pytest.fixture(scope="module")
def exp(tmp_path_factory):
    folder = tmp_path_factory.mktemp("checks")
    make_demo(folder, wells={"B2": "slow", "C2": "fast"}, fields=2, n_frames=32, debris=10, blur=BLUR, seed=11)
    e = Experiment(folder)
    e.run(workers=2)
    return e


def _debris_tracks(e):
    from scipy.spatial import cKDTree

    deb = pd.read_csv(e.folder / "_ground_truth" / "debris.csv")
    c = e.cells[~e.cells["interp"]]
    out = set()
    for (w, f), g in deb.groupby(["well", "field"]):
        sub = c[(c.well == w) & (c.field == f)]
        d, _ = cKDTree(g[["x", "y"]].values).query(sub[["x", "y"]].values)
        out |= set(sub["track"].values[d < 4])
    return sorted(out)


# ------------------------------------------------------------ blur
def test_blurry_images_are_found(exp):
    assert focus.measured(exp)
    found = {(s["well"], s["field"], s["frame"]) for s in focus.suggestions(exp)}
    assert found == set(BLUR)
    # scored again from the images (experiments analysed before), the same images come out
    for m in exp.meta["movies"].values():
        m.pop("focus", None)
    assert not focus.measured(exp) and focus.suggestions(exp) == []
    focus.measure(exp)
    assert {(s["well"], s["field"], s["frame"]) for s in focus.suggestions(exp)} == set(BLUR)
    # left out, or marked fine: no longer suggested
    tag = focus.suggestions(exp)[0]["tag"]
    exp.settings.update({"focus_ok": [tag]})
    assert tag not in {s["tag"] for s in focus.suggestions(exp)}
    exp.settings.update({"focus_ok": [], "excluded": [tag]})
    assert tag not in {s["tag"] for s in focus.suggestions(exp)}
    exp.settings.update({"excluded": []})


def test_sharpness_is_relative_to_the_neighbours():
    r = focus.relative([10, 11, 10, 3, 10, 12, None, 11])
    assert r[3] < 0.4 and all(v > 0.85 for i, v in enumerate(r) if v is not None and i != 3) and r[6] is None


# ------------------------------------------------------------ debris
def test_debris_is_learned_from_hand_removals(exp):
    dt = _debris_tracks(exp)
    rng = np.random.default_rng(0)
    rng.shuffle(dt)
    teach, hidden = dt[: len(dt) // 2], set(dt[len(dt) // 2:])
    c = exp.cells[~exp.cells["interp"]]
    first = c[c.track.isin(teach[:3])].sort_values("frame").groupby("track").head(1)
    few = [{"movie": f"{r.well}_{r.field}", "frame": int(r.frame), "x": float(r.x), "y": float(r.y), "what": "track"}
           for r in first.itertuples()]
    exp.settings.update({"removed": few})
    s = learn.summary(exp)
    assert not s["ready"] and s["need"] == learn.MIN_POS and s["suggestions"] == []
    first = c[c.track.isin(teach)].sort_values("frame").groupby("track").head(1)
    rem = [{"movie": f"{r.well}_{r.field}", "frame": int(r.frame), "x": float(r.x), "y": float(r.y), "what": "track"}
           for r in first.itertuples()]
    try:
        exp.settings.update({"removed": rem})
        s = learn.summary(exp)
        assert s["ready"] and s["cv"]["auc"] > 0.8
        sug = {x["key"] for x in s["suggestions"]}
        assert len(sug & hidden) >= len(hidden) // 2, (len(sug & hidden), len(hidden))
        assert len(sug - set(dt)) <= 2, sug - set(dt)
        # shown in the viewer
        x = s["suggestions"][0]
        fc = analysis.frame_cells(exp, x["well"], x["field"], x["frame"])
        assert any(cc["key"] == x["key"] and cc["debris"] is not None for cc in fc["cells"])
        # "not debris" teaches it and stops the suggestion
        r = c[c.track == x["key"]].sort_values("frame").iloc[0]
        exp.settings.update({"kept": [{"movie": f"{r.well}_{r.field}", "frame": int(r.frame), "x": float(r.x),
                                       "y": float(r.y), "what": "object"}]})
        s2 = learn.summary(exp)
        assert s2["n_kept"] == 1 and x["key"] not in {y["key"] for y in s2["suggestions"]}
    finally:
        exp.settings.update({"removed": [], "kept": []})


def test_logistic_regression_learns_a_rule():
    rng = np.random.default_rng(2)
    X = rng.normal(size=(600, 3))
    y = ((X[:, 0] > 1.0) | (X[:, 0] < -1.4)).astype(float)  # too big or too small
    mu, sd = X.mean(0), X.std(0)
    b = learn._logreg(learn._expand(X, mu, sd), y, np.where(y == 1, 0.5 / y.mean(), 0.5 / (1 - y.mean())))
    p = learn._predict(b, learn._expand(X, mu, sd))
    assert learn._auc(y, p) > 0.97


# ------------------------------------------------------------ Kaplan–Meier
def test_kaplan_meier_by_hand():
    k = survival.km([1, 2, 2, 3, 4, 5], [1, 1, 0, 1, 0, 1])
    assert k["t"] == [1, 2, 3, 4, 5]
    assert np.allclose(k["s"], [5 / 6, 5 / 6 * 4 / 5, 5 / 6 * 4 / 5 * 2 / 3, 5 / 6 * 4 / 5 * 2 / 3, 0])
    assert k["n_risk"] == [6, 5, 3, 2, 1] and k["c"] == [0, 1, 0, 1, 0]
    assert survival.median(k)[0] == 3
    assert all(lo <= s <= hi for s, lo, hi in zip(k["s"], k["lo"], k["hi"]))


def test_logrank_matches_scipy():
    from scipy.stats import CensoredData, logrank

    rng = np.random.default_rng(4)
    for _ in range(10):
        a, b = np.round(rng.gamma(3, 2, 40)) + 1, np.round(rng.gamma(3, 3, 50)) + 1
        ea, eb = rng.random(40) > 0.3, rng.random(50) > 0.3
        mine = survival.logrank([(a, ea), (b, eb)])
        ref = logrank(CensoredData(uncensored=a[ea], right=a[~ea]), CensoredData(uncensored=b[eb], right=b[~eb]))
        assert abs(mine["chi2"] - ref.statistic ** 2) < 1e-6 and abs(mine["p"] - ref.pvalue) < 1e-9


def test_kaplan_meier_counts_cut_off_phases(exp):
    r = survival.km_figure([exp])
    assert [p["phase"] for p in r["phases"]] == ["G1", "S", "G2M"]
    dur = {c["name"]: c for c in analysis.durations_by_condition(exp)["conditions"]}
    for ph in r["phases"]:
        for c in ph["conditions"]:
            if not c["n"]:
                continue
            assert c["censored"] == c["n"] - c["events"] and c["events"] == len(dur[c["name"]]["values"][ph["phase"]])
            # cut-off phases only add time: the median can only stay or grow
            full = dur[c["name"]]["values"][ph["phase"]]
            if c["median"] is not None and full:
                assert c["median"] >= np.percentile(full, 25)
    g1 = r["phases"][0]
    assert g1["test"] and 0 <= g1["test"]["p"] <= 1 and g1["test"]["pairs"]
    csv = survival.to_csv(r)
    assert "Kaplan–Meier" in csv and "log-rank" in csv and "Methods" in csv


# ------------------------------------------------------------ speed: same answers, faster
def test_segment_table_matches_the_per_track_loop(exp):
    def old_durations(e, wells):
        t = e.tracks
        ex = e.excluded_tracks()
        c = analysis._active(e)
        ih = e.settings.interval_h
        sel = t[t["well"].isin(wells) & ~t.index.isin(ex)]
        sub = c[c["track"].isin(sel.index)].sort_values(["track", "frame"])
        vals = {p: [] for p in analysis.PH}
        cens = {p: 0 for p in analysis.PH}
        for key, g in sub.groupby("track", sort=False):
            r = sel.loc[key]
            segs = analysis._segments(g["phase"].values, g["frame"].values)
            for i, (p, a, b) in enumerate(segs):
                ok = (i > 0 or r["start_known"]) and (i < len(segs) - 1 or r["end_known"])
                if ok:
                    vals[analysis.PH[p]].append(round((b - a + 1) * ih, 3))
                else:
                    cens[analysis.PH[p]] += 1
        return vals, cens

    for w in exp.settings.wells:
        new = analysis.durations_for(exp, [w])
        vals, cens = old_durations(exp, [w])
        assert {p: sorted(v) for p, v in new["values"].items()} == {p: sorted(v) for p, v in vals.items()}
        assert new["censored"] == cens


def test_tukey_matches_scipy():
    import scipy.stats as ss

    rng = np.random.default_rng(3)
    for _ in range(10):
        k = int(rng.integers(3, 6))
        smp = [rng.normal(rng.normal(), 1, int(rng.integers(3, 12))) for _ in range(k)]
        r = ss.tukey_hsd(*smp)
        ci = r.confidence_interval(0.95)
        st, p, lo, hi = stats.tukey(smp)
        assert np.allclose(st, r.statistic) and np.allclose(p, r.pvalue, atol=1e-6)
        assert np.allclose(lo, ci.low, atol=1e-6) and np.allclose(hi, ci.high, atol=1e-6)


def test_cache_shares_work_and_follows_changes(exp):
    m = Memo(size=4)
    calls = []

    def slow():
        calls.append(1)
        time.sleep(0.3)
        return 42

    out = []
    th = [threading.Thread(target=lambda: out.append(m.get("k", slow))) for _ in range(5)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert out == [42] * 5 and len(calls) == 1  # five asked at once, computed once
    with pytest.raises(ZeroDivisionError):
        m.get("bad", lambda: 1 / 0)
    assert m.get("bad", lambda: 7) == 7  # a failure is not kept
    v0 = exp_version(exp)
    exp.settings.update({"g1_arrest_h": 23.0})
    v1 = exp_version(exp)
    exp.bump()
    v2 = exp_version(exp)
    exp.settings.update({"g1_arrest_h": 22.0})
    assert len({v0, v1, v2}) == 3
