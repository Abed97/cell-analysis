"""CI probe: can Arc's SE-600M decoder read cell-cycle genes from a cell's State embedding?

State-Tahoe-Filtered stores each cell's SE embedding (obsm X_state, 2,058 values) next to its measured
expression (X). Decode the Tirosh S and G2/M genes from X_state with SE-600M's own gene decoder and compare
with the measured programs, within each cell line. If they agree, State on embeddings (ST-SE-Tahoe) can be
read for the cell cycle. Run with the state add-on's Python.
"""
import os
import sys
import tempfile
import urllib.request

import fsspec
import h5py
import numpy as np
import scipy.sparse as sp
import torch
from omegaconf import OmegaConf

SE = "https://huggingface.co/arcinstitute/SE-600M/resolve/main/"
d = os.path.join(tempfile.gettempdir(), "se600m")
os.makedirs(d, exist_ok=True)
for f in ("config.yaml", "protein_embeddings.pt", "model.safetensors"):
    if not os.path.exists(os.path.join(d, f)):
        urllib.request.urlretrieve(SE + f, os.path.join(d, f))
cfg = OmegaConf.load(os.path.join(d, "config.yaml"))
print(OmegaConf.to_yaml(cfg)[:2500], flush=True)
pe = torch.load(os.path.join(d, "protein_embeddings.pt"), weights_only=False, map_location="cpu")
print("protein embeddings", type(pe), len(pe), flush=True)

from safetensors.torch import load_file  # noqa: E402
from state.emb.inference import Inference  # noqa: E402
from state.emb.nn.model import StateEmbeddingModel  # noqa: E402
from state.emb.utils import get_embedding_cfg  # noqa: E402

model = StateEmbeddingModel(token_dim=get_embedding_cfg(cfg).size, d_model=cfg.model.emsize, nhead=cfg.model.nhead,
                            d_hid=cfg.model.d_hid, nlayers=cfg.model.nlayers, output_dim=cfg.model.output_dim,
                            dropout=0.0, compiled=False, emb_size=get_embedding_cfg(cfg).size, cfg=cfg)
sd = load_file(os.path.join(d, "model.safetensors"))
res = model.load_state_dict(sd, strict=False)
print("missing", res.missing_keys[:10], len(res.missing_keys), "unexpected", res.unexpected_keys[:10], len(res.unexpected_keys))
model.eval()
model.pe_embedding = torch.nn.Embedding.from_pretrained(torch.vstack(list(pe.values())))
inf = Inference(cfg=cfg, protein_embeds=pe)
inf.model = model
print("z_dim_ds", model.z_dim_ds, "rda", cfg.model.get("rda"), flush=True)

S = ("MCM5 PCNA TYMS FEN1 MCM2 MCM4 RRM1 UNG GINS2 MCM6 CDCA7 DTL PRIM1 UHRF1 HELLS RFC2 RPA2 NASP RAD51AP1 GMNN "
     "WDR76 SLBP CCNE2 UBR7 POLD3 MSH2 ATAD2 RAD51 RRM2 CDC45 CDC6 EXO1 TIPIN DSCC1 BLM CASP8AP2 USP1 CLSPN POLA1 "
     "CHAF1B BRIP1 E2F8").split()
G2M = ("HMGB2 CDK1 NUSAP1 UBE2C BIRC5 TPX2 TOP2A NDC80 CKS2 NUF2 CKS1B MKI67 TMPO CENPF TACC3 FAM64A SMC4 CCNB2 "
       "CKAP2L CKAP2 AURKB BUB1 KIF11 ANP32E TUBB4B GTSE1 KIF20B HJURP CDCA3 HN1 CDC20 TTK CDC25C KIF2C RANGAP1 "
       "NCAPD2 DLGAP5 CDCA2 CDCA8 ECT2 KIF23 HMMR AURKA PSRC1 ANLN LBR CKAP5 CENPE CTCF NEK2 G2E3 GAS2L3 CBX5 "
       "CENPA").split()
genes_cc = [g for g in S + G2M if g in pe]
print("cell-cycle genes with protein embeddings", len(genes_cc), "of", len(S + G2M))
print("loss", cfg.loss.get("name"), "output_dim", cfg.model.output_dim, "emsize", cfg.model.emsize)


@torch.no_grad()
def decode(emb, genes, rd=4.0, bs=64):
    """SE-600M's gene decoder on embeddings laid out like obsm X_state: [cell (2048), dataset (10)]."""
    ge = model.gene_embedding_layer(torch.stack([pe[g] for g in genes]).float())
    out = []
    for i in range(0, len(emb), bs):
        e = torch.as_tensor(emb[i:i + bs], dtype=torch.float32)
        cell, ds = e[:, :-model.z_dim_ds], e[:, -model.z_dim_ds:]
        merged = StateEmbeddingModel.resize_batch(cell, ge, task_counts=torch.full((len(e),), rd), ds_emb=ds)
        out.append(model.binary_decoder(merged).squeeze(-1).numpy())
    return np.vstack(out)


BASE = "https://huggingface.co/datasets/arcinstitute/State-Tahoe-Filtered/resolve/main/"
ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 600
meas, dec, grp = [], [], []
import anndata as ad  # noqa: E402

for k, f in enumerate([f"c{i}.h5ad" for i in range(0, 50, 5)]):
    with fsspec.open(BASE + f, "rb", block_size=16 << 20, cache_type="readahead") as fh, h5py.File(fh, "r") as h:
        names = np.array([g.decode() if isinstance(g, bytes) else str(g) for g in h["var/gene_name"][:]])
        n = h["X"].attrs["shape"][0]
        s = n // 3
        ip = h["X/indptr"][s:s + ROWS + 1]
        X = sp.csr_matrix((h["X/data"][ip[0]:ip[-1]], h["X/indices"][ip[0]:ip[-1]], ip - ip[0]), shape=(ROWS, len(names)))
        emb = h["obsm/X_state"][s:s + ROWS].astype(np.float32)
    first = {}
    for i, g in enumerate(names):
        first.setdefault(g, i)
    cols = [first[g] for g in genes_cc]
    meas.append(np.log1p(np.asarray(X[:, cols].todense())))
    out = decode(emb, genes_cc)
    dec.append(out)
    grp += [k] * ROWS
    print(f, "decoded", out.shape, flush=True)
M, D, grp = np.vstack(meas), np.vstack(dec), np.array(grp)


def centre(a):
    a = a.astype(np.float64).copy()
    for k in np.unique(grp):
        a[grp == k] -= a[grp == k].mean(0)
    return a


Mc, Dc = centre(M), centre(D)
r_gene = [np.corrcoef(Mc[:, j], Dc[:, j])[0, 1] for j in range(len(genes_cc))]
print("per-gene r within lines: median", np.nanmedian(r_gene))
for name, gs in (("S", S), ("G2/M", G2M)):
    j = [i for i, g in enumerate(genes_cc) if g in gs]
    r = np.corrcoef(Mc[:, j].mean(1), Dc[:, j].mean(1))[0, 1]
    rl = np.corrcoef(M[:, j].mean(1), D[:, j].mean(1))[0, 1]
    print(f"{name} program: r within lines {r:.3f}; r including line differences {rl:.3f}")
