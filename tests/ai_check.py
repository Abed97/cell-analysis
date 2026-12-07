"""Run the real AI add-ons on a Mac (CI: .github/workflows/ai-addons.yml) and compare with built-in.

python tests/ai_check.py vision   install the Image AI add-on with uv, then analyse a demo plate four
                                  ways and print accuracy against its ground truth and the time taken
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))


def say(*a):
    print(*a, flush=True)


def vision():
    from gt_eval import evaluate

    from pipfucci import addons
    from pipfucci.demo import make_demo
    from pipfucci.experiment import Experiment

    t = time.time()
    last = {"s": None}

    def rep(**kw):
        if kw.get("stage") != last["s"]:
            last["s"] = kw.get("stage")
            say(f"  [{time.time() - t:6.0f}s] {kw.get('stage')} {round(100 * (kw.get('fraction') or 0))}%")

    say("Installing the Image AI add-on with uv ...")
    info = addons.install("vision", rep)
    say("installed:", json.dumps(info), f"in {time.time() - t:.0f} s;",
        "size", addons._size_gb(addons.root()), "GB")
    work = Path(tempfile.mkdtemp())
    src = make_demo(work / "src", wells={"B2": "slow", "C2": "fast"}, n_frames=24, seed=7)
    rows = {}
    for name, cfg in [("built-in", {}), ("cellpose nuclei", {"method": "cellpose"}),
                      ("cellpose cells", {"cells_method": "cellpose"}), ("trackastra", {"track_method": "trackastra"}),
                      ("all AI", {"method": "cellpose", "cells_method": "cellpose", "track_method": "trackastra"})]:
        dst = work / name.replace(" ", "_")
        shutil.copytree(src, dst)
        e = Experiment(dst)
        e.update_settings(cfg)
        t0 = time.time()
        e.run(workers=2, progress=lambda **kw: None)
        m = evaluate(e, dst / "_ground_truth" / "cells.csv")
        mv = next(iter(e.meta["movies"].values()))
        rows[name] = {"s": round(time.time() - t0, 1), **{k: m[k] for k in ("seg_recall", "seg_precision",
                      "phase_smoothed_acc", "link_acc", "division_recall", "track_completeness")},
                      "phase_cells": (mv.get("phase_cells") or [None])[0], "no_colour": (mv.get("phase_nocolour") or [None])[0],
                      "confluence": round(mv["confluence"][0], 3)}
        say(f"{name:16s}", json.dumps(rows[name]))
    log = addons.env_dir("vision") / "worker.log"
    say("worker log tail:", "\n".join(log.read_text().splitlines()[-15:]) if log.exists() else "-")
    assert rows["cellpose nuclei"]["seg_recall"] > 0.8, "Cellpose-SAM found too few nuclei"
    assert rows["cellpose cells"]["phase_cells"], "Cellpose-SAM found no cells in phase contrast"
    assert rows["trackastra"]["link_acc"] > 0.9
    say("AI CHECK OK")


if __name__ == "__main__":
    {"vision": vision}[sys.argv[1]]()
