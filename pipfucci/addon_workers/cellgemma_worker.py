"""CellGemma worker (runs in the cellgemma add-on): how a cell line's genes respond to a drug.

Model: Google DeepMind's CellGemma E4B as an 8-bit GGUF (tenzro/cellgemma-e4b-gguf, 8.6 GB, checked by
its SHA-256), run by llama.cpp's own llama-server on the Mac's GPU. The prompt follows the model card
word for word. Google's Tahoe ExpressionDecoder (a tiny network, run here in numpy) turns the ranked
gene list into predicted expression changes, and the app reads the cell-cycle programs from them.

Commands:
  warmup                                   download llama.cpp, the model and the decoder; start it once
  predict  baseline {gene: value}, drug {name, smiles, conc_um}, max_tokens
"""
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from _proto import progress, serve, versions  # noqa: E402

ROOT = os.path.join(os.environ.get("PIPFUCCI_MODELS", os.path.expanduser("~/.pip-fucci-models")), "cellgemma")
# Pinned revisions: a file replaced on "main" must not break installs. The GGUF was rebuilt on 7 Dec 2026 with
# the 16 tensors that overflowed on GPUs stored as F32 (the earlier 8.6 GB build gave only control tokens there).
GGUF = ("https://huggingface.co/tenzro/cellgemma-e4b-gguf/resolve/24e51e50f268236b4afa671934a7c46d7f1f57a8/"
        "cellgemma-e4b-Q8_0.gguf",
        "cellgemma-e4b-Q8_0.gguf", 9_467_496_256, "3e3d26ca83b9b8000ece7a81ee922f1a943cf2f773762577ee4a0288f51cd38a")
HF = "https://huggingface.co/google/cellgemma-e4b/resolve/6212145e0131d3744171739ea5232afc6aaa7c76/"
CPU_ONLY = "use_cpu"  # written when the Mac's graphics chip cannot run the model, so it runs on the processor
DECODER = "tahoe"  # single-cell drug screens in cancer lines (Tahoe-100M), as the model card advises
LLAMA_TAG = os.environ.get("PIPFUCCI_LLAMA_TAG", "b13043")  # pinned llama.cpp build (checked in CI)
PREAMBLE = (
    "Examine how the single-cell sample, captured in 'Source:', responds "
    "transcriptionally to the perturbation under the stated experimental "
    "conditions. You are given the dataset-wide average prediction in 'Mean "
    "Global prediction:' and you need to predict the residual from that mean "
    "to the true final expression."
)
SERVER = {"p": None, "port": None}


