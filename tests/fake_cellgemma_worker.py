"""Stand-in for the CellGemma worker: same protocol; tubulin drugs push G2/M genes up, CDK4/6 drugs
push both programs down, others do nothing."""
import os
import sys

sys.path.insert(0, os.environ["PIPFUCCI_WORKERS"])
from _proto import progress, serve  # noqa: E402


def warmup(req):
    return {"device": "cpu", "versions": {"fake": "1"}}


def predict(req):
    name = req["drug"]["name"].lower()
    assert req["baseline"] and req["drug"]["smiles"]
    progress(0.5, name)
    g2m = 0.3 if "taxel" in name else -0.2 if "ciclib" in name else 0.0
    g1s = -0.05 if "taxel" in name else -0.2 if "ciclib" in name else 0.0
    from pipfucci_genes import S, G2M  # noqa: F401  (not available: use report_genes)
    return {}


def predict2(req):
    name = req["drug"]["name"].lower()
    progress(0.5, name)
    g2m = 0.3 if "taxel" in name else -0.2 if "ciclib" in name else 0.0
    g1s = -0.05 if "taxel" in name else -0.2 if "ciclib" in name else 0.0
    genes = req["report_genes"]
    half = genes.index("HMGB2")
    lfc = {g: (g1s if i < half else g2m) for i, g in enumerate(genes)}
    return {"up": ["CCNB1"] if g2m > 0 else [], "down": ["MCM5"] if g1s < 0 else [], "n_up": 1, "n_down": 1,
            "tokens": 10, "seconds": 0.1, "lfc": lfc, "raw_head": ""}


serve({"warmup": warmup, "predict": predict2})
