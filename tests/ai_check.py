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
    # small: GitHub's Macs have no usable GPU, so Cellpose-SAM runs on the CPU here (her Macs use the GPU)
    src = make_demo(work / "src", wells={"B2": "slow"}, n_frames=10, shape=(256, 320), seed=7)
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
    if log.exists():
        lines = log.read_text().splitlines()
        say("worker log:", "\n".join([x for x in lines if x.startswith("segment")][:6] + lines[-8:]))
    assert rows["cellpose nuclei"]["seg_recall"] > 0.8, "Cellpose-SAM found too few nuclei"
    assert rows["cellpose cells"]["phase_cells"], "Cellpose-SAM found no cells in phase contrast"
    assert rows["trackastra"]["link_acc"] > 0.9
    say("AI CHECK OK")


def drugs():
    """Download the measured drug data the way the app does and rank drugs for A549 (ACH-000681)."""
    from pipfucci import drugs as D

    t = time.time()
    D.fetch_measured(lambda **kw: None)
    say(f"downloaded in {time.time() - t:.0f} s:", {n: (D.data_dir() / n).stat().st_size for _, n, _ in D.FILES.values()})
    for k, (_, name, _) in D.FILES.items():
        with open(D.data_dir() / name) as fh:
            head = fh.readline()[:300].strip()
            row = fh.readline()[:300].strip()
        say(f"{k}: {head}\n     {row}")
    m = D.models()
    say("cell lines:", len(m), "with PRISM data:", int(m["prism"].sum()))
    say(m[m["name"].str.contains("A549|HeLa|MCF7|U2OS|RPE", case=False)].head(12).to_string())
    info = D.drug_info()
    say("drugs:", len(info), "with a known arrest phase:", info["phase"].value_counts(dropna=True).to_dict())
    for goal in D.GOALS:
        r = D.rank("ACH-000681", goal, limit=6)
        say(f"\nA549 · {r['goal_text']} ({r['n']} drugs):")
        for x in r["rows"]:
            say(f"   {x['name'][:28]:28s} {x['left_pct']:6.1f}% left  z={x['z']}  {x['phase'] or '-':5s} {x['moa'][:40]}")
    t = time.time()
    e = D.expression_row("ACH-000681", report=None)
    top = sorted(e, key=e.get, reverse=True)[:12]
    say(f"\nexpression of A549: {len(e)} genes in {time.time() - t:.0f} s; top: {top}")
    assert len(e) > 15000 and m["prism"].sum() > 400
    say("DRUG DATA OK")


def hfprobe():
    """Print what the CellGemma integration needs to match exactly: the model card's usage code and the
    decoder files (sizes, config, the start of mean_delta_global.json)."""
    import urllib.request

    def get(u, n=None):
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mitosight-ci"}), timeout=60) as r:
            return r.read(n) if n else r.read()

    base = "https://huggingface.co/google/cellgemma-e4b"
    readme = get(base + "/raw/main/README.md").decode()
    a = readme.find("Getting Started")
    say("README (usage section):\n" + readme[a:a + 16000])
    for path in ("", "decoders", "decoders/tahoe"):
        tree = json.loads(get(f"https://huggingface.co/api/models/google/cellgemma-e4b/tree/main/{path}"))
        say(f"tree {path or '/'}:", [(t["path"], t.get("size")) for t in tree])
    say("tahoe config:", get(base + "/raw/main/decoders/tahoe/config.json")[:3000].decode(errors="replace"))
    md = get(base + "/resolve/main/decoders/tahoe/mean_delta_global.json", 1500)
    say("mean_delta_global head:", md.decode(errors="replace"))
    say("generation_config:", get(base + "/raw/main/generation_config.json").decode())
    say("tokenizer_config:", get(base + "/raw/main/tokenizer_config.json").decode())
    try:  # Arc State's Tahoe model: the run folder (vocabulary, gene order, config)
        run = "zeroshot/state_generalization_zeroshot_X_hvg"
        tree = json.loads(get(f"https://huggingface.co/api/models/arcinstitute/ST-HVG-Tahoe/tree/main/{run}?recursive=true"))
        say("ST-HVG-Tahoe run:", [(t["path"].replace(run + "/", ""), t.get("size")) for t in tree][:60])
        cfg = get(f"https://huggingface.co/arcinstitute/ST-HVG-Tahoe/raw/main/{run}/config.yaml").decode()
        say("--- config.yaml:\n" + cfg[:7000])
    except Exception as e:  # noqa: BLE001
        say("state run probe failed:", e)
    try:  # Arc State's Tahoe model: what inference needs
        for repo in ("arcinstitute/ST-HVG-Tahoe",):
            tree = json.loads(get(f"https://huggingface.co/api/models/{repo}/tree/main"))
            say(f"{repo}:", [(t["path"], t.get("size")) for t in tree])
            for f in ("README.md", "config.yaml"):
                if any(t["path"] == f for t in tree):
                    say(f"--- {repo}/{f}:\n" + get(f"https://huggingface.co/{repo}/raw/main/{f}").decode()[:6000])
    except Exception as e:  # noqa: BLE001
        say("state probe failed:", e)
    for rel in json.loads(get("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=6")):
        say("llama.cpp release:", rel["tag_name"], rel.get("published_at"), rel.get("prerelease"),
            [a["name"] for a in rel["assets"]][:40])
    for q in ("pratikgx/cellgemma-e4b-MLX-4bit", "tenzro/cellgemma-e4b-gguf"):
        try:
            tree = json.loads(get(f"https://huggingface.co/api/models/{q}/tree/main"))
            say(f"{q}:", [(t["path"], t.get("size")) for t in tree])
            card = get(f"https://huggingface.co/{q}/raw/main/README.md").decode()
            say(card[:2500])
        except Exception as e:  # noqa: BLE001
            say(q, "unavailable:", e)


