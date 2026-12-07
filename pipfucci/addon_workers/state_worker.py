"""Arc State worker (runs in the state add-on): how her own single cells respond to Tahoe drugs.

Three pieces from Arc Institute, run on the Mac's processor:
  1. SE-600M (State Embedding) turns each of her untreated cells into an embedding: 2,048 numbers for the
     cell and 10 for the dataset (obsm X_state, as in Arc's processed Tahoe files).
  2. ST-SE-Tahoe (State Transition, zero-shot run: trained on Tahoe-100M with whole cell lines held out)
     moves those embeddings to where each drug would take them (`state tx infer`).
  3. SE-600M's gene decoder reads genes back out of an embedding; the app reads the S and G2/M genes.
Checked in CI (tests/state_se_probe.py): decoding Tahoe cells' stored embeddings gives S and G2/M programs that
follow the measured ones, r = 0.85 and 0.95 within cell lines (6,000 cells, 10 lines). The 2,000-gene State
model (ST-HVG-Tahoe) was not used: none of the standard cell-cycle genes is among its genes.
End to end (tests/ai_check.py state, 48 untreated cells each of two Tahoe lines) the direction it gives for
CDK4/6 inhibitors and antimitotics was not consistent, so the app calls its predictions exploratory.

Commands:
  warmup                                       download the models, load them once
  perts                                        drugs (and doses) the model knows
  predict  h5ad, drugs [names], dose_um, max_cells, report_genes
"""
import ast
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
SE_REV = os.environ.get("PIPFUCCI_SE_REV", "5a9a80f44f7ce32ce57059933ef0d735d7c10ce5")  # pinned Hugging Face revisions
ST_REV = os.environ.get("PIPFUCCI_ST_REV", "cc18b5b489d0ba0a4d1a15e8a36b0a26981e8293")
SE_URL = f"https://huggingface.co/arcinstitute/SE-600M/resolve/{SE_REV}/"
ST_URL = f"https://huggingface.co/arcinstitute/ST-SE-Tahoe/resolve/{ST_REV}/"
RUN = "zeroshot/state_generalization_zeroshot_X_state"
# (url, path under ROOT, size in bytes or 0 when it may change)
FILES = [(SE_URL + "config.yaml", "SE-600M/config.yaml", 0),
         (SE_URL + "protein_embeddings.pt", "SE-600M/protein_embeddings.pt", 410_886_729),
         (SE_URL + "model.safetensors", "SE-600M/model.safetensors", 2_860_276_816)] + [
    (ST_URL + f"{RUN}/{f}", f"ST-SE-Tahoe/{f}", size) for f, size in (
        ("config.yaml", 0), ("var_dims.pkl", 977_656), ("pert_onehot_map.pt", 5_727_781),
        ("batch_onehot_map.torch", 7_756_109), ("cell_type_onehot_map.torch", 29_797), ("data_module.torch", 2_093),
        ("checkpoints/final.ckpt", 1_123_195_723))]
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


def files(lo=0.0, hi=0.8):
    total = sum(s for *_, s in FILES) or 1
    done = 0
    for url, rel, size in FILES:
        _get(url, os.path.join(ROOT, rel), size, lo + (hi - lo) * done / total, lo + (hi - lo) * (done + size) / total,
             "Downloading Arc State (4.4 GB, once)")
        done += size
    return os.path.join(ROOT, "SE-600M"), os.path.join(ROOT, "ST-SE-Tahoe")


SE = {}


