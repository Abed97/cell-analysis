"""Stand-in for the vision add-on worker in tests: same protocol, no models.
segment: Otsu threshold + connected components; track: nearest-neighbour links between frames."""
import json
import os
import sys

sys.path.insert(0, os.environ["PIPFUCCI_WORKERS"])

import numpy as np  # noqa: E402
from _proto import progress, serve  # noqa: E402


def warmup(req):
    progress(0.5, "Downloading nothing")
    return {"device": "cpu", "versions": {"fake": "1"}}


def segment(req):
    from scipy import ndimage as ndi
    from skimage.filters import threshold_otsu

    img = np.load(req["input"]).astype(float)
    m = img > threshold_otsu(img)
    lab, n = ndi.label(m)
    np.save(req["output"], lab.astype(np.int32))
    return {"n": int(n)}


def track(req):
    from scipy.spatial import cKDTree
    from skimage.measure import regionprops

    masks = np.load(req["masks"])
    pts = [[(r.label, r.centroid) for r in regionprops(m)] for m in masks]
    links = []
    for t in range(len(pts) - 1):
        a, b = pts[t], pts[t + 1]
        if not a or not b:
            continue
        tree = cKDTree([c for _, c in b])
        for la, ca in a:
            d, j = tree.query(ca)
            if d < 15:
                links.append([t, int(la), t + 1, int(b[j][0])])
        progress((t + 1) / len(pts))
    with open(req["out"], "w") as fh:
        json.dump(links, fh)
    return {"links": len(links)}


serve({"warmup": warmup, "segment": segment, "track": track})
