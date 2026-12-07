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

# None of the Tirosh cell-cycle genes is among the 2,000. Can the 2,000 still read the cell cycle? Score S and
# G2/M on all genes, then learn a linear map from the 2,000 to each score within cell lines (line identity
# removed), and test it on cell lines it did not see.
S = ("MCM5 PCNA TYMS FEN1 MCM2 MCM4 RRM1 UNG GINS2 MCM6 CDCA7 DTL PRIM1 UHRF1 HELLS RFC2 RPA2 NASP RAD51AP1 GMNN "
     "WDR76 SLBP CCNE2 UBR7 POLD3 MSH2 ATAD2 RAD51 RRM2 CDC45 CDC6 EXO1 TIPIN DSCC1 BLM CASP8AP2 USP1 CLSPN POLA1 "
     "CHAF1B BRIP1 E2F8").split()
G2M = ("HMGB2 CDK1 NUSAP1 UBE2C BIRC5 TPX2 TOP2A NDC80 CKS2 NUF2 CKS1B MKI67 TMPO CENPF TACC3 FAM64A SMC4 CCNB2 "
       "CKAP2L CKAP2 AURKB BUB1 KIF11 ANP32E TUBB4B GTSE1 KIF20B HJURP CDCA3 HN1 CDC20 TTK CDC25C KIF2C RANGAP1 "
       "NCAPD2 DLGAP5 CDCA2 CDCA8 ECT2 KIF23 HMMR AURKA PSRC1 ANLN LBR CKAP5 CENPE CTCF NEK2 G2E3 GAS2L3 CBX5 "
       "CENPA").split()
first = {}
for i, g in enumerate(genes):
    first.setdefault(g, i)
grp = np.repeat(np.arange(len(FILES)), ROWS)


def centre(a):
    a = a.astype(np.float64).copy()
    for k in range(len(FILES)):
        a[grp == k] -= a[grp == k].mean(0)
    return a


def program(gs):
    cols = [first[g] for g in gs if g in first]
    return centre(np.asarray(L[:, cols].todense())).mean(1), len(cols)


Hc = centre(H)
out = {}
for key, gs in (("s", S), ("g2m", G2M)):
    y, ng = program(gs)
    best = None
    for alpha in (1e1, 1e2, 1e3, 1e4, 1e5):
        pred = np.zeros_like(y)
        for k in range(5):
            test = (grp % 5) == k
            A = Hc[~test]
            w = np.linalg.solve(A.T @ A + alpha * np.eye(A.shape[1]), A.T @ y[~test])
            pred[test] = Hc[test] @ w
        r2 = 1 - ((y - pred) ** 2).sum() / (y ** 2).sum()
        print(f"{key}: genes {ng}, alpha {alpha:g}, R2 on unseen cell lines {r2:.3f}", flush=True)
        if best is None or r2 > best[0]:
            best = (r2, alpha)
    w = np.linalg.solve(Hc.T @ Hc + best[1] * np.eye(Hc.shape[1]), Hc.T @ y)
    top = np.argsort(-np.abs(w))[:15]
    print(key, "top genes", [(names[j], round(float(w[j]), 4)) for j in top])
    out[key] = {"r2": round(float(best[0]), 3), "alpha": best[1], "w": [round(float(x), 6) for x in w]}
print("HVG_JSON", json.dumps({"target_sum": 4000, "genes": names, "index": [int(i) if ok else None for i, ok in zip(idx, strong)],
                              "readout": out}))
