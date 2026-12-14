"""Local HTTP server (127.0.0.1 only) that the app window talks to. Standard library only."""

from __future__ import annotations

import json
import math
import mimetypes
import os
import platform
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

from . import APP_NAME, DISPLAY_NAME, GITHUB_REPO, __version__
from . import analysis, render
from .settings import load_json, save_json

WEB_DIR = Path(__file__).parent / "web"


def app_data_dir() -> Path:
    if sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / APP_NAME
    elif os.name == "nt":
        d = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    else:
        d = Path.home() / ".pip-fucci"
    d.mkdir(parents=True, exist_ok=True)
    return d


def demo_dir() -> Path:
    docs = Path.home() / "Documents"
    base = docs if docs.is_dir() else Path.home()
    return base / "PIP-FUCCI demo data"


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if math.isfinite(f) else None
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, Path):
        return str(o)
    return o


class AppState:
    def __init__(self):
        self.exp = None
        self.window = None  # pywebview window, when running as an app
        self.job = None
        self.drug_res = None  # the last drug ranking (Drug ideas page), with any predictions made for it
        self.progress = {"running": False}
        self.cancel = threading.Event()
        self.lock = threading.RLock()
        self.update_info = None
        self.restart_requested = False
        self.healthy = False
        self.server = None
        self.is_child = False  # True when started by "Update now" (backend without a window)
        self.shell_pid = os.getpid()
        self.retired = False
        self.handing_over = False  # "Update now" is starting the newer copy
        self.remote_worker = None
        self.last_req = 0.0  # when the window last asked for something (the warm-up waits for a pause)
        self.warmer = None

    # ---------------- recent experiments
    def recent(self) -> list:
        items = load_json(app_data_dir() / "recent.json", []) or []
        return [r for r in items if Path(r.get("folder", "")).is_dir()][:8]

    def add_recent(self, exp) -> None:
        items = [r for r in self.recent() if r.get("folder") != str(exp.folder)]
        items.insert(0, {"folder": str(exp.folder), "name": exp.settings.experiment_name or exp.folder.name,
                         "opened": time.strftime("%Y-%m-%d %H:%M")})
        save_json(app_data_dir() / "recent.json", items[:8])

    # ---------------- background jobs
    def start_job(self, name: str, fn, label: str | None = None, where: str | None = None) -> None:
        with self.lock:
            if self.progress.get("running"):
                raise RuntimeError("Something is already running. Wait for it to finish or cancel it.")
            self.cancel.clear()
            exp = self.exp
            self.progress = {"running": True, "job": name, "stage": "Starting", "fraction": 0.0, "eta_s": None,
                             "started": time.time(), "where": where, "remote": bool(where),
                             "experiment": label or ((exp.settings.experiment_name or exp.folder.name) if exp else None)}

        def report(**kw):
            self.progress.update(kw)

        def target():
            from .macos import activity

            try:
                with activity("Analysing images"):  # full speed while the window is hidden
                    fn(report)
                self.progress.update({"running": False, "fraction": 1.0, "stage": "Done", "error": None,
                                      "finished": time.time()})
            except Exception as e:  # noqa: BLE001
                from .experiment import Cancelled

                if isinstance(e, Cancelled):
                    self.progress.update({"running": False, "stage": "Cancelled", "error": None, "cancelled": True})
                else:
                    traceback.print_exc()
                    # the other Mac did not start (or stopped answering): keep the diagnosis for the window
                    self.progress.update({"running": False, "stage": "Failed", "error": str(e),
                                          "stalled": getattr(e, "info", None)})

        self.job = threading.Thread(target=target, daemon=True)
        self.job.start()


STATE = AppState()


def _is_worker() -> bool:
    """This Mac analyses what the other Macs send (Settings) and the shared folder is here."""
    from . import remote

    try:
        pr = remote.prefs()
        return bool(pr["worker"] and remote.shared_dir(pr["shared"]) is not None)
    except Exception:  # noqa: BLE001
        return False


def _plan_info(exp) -> dict:
    from . import remote

    try:
        return remote.plan_info(exp)
    except Exception:  # noqa: BLE001
        return {"use": False}


def experiment_state(exp) -> dict:
    if exp is None:
        return None
    ok, msg = exp.channels_ok()
    s = exp.settings
    data_ver = ""
    if exp.has_results:
        from .cache import version

        try:
            data_ver = version(all_exps(exp))  # pages keep what they loaded while this stays the same
        except Exception:  # noqa: BLE001
            data_ver = str(time.time())
    return {
        "data_ver": data_ver,
        "summary": exp.summary(),
        "remote": _plan_info(exp),
        "settings": s.to_dict(),
        "derived": s.derived(),
        "has_results": exp.has_results,
        "stale": exp.stale,
        "track_outdated": exp.track_outdated(),
        "channels_ok": ok,
        "channels_msg": msg,
        "movies": [{"well": m["well"], "field": m["field"], "shape": m.get("shape")}
                   for m in exp.meta.get("movies", {}).values()] if exp.has_results else [],
        "hours": exp.frame_hours(),
        "n_tracks": int(len(exp.tracks)) if exp.has_results else 0,
        "n_cells": int(len(exp.cells)) if exp.has_results else 0,
        "results_dir": str(exp.results_dir),
        "run": exp.meta.get("run", {}).get("finished") if exp.has_results else None,
        "floor": exp.meta.get("floor"),
        "old_format": bool(exp.has_results and "interp" not in exp.cells.columns),
        "mask_stale": exp.mask_settings_changed(),
        "excluded_wells": sorted(exp.excluded_wells()),
        "linked": linked_info(exp),
        "saved_at": _saved_at(exp),
    }


def _saved_at(exp):
    try:
        return time.strftime("%H:%M", time.localtime((exp.results_dir / "experiment.json").stat().st_mtime))
    except OSError:
        return None


# ------------------------------------------------------------------ other experiments to compare with
_LINKED: dict = {}


def _stamp(folder: Path) -> tuple:
    rd = folder / "PIP-FUCCI results"
    out = []
    for n in ("experiment.json", "cells.pkl", "tracks.pkl", "track_flags.json"):
        try:
            out.append((rd / n).stat().st_mtime)
        except OSError:
            out.append(0)
    return tuple(out)


def load_linked(path: str):
    """An analysed experiment, read-only, cached until its files change."""
    from .experiment import Experiment

    p = Path(path)
    if not (p / "PIP-FUCCI results" / "cells.pkl").exists():
        return None
    st = _stamp(p)
    hit = _LINKED.get(str(p))
    if hit and hit[0] == st:
        return hit[1]
    try:
        e = Experiment(p)
    except Exception:
        return None
    if not e.has_results:
        return None
    _LINKED[str(p)] = (st, e)
    return e


def linked_info(exp) -> list:
    out = []
    for p in exp.settings.linked:
        e = load_linked(p)
        if e is None:
            out.append({"folder": p, "name": Path(p).name, "ok": False,
                        "msg": "Folder not analysed yet" if Path(p).is_dir() else "Folder not found (moved or renamed?)"})
            continue
        conds = [c["name"] for c in analysis._conditions(e)]
        out.append({"folder": p, "name": e.settings.experiment_name or e.folder.name, "ok": True,
                    "conditions": conds, "n_wells": len(e.index["wells"]), "interval_min": e.settings.interval_min})
    return out


