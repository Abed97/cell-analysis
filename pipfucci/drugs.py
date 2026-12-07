"""Drug ideas: which drugs could push her cells toward a cell-cycle goal.

Measured: the PRISM Repurposing 19Q4 primary screen (Corsello et al., Nature Cancer 2020): 4,518
drugs, each at 2.5 uM, and how many cells of 578 cancer cell lines were left after 5 days compared
with untreated (log2 fold change). Downloaded once from figshare (about 43 MB).
Expected phase: where each drug is known to stop the cell cycle, from its annotated targets and
mechanism (the map below; most drugs have none).
Cell lines and gene expression: DepMap 24Q4 (figshare+). The expression of her line is the
starting point for CellGemma's predictions (see cellgemma.py).
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from .updater import support_dir

FIG = "https://ndownloader.figshare.com/files/"
FILES = {
    "prism_lfc": (FIG + "20237709", "prism-primary-logfold-change.csv", 41_254_209),
    "prism_drugs": (FIG + "20237715", "prism-primary-treatment-info.csv", 1_185_606),
    "prism_lines": (FIG + "20237718", "prism-primary-cell-line-info.csv", 46_849),
    "models": (FIG + "51065297", "depmap-24Q4-Model.csv", 645_696),
}
EXPRESSION = (FIG + "51065489", 506_628_654)  # DepMap 24Q4 OmicsExpressionProteinCodingGenesTPMLogp1.csv
CITE = ("PRISM Repurposing 19Q4 primary screen (Corsello et al., Nature Cancer 2020; figshare 9393293); "
        "DepMap 24Q4 Public (figshare+ 27993248).")

GOALS = {
    "stop": "Stop or slow the cell cycle",
    "G1": "Hold cells in G1",
    "S": "Hold cells in S phase",
    "G2/M": "Hold cells in G2/M",
}

# Where a drug stops the cycle, from its targets (gene symbols in PRISM's 'target' column).
TARGET_PHASE = {
    "G1": {"CDK4", "CDK6", "CDK2", "CCND1"},
    "S": {"RRM1", "RRM2", "TYMS", "DHFR", "POLA1", "POLA2", "POLD1", "POLE", "TOP1", "GART", "PPAT",
          "IMPDH1", "IMPDH2", "DHODH", "CAD"},
    "G2/M": {"TUBB", "TUBB1", "TUBB2A", "TUBB3", "TUBB4A", "TUBB4B", "TUBA1A", "TUBA1B", "TUBA4A",
             "AURKA", "AURKB", "AURKC", "PLK1", "KIF11", "CENPE", "CDK1", "TOP2A", "TOP2B", "TTK"},
}
# ... and from its mechanism (PRISM's 'moa'), when the targets say nothing
MOA_PHASE = [
    (r"CDK4/6|CDK4|CDK6", "G1"),
    (r"tubulin|microtubule|spindle", "G2/M"),
    (r"aurora kinase", "G2/M"),
    (r"PLK inhibitor|polo-like", "G2/M"),
    (r"kinesin|KSP|Eg5", "G2/M"),
    (r"topoisomerase II|topoisomerase 2", "G2/M"),
    (r"ribonucleotide reductase", "S"),
    (r"DNA synthesis|DNA polymerase|thymidylate synthase|dihydrofolate reductase|purine|pyrimidine", "S"),
    (r"topoisomerase I\b|topoisomerase 1\b|topoisomerase inhibitor$", "S"),
]

_LOCK = threading.Lock()
_CACHE: dict = {}


def data_dir() -> Path:
    d = support_dir() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def have_measured() -> bool:
    return all((data_dir() / name).exists() for _, name, _ in FILES.values())


def download(url: str, dest: Path, size: int, report=None, cancel=None, label="Downloading") -> None:
    """Download url to dest with progress, via a temporary file (an interrupted download leaves nothing)."""
    from .net import urlopen

    tmp = dest.with_suffix(dest.suffix + ".part")
    req = __import__("urllib.request").request.Request(url, headers={"User-Agent": "Mitosight"})
    with urlopen(req, timeout=60) as r, open(tmp, "wb") as fh:
        total = int(r.headers.get("Content-Length") or size or 0)
        got = 0
        while True:
            if cancel is not None and cancel.is_set():
                fh.close()
                tmp.unlink(missing_ok=True)
                from .experiment import Cancelled

                raise Cancelled()
            chunk = r.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            got += len(chunk)
            if report and total:
                report(got / total)
    tmp.replace(dest)


def fetch_measured(report=None, cancel=None) -> None:
    """The PRISM screen and the DepMap cell-line list, once (about 43 MB)."""
    report = report or (lambda **kw: None)
    todo = [(k, v) for k, v in FILES.items() if not (data_dir() / v[1]).exists()]
    total = sum(v[2] for _, v in todo) or 1
    done = 0
    for k, (url, name, size) in todo:
        download(url, data_dir() / name, size,
                 lambda f, d0=done, s=size: report(stage=f"Downloading the drug data ({name})",
                                                    fraction=min(0.99, (d0 + f * s) / total)), cancel)
        done += size
    _CACHE.clear()
    report(stage="Ready", fraction=1.0)


# ------------------------------------------------------------------ loading (tolerant of column names)
def _col(df: pd.DataFrame, *names):
    low = {c.lower(): c for c in df.columns}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def models() -> pd.DataFrame:
    """Cell lines: id (ACH-...), name, lineage, disease, and whether PRISM measured them."""
    with _LOCK:
        if "models" in _CACHE:
            return _CACHE["models"]
    m = pd.read_csv(data_dir() / FILES["models"][1], low_memory=False)
    out = pd.DataFrame({
        "id": m[_col(m, "ModelID", "DepMap_ID")],
        "name": m[_col(m, "CellLineName", "cell_line_name", "StrippedCellLineName")].fillna(""),
        "stripped": m[_col(m, "StrippedCellLineName", "stripped_cell_line_name")].fillna("") if _col(m, "StrippedCellLineName", "stripped_cell_line_name") else "",
        "lineage": m[_col(m, "OncotreeLineage", "lineage")].fillna("") if _col(m, "OncotreeLineage", "lineage") else "",
        "disease": m[_col(m, "OncotreePrimaryDisease", "primary_disease")].fillna("") if _col(m, "OncotreePrimaryDisease", "primary_disease") else "",
    })
    try:
        lfc = _lfc()
        out["prism"] = out["id"].isin(lfc.index)
    except Exception:  # noqa: BLE001
        out["prism"] = False
    out = out[out["id"].astype(str).str.startswith("ACH-")].sort_values("name", key=lambda s: s.str.lower())
    with _LOCK:
        _CACHE["models"] = out
    return out


def _lfc() -> pd.DataFrame:
    """Viability matrix: rows cell lines (ACH ids), columns treatments."""
    with _LOCK:
        if "lfc" in _CACHE:
            return _CACHE["lfc"]
    df = pd.read_csv(data_dir() / FILES["prism_lfc"][1], index_col=0)
    df.index = df.index.astype(str)
    if not df.index.str.startswith("ACH-").any() and df.columns.str.startswith("ACH-").any():
        df = df.T  # treatments as rows: turn it round
    lines = pd.read_csv(data_dir() / FILES["prism_lines"][1])
    rn, dm = _col(lines, "row_name"), _col(lines, "depmap_id")
    if rn and dm and not df.index.str.startswith("ACH-").any():  # rows named by PRISM's own names
        df = df.rename(index=dict(zip(lines[rn].astype(str), lines[dm].astype(str))))
    df = df[df.index.str.startswith("ACH-")]
    df = df.groupby(level=0).mean()
    with _LOCK:
        _CACHE["lfc"] = df.astype(np.float32)
    return _CACHE["lfc"]


def drug_info() -> pd.DataFrame:
    with _LOCK:
        if "drugs" in _CACHE:
            return _CACHE["drugs"]
    t = pd.read_csv(data_dir() / FILES["prism_drugs"][1])
    key = _col(t, "column_name", "treatment", "broad_id")
    out = pd.DataFrame({
        "column": t[key].astype(str),
        "name": t[_col(t, "name", "drug_name")].fillna("").astype(str),
        "moa": t[_col(t, "moa")].fillna("").astype(str) if _col(t, "moa") else "",
        "target": t[_col(t, "target")].fillna("").astype(str) if _col(t, "target") else "",
        "smiles": t[_col(t, "smiles")].fillna("").astype(str) if _col(t, "smiles") else "",
        "dose_um": pd.to_numeric(t[_col(t, "dose")], errors="coerce") if _col(t, "dose") else 2.5,
        "clinical": t[_col(t, "phase")].fillna("").astype(str) if _col(t, "phase") else "",
    }).drop_duplicates("column")
    out["phase"], out["why"] = zip(*[expected_phase(tg, mo) for tg, mo in zip(out["target"], out["moa"])])
    out = out.set_index("column")
    with _LOCK:
        _CACHE["drugs"] = out
    return out


def expected_phase(target: str, moa: str) -> tuple[str | None, str]:
    """Where the drug is known to stop the cycle, and why we think so (targets first, then mechanism)."""
    genes = {g.strip().upper() for g in re.split(r"[,;|]", target or "") if g.strip()}
    pan = sorted(genes & {"CDK1", "CDK7", "CDK9"})
    if pan and genes & {"CDK2", "CDK4", "CDK6"}:  # pan-CDK inhibitors (dinaciclib, alvocidib...): no single phase
        return None, f"pan-CDK ({', '.join(sorted(genes & {'CDK1', 'CDK2', 'CDK4', 'CDK6', 'CDK7', 'CDK9'}))}): several phases"
    for ph, tset in TARGET_PHASE.items():
        hit = sorted(genes & tset)
        if hit:
            return ph, f"targets {', '.join(hit[:3])}"
    for pat, ph in MOA_PHASE:
        if re.search(pat, moa or "", flags=re.I):
            return ph, (moa or "").split(",")[0]
    return None, ""


# ------------------------------------------------------------------ ranking
def rank(model_id: str, goal: str, only_phase: bool = True, limit: int = 150) -> dict:
    """Drugs ranked for one cell line and goal, from the measured screen."""
    if goal not in GOALS:
        raise ValueError("Unknown goal")
    lfc = _lfc()
    if model_id not in lfc.index:
        raise ValueError("PRISM did not measure this cell line, so there is no measured data for it. "
                         "CellGemma predictions can still be made from its gene expression.")
    info = drug_info()
    row = lfc.loc[model_id]
    cols = [c for c in row.index if c in info.index and np.isfinite(row[c])]
    mine = row[cols]
    allv = lfc[cols]
    mu, sd = allv.mean(axis=0), allv.std(axis=0).replace(0, np.nan)
    z = (mine - mu) / sd
    df = info.loc[cols].copy()
    df["lfc"] = mine.values
    df["left_pct"] = np.round(100 * np.power(2.0, df["lfc"].clip(-10, 3)), 1)
    df["z"] = np.round(z.values, 2)
    df["n_lines"] = allv.notna().sum(axis=0).values
    if goal != "stop" and only_phase:
        df = df[df["phase"] == goal]
    df = df.sort_values(["lfc", "z"])
    # one row per drug (a few were screened twice): keep its strongest
    df = df[~df["name"].str.lower().duplicated()]
    n_all = len(df)
    df = df.head(limit)
    def txt(v):
        return v if isinstance(v, str) and v != "NA" else ""

    def fin(v, nd=None):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return (round(v, nd) if nd is not None else v) if np.isfinite(v) else None

    rows = [{"name": txt(r["name"]), "moa": txt(r["moa"]), "target": txt(r["target"]),
             "phase": txt(r["phase"]) or None, "why": txt(r["why"]), "left_pct": fin(r["left_pct"], 1),
             "lfc": fin(r["lfc"], 3), "z": fin(r["z"], 2), "dose_um": fin(r["dose_um"], 2),
             "smiles": txt(r["smiles"]), "clinical": txt(r["clinical"])} for _, r in df.iterrows()]
    m = models()
    meta = m[m["id"] == model_id]
    return {"model": model_id, "line": meta["name"].iloc[0] if len(meta) else model_id, "goal": goal,
            "goal_text": GOALS[goal], "n": n_all, "rows": rows, "cite": CITE}


def export_csv(res: dict, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", f"{res['line']} {res['goal_text']}").strip()
    p = folder / f"Drug ideas - {safe}.csv"
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["drug", "mechanism", "targets", "known to stop cells in", "cells left after 5 days (%)",
                    "log2 fold change", "vs other cell lines (z)", "dose (uM)", "CellGemma G1/S change",
                    "CellGemma G2/M change", "CellGemma effect", "State G1/S change", "State G2/M change",
                    "State effect", "clinical phase"])
        for r in res["rows"]:
            pr, ps = r.get("pred") or {}, r.get("pred_state") or {}
            w.writerow([r["name"], r["moa"], r["target"], r["phase"] or "", r["left_pct"], r["lfc"], r["z"],
                        r["dose_um"], pr.get("g1s", ""), pr.get("g2m", ""), pr.get("call", ""), ps.get("g1s", ""),
                        ps.get("g2m", ""), ps.get("call", ""), r["clinical"]])
        w.writerow([])
        w.writerow([f"Measured: {CITE}"])
        for k in ("pred_note", "state_note"):
            if res.get(k):
                w.writerow([f"Predicted: {res[k]}"])
    return p


# ------------------------------------------------------------------ baseline expression for predictions
def expression_row(model_id: str, report=None, cancel=None) -> dict:
    """Gene expression (log2 TPM + 1) of one cell line from DepMap 24Q4, saved once per line.
    The 507 MB file is read as it downloads and the download stops at that line."""
    out = data_dir() / "expression" / f"{model_id}.json"
    if out.exists():
        return json.loads(out.read_text())
    out.parent.mkdir(parents=True, exist_ok=True)
    from .net import urlopen

    url, size = EXPRESSION
    req = __import__("urllib.request").request.Request(url, headers={"User-Agent": "Mitosight"})
    with urlopen(req, timeout=60) as r:
        text = io.TextIOWrapper(r, encoding="utf-8", newline="")
        reader = csv.reader(text)
        header = next(reader)
        genes, gidx = [], []
        for i, h in enumerate(header):
            m = re.match(r"^\s*([A-Za-z0-9\-\.]+) \(\d+\)\s*$", h)
            if m:
                genes.append(m.group(1).upper())
                gidx.append(i)
        id_cols = [i for i, h in enumerate(header) if i not in set(gidx)]
        default_col = next((i for i, h in enumerate(header) if h.strip().lower() in ("isdefaultentryformodel",)), None)
        got = 0
        for row in reader:
            got += sum(len(x) + 1 for x in row)
            if report and size:
                report(min(0.99, got / size))
            if cancel is not None and cancel.is_set():
                from .experiment import Cancelled

                raise Cancelled()
            if model_id not in (row[i] for i in id_cols):
                continue
            if default_col is not None and row[default_col].strip().lower() in ("no", "false", "0"):
                continue
            vals = {}
            for g, i in zip(genes, gidx):
                try:
                    vals[g] = float(row[i])
                except (ValueError, IndexError):
                    pass
            out.write_text(json.dumps(vals))
            return vals
    raise ValueError(f"DepMap has no gene expression for {model_id}.")
