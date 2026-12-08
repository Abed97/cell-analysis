"""Optional AI add-ons, installed only when she picks them.

Each add-on is its own Python environment (made with uv, which ships inside the app) in the support
folder, so the app stays small and a broken add-on can never break the app. The app talks to an
add-on through a worker script (pipfucci/addon_workers/) run with that environment's Python: one JSON
request per line on stdin, JSON progress and answers per line on stdout. Models are downloaded on
first use into the add-on folder; removing the add-on frees all of it.
"""
from __future__ import annotations

import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .updater import support_dir

WORKERS = Path(__file__).parent / "addon_workers"
PYTHON = "3.12"

ADDONS: dict[str, dict] = {
    "vision": {
        "title": "Image AI: Cellpose-SAM and Trackastra",
        "what": "Cellpose-SAM outlines nuclei and whole cells; Trackastra follows cells and finds divisions.",
        "packages": ["torch>=2.5", "cellpose>=4.2,<5", "trackastra>=0.5,<0.7", "truststore", "certifi"],
        "worker": "vision_worker.py",
        "download": "about 2.5 GB",
        "disk_gb": 4.0,
    },
    "cellgemma": {
        "title": "CellGemma: predicted drug responses",
        "what": "Google DeepMind's model of how a cell's genes respond to a drug (8-bit, run by llama.cpp).",
        "packages": ["numpy", "safetensors", "truststore", "certifi"],
        "worker": "cellgemma_worker.py",
        "download": "about 10 GB",
        "disk_gb": 11.0,
        "ram_gb": 16,
    },
    "state": {
        "title": "Arc State: predicted drug responses from single-cell data",
        "what": "Arc Institute's virtual cell model (SE-600M + ST-SE-Tahoe); needs single-cell RNA-seq of her "
                "untreated cells.",
        "packages": ["arc-state>=0.11,<0.12", "truststore", "certifi"],
        "worker": "state_worker.py",
        "download": "about 4.4 GB",
        "disk_gb": 7.0,
        "ram_gb": 8,
    },
}


class AddonError(RuntimeError):
    pass


def _cancelled():
    from .experiment import Cancelled

    raise Cancelled()


def root() -> Path:
    d = support_dir() / "addons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def env_dir(addon: str) -> Path:
    return root() / addon


def env_python(addon: str) -> Path:
    d = env_dir(addon) / "env"
    return d / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def models_dir() -> Path:
    d = root() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ram_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except (ValueError, OSError, AttributeError):
        return 0.0


def supported(addon: str | None = None) -> tuple[bool, str]:
    """Add-ons need an Apple Silicon Mac (or, for testing, Linux). Intel Macs have no current PyTorch."""
    if sys.platform == "darwin" and platform.machine() != "arm64":
        return False, "AI add-ons need a Mac with Apple silicon (M1 or later); this Mac has an Intel processor."
    if uv_path() is None:
        return False, "This copy of the app has no installer for add-ons; update the app first."
    need = ADDONS.get(addon or "", {}).get("ram_gb")
    if need and 0 < ram_gb() < need - 1:
        return False, (f"{ADDONS[addon]['title']} needs a Mac with at least {need} GB of memory; this one has "
                       f"{ram_gb():.0f} GB. Install it on the Mac mini and run predictions there.")
    return True, ""


def uv_path() -> Path | None:
    cands = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cands += [Path(base) / "bin" / "uv", Path(base).parent / "Resources" / "bin" / "uv"]
    if os.environ.get("PIPFUCCI_UV"):
        cands.insert(0, Path(os.environ["PIPFUCCI_UV"]))
    w = shutil.which("uv")
    if w:
        cands.append(Path(w))
    for c in cands:
        if c.exists() and os.access(c, os.X_OK):
            return c
    return None


def _uv_env() -> dict:
    r = root()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "CONDA", "UV_"))}
    env.update({
        "UV_CACHE_DIR": str(r / ".cache"),
        "UV_PYTHON_INSTALL_DIR": str(r / ".python"),
        "UV_PYTHON_PREFERENCE": "only-managed",  # never use (or disturb) a Python she may have
        "UV_NO_CONFIG": "1",
        "UV_SYSTEM_CERTS": "1",  # the Mac's certificates, so a university network's proxy is trusted
        "UV_NATIVE_TLS": "1",  # (the older name of the same setting)
        "UV_NO_PROGRESS": "1",
    })
    return env


