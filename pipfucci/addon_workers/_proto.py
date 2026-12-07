"""Line protocol shared by the add-on workers (runs inside an add-on's own Python, not the app's).

Requests come one JSON object per line on stdin; answers go one per line on the real stdout:
{"progress": 0.4, "msg": "..."} while working, then {"ok": true, ...} or {"error": "..."}.
Anything libraries print goes to stderr (the add-on's log file), so it cannot garble the answers.
"""
import json
import os
import sys
import traceback

_OUT = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)
sys.stdout = sys.stderr

try:  # the Mac's own certificates (a university network may inspect HTTPS)
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass


def send(**kw):
    _OUT.write(json.dumps(kw) + "\n")
    _OUT.flush()


def progress(fraction, msg=None):
    send(progress=round(float(fraction), 4), msg=msg)


def serve(handlers: dict):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            send(error="bad request")
            continue
        cmd = req.get("cmd")
        if cmd == "quit":
            send(ok=True)
            return
        fn = handlers.get(cmd)
        if fn is None:
            send(error=f"unknown command {cmd}")
            continue
        try:
            res = fn(req) or {}
            send(ok=True, **res)
        except Exception as e:  # noqa: BLE001 - reported to the app, which shows it
            traceback.print_exc()
            send(error=f"{type(e).__name__}: {e}")


def device():
    import torch

    if torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def versions(*names):
    from importlib.metadata import PackageNotFoundError, version

    out = {}
    for n in names:
        try:
            out[n] = version(n)
        except PackageNotFoundError:
            pass
    return out