def all_exps(exp) -> list:
    return [exp] + [e for e in (load_linked(p) for p in exp.settings.linked) if e is not None]


def link_experiment(path: str) -> dict:
    exp = need_exp()
    p = Path(path).expanduser().resolve()
    if p == exp.folder:
        raise ValueError("That is the experiment that is already open.")
    if not p.is_dir():
        raise ValueError(f"Folder not found: {p}")
    if load_linked(str(p)) is None:
        raise ValueError("That folder has not been analysed yet. Open it, run the analysis, then add it here.")
    if str(p) not in exp.settings.linked:
        exp.update_settings({"linked": exp.settings.linked + [str(p)]})
    return state()


def state() -> dict:
    from . import addons
    from .updater import UPDATER, mark_healthy

    if not STATE.healthy:  # the window loaded and asked for state: this version works
        STATE.healthy = True
        try:
            just = mark_healthy()
            if just:
                UPDATER._set(just_updated=just)
        except Exception:
            pass
    return {
        "app": APP_NAME, "display_name": DISPLAY_NAME, "version": __version__, "repo": GITHUB_REPO, "platform": sys.platform,
        "native_dialogs": STATE.window is not None or sys.platform == "darwin",
        "remote_worker": _is_worker(),
        "addons": addons.status(),
        "experiment": experiment_state(STATE.exp),
        "progress": STATE.progress,
        "recent": STATE.recent(),
        "demo_folder": str(demo_dir()),
    }


# ------------------------------------------------------------------ actions
def open_folder(path: str):
    from .experiment import Experiment

    p = Path(path).expanduser()
    if not p.is_dir():
        raise ValueError(f"Folder not found: {p}")
    exp = Experiment(p)
    STATE.exp = exp
    if not (exp.results_dir / "experiment.json").exists():
        exp.save()
    STATE.add_recent(exp)
    try:
        resume_remote(exp)
    except Exception:  # noqa: BLE001 - optional
        traceback.print_exc()
    # analysed before colonies existed: measure them from the saved masks (seconds, no re-run)
    if (exp.has_results and exp.stale is None and exp.meta.get("colony_sizes") != 1
            and (exp.results_dir / "masks").is_dir() and not STATE.progress.get("running")):
        try:
            run_remeasure()
        except Exception:  # noqa: BLE001 - optional
            pass
    return state()


def _core_info() -> dict:
    """Cores on this Mac, its memory and what Auto would use (for the open experiment's image size)."""
    from .experiment import WORKER_GB, worker_count

    try:
        per = STATE.exp.worker_gb() if STATE.exp is not None else WORKER_GB
    except Exception:
        per = WORKER_GB
    try:
        mem = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30)
    except Exception:
        mem = None
    return {"cpus": os.cpu_count() or 1, "auto_workers": worker_count(per_worker_gb=per), "mem_gb": mem}


def pick_file(title: str = "Choose a file", ext: str = "h5ad", types: tuple | None = None):
    """A native Open dialog for one file (the window's own, or AppleScript)."""
    w = STATE.window
    if w is not None:
        try:
            import webview

            kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
            res = w.create_file_dialog(kind, file_types=types or (f"{ext} files (*.{ext})",))
            if res:
                return res[0] if isinstance(res, (list, tuple)) else res
            return None
        except Exception:
            traceback.print_exc()
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["osascript", "-e", f'POSIX path of (choose file with prompt "{title}")'],
                                 capture_output=True, text=True, timeout=600)
            return out.stdout.strip() or None
        except Exception:
            return None
    return None


def pick_folder():
    w = STATE.window
    if w is not None:
        try:
            import webview

            kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
            if kind is None:
                kind = webview.FOLDER_DIALOG
            res = w.create_file_dialog(kind)
            if res:
                return res[0] if isinstance(res, (list, tuple)) else res
            return None
        except Exception:
            traceback.print_exc()
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose the Incucyte export folder")'],
                                 capture_output=True, text=True, timeout=600)
            p = out.stdout.strip()
            return p or None
        except Exception:
            return None
    return None


def reveal(path: str):
    p = Path(path)
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)] if p.is_file() else ["open", str(p)])
    elif os.name == "nt":
        os.startfile(str(p))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(p)])


def open_url(url: str):
    if not url.startswith("https://github.com/"):
        raise ValueError("Only GitHub links can be opened")
    import webbrowser

    webbrowser.open(url)


def check_update():
    if STATE.update_info is not None or not GITHUB_REPO:
        return STATE.update_info or {"available": False}
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": APP_NAME})
        from .net import urlopen

        with urlopen(req, timeout=6) as r:
            data = json.loads(r.read().decode())
        latest = str(data.get("tag_name", "")).lstrip("v")

        def vt(v):
            return tuple(int(x) for x in v.split(".") if x.isdigit())

        avail = bool(latest) and vt(latest) > vt(__version__)
        STATE.update_info = {"available": avail, "latest": latest, "url": data.get("html_url")}
    except Exception:
        STATE.update_info = {"available": False}
    return STATE.update_info


def update_now() -> dict:
    """Start the downloaded version as a backend, hand the window over to it, then retire."""
    from .updater import (EXE_REL, UPDATER, note_attempt, note_failed, spawn_backend, versions_dir)

    if STATE.progress.get("running"):
        raise ValueError("Wait for the analysis to finish, then update.")
    st = UPDATER.status
    ver = st.get("ready_version")
    if st.get("state") != "ready" or not ver:
        raise ValueError("No update is ready yet.")
    exe = versions_dir() / f"PIP-FUCCI-{ver}.app" / EXE_REL
    if not exe.is_file():
        raise ValueError("The downloaded update is missing. It will download again shortly.")
    ready = versions_dir() / f".ready-{os.getpid()}-{int(time.time() * 1000)}"
    cmd = [str(exe), "--serve", "--parent-pid", str(STATE.shell_pid), "--ready-file", str(ready)]
    if STATE.exp is not None:
        cmd += ["--folder", str(STATE.exp.folder)]
    note_attempt(ver)
    STATE.handing_over = True  # no new work for the other Macs from this copy
    try:
        port = spawn_backend(cmd, ready)
    except Exception:
        STATE.handing_over = False
        note_failed(ver)
        raise
    UPDATER.stop()

    def retire():
        STATE.retired = True
        if STATE.is_child:
            os._exit(0)
        if STATE.server is not None:
            STATE.server.shutdown()

    threading.Timer(15.0, retire).start()
    return {"url": f"http://127.0.0.1:{port}/", "version": ver}


FIG_DPI = 300  # the window draws figures at 300/96 of their size on screen, so they print at 300 dpi


