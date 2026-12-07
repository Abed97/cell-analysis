"""CI probe: where Arc State's 2,000 input genes (HVGs) are named. Run with the state add-on's Python."""
import json
import sys
import urllib.request

import fsspec
import h5py

print(urllib.request.urlopen("https://huggingface.co/arcinstitute/ST-HVG-Tahoe/resolve/main/zeroshot/generalization.toml").read().decode())
tree = json.load(urllib.request.urlopen("https://huggingface.co/api/datasets/arcinstitute/State-Tahoe-Filtered/tree/main?recursive=1"))
for f in tree:
    print("ds:", f.get("path"), f.get("size"))
h5s = [f["path"] for f in tree if f["path"].endswith((".h5", ".h5ad"))]
for path in h5s[:2]:
    url = f"https://huggingface.co/datasets/arcinstitute/State-Tahoe-Filtered/resolve/main/{path}"
    with fsspec.open(url, "rb", block_size=1 << 20) as fh, h5py.File(fh, "r") as h:
        print(path, "keys", list(h.keys()))
        for g in ("uns", "var", "obsm"):
            if g in h:
                print(" ", g, {k: (getattr(h[g][k], "shape", None) or list(h[g][k].keys())[:6]) for k in h[g].keys()})
        for k in ("uns/hvg_names", "var/highly_variable"):
            if k in h:
                v = h[k][:]
                print(" ", k, len(v), [x.decode() if isinstance(x, bytes) else x for x in v[:12]])
                if k == "uns/hvg_names":
                    print("HVG_JSON", json.dumps([x.decode() if isinstance(x, bytes) else str(x) for x in v]))
    sys.stdout.flush()