def se():
    """SE-600M from its safetensors (the .ckpt files on Hugging Face are 11.5 GB with training state)."""
    if not SE:
        import torch
        from omegaconf import OmegaConf
        from safetensors.torch import load_file
        from state.emb.inference import Inference
        from state.emb.nn.model import StateEmbeddingModel
        from state.emb.utils import get_embedding_cfg

        d, _ = files()
        cfg = OmegaConf.load(os.path.join(d, "config.yaml"))
        pe = torch.load(os.path.join(d, "protein_embeddings.pt"), weights_only=False, map_location="cpu")
        m = StateEmbeddingModel(token_dim=get_embedding_cfg(cfg).size, d_model=cfg.model.emsize, nhead=cfg.model.nhead,
                                d_hid=cfg.model.d_hid, nlayers=cfg.model.nlayers, output_dim=cfg.model.output_dim,
                                dropout=0.0, compiled=False, emb_size=get_embedding_cfg(cfg).size, cfg=cfg)
        res = m.load_state_dict(load_file(os.path.join(d, "model.safetensors")), strict=False)
        if res.missing_keys:
            raise RuntimeError(f"SE-600M weights incomplete: {res.missing_keys[:5]}")
        m.pe_embedding = torch.nn.Embedding.from_pretrained(torch.vstack(list(pe.values())))
        m.eval()
        inf = Inference(cfg=cfg, protein_embeds=pe)
        inf.model = m
        SE.update(model=m, inf=inf, pe=pe)
    return SE


def decode(emb, genes, bs=64):
    """SE-600M's gene decoder on embeddings laid out like X_state: [cell (2,048), dataset (10)]."""
    import torch
    from state.emb.nn.model import StateEmbeddingModel

    s = se()
    m = s["model"]
    with torch.no_grad():
        ge = m.gene_embedding_layer(torch.stack([s["pe"][g] for g in genes]).float())
        out = []
        for i in range(0, len(emb), bs):
            e = torch.as_tensor(np.asarray(emb[i:i + bs]), dtype=torch.float32)
            cell, ds = e[:, :-m.z_dim_ds], e[:, -m.z_dim_ds:]
            merged = StateEmbeddingModel.resize_batch(cell, ge, task_counts=torch.full((len(e),), 4.0), ds_emb=ds)
            out.append(m.binary_decoder(merged).squeeze(-1).numpy())
    return np.vstack(out)


VOCAB = {}


def vocab():
    if not VOCAB:
        import torch

        _, d = files()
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
        VOCAB.update({"perts": perts, "input_dim": int(vd["input_dim"])})
    return VOCAB


def warmup(req):
    files(0.0, 0.85)
    v = vocab()
    progress(0.9, "Loading SE-600M")
    s = se()
    import state  # noqa: F401  (the package that runs the transition model)

    return {"device": "cpu", "versions": {**versions("arc-state", "torch", "anndata", "scanpy"),
                                          "genes": len(s["pe"]), "drugs": len(v["perts"])}}


def perts(req):
    return {"drugs": sorted({vals[0][2] for vals in vocab()["perts"].values()})}


def _counts(path, keep, seed=42):
    """Her cells as counts with gene symbols, at most `keep` of them."""
    import anndata as ad
    import scipy.sparse as sp

    a = ad.read_h5ad(path)
    if a.raw is not None and a.raw.X is not None:
        a = ad.AnnData(a.raw.X, obs=a.obs, var=a.raw.var)
    elif "counts" in a.layers:
        a = ad.AnnData(a.layers["counts"], obs=a.obs, var=a.var)
    names = a.var["gene_symbols"] if "gene_symbols" in a.var else a.var.get("feature_name", a.var_names)
    rng = np.random.default_rng(seed)
    if a.n_obs > keep:
        a = a[np.sort(rng.choice(a.n_obs, keep, replace=False))].copy()
    X = sp.csr_matrix(a.X, dtype=np.float32)
    sample = X.data[:5000]
    if sample.size and not np.allclose(sample, np.round(sample)) and X.max() < 30:
        X.data = np.expm1(X.data)  # log-normalised: undo the log (SE-600M normalises counts itself)
    out = ad.AnnData(X)
    out.var_names = [str(n).upper() for n in names]
    out.var_names_make_unique()
    out.obs_names = [f"c{i}" for i in range(out.n_obs)]
    return out