def _get(url, dest, size=0, lo=0.0, hi=1.0, msg="Downloading", sha=None):
    """Download with resume and progress; check the SHA-256 when given."""
    if os.path.exists(dest) and (not size or os.path.getsize(dest) == size):
        return dest
    if os.path.exists(dest):
        os.remove(dest)  # an older or broken copy
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if size and have > size:
        os.remove(part)
        have = 0
    if not (size and have == size):  # (a finished download that was not checked yet needs no request)
        req = urllib.request.Request(url, headers={"User-Agent": "Mitosight",
                                                   **({"Range": f"bytes={have}-"} if have else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            if have and r.status != 206:  # the server ignored the range: start again
                have = 0
            total = size or (have + int(r.headers.get("Content-Length") or 0))
            with open(part, "ab" if have else "wb") as fh:
                got, t = have, 0.0
                while True:
                    chunk = r.read(4 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
                    got += len(chunk)
                    if total and time.time() - t > 1:
                        t = time.time()
                        progress(lo + (hi - lo) * got / total, f"{msg}: {got / 1e9:.2f} of {total / 1e9:.2f} GB")
    if size and os.path.getsize(part) != size:  # cut short: keep it, the next try carries on from here
        raise RuntimeError(f"The download of {os.path.basename(dest)} stopped early "
                           f"({os.path.getsize(part) / 1e9:.2f} of {size / 1e9:.2f} GB); try again to carry on.")
    if sha:
        progress(hi, f"{msg}: checking the file")
        h = hashlib.sha256()
        with open(part, "rb") as fh:
            for block in iter(lambda: fh.read(16 << 20), b""):
                h.update(block)
        if h.hexdigest() != sha:
            os.remove(part)
            raise RuntimeError(f"{os.path.basename(dest)} is not the expected file (checksum differs); try again.")
    os.replace(part, dest)
    return dest


def _llama_server():
    """llama.cpp's official prebuilt binary for this computer, downloaded once."""
    d = os.path.join(ROOT, "llama.cpp")
    for dp, _, files in os.walk(d):
        if "llama-server" in files:
            return os.path.join(dp, "llama-server")
    os.makedirs(d, exist_ok=True)
    api = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{LLAMA_TAG}"
    rel = json.loads(urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "Mitosight"}),
                                            timeout=60).read())
    want = "macos-arm64" if sys.platform == "darwin" else "ubuntu-x64" if platform.machine() in ("x86_64", "AMD64") else "ubuntu-arm64"
    asset = next((a for a in rel["assets"] if a["name"].startswith("llama-") and f"bin-{want}." in a["name"]
                  and a["name"].endswith((".zip", ".tar.gz"))), None)
    if asset is None:
        raise RuntimeError(f"llama.cpp {rel.get('tag_name')} has no build for {want}.")
    z = _get(asset["browser_download_url"], os.path.join(d, asset["name"]), asset["size"], 0.0, 0.05,
             "Downloading llama.cpp")
    out = os.path.join(d, rel["tag_name"])
    os.makedirs(out, exist_ok=True)
    if z.endswith(".tar.gz"):  # tar keeps the library symlinks the binaries need
        import tarfile

        with tarfile.open(z) as tf:
            tf.extractall(out, filter="data")
    elif shutil.which("unzip"):
        subprocess.run(["unzip", "-q", "-o", z, "-d", out], check=True)
    else:
        zipfile.ZipFile(z).extractall(out)
    os.remove(z)
    for dp, _, files in os.walk(out):
        for f in files:
            p = os.path.join(dp, f)
            if f.startswith("llama-") or f.endswith((".dylib", ".so")) or ".so." in f:
                os.chmod(p, 0o755)
    for dp, _, files in os.walk(out):
        if "llama-server" in files:
            with open(os.path.join(ROOT, "llama.cpp", "VERSION"), "w") as fh:
                fh.write(rel["tag_name"])
            return os.path.join(dp, "llama-server")
    raise RuntimeError("The llama.cpp download has no llama-server.")


def _files():
    os.makedirs(ROOT, exist_ok=True)
    srv = _llama_server()
    gguf = _get(GGUF[0], os.path.join(ROOT, GGUF[1]), GGUF[2], 0.05, 0.9, "Downloading CellGemma (9.5 GB, once)", GGUF[3])
    dec = os.path.join(ROOT, DECODER)
    os.makedirs(dec, exist_ok=True)
    for f in ("config.json", "model.safetensors", "mean_delta_global.json"):
        _get(HF + f"decoders/{DECODER}/{f}", os.path.join(dec, f), 0, 0.9, 0.92, "Downloading the decoder")
    genes = os.path.join(dec, "genes.json")
    if not os.path.exists(genes):  # the decoder's gene list, from the model card's control sample
        tmp = _get(HF + "controls_sample.json", os.path.join(ROOT, "controls_sample.json"), 0, 0.92, 0.98,
                   "Downloading the gene list")
        with open(tmp) as fh:
            ctl = json.load(fh)
        with open(genes, "w") as fh:
            json.dump([g.upper() for g in ctl[DECODER]["genes"]], fh)
        os.remove(tmp)
    return srv, gguf, dec


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _gpu():
    return sys.platform == "darwin" and not os.path.exists(os.path.join(ROOT, CPU_ONLY))


def _cpu_from_now_on(why):
    with open(os.path.join(ROOT, CPU_ONLY), "w") as fh:
        fh.write(why + "\n")
    print(f"CellGemma: using the processor from now on ({why})", file=sys.stderr, flush=True)


def _start():
    if SERVER["p"] is not None and SERVER["p"].poll() is None:
        return SERVER["port"]
    srv, gguf, _ = _files()
    port = _free_port()
    log = open(os.path.join(ROOT, "llama-server.log"), "a")
    gpu = _gpu()
    SERVER["p"] = subprocess.Popen([srv, "-m", gguf, "--jinja", "-c", "16384", "-np", "1", "--host", "127.0.0.1",
                                    "--port", str(port), *(["-ngl", "99"] if gpu else ["-ngl", "0"])],
                                   stdout=log, stderr=log)
    SERVER["port"] = port
    t0 = time.time()
    while time.time() - t0 < 600:
        if SERVER["p"].poll() is not None:
            if gpu:  # e.g. the graphics chip could not hold the model: the processor can
                _cpu_from_now_on("llama.cpp stopped while loading on the graphics chip")
                return _start()
            raise RuntimeError("llama.cpp stopped while loading CellGemma (see llama-server.log).")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
                if r.status == 200:
                    return port
        except Exception:  # noqa: BLE001 - still loading
            pass
        progress(0.99, "Loading CellGemma into memory")
        time.sleep(1)
    raise RuntimeError("CellGemma did not load within 10 minutes.")


def _stop():
    p = SERVER.get("p")
    if p is not None and p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=20)
        except Exception:  # noqa: BLE001
            p.kill()