def worker_env(addon: str) -> dict:
    m = models_dir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "CONDA"))}
    env.update({
        "CELLPOSE_LOCAL_MODELS_PATH": str(m / "cellpose"),
        "HF_HOME": str(m / "huggingface"),
        "PYTORCH_ENABLE_MPS_FALLBACK": "1",  # an operation the Mac GPU lacks runs on the CPU instead
        "TOKENIZERS_PARALLELISM": "false",
        "PIPFUCCI_MODELS": str(m),
    })
    return env


def installed_info(addon: str) -> dict | None:
    p = env_dir(addon) / "installed.json"
    if not p.exists() or not env_python(addon).exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def _size_gb(path: Path) -> float:
    total = 0
    for dp, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return round(total / 1e9, 2)


def status() -> dict:
    ok, why = supported()
    out = {"supported": ok, "why": why, "addons": {}}
    for k, a in ADDONS.items():
        if not (WORKERS / a["worker"]).exists():
            continue  # not in this version of the app yet
        info = installed_info(k)
        ok_k, why_k = supported(k)
        out["addons"][k] = {"title": a["title"], "what": a["what"], "download": a["download"],
                            "installed": info is not None, "info": info, "ram_gb": a.get("ram_gb"),
                            "can": ok_k, "why": why_k}
    return out


def _run_uv(args: list, report, cancel, stage: str, lo: float, hi: float, n_expected: int = 0):
    """Run uv, turning its 'Downloading x' / 'Downloaded x' lines into progress between lo and hi."""
    uv = uv_path()
    if uv is None:
        raise AddonError("The add-on installer (uv) is missing from this copy of the app.")
    p = subprocess.Popen([str(uv), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         env=_uv_env(), bufsize=1)
    lines, done, total = [], 0, max(1, n_expected)
    q: queue.Queue = queue.Queue()

    def pump():
        for line in p.stdout:
            q.put(line)
        q.put(None)

    threading.Thread(target=pump, daemon=True).start()
    while True:
        if cancel is not None and cancel.is_set():
            p.kill()
            _cancelled()
        try:
            line = q.get(timeout=0.5)
        except queue.Empty:
            continue
        if line is None:
            break
        lines.append(line.rstrip())
        m = re.search(r"Resolved (\d+) packages", line)
        if m:
            total = max(total, int(m.group(1)))
        if re.match(r"\s*(Downloaded|Prepared|Installed)\b", line) or "Downloaded " in line:
            done += 1
        what = re.search(r"Downloading (\S+)(?: \(([\d.]+\s*\w+)\))?", line)
        msg = f"{stage}: {what.group(1)}{' (' + what.group(2) + ')' if what and what.group(2) else ''}" if what else stage
        report(stage=msg, fraction=lo + (hi - lo) * min(1.0, done / total))
    rc = p.wait()
    try:
        with open(root() / "install.log", "a") as fh:
            fh.write(f"\n$ uv {' '.join(args)}\n" + "\n".join(lines) + "\n")
    except OSError:
        pass
    if rc != 0:
        tail = "\n".join(lines[-8:])
        raise AddonError(f"Installing failed ({stage}). The last lines were:\n{tail}")


def install(addon: str, report=None, cancel=None) -> dict:
    """Make the add-on's Python environment, install its packages and download its models."""
    report = report or (lambda **kw: None)
    if addon not in ADDONS:
        raise AddonError(f"Unknown add-on {addon}")
    ok, why = supported(addon)
    if not ok:
        raise AddonError(why)
    a = ADDONS[addon]
    free = shutil.disk_usage(root()).free / 1e9
    if free < a["disk_gb"] + 1:
        raise AddonError(f"{a['title']} needs about {a['disk_gb']:.0f} GB of free disk space; "
                         f"this Mac has {free:.1f} GB free.")
    d = env_dir(addon)
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    report(stage="Getting Python for the add-on", fraction=0.02)
    _run_uv(["python", "install", PYTHON], report, cancel, "Getting Python", 0.02, 0.1)
    _run_uv(["venv", "--python", PYTHON, str(d / "env")], report, cancel, "Making the add-on's environment", 0.1, 0.12)
    _run_uv(["pip", "install", "--python", str(env_python(addon)), *a["packages"]], report, cancel,
            "Downloading packages", 0.12, 0.7, n_expected=40)
    report(stage="Downloading the AI model (first time only)", fraction=0.72)
    w = Worker(addon)
    try:
        res = w.call({"cmd": "warmup"}, report=lambda f, msg=None: report(stage=msg or "Downloading the AI model",
                                                                          fraction=0.72 + 0.27 * f),
                     cancel=cancel)
    finally:
        w.close()
    info = {"addon": addon, "installed": time.strftime("%Y-%m-%d %H:%M"), "packages": res.get("versions", {}),
            "device": res.get("device"), "app_python": platform.python_version()}
    if res.get("bench_s_512") is not None:  # seconds for one 512 x 512 image, measured on this Mac
        info["bench_s_512"] = res["bench_s_512"]
    (d / "installed.json").write_text(json.dumps(info, indent=1))
    report(stage="Ready", fraction=1.0)
    return info


def remove(addon: str) -> None:
    d = env_dir(addon)
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)


