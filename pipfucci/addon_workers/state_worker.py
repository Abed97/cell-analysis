"""Arc State worker (runs in the state add-on): how her own single cells respond to Tahoe drugs.

Model: Arc Institute's State Transition model trained on Tahoe-100M with highly variable gene inputs
(arcinstitute/ST-HVG-Tahoe, zero-shot run, pinned revision), run with the arc-state package's own
`state tx infer`. Her untreated cells (an .h5ad of single-cell RNA-seq) are the starting state; State
simulates each drug on copies of them, and the mean change of each gene is returned.

Input genes: the model reads 2,000 highly variable genes (obsm X_hvg = log1p of counts scaled to 4,000 per
cell). The run folder does not name them; state_hvg.json does, recovered by matching X_hvg to X in Arc's
processed Tahoe files (tests/state_probe.py). Genes it could not name were zero in every cell checked and are
left at zero.

Commands:
  warmup                                       download the model, load its vocabulary
  perts                                        drugs (and doses) the model knows
  predict  h5ad, drugs [names], dose_um, max_cells, report_genes
"""
import ast
import json
import os
import pickle
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from _proto import progress, serve, versions  # noqa: E402

ROOT = os.path.join(os.environ.get("PIPFUCCI_MODELS", os.path.expanduser("~/.pip-fucci-models")), "state")
REPO = "https://huggingface.co/arcinstitute/ST-HVG-Tahoe/resolve/18118ca49c1da2a5c631ef5024448a85e0978f08/"
RUN = "zeroshot/state_generalization_zeroshot_X_hvg"
FILES = [("config.yaml", 0), ("var_dims.pkl", 977_656), ("pert_onehot_map.pt", 5_727_781),
         ("batch_onehot_map.torch", 7_756_109), ("cell_type_onehot_map.torch", 29_797), ("data_module.torch", 2_093),
         ("checkpoints/final.ckpt", 1_084_165_727)]
HVG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state_hvg.json")
TARGET_SUM = 4000.0  # Tahoe X: counts scaled to 4,000 per cell; X_hvg = log1p(X)
CONTROL = "[('DMSO_TF', 0.0, 'uM')]"
PERT_COL = "drugname_drugconc"