class Decoder:
    """Google's ExpressionDecoder (model card), in numpy: BatchNorm and an MLP over
    [is_up, rank, n_up, n_down, task one-hot (8), control expression]."""

    def __init__(self, folder):
        from safetensors.numpy import load_file

        w = load_file(os.path.join(folder, "model.safetensors"))
        layers = []
        idx = sorted({int(k.split(".")[1]) for k in w if k.startswith("mlp.")})  # ReLUs have no weights
        for i in idx:
            p = {k.split(".", 2)[2]: v for k, v in w.items() if k.startswith(f"mlp.{i}.")}
            if "running_mean" in p:
                layers.append(("bn", p))
            elif "weight" in p:
                layers.append(("lin", p))
        if not layers:
            raise RuntimeError("Unexpected decoder file.")
        self.layers = layers
        with open(os.path.join(folder, "mean_delta_global.json")) as fh:
            self.mean_delta = {k.upper(): float(v) for k, v in json.load(fh).items()}
        with open(os.path.join(folder, "genes.json")) as fh:
            self.genes = json.load(fh)

    def mlp(self, x):
        lins = [n for n, (kind, _) in enumerate(self.layers) if kind == "lin"]
        for n, (kind, p) in enumerate(self.layers):
            if kind == "bn":
                x = (x - p["running_mean"]) / np.sqrt(p["running_var"] + 1e-5) * p["weight"] + p["bias"]
            else:
                x = x @ p["weight"].T + p["bias"]
                if n != lins[-1]:
                    x = np.maximum(x, 0)
        return x

    def __call__(self, feats, ctrl):
        eps = 1e-6
        ctrl = ctrl.reshape(-1, 1).astype(np.float64)
        x = self.mlp(np.concatenate([feats, ctrl], axis=1).astype(np.float64))
        ctrl_safe = ctrl - np.where(x >= 0, eps, -eps)
        exp_term = np.minimum(x / ctrl_safe, 88.0)
        neg = ctrl_safe * (np.exp(exp_term) - 1.0)
        return (np.where(x > 0, x, neg) + eps).ravel()


DEC = {}


def _decoder():
    if "d" not in DEC:
        _, _, folder = _files()
        DEC["d"] = Decoder(folder)
    return DEC["d"]


def top_genes(v, genes, k=1000):
    order = np.argsort(v)[::-1]
    return " ".join([genes[i] for i in order if v[i] > 0][:k])