def cellgemma():
    """Install CellGemma, then predict three drugs with known effects on A549: palbociclib (CDK4/6,
    stops cells in G1), paclitaxel (tubulin, stops them in mitosis), hydroxyurea (stalls S phase)."""
    from pipfucci import addons
    from pipfucci import cellgemma as CG
    from pipfucci import drugs as D

    t = time.time()
    last = {"s": None}

    def rep(**kw):
        st = kw.get("stage")
        if st != last["s"] and not (st or "").startswith("Downloading CellGemma (8.6"):
            last["s"] = st
            say(f"  [{time.time() - t:6.0f}s] {st} {round(100 * (kw.get('fraction') or 0))}%")

    say("RAM", round(addons.ram_gb(), 1), "GB; installing CellGemma ...")
    info = addons.install("cellgemma", rep)
    say("installed:", json.dumps(info), f"in {time.time() - t:.0f} s")
    D.fetch_measured()
    info_d = D.drug_info()
    picks = []
    for name in ("palbociclib", "paclitaxel", "hydroxyurea"):
        r = info_d[info_d["name"].str.lower() == name].iloc[0]
        picks.append({"name": r["name"], "smiles": r["smiles"], "moa": r["moa"], "target": r["target"],
                      "phase": r["phase"], "why": r["why"], "left_pct": None, "lfc": None, "z": None,
                      "dose_um": 2.5, "clinical": r["clinical"]})
    res = {"model": "ACH-000681", "line": "A549", "goal": "stop", "goal_text": "x", "n": 3, "rows": picks}
    t = time.time()
    out = CG.predict_job(res, "ACH-000681", "stop", int(os.environ.get("CG_DRUGS", "3")), rep, None)
    done = [r for r in out["rows"] if r.get("pred")]
    for r in done:
        p = r["pred"]
        say(f"{r['name']:12s} {p['call']:50s} G1/S {p['g1s']:+.3f} G2/M {p['g2m']:+.3f} tokens {p['tokens']} "
            f"in {p['seconds']} s; CDKN1A {p['extra'].get('CDKN1A')}; up {p['up'][:8]}; down {p['down'][:8]}")
    say(f"{len(done)} drugs in {time.time() - t:.0f} s")
    log = addons.models_dir() / "cellgemma" / "llama-server.log"
    say("llama-server log tail:", "\n".join(log.read_text().splitlines()[-12:]) if log.exists() else "-")
    wlog = addons.env_dir("cellgemma") / "worker.log"
    if wlog.exists():
        say("worker:", "\n".join(x for x in wlog.read_text().splitlines() if x.startswith("CellGemma")))
    assert done and all(r["pred"]["tokens"] > 20 for r in done), "CellGemma produced (almost) nothing"
    say("CELLGEMMA OK")