def raster_files(png: bytes, base: Path, which: str = "png", dpi: int = FIG_DPI) -> list[Path]:
    """The figure as a picture: PNG, TIFF (LZW, RGB on white, what most journals ask for) or both,
    tagged with its dpi (300 unless asked) so it opens at its intended size."""
    import io as _io

    from PIL import Image

    im = Image.open(_io.BytesIO(png))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    out = []
    if which in ("png", "both"):
        p = base.with_name(base.name + ".png")
        im.save(p, format="PNG", dpi=(dpi, dpi), optimize=True)
        out.append(p)
    if which in ("tif", "both"):
        p = base.with_name(base.name + ".tif")
        im.save(p, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        out.append(p)
    return out


def save_figure(b: dict) -> dict:
    import base64
    import re

    exp = need_results()
    name = re.sub(r"[^A-Za-z0-9 _().+-]+", "_", str(b.get("name") or "figure")).strip() or "figure"
    out = exp.results_dir / "figures"
    stamp = " " + time.strftime("%Y-%m-%d %H%M%S")
    if b.get("folder"):  # "Export all": one dated folder, plain file names
        sub = re.sub(r"[^A-Za-z0-9 _().+-]+", "_", str(b["folder"])).strip() or "All graphs"
        out = out / sub
        stamp = ""
    out.mkdir(parents=True, exist_ok=True)
    written = []
    if b.get("svg"):
        p = out / f"{name}{stamp}.svg"
        p.write_text(b["svg"], encoding="utf-8")
        written.append(p)
    if b.get("png"):
        from .updater import load_prefs

        which = b.get("raster")
        if which not in ("png", "tif", "both"):
            which = load_prefs().get("fig_raster", "png")
        written += raster_files(base64.b64decode(b["png"].split(",", 1)[-1]), out / f"{name}{stamp}", which)
    if not written:
        raise ValueError("Nothing to save.")
    return {"path": str(written[-1]), "folder": str(out)}


BLOT_TYPES = ("Blot images (*.tif;*.tiff;*.png;*.jpg;*.jpeg)", "All files (*.*)")


def blot_post(ep: str, b: dict) -> dict:
    """The Western blots page: experiments of replicates (blots.py)."""
    import base64

    from . import blots

    name = b.get("name")
    if ep == "blot_list":
        return {"experiments": blots.list_experiments(), "root": str(blots.root())}
    if ep == "blot_new":
        return blots.analyze(blots.new_experiment(b.get("title") or ""))
    if ep == "blot_example":
        return blots.analyze(blots.example())
    if ep == "blot_load":
        return blots.analyze(blots.load_exp(name))
    if ep == "blot_save":
        e = b.get("exp") or {}
        if not (blots.folder(e.get("name", "")) / "experiment.json").exists():
            raise ValueError("That experiment is not there any more.")
        return blots.analyze(blots.save_exp(e))
    if ep == "blot_rename":
        e = blots.load_exp(name)
        new = str(b.get("title") or "").strip()
        if not new or new == e["name"]:
            return blots.analyze(e)
        if blots.folder(new).exists() and blots.folder(new) != blots.folder(e["name"]):
            raise ValueError(f"There is already an experiment called “{new}”.")
        if blots.folder(new) != blots.folder(e["name"]):
            blots.folder(e["name"]).rename(blots.folder(new))
        e["name"] = new
        return blots.analyze(blots.save_exp(e))
    if ep == "blot_add_image":
        e = blots.load_exp(name)
        kind = b.get("kind")
        path = b.get("path") or pick_file("Choose the chemiluminescence image" if kind == "chemi"
                                          else "Choose the colorimetric image (with the ladder)", types=BLOT_TYPES)
        if not path:
            return {"cancelled": True}
        return blots.analyze(blots.add_image(e, int(b.get("rep") or 0), str(b.get("pid")), kind, path))
    if ep == "blot_remove_image":
        e = blots.load_exp(name)
        return blots.analyze(blots.remove_image(e, int(b.get("rep") or 0), str(b.get("pid")), b.get("kind")))
    if ep == "blot_export":
        an = blots.analyze(blots.load_exp(name))
        if not an["summary"] and not any(r["results"] for r in an["replicates"]):
            raise ValueError("Nothing measured yet: add images and draw boxes around the bands first.")
        return {"path": str(blots.export_csv(an))}
    if ep == "blot_save_figure":
        e = blots.load_exp(name)
        out = blots.folder(e["name"]) / "Figures"
        out.mkdir(parents=True, exist_ok=True)
        fn = blots._slug(str(b.get("fig") or "figure"))
        written = []
        if b.get("svg"):
            p = out / f"{fn}.svg"
            p.write_text(b["svg"], encoding="utf-8")
            written.append(p)
        if b.get("png"):
            which = b.get("raster") if b.get("raster") in ("png", "tif", "both") else "png"
            dpi = 600 if int(b.get("dpi") or 300) == 600 else 300
            written += raster_files(base64.b64decode(b["png"].split(",", 1)[-1]), out / fn, which, dpi)
        if not written:
            raise ValueError("Nothing to save.")
        return {"path": str(written[-1]), "folder": str(out)}
    raise ValueError("unknown endpoint")


def blot_get(ep: str, q: dict) -> bytes:
    """Pictures for the Western blots page: an image of a replicate's protein, or a strip for the figure."""
    from . import blots

    e = blots.load_exp(q.get("name", ""))
    ent = (e["data"].get(str(int(q.get("rep") or 0))) or {}).get(q.get("pid", ""))
    if not ent:
        raise ValueError("No image there.")
    rot = float(q.get("rot", ent["rotation"]))
    chemi = blots.image_path(e, ent["chemi"]["file"]) if ent.get("chemi") else None
    if ep == "blot_image":
        if q.get("kind") == "color":
            if not ent.get("color"):
                raise ValueError("No colorimetric image.")
            color = blots.image_path(e, ent["color"]["file"])
            if chemi:
                _, info = blots.load(chemi)
            else:
                from PIL import Image

                with Image.open(color) as im:
                    info = {"width": im.width, "height": im.height}
            f = blots.preview_factor(info["width"], info["height"])
            return blots.preview_color(color, rot, (math.ceil(info["width"] / f), math.ceil(info["height"] / f)))
        if not chemi:
            raise ValueError("No chemiluminescence image.")
        return blots.preview_chemi(chemi, rot, ent["invert"])
    if ep == "blot_crop":
        if not chemi:
            raise ValueError("No chemiluminescence image.")
        box = [float(q[k]) for k in ("x0", "y0", "x1", "y1")]
        levels = [float(q[k]) for k in ("lx0", "ly0", "lx1", "ly1")] if "lx0" in q else None
        return blots.crop_png(chemi, rot, ent["invert"], box, float(q.get("s") or 1), levels=levels)
    raise ValueError("unknown picture")


def need_exp():
    if STATE.exp is None:
        raise ValueError("Open an experiment folder first.")
    return STATE.exp


def export_image(b: dict) -> dict:
    """Annotated images of the viewer's field for a paper or a talk (see annotate.py)."""
    from . import annotate

    exp = need_results()
    well, field = str(b["well"]), int(b["field"])
    if f"{well}_{field}" not in exp.meta.get("movies", {}):
        raise ValueError("No such field.")
    hours = exp.frame_hours()
    if b.get("hours"):
        frames = []
        for h in b["hours"]:
            f = int(np.argmin(np.abs(np.asarray(hours) - float(h))))
            if f not in frames:
                frames.append(f)
    else:
        frames = [int(f) for f in b.get("frames") or [] if 0 <= int(f) < len(hours)]
    allowed = {"phase", "red", "green", "bgsub", "masks", "confluence"}
    layers = {x for x in b.get("layers") or [] if x in allowed}
    crop = float(b["crop_um"]) if b.get("crop_um") and b.get("sel") else None
    if crop is not None and not 5 <= crop <= 5000:
        raise ValueError("The square should be between 5 and 5000 µm.")
    return annotate.export(exp, well, field, frames, layers, fmt=str(b.get("fmt", "png")), scale=int(b.get("scale", 2)),
                           numbers=bool(b.get("numbers")), select_track=b.get("sel") or None, crop_um=crop,
                           strip=bool(b.get("strip")), label=str(b.get("label", "field")), time=bool(b.get("time", True)),
                           bar=bool(b.get("bar", True)), legend=bool(b.get("legend")), text=str(b.get("text", "medium")),
                           outline=int(b.get("outline") or 2))


def export_montage(b: dict) -> dict:
    """One cell's image montage (the track card) for a paper or a talk (see annotate.track_montage)."""
    from . import annotate

    exp = need_results()
    rows = [r for r in (b.get("rows") or []) if r in annotate.MONT_ROWS]
    return annotate.track_montage(exp, str(b["key"]), n=int(b.get("n", 8)), rows=rows, fmt=str(b.get("fmt", "png")),
                                  scale=int(b.get("scale", 4)), calls=bool(b.get("calls", True)),
                                  times=bool(b.get("times", True)), title=bool(b.get("title", True)),
                                  bar=bool(b.get("bar", True)), text=str(b.get("text", "medium")))


def hand_remove(b: dict) -> dict:
    """Take one object out of the counts by hand: a nucleus in this image ("object"), its whole
    track ("track"), or a confluence area ("patch", in this image or with every=True in all)."""
    exp = need_results()
    what = b.get("what")
    if what not in ("object", "track", "patch"):
        raise ValueError("Unknown kind of object.")
    well, field, frame = str(b["well"]), int(b["field"]), int(b["frame"])
    x, y = float(b["x"]), float(b["y"])
    movie = f"{well}_{field}"
    if movie not in exp.meta.get("movies", {}):
        raise ValueError("No such field.")
    if what == "patch":
        if STATE.progress.get("running"):
            raise ValueError("Wait until the current analysis has finished.")
        from .pipeline import MovieMasks

        m = MovieMasks(exp.results_dir / "masks" / movie).cells(frame)
        if m is None:
            raise ValueError("No confluence mask for this image.")
        xi, yi = int(x / 2), int(y / 2)
        win = m[max(0, yi - 4):yi + 5, max(0, xi - 4):xi + 5]
        if not win.any():
            raise ValueError("There is no confluence area here. Click inside a blue area.")
        entry = {"movie": movie, "frame": -1 if b.get("every") else frame, "x": x, "y": y, "what": "patch"}
    else:
        lbl = exp.nearest_cell(well, field, frame, x, y)
        if lbl is None:
            raise ValueError("There is no nucleus here.")
        c = exp.cells.loc[lbl]
        entry = {"movie": movie, "frame": frame, "x": float(c["x"]), "y": float(c["y"]), "what": what}
    with exp.lock:
        exp.settings.update({"removed": exp.settings.removed + [entry]})
        exp.save()
    if what == "patch":
        exp.measure_frames(movie, None if entry["frame"] < 0 else [frame])
    return {"ok": True, "removed": len(exp.settings.removed)}


def debris_remove(b: dict) -> dict:
    """Remove suggested debris: whole tracks, each matched by its first image (as a hand removal)."""
    exp = need_results()
    keys = [str(k) for k in (b.get("tracks") or [])][:5000]
    c = exp.cells
    real = c[c["track"].isin(keys)]
    if "interp" in real:
        real = real[~real["interp"].values.astype(bool)]
    first = real.sort_values("frame").groupby("track").head(1)
    new = [{"movie": f"{r.well}_{int(r.field)}", "frame": int(r.frame), "x": float(r.x), "y": float(r.y), "what": "track"}
           for r in first.itertuples()]
    if not new:
        raise ValueError("Nothing to remove.")
    with exp.lock:
        exp.settings.update({"removed": exp.settings.removed + new})
        exp.save()
    return {"ok": True, "removed": len(new)}


def debris_keep(b: dict) -> dict:
    """"Not debris": the model learns that this track is a cell, and stops suggesting it."""
    exp = need_results()
    c = exp.cells
    real = c[c["track"] == str(b["key"])]
    if "interp" in real:
        real = real[~real["interp"].values.astype(bool)]
    if not len(real):
        raise ValueError("No such cell.")
    r = real.sort_values("frame").iloc[0]
    with exp.lock:
        exp.settings.update({"kept": exp.settings.kept + [{"movie": f"{r['well']}_{int(r['field'])}", "frame": int(r["frame"]),
                                                           "x": float(r["x"]), "y": float(r["y"]), "what": "object"}]})
        exp.save()
    return {"ok": True}


def run_focus_check() -> dict:
    """Score every image's sharpness (experiments analysed before the scores were kept)."""
    from . import focus

    exp = need_results()
    STATE.start_job("focus", lambda report: focus.measure(exp, progress=report, cancel=STATE.cancel),
                    label=exp.settings.experiment_name or exp.folder.name)
    return {"ok": True}


def hand_unremove(b: dict) -> dict:
    """Count objects again: one removal (index), or every removal in a field (movie)."""
    exp = need_results()
    rem = list(exp.settings.removed)
    if "index" in b:
        i = int(b["index"])
        if not 0 <= i < len(rem):
            raise ValueError("Already put back.")
        gone = [rem.pop(i)]
    else:
        movie = str(b.get("movie", ""))
        gone = [r for r in rem if r["movie"] == movie]
        rem = [r for r in rem if r["movie"] != movie]
    with exp.lock:
        exp.settings.update({"removed": rem})
        exp.save()
    for movie in {r["movie"] for r in gone if r["what"] == "patch"}:
        frames = {r["frame"] for r in gone if r["what"] == "patch" and r["movie"] == movie}
        exp.measure_frames(movie, None if -1 in frames else sorted(frames))
    return {"ok": True, "removed": len(rem)}


def need_results():
    exp = need_exp()
    if not exp.has_results:
        raise ValueError("Run the analysis first.")
    return exp


def _remote_or_here(name: str, exp, local, here: bool = False) -> dict:
    """Run a heavy job here, or on the other Mac through the shared folder (Settings); here=True runs
    it on this Mac whatever Settings say (after the other Mac did not start it)."""
    from . import remote

    if here:
        STATE.start_job(name, local)
        return {"ok": True}
    try:
        p = remote.plan(exp)
    except Exception:  # noqa: BLE001 - a broken shared folder never blocks working here
        traceback.print_exc()
        p = None
    if p is None:
        STATE.start_job(name, local)
        return {"ok": True}
    ok, msg = exp.channels_ok()
    if not ok:
        raise ValueError(msg)
    rid = remote.submit(exp, name, p["shared"])
    STATE.start_job(name, lambda report: follow_remote(exp.folder, p["shared"], rid, report), where=p["target"])
    return {"ok": True, "remote": p["target"]}


SUPPORT_EMAIL = ""  # where "Email to Abed" sends the diagnostics (empty: she fills in the address)


def _diag_context():
    from . import remote

    shared = remote.shared_dir()
    rid = created = None
    exp = STATE.exp
    if exp is not None and shared is not None:
        rel = remote.rel_of(exp.folder, shared)
        q = remote.queue_dir(shared)
        newest = None
        for p in sorted(q.glob("*.request.json"), reverse=True) if q.is_dir() else []:
            r = remote.read_json(p)
            if isinstance(r, dict) and r.get("rel") == rel and remote.mine(r):
                newest = r
                break
        if newest:
            rid, created = newest["id"], float(newest.get("created", 0)) or None
    return shared, rid, created


def diagnostics() -> dict:
    """Why the Macs are not working together: a sentence, what to do, and the full report."""
    from . import remote

    shared, rid, created = _diag_context()
    info = remote.diagnose(shared, rid, created)
    return {**info, "loop": dict(remote.LOOP), "text": remote.report_text(shared, rid, created, app_data_dir() / "pip-fucci.log")}


def send_diagnostics(b: dict) -> dict:
    """Save the report on the Desktop and open an email to Abed with it (or copy it: the window does that)."""
    import urllib.parse

    d = diagnostics()
    desk = Path.home() / "Desktop"
    folder = desk if desk.is_dir() else app_data_dir()
    path = folder / f"Mitosight diagnostics {time.strftime('%Y-%m-%d %H%M%S')}.txt"
    path.write_text(d["text"], encoding="utf-8")
    if b.get("how") == "email":
        body = (d["text"][:5000] + f"\n\n(The full report is on the Desktop: {path.name}. Please attach it.)")
        url = "mailto:" + urllib.parse.quote(SUPPORT_EMAIL) + "?" + urllib.parse.urlencode(
            {"subject": f"Mitosight diagnostics ({d['who']})", "body": body}, quote_via=urllib.parse.quote)
        if sys.platform == "darwin":
            subprocess.Popen(["open", url])
    return {"saved": str(path), "text": d["text"]}


def follow_remote(folder, shared, rid: str, report) -> None:
    """Wait for the other Mac, then load the results it made (they arrive through the sync)."""
    from . import remote
    from .experiment import Experiment

    remote.wait(folder, shared, rid, report, STATE.cancel)
    report(stage="Loading the results", fraction=1.0)
    fresh = Experiment(folder)
    if STATE.exp is not None and Path(STATE.exp.folder) == Path(fresh.folder):
        STATE.exp = fresh
    remote.mark_loaded(shared, rid)


def resume_remote(exp) -> None:
    """Opening an experiment that the other Mac is (or was) analysing: keep following it."""
    from . import remote

    if STATE.progress.get("running"):
        return
    shared = remote.shared_dir()
    r = remote.pending(shared, remote.rel_of(exp.folder, shared))
    if r is None:
        return
    st = remote.read_json(remote.queue_dir(shared) / f"{r['id']}.status.json") or {}
    STATE.start_job(r.get("job", "analysis"), lambda report: follow_remote(exp.folder, shared, r["id"], report),
                    where=st.get("host") or "the other Mac")


def start_remote_worker() -> None:
    """On every Mac: listens for analyses sent from her other Macs, when Settings say so."""
    from . import remote
    from .experiment import Experiment

    if STATE.remote_worker is not None:
        return

    def busy():
        return bool(STATE.progress.get("running")) or STATE.retired or STATE.handing_over

    def done(folder):
        if STATE.exp is not None and Path(STATE.exp.folder) == Path(folder).resolve():
            STATE.exp = Experiment(folder)

    def doing():
        p = STATE.progress
        if not p.get("running"):
            return None
        what = {"analysis": "an analysis", "remask": "new confluence masks", "remeasure": "measuring",
                "retrack": "tracking", "remote": "an analysis from another Mac", "addon": "installing an add-on"}.get(p.get("job"), "an analysis")
        if p.get("remote") and p.get("job") != "remote":
            return f"waiting for {p.get('where') or 'another Mac'}"
        return f"{what} of {p.get('experiment')}" if p.get("experiment") else what

    STATE.remote_worker = remote.WorkerLoop(busy, lambda n, fn, label: STATE.start_job(n, fn, label=label),
                                            STATE.cancel, done, alive=lambda: not STATE.retired, doing=doing)
    STATE.remote_worker.start()


def remote_state() -> dict:
    from . import remote

    pr = remote.prefs()
    shared = remote.shared_dir(pr["shared"])
    w = STATE.remote_worker
    hw = remote.hardware()
    return {"me": hw["name"], "me_id": hw["id"], "me_computer": hw["computer"], "version": __version__,
            "shared": pr["shared"], "shared_ok": shared is not None,
            "shared_name": shared.name if shared else None, "run_on": pr["run_on"], "worker": pr["worker"],
            "workers": remote.workers(shared), "plan": remote.plan_info(STATE.exp),
            "working_on": getattr(w, "current", None), "root": str(shared) if shared else None,
            "loop": {**remote.LOOP, "beat_ago": remote.ago(time.time() - remote.LOOP["last_beat"]) if remote.LOOP["last_beat"] else None}}


def remote_prefs(b: dict) -> dict:
    from . import remote
    from .updater import save_prefs

    patch = {}
    if "shared_folder" in b:
        v = str(b["shared_folder"] or "")
        if v and not Path(v).expanduser().is_dir():
            raise ValueError(f"Folder not found: {v}")
        patch["shared_folder"] = v
    if "run_on" in b:
        patch["run_on"] = "remote" if b["run_on"] == "remote" else "here"
    if "worker" in b:
        patch["worker"] = bool(b["worker"])
    save_prefs(patch)
    pr = remote.prefs()
    shared = remote.shared_dir(pr["shared"])
    if pr["worker"] and shared is not None:
        try:
            remote.heartbeat(shared, None, os.cpu_count())
        except OSError:
            pass
    return remote_state()


def add_login_item() -> dict:
    """Open Mitosight when this Mac starts (Login Items), for a Mac that works for the others."""
    import os as _os

    stub = _os.environ.get("PIPFUCCI_STUB")
    exe = Path(stub) if stub else Path(sys.executable)
    app = next((p for p in [exe, *exe.parents] if p.suffix == ".app"), None)
    if sys.platform != "darwin" or app is None or not getattr(sys, "frozen", False):
        raise ValueError("Only the Mac app can open itself at login.")
    script = ('tell application "System Events" to if not (exists login item "%s") then '
              'make login item at end with properties {path:"%s", hidden:false}' % (app.stem, str(app)))
    out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise ValueError("macOS did not allow it. Add Mitosight in System Settings › General › Login Items "
                         "(the + button), or allow Mitosight to control System Events when asked.")
    return {"ok": True, "app": str(app)}


# ------------------------------------------------------------ answers kept until the data change
CACHED = ("population", "colony_dist", "box_stats", "figures", "scatter", "tracks", "durations", "km", "debris",
          "focus")
QUIET = {"progress", "state", "update", "remote", "frame"}  # polls and pictures: not "she is waiting"


def _compute(ep: str, q: dict):
    from . import compare

    if ep == "population":
        return compare.population(all_exps(need_results()))
    if ep == "colony_dist":
        return compare.colony_dist(all_exps(need_results()), float(q["every"]) if q.get("every") else None)
    if ep == "box_stats":
        return box_stats(q)
    if ep == "figures":
        return compare.figures(all_exps(need_results()))
    if ep == "scatter":
        exp = need_results()
        fld = int(q["field"]) if q.get("field") else None
        return analysis.scatter(exp, int(q["frame"]), q.get("well") or None, fld, q.get("condition") or None,
                                max_points=int(q.get("max") or 3000))
    if ep == "tracks":
        return analysis.tracks_overview(need_results(), q.get("condition") or None, q.get("well") or None,
                                        q.get("sort") or "division")
    if ep == "durations":
        return analysis.durations_by_condition(need_results())
    if ep == "km":
        from . import survival

        return survival.km_figure(all_exps(need_results()), q.get("phase") or None)
    if ep == "debris":
        from . import learn

        return learn.summary(need_results())
    if ep == "focus":
        from . import focus

        return focus.summary(need_results())
    raise ValueError(ep)


def cached(ep: str, q: dict):
    """The answer for this request, computed once per version of the data (see cache.py)."""
    from .cache import MEMO, version

    exp = need_results()
    exps = all_exps(exp) if ep not in ("scatter", "tracks", "durations", "debris", "focus") else [exp]
    key = (ep, tuple(sorted((k, v) for k, v in q.items() if k not in ("v", "_", "save", "folder"))), version(exps))
    return MEMO.get(key, lambda: _compute(ep, q))


def _warm_list(exp) -> list:
    """What the Figures page (and Single cells) will ask for first, with the same parameters."""
    o = {"on": True, "unit": "auto", "control": None, **(exp.settings.stats_opts or {})}
    base = {"unit": str(o.get("unit") or "auto")}
    if o.get("control"):
        base["control"] = str(o["control"])
    out = [("figures", {}), ("population", {}), ("colony_dist", {})]
    out += [("box_stats", {"what": "arrest", **base})]
    if o.get("on", True):
        out += [("box_stats", {"what": w, **base}) for w in ("durations", "colonies")]
    out += [("km", {}), ("debris", {}), ("focus", {})]
    conds = [c for c in exp.settings.conditions if any(v == c["id"] for v in exp.settings.wells.values())]
    if conds:
        out.append(("tracks", {"condition": conds[0]["id"], "sort": "division"}))
    return out


def _warm_loop() -> None:
    """In the background: compute what the pages will ask for, whenever the data changed and
    nothing else is going on, so Figures opens at once."""
    from .cache import version

    done = None
    while not STATE.retired:
        time.sleep(2.0)
        exp = STATE.exp
        if exp is None or not exp.has_results or exp.stale or STATE.progress.get("running"):
            continue
        if time.time() - STATE.last_req < 1.5:  # she is clicking around: wait for a pause
            continue
        try:
            ver = version(all_exps(exp))
        except Exception:  # noqa: BLE001
            continue
        if ver == done:
            continue
        for ep, q in _warm_list(exp):
            if STATE.exp is not exp or STATE.progress.get("running"):
                break
            try:
                cached(ep, q)
            except Exception:  # noqa: BLE001 - warming is a favour, never an error
                pass
        else:
            done = ver


def save_km(q: dict) -> dict:
    import re

    from . import survival

    res = cached("km", {k: v for k, v in q.items() if k not in ("save", "folder")})
    folder = need_results().results_dir / "figures"
    name = "Statistics - time in each phase (Kaplan-Meier)"
    if q.get("folder"):
        folder = folder / (re.sub(r"[^A-Za-z0-9 _().+-]+", "_", str(q["folder"])).strip() or "All graphs")
    else:
        name += " " + time.strftime("%Y-%m-%d %H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.csv"
    path.write_text(survival.to_csv(res), encoding="utf-8")
    return {"saved": str(path)}


def box_stats(q: dict) -> dict:
    """Statistics between conditions for the duration and colony box plots (see stats.py)."""
    from . import compare, stats

    exps = all_exps(need_results())
    what = q.get("what") if q.get("what") in ("colonies", "arrest") else "durations"
    times = None
    if what == "colonies":
        ev = float(q["every"]) if q.get("every") else None
        times = compare.colony_dist(exps, ev)["times"]
        if q.get("times"):
            want = [float(x) for x in str(q["times"]).split(",") if x.strip()]
            times = [t for t in times if any(abs(t - w) < 1e-6 for w in want)] or times
    cutoff = float(q["cutoff"]) if q.get("cutoff") else exps[0].settings.g1_arrest_h
    res = stats.run(exps, what, q.get("unit") or "auto", q.get("control") or None, times, cutoff)
    if q.get("save"):
        import re

        name = {"durations": "Statistics - phase durations", "colonies": "Statistics - colonies",
                "arrest": "Statistics - G1 arrest"}[what]
        folder = need_results().results_dir / "figures"
        if q.get("folder"):  # "Export all": the same dated folder as the figures
            folder = folder / (re.sub(r"[^A-Za-z0-9 _().+-]+", "_", str(q["folder"])).strip() or "All graphs")
        else:
            name += " " + time.strftime("%Y-%m-%d %H%M%S")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.csv"
        path.write_text(stats.to_csv(res), encoding="utf-8")
        res["saved"] = str(path)
    return res


def run_analysis(here: bool = False):
    exp = need_exp()

    from .updater import load_prefs

    workers = load_prefs().get("workers") or None

    def job(report):
        download_first(exp, report)
        exp.run(progress=report, cancel=STATE.cancel, workers=workers)

    return _remote_or_here("analysis", exp, job, here=here)


def download_first(exp, report) -> None:
    """Images kept only in the cloud (OneDrive) are downloaded before the analysis, a few at a time with
    progress, instead of one by one in the middle of it (where a slow download made it fail)."""
    from . import remote

    remote.ensure_images(Path(exp.folder), remote.image_list(exp), report, STATE.cancel, "this Mac")


def run_remask(here: bool = False):
    exp = need_results()
    from .updater import load_prefs

    workers = load_prefs().get("workers") or None
    return _remote_or_here("remask", exp, lambda report: (download_first(exp, report),
                                                         exp.remask(progress=report, cancel=STATE.cancel, workers=workers)),
                           here=here)


def run_remeasure(here: bool = False):
    exp = need_results()
    from .updater import load_prefs

    workers = load_prefs().get("workers") or None
    return _remote_or_here("measure", exp, lambda report: (download_first(exp, report),
                                                          exp.remeasure(progress=report, cancel=STATE.cancel, workers=workers)),
                           here=here)


def install_addon(addon: str) -> dict:
    from . import addons

    if addon not in addons.ADDONS:
        raise ValueError("Unknown add-on.")
    ok, why = addons.supported(addon)
    if not ok:
        raise ValueError(why)
    STATE.start_job("addon", lambda report: addons.install(addon, report, STATE.cancel),
                    label=addons.ADDONS[addon]["title"])
    return {"ok": True}


def run_retrack():
    exp = need_results()
    from .updater import load_prefs

    workers = load_prefs().get("workers") or None

    def job(report):
        download_first(exp, report)  # following cells in phase contrast reads the images
        exp.retrack(progress=report, cancel=STATE.cancel, workers=workers)

    STATE.start_job("retrack", job)
    return {"ok": True}


def make_demo_job():
    from .demo import make_demo

    target = demo_dir()

    def job(report):
        if not (target / "PIP-FUCCI results" / "experiment.json").exists():
            report(stage="Creating demo images", fraction=0.02)
            make_demo(target, progress=lambda f: report(stage="Creating demo images", fraction=0.5 * f))
        open_folder(str(target))
        exp = STATE.exp
        if not exp.has_results:
            exp.run(progress=lambda **kw: report(**{**kw, "fraction": 0.5 + 0.5 * kw.get("fraction", 0)}),
                    cancel=STATE.cancel)

    STATE.start_job("demo", job)
    return {"ok": True}


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "PIPFUCCI/1"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in {"Cache-Control": "no-store", **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(_clean(obj)).encode(), "application/json")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode() or "{}")
        except Exception:
            return {}

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self._static("index.html")
            if u.path.startswith("/static/"):
                return self._static(u.path[len("/static/"):])
            if not u.path.startswith("/api/"):
                return self._send(404, b"not found", "text/plain")
            ep = u.path[5:]
            if ep == "state":
                return self._json(state())
            if ep == "remote":
                return self._json(remote_state())
            if ep == "progress":
                return self._json(STATE.progress)
            if ep == "frame":
                exp = need_exp()
                layers = set((q.get("layers") or "phase,red,green,masks").split(","))
                arr = render.composite(exp, q["well"], int(q["field"]), int(q["frame"]), layers, q.get("sel") or None,
                                       outline_px=int(q.get("ow") or 2))
                # cacheable: the page puts a version in the address that changes with gates and results
                return self._send(200, render.encode(arr, "JPEG", 88, sharp_colour="masks" in layers), "image/jpeg",
                                  {"Cache-Control": "private, max-age=900"})
            if ep in ("blot_image", "blot_crop"):
                try:
                    png = blot_get(ep, q)
                except (ValueError, OSError) as err:
                    return self._send(404, str(err).encode(), "text/plain")
                return self._send(200, png, "image/png", {"Cache-Control": "private, max-age=600"})
            if ep == "montage":
                exp = need_results()
                arr, _ = render.montage(exp, q["key"])
                return self._send(200, render.encode(arr, "PNG"), "image/png")
            if ep not in QUIET:
                STATE.last_req = time.time()
            if ep == "diagnostics":
                return self._json(diagnostics())
            if ep in CACHED and not q.get("save"):
                return self._json(cached(ep, q))
            if ep == "km":  # with save: the table as CSV next to the figures
                return self._json(save_km(q))
            if ep == "drugs":
                from . import addons, drugs

                return self._json({"have_measured": drugs.have_measured(), "goals": drugs.GOALS, "cite": drugs.CITE,
                                   "last": STATE.drug_res and {k: STATE.drug_res[k] for k in ("model", "goal")}})
            if ep == "drug_lines":
                from . import drugs

                m = drugs.models()
                return self._json({"lines": [{"id": r.id, "name": r.name, "lineage": r.lineage, "disease": r.disease,
                                              "prism": bool(r.prism)} for r in m.itertuples()]})
            if ep == "stats":
                exp = need_results()
                return self._json(analysis.detection_stats(exp, q["well"], int(q["field"]), int(q["frame"])))
            if ep == "box_stats":
                return self._json(box_stats(q))
            if ep == "frame_cells":
                exp = need_results()
                return self._json(analysis.frame_cells(exp, q["well"], int(q["field"]), int(q["frame"])))
            if ep == "lineage":
                return self._json(analysis.lineage(need_results(), q["key"]))
            if ep == "prefs":
                from .updater import load_prefs

                return self._json({**load_prefs(), **_core_info()})
            if ep == "track":
                exp = need_results()
                d = analysis.track_detail(exp, q["key"])
                _, picks = render.montage_picks(exp, q["key"])
                d["montage_frames"] = picks
                return self._json(d)
            if ep == "update":
                from .updater import UPDATER

                if UPDATER.status["enabled"]:
                    return self._json(UPDATER.snapshot())
                return self._json({**check_update(), "enabled": False})
            return self._send(404, b"unknown endpoint", "text/plain")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 400)

    def do_POST(self):
        u = urlparse(self.path)
        b = self._body()
        try:
            ep = u.path[5:] if u.path.startswith("/api/") else ""
            STATE.last_req = time.time()
            if ep == "open":
                return self._json(open_folder(b.get("path", "")))
            if ep == "pick_folder":
                return self._json({"path": pick_folder()})
            if ep == "close":
                STATE.exp = None
                return self._json(state())
            if ep == "settings":
                exp = need_exp()
                r = exp.update_settings(b)
                if exp.has_results and ("wells" in b or "conditions" in b):
                    exp._build_tracks()
                if r.get("action") == "remeasure":
                    try:
                        run_remeasure()
                    except RuntimeError:  # something else is running; it is measured on the next run
                        r["action"] = None
                return self._json({"result": r, "state": state()})
            if ep == "gates":
                exp = need_results()
                if b.get("mode") in ("lines", "clusters"):
                    exp.update_settings({"gate_mode": b["mode"]})
                elif b.get("refit"):  # fit the groups again to the nuclei as they are now
                    exp.settings.gmm = None
                    exp.classify()
                    exp._save_results()
                    exp.save()
                elif b.get("auto"):
                    exp.settings.gate_green = None
                    exp.settings.gate_red = None
                    exp.classify()
                    exp._save_results()
                    exp.save()
                else:
                    exp.update_settings({k: b[k] for k in ("gate_green", "gate_red") if k in b})
                return self._json({"gate_green": exp.settings.gate_green, "gate_red": exp.settings.gate_red,
                                   "mode": exp.meta.get("gating", "lines"), "wanted": exp.settings.gate_mode,
                                   "note": exp.meta.get("gmm_note")})
            if ep == "run":
                return self._json(run_analysis(here=bool(b.get("here"))))
            if ep == "send_diagnostics":
                return self._json(send_diagnostics(b))
            if ep == "retrack":
                return self._json(run_retrack())
            if ep == "drug_data":
                from . import drugs

                STATE.start_job("drugdata", lambda report: drugs.fetch_measured(report, STATE.cancel), label="Drug data")
                return self._json({"ok": True})
            if ep == "drug_rank":
                from . import drugs

                res = drugs.rank(str(b.get("model")), str(b.get("goal", "stop")), bool(b.get("only_phase", True)))
                prev = STATE.drug_res or {}
                if prev.get("model") == res["model"]:  # keep predictions already made for this line
                    for key in ("pred", "pred_state"):
                        preds = {r["name"]: r.get(key) for r in prev.get("rows", []) if r.get(key)}
                        for r in res["rows"]:
                            if r["name"] in preds:
                                r[key] = preds[r["name"]]
                    for key in ("pred_note", "state_note"):
                        if prev.get(key):
                            res[key] = prev[key]
                STATE.drug_res = res
                return self._json(res)
            if ep == "drug_predict":
                from . import cellgemma

                model, goal = str(b.get("model") or (STATE.drug_res or {}).get("model")), str(b.get("goal", "stop"))
                n = max(1, min(60, int(b.get("n", 20))))
                res = STATE.drug_res if STATE.drug_res and STATE.drug_res.get("model") == model else None

                def job(report):
                    STATE.drug_res = cellgemma.predict_job(res, model, goal, n, report, STATE.cancel)

                STATE.start_job("predict", job, label=f"CellGemma predictions")
                return self._json({"ok": True})
            if ep == "drug_predict_state":
                from . import statepred

                h5ad = b.get("h5ad") or pick_file("Choose single-cell RNA-seq of your untreated cells (.h5ad)")
                if not h5ad:
                    return self._json({"ok": False})
                if not str(h5ad).lower().endswith(".h5ad"):
                    raise ValueError("Choose an .h5ad file (AnnData single-cell data).")
                model, goal = b.get("model") or (STATE.drug_res or {}).get("model"), str(b.get("goal", "stop"))
                n = max(1, min(60, int(b.get("n", 20))))
                res = STATE.drug_res if STATE.drug_res and STATE.drug_res.get("model") == model else None

                def job(report):
                    STATE.drug_res = statepred.predict_job(res, model, goal, h5ad, n, report, STATE.cancel)

                STATE.start_job("predict", job, label="Arc State predictions")
                return self._json({"ok": True, "h5ad": h5ad})
            if ep == "drug_result":
                return self._json(STATE.drug_res or {})
            if ep == "drug_export":
                from . import drugs

                if not STATE.drug_res:
                    raise ValueError("Rank drugs first.")
                folder = (STATE.exp.results_dir / "Drug ideas") if STATE.exp is not None else \
                    (Path.home() / "Documents" / "Mitosight drug ideas")
                p = drugs.export_csv(STATE.drug_res, folder)
                return self._json({"path": str(p)})
            if ep == "addon_install":
                return self._json(install_addon(b.get("addon")))
            if ep == "addon_remove":
                from . import addons

                if STATE.progress.get("running"):
                    raise RuntimeError("Something is running; remove the add-on when it has finished.")
                addons.remove(b.get("addon"))
                return self._json(addons.status())
            if ep == "demo":
                return self._json(make_demo_job())
            if ep == "cancel":
                STATE.cancel.set()
                return self._json({"ok": True})
            if ep == "remote_prefs":
                return self._json(remote_prefs(b))
            if ep == "pick_shared":
                pth = pick_folder()
                return self._json(remote_prefs({"shared_folder": pth}) if pth else remote_state())
            if ep == "login_item":
                return self._json(add_login_item())
            if ep == "export_image":
                return self._json(export_image(b))
            if ep == "remove":
                return self._json(hand_remove(b))
            if ep == "unremove":
                return self._json(hand_unremove(b))
            if ep == "track_flag":
                exp = need_results()
                kw = {k: b[k] for k in ("excluded", "reviewed") if k in b}
                return self._json(exp.track_flag(b["key"], **kw))
            if ep == "export":
                from .export import export_all

                exp = need_results()
                out = export_all(exp, all_exps(exp)[1:])
                return self._json({"path": str(out)})
            if ep == "reveal":
                reveal(b.get("path") or str(need_exp().results_dir))
                return self._json({"ok": True})
            if ep == "update_now":
                return self._json(update_now())
            if ep == "prefs":
                from .updater import save_prefs

                return self._json({**save_prefs(b), **_core_info()})
            if ep == "check_updates":
                from .updater import UPDATER

                if not UPDATER.status["enabled"]:
                    STATE.update_info = None
                    return self._json({**check_update(), "enabled": False})
                UPDATER.check_now()
                return self._json({"ok": True})
            if ep == "link":
                return self._json(link_experiment(b.get("path", "")))
            if ep == "unlink":
                exp = need_exp()
                exp.update_settings({"linked": [p for p in exp.settings.linked if p != b.get("path")]})
                return self._json(state())
            if ep == "remask":
                return self._json(run_remask(here=bool(b.get("here"))))
            if ep == "rerun_stalled":  # the job the other Mac did not start: again there, or here
                job, here = STATE.progress.get("job"), bool(b.get("here"))
                if job == "remask":
                    return self._json(run_remask(here=here))
                if job == "measure":
                    return self._json(run_remeasure(here=here))
                return self._json(run_analysis(here=here))
            if ep == "debris_remove":
                return self._json(debris_remove(b))
            if ep == "debris_keep":
                return self._json(debris_keep(b))
            if ep == "focus_check":
                return self._json(run_focus_check())
            if ep == "export_montage":
                return self._json(export_montage(b))
            if ep == "save_figure":
                return self._json(save_figure(b))
            if ep.startswith("blot_"):
                return self._json(blot_post(ep, b))
            if ep == "restart":
                from .updater import UPDATER

                if STATE.progress.get("running"):
                    raise ValueError("Wait for the analysis to finish before restarting.")
                if UPDATER.status.get("state") != "ready":
                    raise ValueError("No update is ready yet.")
                if STATE.window is None:
                    raise ValueError("Restart is only available in the app window.")
                STATE.restart_requested = True
                threading.Timer(0.3, STATE.window.destroy).start()
                return self._json({"ok": True})
            if ep == "open_url":
                open_url(b.get("url", ""))
                return self._json({"ok": True})
            return self._send(404, b"unknown endpoint", "text/plain")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 400)

    def _static(self, rel: str):
        p = (WEB_DIR / rel).resolve()
        if WEB_DIR.resolve() not in p.parents and p != WEB_DIR.resolve() or not p.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if p.suffix == ".js":
            ctype = "text/javascript"
        return self._send(200, p.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))


def serve(port: int = 0) -> tuple[ThreadingHTTPServer, int]:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    if STATE.warmer is None:
        STATE.warmer = threading.Thread(target=_warm_loop, daemon=True, name="warm-up")
        STATE.warmer.start()
    return srv, srv.server_address[1]