def _says_something(port):
    """A short answer with real words: some GPU builds of a model give only control tokens."""
    body = {"messages": [{"role": "user", "content": "Name three genes."}], "max_tokens": 24, "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False}}
    with urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"}), timeout=600) as r:
        text = (json.loads(r.read())["choices"][0]["message"].get("content") or "").strip()
    print(f"CellGemma check answer: {text[:80]!r}", file=sys.stderr, flush=True)
    return sum(ch.isalpha() for ch in text) >= 3


def warmup(req):
    _files()
    progress(0.99, "Starting CellGemma once to check it works")
    port = _start()
    if not _says_something(port):
        if not _gpu():
            _stop()
            raise RuntimeError("CellGemma loaded but gave no usable answer (see llama-server.log).")
        _stop()
        _cpu_from_now_on("no usable answer on the graphics chip")
        if not _says_something(_start()):
            _stop()
            raise RuntimeError("CellGemma loaded but gave no usable answer (see llama-server.log).")
    _decoder()
    ver = open(os.path.join(ROOT, "llama.cpp", "VERSION")).read().strip()
    _stop()
    return {"device": "metal" if _gpu() else "cpu",
            "versions": {**versions("numpy", "safetensors"), "llama.cpp": ver, "model": GGUF[1]}}


def predict(req):
    dec = _decoder()
    genes = dec.genes
    base = {k.upper(): float(v) for k, v in req["baseline"].items()}
    ctrl = np.array([base.get(g, 0.0) for g in genes], dtype=np.float32)
    mean_vec = np.array([dec.mean_delta.get(g, 0.0) for g in genes], dtype=np.float32)
    baseline = np.maximum(0.0, ctrl + mean_vec)
    d = req["drug"]
    pert = f"Drug name: {d['name']}\nDrug SMILES: {d['smiles']}\nConcentration: {d.get('conc_um', 0.5):g} uM"
    prompt = (f"{PREAMBLE}\n\n{pert}\n\nSource: {top_genes(ctrl, genes)}\n\n"
              f"Mean Global prediction: {top_genes(baseline, genes)}\nTarget: ")
    port = _start()
    max_tokens = int(req.get("max_tokens", 8192))
    body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.7, "top_k": 64, "top_p": 0.95,
            "max_tokens": max_tokens, "stream": True, "chat_template_kwargs": {"enable_thinking": False}}
    if req.get("seed") is not None:
        body["seed"] = int(req["seed"])
    r = urllib.request.urlopen(urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}), timeout=3600)
    text, n, t0, last = [], 0, time.time(), 0.0
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            delta = json.loads(data)["choices"][0].get("delta", {}).get("content") or ""
        except (ValueError, KeyError, IndexError):
            continue
        text.append(delta)
        n += 1
        if time.time() - last > 1:
            last = time.time()
            progress(min(0.99, n / max_tokens), f"{d['name']}: {n} tokens")
    out = "".join(text).strip()
    idx = {g: i for i, g in enumerate(genes)}
    toks = out.split()
    up = [t[1:].upper() for t in toks if t.startswith("+")]
    down = [t[1:].upper() for t in toks if t.startswith("-")]
    up = list(dict.fromkeys(g for g in up if g in idx))
    down = list(dict.fromkeys(g for g in down if g in idx))
    resid = np.zeros_like(baseline)
    if up or down:
        task = [0.0] * 7 + [1.0]  # mean_global residual task
        feats, cv, ix = [], [], []
        for is_up, lst in ((1.0, up), (0.0, down)):
            for rank, g in enumerate(lst):
                feats.append([is_up, float(rank), float(len(up)), float(len(down))] + task)
                cv.append(baseline[idx[g]])
                ix.append(idx[g])
        resid[ix] = dec(np.array(feats), np.array(cv))
    lfc = baseline + resid - ctrl
    return {"up": up[:40], "down": down[:40], "n_up": len(up), "n_down": len(down), "tokens": n,
            "seconds": round(time.time() - t0, 1), "lfc": {g: round(float(lfc[idx[g]]), 4) for g in req.get("report_genes", []) if g in idx},
            "raw_head": out[:300]}


def quit_hook():
    _stop()


if __name__ == "__main__":
    try:
        serve({"warmup": warmup, "predict": predict})
    finally:
        _stop()
