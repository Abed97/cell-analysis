"""CI probe: recover the names of Arc State's 2,000 input genes (X_hvg) from Arc's processed Tahoe file.

State-Tahoe-Filtered keeps all 62,710 genes in X and the 2,000-gene model input in obsm/X_hvg, but no list
of which genes those are. Each X_hvg column is one X column after the same per-cell normalisation, so
matching columns over a few thousand cells names them. Run with the state add-on's Python.
"""
import json
import sys

import fsspec
import h5py
import numpy as np

URL = "https://huggingface.co/datasets/arcinstitute/State-Tahoe-Filtered/resolve/main/c1.h5ad"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3000

with fsspec.open(URL, "rb", block_size=16 << 20, cache_type="readahead") as fh, h5py.File(fh, "r") as h:
    X = h["X"]
    print("X attrs", dict(X.attrs), "layers", list(h["layers"].keys()))
    genes = np.array([g.decode() if isinstance(g, bytes) else str(g) for g in h["var/gene_name"][:]])
    if isinstance(X, h5py.Group):
        ip = X["indptr"][: N + 1]
        data = X["data"][ip[0]:ip[-1]]
        ind = X["indices"][ip[0]:ip[-1]]
        dense = np.zeros((N, len(genes)), dtype=np.float32)
        for r in range(N):
            a, b = ip[r] - ip[0], ip[r + 1] - ip[0]
            dense[r, ind[a:b]] = data[a:b]
    else:
        dense = X[:N].astype(np.float32)
    hv = h["obsm/X_hvg"][:N].astype(np.float32)
print("X sample", dense[0][dense[0] > 0][:8], "integers:", bool(np.allclose(dense, np.round(dense))))
print("X_hvg sample", hv[0][hv[0] > 0][:8])
tot = dense.sum(1, keepdims=True)
cands = {"raw": dense, "log1p": np.log1p(dense), "log1p_1e4": np.log1p(dense / tot * 1e4)}
best = None
for name, M in cands.items():
    Mn = M / (np.linalg.norm(M, axis=0) + 1e-9)
    Hn = hv / (np.linalg.norm(hv, axis=0) + 1e-9)
    sim = Hn.T @ Mn  # 2000 x 62710 cosine similarity
    idx = sim.argmax(1)
    score = sim[np.arange(len(idx)), idx]
    err = np.abs(M[:, idx] - hv).max()
    print(f"{name}: median cos {np.median(score):.6f} min {score.min():.6f} max abs diff {err:.4g} "
          f"increasing {bool(np.all(np.diff(idx) > 0))} unique {len(set(idx.tolist()))}")
    if best is None or np.median(score) > best[0]:
        best = (np.median(score), name, idx, score)
_, name, idx, score = best
print("best", name, "weak matches", int((score < 0.999).sum()), "first", list(genes[idx][:12]))
print("HVG_JSON", json.dumps({"transform": name, "genes": genes[idx].tolist(), "cos": np.round(score, 5).tolist()}))