STATE_CELLS = r"""
import sys, json, numpy as np, fsspec, h5py, anndata as ad, scipy.sparse as sp
url, out, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
with fsspec.open(url, "rb", block_size=8 << 20, cache_type="readahead") as fh, h5py.File(fh, "r") as h:
    def col(name):
        g = h["obs"][name]
        if isinstance(g, h5py.Group):
            cats = [c.decode() if isinstance(c, bytes) else str(c) for c in g["categories"][:]]
            return np.array(cats, dtype=object)[g["codes"][:]]
        return np.array([c.decode() if isinstance(c, bytes) else str(c) for c in g[:]], dtype=object)
    print("obs columns", list(h["obs"].keys()))
    pert = col("drugname_drugconc")
    line = col("cell_name")[0]
    rows = np.where(pert == "[('DMSO_TF', 0.0, 'uM')]")[0]
    rows = np.sort(np.random.default_rng(0).choice(rows, n, replace=False))
    genes = [g.decode() if isinstance(g, bytes) else str(g) for g in h["var/gene_name"][:]]
    ip = h["X/indptr"]
    data, ind, ptr = [], [], [0]
    for r in rows:
        a, b = ip[r], ip[r + 1]
        data.append(h["X/data"][a:b]); ind.append(h["X/indices"][a:b]); ptr.append(ptr[-1] + b - a)
X = sp.csr_matrix((np.concatenate(data), np.concatenate(ind), np.array(ptr)), shape=(n, len(genes)))
a = ad.AnnData(X)
a.var_names = genes
a.var_names_make_unique()
a.write_h5ad(out)
print(json.dumps({"line": str(line), "dmso_cells": int(len(rows))}))
"""


def state():
    """Install Arc State and predict known drugs on real untreated (DMSO) Tahoe cells: a CDK4/6 inhibitor should
    lower the S and G2/M genes, an antimitotic should raise G2/M relative to S."""
    import subprocess
    import urllib.request

    from pipfucci import addons
    from pipfucci.addons import Worker
    from pipfucci.cellgemma import EXTRA, G2M_GENES, S_GENES, score

    t = time.time()
    last = {"s": None}

    def rep(**kw):
        st = kw.get("stage")
        if st != last["s"] and not (st or "").startswith("Downloading Arc State"):
            last["s"] = st
            say(f"  [{time.time() - t:6.0f}s] {st} {round(100 * (kw.get('fraction') or 0))}%")

    for repo in ("SE-600M", "ST-SE-Tahoe"):
        say(repo, "revision", json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/arcinstitute/{repo}"))["sha"])
    info = addons.install("state", rep)
    say("installed:", json.dumps(info), f"in {time.time() - t:.0f} s; size", addons._size_gb(addons.root()), "GB")
    n = int(os.environ.get("STATE_CELLS", "48"))
    for k in (int(x) for x in os.environ.get("STATE_FILES", "1").split(",")):
        h5 = Path(tempfile.mkdtemp()) / "cells.h5ad"
        url = f"https://huggingface.co/datasets/arcinstitute/State-Tahoe-Filtered/resolve/main/c{k}.h5ad"
        r = subprocess.run([str(addons.env_python("state")), "-c", STATE_CELLS, url, str(h5), str(n)],
                           capture_output=True, text=True)
        say(r.stdout.strip(), r.stderr[-1500:] if r.returncode else "")
        with Worker("state") as w:
            known = {d.lower(): d for d in w.call({"cmd": "perts"})["drugs"]}
            want = [known[d] for d in ("palbociclib", "abemaciclib", "ribociclib", "docetaxel", "vincristine", "paclitaxel",
                                       "dmso_tf", "metformin") if d in known]
            say("drugs:", want, "of", len(known))
            t = time.time()
            out = w.call({"cmd": "predict", "h5ad": str(h5), "drugs": want, "dose_um": 2.5, "max_cells": n,
                          "report_genes": S_GENES + G2M_GENES + EXTRA},
                         report=lambda f, msg=None: rep(stage=msg, fraction=f))
        say(f"predicted in {time.time() - t:.0f} s on {out['cells']} cells; genes found {out['genes_found']}")
        for d, o in out["results"].items():
            p = score(o["lfc"])
            say(f"  {d:14s} dose {o['dose_um']:6} {p['call']:50s} G1/S {p['g1s']:+.3f} G2/M {p['g2m']:+.3f}; "
                f"up {o['up'][:5]} down {o['down'][:5]}")
        assert out["results"]
    log = addons.env_dir("state") / "worker.log"
    if log.exists():
        say("worker log:", "\n".join([x for x in log.read_text().splitlines() if "embedded" in x][-3:]))
    say("STATE OK")


if __name__ == "__main__":
    {"vision": vision, "drugs": drugs, "hfprobe": hfprobe, "cellgemma": cellgemma, "state": state}[sys.argv[1]]()
