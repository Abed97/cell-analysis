"""Image AI worker: Cellpose-SAM segmentation and Trackastra tracking (runs in the vision add-on).

Commands:
  warmup                       download and load both models, say which device they run on
  segment  input, output, diameter, kind   one 2-D image (.npy) -> int32 labels (.npy)
  track    imgs, masks, out, mode           movie (.npy, T x H x W) -> links as JSON
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from _proto import device, progress, serve, versions  # noqa: E402

CP = None
TRK = None
MODELS = os.environ.get("PIPFUCCI_MODELS", os.path.expanduser("~/.pip-fucci-models"))


def _cellpose():
    global CP
    if CP is None:
        from cellpose import models

        dev = device()
        import torch

        # 16-bit weights are Cellpose's default for NVIDIA cards; on a Mac (CPU, or the GPU of an M1) they are
        # emulated and many times slower, so 32-bit there.
        CP = models.CellposeModel(gpu=dev != "cpu", device=torch.device(dev), use_bfloat16=dev == "cuda")
    return CP


def _trackastra():
    global TRK
    if TRK is None:
        from pathlib import Path

        from trackastra.model import Trackastra

        TRK = Trackastra.from_pretrained("general_2d", device=device(),
                                         download_dir=Path(MODELS) / "trackastra")
    return TRK


def warmup(req):
    progress(0.05, "Downloading Cellpose-SAM (about 1.2 GB, once)")
    _cellpose()
    progress(0.8, "Downloading Trackastra (small)")
    _trackastra()
    # one tiny run, so a broken install shows now and not in the middle of her analysis
    img = np.zeros((96, 96), np.float32)
    img[30:50, 30:50] = 1.0
    _cellpose().eval(img, diameter=20)
    # how fast Cellpose-SAM is on this Mac: a 512 x 512 image of round cells (the second run, warm)
    import time

    progress(0.9, "Timing Cellpose-SAM on this Mac")
    yy, xx = np.mgrid[:512, :512]
    rng = np.random.default_rng(0)
    img = np.zeros((512, 512), np.float32)
    for y, x in rng.uniform(20, 492, (60, 2)):
        img += np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / 60.0)
    _cellpose().eval(img)
    t = time.time()
    _cellpose().eval(img)
    bench = round(time.time() - t, 2)
    progress(1.0, "Ready")
    return {"device": device(), "versions": versions("torch", "cellpose", "trackastra", "numpy"),
            "bench_s_512": bench}


def segment(req):
    import time

    t = time.time()
    img = np.load(req["input"])
    model = _cellpose()
    kw = {"flow_threshold": float(req.get("flow_threshold", 0.4)),
          "cellprob_threshold": float(req.get("cellprob_threshold", 0.0))}
    if req.get("diameter"):
        kw["diameter"] = float(req["diameter"])
    masks = model.eval(img.astype(np.float32), **kw)[0]
    masks = np.asarray(masks)
    np.save(req["output"], masks.astype(np.int32))
    print(f"segment {req.get('kind')} {img.shape} diameter {req.get('diameter')}: {int(masks.max())} objects in "
          f"{time.time() - t:.1f} s", file=sys.stderr, flush=True)
    return {"n": int(masks.max()), "s": round(time.time() - t, 2)}


def track(req):
    imgs = np.load(req["imgs"])
    masks = np.load(req["masks"])
    progress(0.05, "Trackastra: reading the movie")
    model = _trackastra()
    res = model.track(imgs, masks, mode=req.get("mode", "greedy"))
    graph = res[0] if isinstance(res, tuple) else res
    nodes = graph.nodes
    links = [[int(nodes[u]["time"]), int(nodes[u]["label"]), int(nodes[v]["time"]), int(nodes[v]["label"])]
             for u, v in graph.edges]
    import json

    with open(req["out"], "w") as fh:
        json.dump(links, fh)
    return {"links": len(links)}


if __name__ == "__main__":
    serve({"warmup": warmup, "segment": segment, "track": track})
