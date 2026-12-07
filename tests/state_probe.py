"""CI probe: recover the names of Arc State's 2,000 input genes (X_hvg) from Arc's processed Tahoe files.

State-Tahoe-Filtered keeps all 62,710 genes in X (normalised, not logged) and the 2,000-gene model input in
obsm/X_hvg = log1p of the same values, but no list of which genes those are. Matching each X_hvg column to
an X column over cells from many cell lines names them. Run with the state add-on's Python.
"""
import json
import sys

import fsspec
import h5py
import numpy as np
import scipy.sparse as sp

BASE = "https://huggingface.co/datasets/arcinstitute/State-Tahoe-Filtered/resolve/main/"
FILES = [f"c{i}.h5ad" for i in range(0, 50, 3)]
ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 800

mats, hvs, genes = [], [], None
for f in FILES:
    with fsspec.open(BASE + f, "rb", block_size=16 << 20, cache_type="readahead") as fh, h5py.File(fh, "r") as h:
        if genes is None:
            genes = np.array([g.decode() if isinstance(g, bytes) else str(g) for g in h["var/gene_name"][:]])
        n = h["X"].attrs["shape"][0]
        s = n // 2
        ip = h["X/indptr"][s:s + ROWS + 1]
        data = h["X/data"][ip[0]:ip[-1]]
        ind = h["X/indices"][ip[0]:ip[-1]]
        m = sp.csr_matrix((data, ind, ip - ip[0]), shape=(ROWS, len(genes)), dtype=np.float32)
        mats.append(m)
        hvs.append(h["obsm/X_hvg"][s:s + ROWS].astype(np.float32))
        print(f, "cells", n, "row sums", np.round(np.asarray(m.sum(1)).ravel()[:4], 1), flush=True)
X = sp.vstack(mats).tocsc()
H = np.vstack(hvs)
L = X.copy()
L.data = np.log1p(L.data)
ln = np.sqrt(np.asarray(L.multiply(L).sum(0)).ravel()) + 1e-9
hn = np.linalg.norm(H, axis=0) + 1e-9
sim = np.asarray((L.T @ H)).T / hn[:, None] / ln[None, :]  # 2000 x genes
idx = sim.argmax(1)
score = sim[np.arange(len(idx)), idx]
strong = score > 0.9999
print("cells", H.shape[0], "strong", int(strong.sum()), "of", len(idx), "unique", len(set(idx[strong].tolist())),
      "strong increasing", bool(np.all(np.diff(idx[strong]) > 0)), "zero columns in H", int((hn < 1e-6).sum()))
# HVG order follows the gene order (scanpy keeps it), so a weak column lies between its strong neighbours.
fixed = idx.copy()
amb = []
for j in np.where(~strong)[0]:
    lo = max([idx[k] for k in range(j) if strong[k]], default=-1)
    hi = min([idx[k] for k in range(j + 1, len(idx)) if strong[k]], default=len(genes))
    gap = np.arange(lo + 1, hi)
    if len(gap):
        fixed[j] = gap[np.argmax(sim[j, gap])]
    amb.append((int(j), int(len(gap)), float(np.round(sim[j, fixed[j]], 4))))
print("weak columns (col, genes in gap, cos):", amb[:40])
H0 = (hn < 1e-6)
print("max abs diff on strong:", float(np.abs(np.asarray(L[:, idx[strong]].todense()) - H[:, strong]).max()))
print("HVG_JSON", json.dumps({"genes": genes[fixed].tolist(), "strong": strong.tolist(),
                              "gap": [a[1] for a in amb], "weak_cols": [a[0] for a in amb]}))
