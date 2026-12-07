"""CellGemma predictions for the Drug ideas page (the model runs in the cellgemma add-on).

For each drug, CellGemma predicts how her line's genes change; the app reads two cell-cycle programs
from that: the G1/S (S-phase) genes and the G2/M genes of Tirosh et al., Science 2016 (the lists
Seurat uses for cell-cycle scoring). Both going down: fewer cells cycling (as in a G1 arrest);
G2/M up relative to G1/S: cells piling up in G2/M; G1/S up relative to G2/M: cells piling up in S.
These are predictions from gene expression, to be tested with PIP-FUCCI.
"""
from __future__ import annotations

import math
import time

from . import drugs
from .addons import Worker, require

S_GENES = ["MCM5", "PCNA", "TYMS", "FEN1", "MCM7", "MCM4", "RRM1", "UNG", "GINS2", "MCM6", "CDCA7", "DTL",
           "PRIM1", "UHRF1", "CENPU", "HELLS", "RFC2", "POLR1B", "NASP", "RAD51AP1", "GMNN", "WDR76", "SLBP",
           "CCNE2", "UBR7", "POLD3", "MSH2", "ATAD2", "RAD51", "RRM2", "CDC45", "CDC6", "EXO1", "TIPIN",
           "DSCC1", "BLM", "CASP8AP2", "USP1", "CLSPN", "POLA1", "CHAF1B", "MRPL36", "E2F8"]
G2M_GENES = ["HMGB2", "CDK1", "NUSAP1", "UBE2C", "BIRC5", "TPX2", "TOP2A", "NDC80", "CKS2", "NUF2", "CKS1B",
             "MKI67", "TMPO", "CENPF", "TACC3", "PIMREG", "SMC4", "CCNB2", "CKAP2L", "CKAP2", "AURKB", "BUB1",
             "KIF11", "ANP32E", "TUBB4B", "GTSE1", "KIF20B", "HJURP", "CDCA3", "JPT1", "CDC20", "TTK", "CDC25C",
             "KIF2C", "RANGAP1", "NCAPD2", "DLGAP5", "CDCA2", "CDCA8", "ECT2", "KIF23", "HMMR", "AURKA", "PSRC1",
             "ANLN", "LBR", "CKAP5", "CENPE", "CTCF", "NEK2", "G2E3", "GAS2L3", "CBX5", "CENPA"]
EXTRA = ["CDKN1A", "CCND1", "CCNE1", "CCNB1", "E2F1", "MYC"]  # reported alongside
CONC_UM = 2.5  # the PRISM screen's dose, so predictions and measurements describe the same treatment
T = 0.03  # mean log change of a program that counts as a change


def baseline(expr: dict) -> dict:
    """DepMap gives log2(TPM + 1) from bulk RNA-seq; CellGemma was trained on library-size normalised
    counts with log1p (per 10,000). TPM / 100 is that normalisation, then log1p."""
    out = {}
    for g, v in expr.items():
        tpm = max(0.0, 2.0 ** float(v) - 1.0)
        if tpm > 0:
            out[g] = math.log1p(tpm / 100.0)
    return out


def score(lfc: dict) -> dict:
    s = [lfc[g] for g in S_GENES if g in lfc]
    m = [lfc[g] for g in G2M_GENES if g in lfc]
    g1s = sum(s) / len(s) if s else 0.0
    g2m = sum(m) / len(m) if m else 0.0
    if g1s < -T and g2m < -T and abs(g2m - g1s) < 2 * T:
        call = "slows the cycle (G1/S and G2/M genes down)"
    elif g2m - g1s > T:
        call = "towards G2/M (G2/M genes up relative to G1/S)"
    elif g1s - g2m > T:
        call = "towards S (G1/S genes up relative to G2/M)"
    elif g1s > T and g2m > T:
        call = "more cycling"
    else:
        call = "little change in cell-cycle genes"
    return {"g1s": round(g1s, 3), "g2m": round(g2m, 3), "call": call}


