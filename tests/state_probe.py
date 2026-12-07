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
FILES = [f"c{i}.h5ad" for i in range(50)]
ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 600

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
order = np.argsort(-sim, axis=1)[:, :3]
idx = order[:, 0].copy()
score = sim[np.arange(len(idx)), idx]
strong = score > 0.9999
# identical columns (ties): give each HVG column its own gene, keeping the gene order
for j in range(1, len(idx)):
    if strong[j] and strong[j - 1] and idx[j] == idx[j - 1]:
        alt = [g for g in order[j] if g != idx[j - 1] and sim[j, g] > 0.9999]
        if alt:
            idx[j] = alt[0]
bad = [(int(j), int(idx[j - 1]), int(idx[j])) for j in range(1, len(idx)) if strong[j] and strong[j - 1] and idx[j] <= idx[j - 1]]
print("cells", H.shape[0], "strong", int(strong.sum()), "unique", len(set(idx[strong].tolist())), "out of order", bad[:20],
      "zero columns in H", int((hn < 1e-6).sum()))
print("max abs diff on strong:", float(np.abs(np.asarray(L[:, idx[strong]].todense()) - H[:, strong]).max()))
names = [str(genes[i]) if ok else None for i, ok in zip(idx, strong)]
print("HVG_JSON", json.dumps({"target_sum": 4000, "genes": names, "index": [int(i) if ok else None for i, ok in zip(idx, strong)]}))