def _get(url, dest, size, lo, hi, msg):
    if os.path.exists(dest) and (not size or os.path.getsize(dest) == size):
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(url, headers={"User-Agent": "Mitosight", **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:
            have = 0
        total = size or (have + int(r.headers.get("Content-Length") or 0))
        with open(part, "ab" if have else "wb") as fh:
            got, t = have, 0.0
            while True:
                chunk = r.read(4 << 20)
                if not chunk:
                    break
                fh.write(chunk)
                got += len(chunk)
                if total and time.time() - t > 1:
                    t = time.time()
                    progress(lo + (hi - lo) * got / total, f"{msg}: {got / 1e9:.2f} of {total / 1e9:.2f} GB")
    if size and os.path.getsize(part) != size:
        os.remove(part)
        raise RuntimeError(f"{os.path.basename(dest)} was cut short in the download; try again.")
    os.replace(part, dest)
    return dest


def run_dir():
    d = os.path.join(ROOT, RUN)
    total = sum(s for _, s in FILES) or 1
    done = 0
    for f, size in FILES:
        _get(REPO + f"{RUN}/{f}", os.path.join(d, f), size, done / total, (done + size) / total,
             "Downloading Arc State (1.1 GB, once)")
        done += size
    return d


VOCAB = {}


def vocab():
    if not VOCAB:
        import torch

        d = run_dir()
        with open(os.path.join(d, "var_dims.pkl"), "rb") as fh:
            vd = pickle.load(fh)
        pm = torch.load(os.path.join(d, "pert_onehot_map.pt"), map_location="cpu", weights_only=False)
        perts = {}
        for key in pm:
            try:
                items = ast.literal_eval(key)
            except (ValueError, SyntaxError):
                continue
            if isinstance(items, list) and len(items) == 1 and items[0][0] != "DMSO_TF":
                name, conc, unit = items[0]
                perts.setdefault(str(name).lower(), []).append((float(conc), key, str(name)))
        with open(HVG) as fh:
            names = json.load(fh)["genes"]
        if len(names) != int(vd["input_dim"]):
            raise RuntimeError(f"state_hvg.json names {len(names)} genes; the model reads {vd['input_dim']}.")
        VOCAB.update({"genes": [str(g).upper() if g else "" for g in names], "perts": perts})
    return VOCAB


def warmup(req):
    v = vocab()
    import state  # noqa: F401  (the package that runs the model)

    return {"device": "cpu", "versions": {**versions("arc-state", "torch", "anndata", "scanpy"),
                                          "genes": sum(1 for g in v["genes"] if g), "drugs": len(v["perts"])}}


def perts(req):
    return {"drugs": sorted({vals[0][2] for vals in vocab()["perts"].values()})}


def predict(req):
    import anndata as ad
    import pandas as pd
    import scanpy as sc
    import scipy.sparse as sp

    v = vocab()
    genes = v["genes"]
    progress(0.02, "Reading your single-cell file")
    a = ad.read_h5ad(req["h5ad"])
    if a.raw is not None and a.raw.X is not None:
        a = ad.AnnData(a.raw.X, obs=a.obs, var=a.raw.var)
    elif "counts" in a.layers:
        a = ad.AnnData(a.layers["counts"], obs=a.obs, var=a.var)
    names = a.var["gene_symbols"] if "gene_symbols" in a.var else a.var.get("feature_name", a.var_names)
    a.var_names = [str(n).upper() for n in names]
    a.var_names_make_unique()
    rng = np.random.default_rng(42)
    keep = int(req.get("max_cells", 256))
    if a.n_obs > keep:
        a = a[np.sort(rng.choice(a.n_obs, keep, replace=False))].copy()
    X = a.X.toarray() if sp.issparse(a.X) else np.asarray(a.X, dtype=np.float64)
    X = np.asarray(X, dtype=np.float64)
    sample = X[X > 0][:5000]
    if sample.size and not np.allclose(sample, np.round(sample)) and X.max() < 30:
        X = np.expm1(X)  # already log-normalised: undo the log, then scale like Tahoe
    tot = X.sum(axis=1, keepdims=True)
    tot[tot == 0] = 1
    X = np.log1p(X / tot * TARGET_SUM)
    col = {g: i for i, g in enumerate(a.var_names)}
    hv = np.zeros((a.n_obs, len(genes)), dtype=np.float32)
    named = [g for g in genes if g]
    found = 0
    for j, g in enumerate(genes):
        i = col.get(g) if g else None
        if i is not None:
            found += 1
            hv[:, j] = X[:, i]
    if found < 0.5 * len(named):
        raise RuntimeError(f"Only {found} of the model's {len(named)} genes are in your file; use gene symbols "
                           "(e.g. MCM5) as gene names.")
    dose = float(req.get("dose_um", 2.5))
    chosen = {}
    for name in req["drugs"]:
        opts = v["perts"].get(str(name).lower())
        if opts:
            conc, key, real = min(opts, key=lambda o: abs(np.log10(max(o[0], 1e-6)) - np.log10(dose)))
            chosen[name] = (key, conc)
    if not chosen:
        raise RuntimeError("None of these drugs is in the Tahoe screen State was trained on.")
    # Her cells are the controls; one row per cell per drug asks State for the treated version (State takes the
    # starting expression of each treated row from the control cells itself).
    n = a.n_obs
    labels = [CONTROL] * n + [k for k, _ in chosen.values() for _ in range(n)]
    big = np.zeros((len(labels), len(genes)), dtype=np.float32)
    big[:n] = hv
    obs = pd.DataFrame({PERT_COL: labels, "cell_name": "user", "sample": "user"},
                       index=[f"c{i}" for i in range(len(labels))])
    inp = ad.AnnData(np.zeros((len(labels), 1), dtype=np.float32), obs=obs, obsm={"X_hvg": big})
    with tempfile.TemporaryDirectory() as tmp:
        fin, fout = os.path.join(tmp, "in.h5ad"), os.path.join(tmp, "out.h5ad")
        inp.write_h5ad(fin)
        progress(0.1, f"State: simulating {len(chosen)} drugs on {n} of your cells")
        cmd = [sys.executable, "-m", "state", "tx", "infer", "--model-dir", run_dir(), "--checkpoint",
               os.path.join(run_dir(), "checkpoints", "final.ckpt"), "--adata", fin, "--embed-key", "X_hvg",
               "--pert-col", PERT_COL, "--output", fout, "--batch-col", "sample",
               "--celltype-col", "cell_name", "--control-pert", CONTROL, "--seed", "42", "--quiet"]
        r = subprocess.run(cmd, stdout=sys.stderr, stderr=sys.stderr)
        if r.returncode != 0:
            raise RuntimeError("State's inference stopped with an error (see the add-on log).")
        o = ad.read_h5ad(fout)
        pred = np.asarray(o.obsm["X_hvg"])
        lab = o.obs[PERT_COL].astype(str).values
    ctrl = pred[lab == CONTROL].mean(axis=0)
    want = [g for g in req.get("report_genes", []) if g and g in set(genes)]
    gi = {g: j for j, g in enumerate(genes) if g}
    named_idx = np.array([j for j, g in enumerate(genes) if g])
    out = {}
    for name, (key, conc) in chosen.items():
        m = lab == key
        if not m.any():
            continue
        delta = pred[m].mean(axis=0) - ctrl
        order = named_idx[np.argsort(delta[named_idx])]
        out[name] = {"dose_um": conc, "lfc": {g: round(float(delta[gi[g]]), 4) for g in want},
                     "up": [genes[j] for j in order[::-1][:30]], "down": [genes[j] for j in order[:30]],
                     "n_cells": int(m.sum())}
    return {"results": out, "genes_found": found, "genes_model": len(named), "cells": int(n),
            "missing": [d for d in req["drugs"] if d not in chosen]}


if __name__ == "__main__":
    serve({"warmup": warmup, "perts": perts, "predict": predict})