def fit(pred: dict, goal: str) -> float:
    """How well a prediction matches her goal (higher is better)."""
    g1s, g2m = pred["g1s"], pred["g2m"]
    return {"stop": -(g1s + g2m), "G1": -(g1s + g2m), "S": g1s - g2m, "G2/M": g2m - g1s}[goal]


def candidates(res: dict | None, model_id: str, goal: str, n: int) -> list[dict]:
    """The drugs to predict: the top of the measured ranking, or, for a line PRISM did not measure,
    the drugs known to act in the goal's phase (approved drugs first)."""
    if res and res.get("model") == model_id and res.get("rows"):
        rows = [r for r in res["rows"] if r.get("smiles")]
        return rows[:n]
    info = drugs.drug_info()
    pool = info[info["phase"] == goal] if goal != "stop" else info[info["phase"].notna()]
    pool = pool[pool["smiles"].str.len() > 0].copy()
    pool["rank"] = pool["clinical"].map({"Launched": 0, "Phase 3": 1, "Phase 2": 2}).fillna(3)
    pool = pool.sort_values(["rank", "name"]).drop_duplicates("name")
    return [{"name": r["name"], "moa": r["moa"], "target": r["target"], "phase": r["phase"], "why": r["why"],
             "left_pct": None, "lfc": None, "z": None, "dose_um": None, "smiles": r["smiles"],
             "clinical": r["clinical"]} for _, r in pool.head(n).iterrows()]


def predict_job(res: dict | None, model_id: str, goal: str, n: int, report, cancel) -> dict:
    """Predict the top n drugs for her line; returns the ranking with predictions filled in."""
    require("cellgemma")
    report(stage="Getting your cell line's gene expression (DepMap)", fraction=0.01)
    expr = drugs.expression_row(model_id, report=lambda f: report(
        stage="Getting your cell line's gene expression (DepMap, once per line)", fraction=0.01 + 0.04 * f), cancel=cancel)
    base = baseline(expr)
    rows = candidates(res, model_id, goal, n)
    if not rows:
        raise ValueError("No drugs with a known structure to predict for.")
    if not res or res.get("model") != model_id:
        m = drugs.models()
        meta = m[m["id"] == model_id]
        res = {"model": model_id, "line": meta["name"].iloc[0] if len(meta) else model_id, "goal": goal,
               "goal_text": drugs.GOALS[goal], "n": len(rows), "rows": rows, "cite": drugs.CITE, "predicted_only": True}
    t0 = time.time()
    with Worker("cellgemma") as w:
        for k, r in enumerate(rows):
            def rep(f, msg=None, k=k):
                el = time.time() - t0
                frac = (k + f) / len(rows)
                report(stage=f"CellGemma: {r['name']} ({k + 1} of {len(rows)})", done=k, total=len(rows),
                       unit="drugs", fraction=0.05 + 0.95 * frac, eta_s=(el / frac - el) if frac > 0.02 else None)
            rep(0.0)
            out = w.call({"cmd": "predict", "baseline": base, "report_genes": S_GENES + G2M_GENES + EXTRA,
                          "drug": {"name": r["name"], "smiles": r["smiles"], "conc_um": CONC_UM}},
                         report=rep, cancel=cancel)
            pred = score(out["lfc"])
            pred.update({"up": out["up"][:12], "down": out["down"][:12], "fit": round(fit(pred, goal), 3),
                         "extra": {g: out["lfc"].get(g) for g in EXTRA if g in out["lfc"]},
                         "tokens": out["tokens"], "seconds": out["seconds"]})
            for x in res["rows"]:
                if x["name"] == r["name"]:
                    x["pred"] = pred
    if res.get("predicted_only"):
        res["rows"].sort(key=lambda x: -(x.get("pred") or {}).get("fit", -9))
    res["pred_note"] = ("CellGemma (Google DeepMind, 8-bit GGUF) from DepMap bulk RNA-seq of this line, "
                        f"{CONC_UM:g} uM, Tahoe decoder; G1/S and G2/M programs from Tirosh et al. 2016.")
    report(stage="Done", fraction=1.0)
    return res
