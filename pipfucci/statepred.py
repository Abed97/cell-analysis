"""Arc State predictions for the Drug ideas page (the model runs in the state add-on).

State needs single-cell RNA-seq of her untreated cells (an .h5ad file). SE-600M embeds them, ST-SE-Tahoe
moves the embeddings as each drug would, and SE-600M's decoder reads the S and G2/M genes back out; the app
scores the same programs as for CellGemma. Only drugs from the
Tahoe-100M screen (about 380) can be predicted, at the Tahoe dose nearest the PRISM dose.
"""
from __future__ import annotations

from . import drugs
from .addons import Worker, require
from .cellgemma import CONC_UM, EXTRA, G2M_GENES, S_GENES, fit, score


def predict_job(res: dict | None, model_id: str | None, goal: str, h5ad: str, n: int, report, cancel,
                cells: int = 128) -> dict:
    require("state")
    report(stage="Arc State: loading", fraction=0.02)
    with Worker("state") as w:
        known = {d.lower(): d for d in w.call({"cmd": "perts"}, cancel=cancel)["drugs"]}
        rows = list((res or {}).get("rows") or [])
        names = [r["name"] for r in rows if r["name"].lower() in known][:n]
        if len(names) < n:  # add Tahoe drugs known to act in the goal's phase
            info = drugs.drug_info() if drugs.have_measured() else None
            if info is not None:
                pool = info[info["name"].str.lower().isin(known)]
                pool = pool[pool["phase"] == goal] if goal != "stop" else pool[pool["phase"].notna()]
                for _, r in pool.drop_duplicates("name").iterrows():
                    if len(names) >= n:
                        break
                    if r["name"] not in names:
                        names.append(r["name"])
                        rows.append({"name": r["name"], "moa": r["moa"], "target": r["target"], "phase": r["phase"],
                                     "why": r["why"], "left_pct": None, "lfc": None, "z": None, "dose_um": None,
                                     "smiles": r["smiles"], "clinical": r["clinical"]})
        if not names:
            raise ValueError("None of these drugs was in the Tahoe screen State learned from.")
        out = w.call({"cmd": "predict", "h5ad": h5ad, "drugs": [known[x.lower()] for x in names], "dose_um": CONC_UM,
                      "max_cells": cells, "report_genes": S_GENES + G2M_GENES + EXTRA},
                     report=lambda f, msg=None: report(stage=msg or "Arc State", fraction=0.05 + 0.9 * f), cancel=cancel)
    if res is None:
        res = {"model": model_id, "line": "your cells", "goal": goal, "goal_text": drugs.GOALS[goal], "n": len(rows),
               "rows": rows, "cite": drugs.CITE, "predicted_only": True}
    else:
        res["rows"] = rows
    by_lower = {k.lower(): v for k, v in out["results"].items()}
    for r in res["rows"]:
        o = by_lower.get(r["name"].lower())
        if o:
            p = score(o["lfc"])
            p.update({"up": o["up"][:12], "down": o["down"][:12], "fit": round(fit(p, goal), 3), "dose_um": o["dose_um"],
                      "n_genes": sum(1 for g in S_GENES + G2M_GENES if g in o["lfc"])})
            r["pred_state"] = p
    n_cc = max((r["pred_state"]["n_genes"] for r in res["rows"] if r.get("pred_state")), default=0)
    res["state_note"] = (f"Arc State (SE-600M embeddings, ST-SE-Tahoe zero-shot) on {out['cells']} of your cells; "
                         f"{out['genes_found']:,} of your genes known to it; cell-cycle programs read from "
                         f"{n_cc} S and G2/M genes.")
    report(stage="Done", fraction=1.0)
    return res