def predict(req):
    import anndata as ad
    import pandas as pd

    v = vocab()
    progress(0.02, "Reading your single-cell file")
    cells = _counts(req["h5ad"], int(req.get("max_cells", 64)))
    s = se()
    found = int(sum(1 for g in cells.var_names if g in s["pe"]))
    if found < 2000:
        raise RuntimeError(f"Only {found} genes of your file are known to State; use gene symbols (e.g. MCM5) as "
                           "gene names.")
    dose = float(req.get("dose_um", 2.5))
    chosen = {}
    for name in req["drugs"]:
        opts = v["perts"].get(str(name).lower())
        if opts:
            conc, key, real = min(opts, key=lambda o: abs(np.log10(max(o[0], 1e-6)) - np.log10(dose)))
            chosen[name] = (key, conc)
    if not chosen:
        raise RuntimeError("None of these drugs is in the Tahoe screen State was trained on.")
    n = cells.n_obs
    with tempfile.TemporaryDirectory() as tmp:
        fcells, fin, fout = (os.path.join(tmp, x) for x in ("cells.h5ad", "in.h5ad", "out.h5ad"))
        cells.write_h5ad(fcells)
        progress(0.08, f"State: embedding {n} of your cells with SE-600M (a few minutes)")
        t = time.time()
        emb = np.asarray(s["inf"].encode_adata(fcells, None, emb_key="X_state", dataset_name="user", batch_size=8),
                         dtype=np.float32)
        print(f"embedded {n} cells in {time.time() - t:.0f} s: {emb.shape}", file=sys.stderr, flush=True)
        if emb.shape[1] != v["input_dim"]:
            raise RuntimeError(f"SE-600M gave {emb.shape[1]} numbers per cell; State expects {v['input_dim']}.")
        # her cells are the controls; one row per cell per drug asks State for the treated version (State takes
        # the starting point of each treated row from the control cells itself)
        labels = [CONTROL] * n + [k for k, _ in chosen.values() for _ in range(n)]
        big = np.zeros((len(labels), emb.shape[1]), dtype=np.float32)
        big[:n] = emb
        obs = pd.DataFrame({PERT_COL: labels, "cell_name": "user", "sample": "user"},
                           index=[f"r{i}" for i in range(len(labels))])
        ad.AnnData(np.zeros((len(labels), 1), dtype=np.float32), obs=obs, obsm={"X_state": big}).write_h5ad(fin)
        progress(0.6, f"State: simulating {len(chosen)} drugs on your cells")
        _, st = files()
        cmd = [sys.executable, "-m", "state", "tx", "infer", "--model-dir", st, "--checkpoint",
               os.path.join(st, "checkpoints", "final.ckpt"), "--adata", fin, "--embed-key", "X_state",
               "--pert-col", PERT_COL, "--output", fout, "--celltype-col", "cell_name", "--batch-col", "sample",
               "--control-pert", CONTROL, "--seed", "42", "--quiet"]
        r = subprocess.run(cmd, stdout=sys.stderr, stderr=sys.stderr)
        if r.returncode != 0:
            raise RuntimeError("State's inference stopped with an error (see the add-on log).")
        o = ad.read_h5ad(fout)
        pred = np.asarray(o.obsm["X_state"], dtype=np.float32)
        lab = o.obs[PERT_COL].astype(str).values
    progress(0.85, "State: reading the cell-cycle genes")
    want = [g for g in dict.fromkeys(req.get("report_genes", [])) if g in s["pe"]]
    dec = decode(pred, want)
    ctrl = dec[lab == CONTROL].mean(axis=0)
    out = {}
    for name, (key, conc) in chosen.items():
        m = lab == key
        if not m.any():
            continue
        delta = dec[m].mean(axis=0) - ctrl
        order = np.argsort(delta)
        out[name] = {"dose_um": conc, "lfc": {g: round(float(delta[j]), 4) for j, g in enumerate(want)},
                     "up": [want[j] for j in order[::-1][:12]], "down": [want[j] for j in order[:12]],
                     "n_cells": int(m.sum())}
    return {"results": out, "genes_found": found, "cells": int(n),
            "missing": [d for d in req["drugs"] if d not in chosen]}


if __name__ == "__main__":
    serve({"warmup": warmup, "perts": perts, "predict": predict})
