"""Stand-in for the Arc State worker: same protocol; tubulin drugs push G2/M genes up relative to S, CDK4/6
drugs push both programs down, others do nothing."""
import os
import sys

sys.path.insert(0, os.environ["PIPFUCCI_WORKERS"])
from _proto import progress, serve  # noqa: E402

DRUGS = ["Paclitaxel", "Palbociclib", "Aspirin", "Docetaxel"]


def warmup(req):
    return {"device": "cpu", "versions": {"fake": "1"}}


def perts(req):
    return {"drugs": DRUGS}


def predict(req):
    assert os.path.exists(req["h5ad"]) and req["max_cells"] > 0
    genes = req["report_genes"]
    half = genes.index("HMGB2")  # S genes first, then G2/M (as statepred sends them)
    out = {}
    for name in req["drugs"]:
        progress(0.5, name)
        n = name.lower()
        g2m = 0.3 if "taxel" in n else -0.2 if "ciclib" in n else 0.0
        g1s = -0.05 if "taxel" in n else -0.2 if "ciclib" in n else 0.0
        lfc = {g: (g1s if i < half else g2m) for i, g in enumerate(genes)}
        out[name] = {"dose_um": 2.5, "lfc": lfc, "up": genes[:3], "down": genes[-3:], "n_cells": 10}
    return {"results": out, "genes_found": 15000, "cells": 10, "missing": [d for d in req["drugs"] if d not in DRUGS]}


if __name__ == "__main__":
    serve({"warmup": warmup, "perts": perts, "predict": predict})