def require(addon: str) -> None:
    if installed_info(addon) is None:
        raise AddonError(f"{ADDONS[addon]['title']} is not installed on this Mac. Install it under Settings "
                         f"(AI add-ons), or choose Built-in.")


class Worker:
    """One running add-on worker. call() sends a request and waits for the answer, passing progress
    lines on; the worker keeps its model loaded between calls."""

    def __init__(self, addon: str):
        py = env_python(addon)
        if not py.exists():
            require(addon)
        script = WORKERS / ADDONS[addon]["worker"]
        self.log = open(env_dir(addon) / "worker.log", "a")
        self.log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} start\n")
        self.log.flush()
        self.p = subprocess.Popen([str(py), "-u", "-E", "-s", str(script)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log, text=True, bufsize=1,
                                  env=worker_env(addon), cwd=str(env_dir(addon)))
        self.q: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self.addon = addon

    def _pump(self):
        for line in self.p.stdout:
            self.q.put(line)
        self.q.put(None)

    def call(self, req: dict, report=None, cancel=None, timeout: float | None = None) -> dict:
        if self.p.poll() is not None:
            raise AddonError(self._died())
        try:
            self.p.stdin.write(json.dumps(req) + "\n")
            self.p.stdin.flush()
        except (BrokenPipeError, OSError):
            raise AddonError(self._died()) from None
        t0 = time.time()
        while True:
            if cancel is not None and cancel.is_set():
                self.close(kill=True)
                _cancelled()
            if timeout and time.time() - t0 > timeout:
                self.close(kill=True)
                raise AddonError(f"The {self.addon} add-on did not answer within {timeout:.0f} s.")
            try:
                line = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            if line is None:
                raise AddonError(self._died())
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "progress" in msg:
                if report:
                    report(float(msg["progress"]), msg.get("msg"))
                continue
            if "error" in msg:
                raise AddonError(f"{ADDONS[self.addon]['title']}: {msg['error']}")
            return msg

    def _died(self) -> str:
        self.p.poll()
        try:
            self.log.flush()
            tail = (env_dir(self.addon) / "worker.log").read_text().splitlines()[-6:]
        except Exception:
            tail = []
        return (f"The {ADDONS[self.addon]['title']} add-on stopped unexpectedly (exit {self.p.returncode}). "
                + (" | ".join(tail) if tail else ""))

    def close(self, kill: bool = False):
        try:
            if not kill and self.p.poll() is None:
                self.p.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                self.p.stdin.flush()
                self.p.wait(timeout=10)
        except Exception:
            pass
        if self.p.poll() is None:
            self.p.kill()
        try:
            self.log.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close(kill=exc[0] is not None)
        return False
