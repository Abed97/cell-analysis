"""CI probe: does Arc's ST-SE-Tahoe (State on SE-600M embeddings) predict all genes, so cell-cycle genes can be read?"""
import json
import pickle
import sys
import tempfile
import urllib.request

import torch

for repo in ("arcinstitute/ST-SE-Tahoe", "arcinstitute/SE-600M"):
    tree = json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=1"))
    for f in tree:
        if f.get("size", 0) < 5e8 or f["path"].endswith(("ckpt", "safetensors", ".pt", ".torch", ".pkl")):
            if "eval" not in f["path"] and not f["path"].endswith(".csv"):
                print(repo, f["path"], f.get("size"))
    sys.stdout.flush()
base = "https://huggingface.co/arcinstitute/ST-SE-Tahoe/resolve/main/"
runs = sorted({f["path"].rsplit("/", 1)[0] for f in json.load(urllib.request.urlopen(
    "https://huggingface.co/api/models/arcinstitute/ST-SE-Tahoe/tree/main?recursive=1")) if f["path"].endswith("var_dims.pkl")})
print("runs", runs)
d = tempfile.mkdtemp()
for run in runs[:2]:
    for f in ("var_dims.pkl", "config.yaml", "data_module.torch"):
        try:
            urllib.request.urlretrieve(base + f"{run}/{f}", f"{d}/{f}")
        except Exception as e:  # noqa: BLE001
            print(run, f, "missing", e)
    vd = pickle.load(open(f"{d}/var_dims.pkl", "rb"))
    print(run, "var_dims", {k: (len(v) if hasattr(v, "__len__") and not isinstance(v, str) else v) for k, v in vd.items()})
    print(run, "data_module", torch.load(f"{d}/data_module.torch", map_location="cpu", weights_only=False))
    print(run, "config", open(f"{d}/config.yaml").read()[:3000])
