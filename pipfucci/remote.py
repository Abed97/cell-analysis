"""Analyses run on another Mac through a folder both Macs sync (OneDrive; iCloud Drive or Dropbox work
the same way).

The Mac that asks (her MacBook) writes a request into "<shared folder>/Mitosight jobs". The Mac
that works (her Mac mini, with "Run analyses sent from my other Macs" on) picks it up, analyses the
experiment, which lives in the shared folder too, and writes its progress next to the request
every few seconds. Results land in the experiment's own results folder, so the sync brings them
to every Mac; when the asking Mac has received all of them (checked against a list of files and
checksums the worker writes last) it loads them.

Every file has one writer, so the sync never has two versions of a file to reconcile:
  <id>.request.json, <id>.cancel.json   written by the asking Mac
  <id>.status.json                      written by the working Mac
  worker <name>.json                    each working Mac's heartbeat
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

QUEUE = "Mitosight jobs"
REMOTE_JOBS = {"analysis": "run", "remask": "remask", "measure": "remeasure"}
HEARTBEAT_S = 30      # a working Mac says it is there this often
ONLINE_S = 300        # seen within 5 minutes counts as on (the sync can lag a minute or two)
STATUS_EVERY_S = 4    # progress written this often while working
POLL_S = 2            # the asking Mac looks for news this often
KEEP_DAYS = 14        # finished requests are tidied away after this
KEY_FILES = ("cells.pkl", "tracks.pkl", "meta.json")
FINISHED = ("done", "failed", "cancelled")

IMAGES_PATIENCE_S = 3600  # images that stop arriving for an hour: give up and say so
NO_PICKUP_S = float(os.environ.get("PIPFUCCI_NO_PICKUP_S") or 120)  # nobody starts it this long: stop, say why
SILENT_S = 120  # no news at all from the working Mac for this long: stop waiting (it may carry on)

# What this Mac's listening loop is doing, for Settings and the diagnostics.
LOOP = {"state": "off", "reason": "", "last_loop": None, "last_beat": None, "last_error": None, "error_at": None,
        "loops": 0, "queue": None}


class Stalled(RuntimeError):
    """The other Mac did not start (or stopped answering): .info says why, in words."""

    def __init__(self, message: str, info: dict):
        super().__init__(message)
        self.info = info

_hw_cache: list = []


def _legacy_name() -> str:
    """The name earlier versions used: the one she gave this Mac in System Settings."""
    name = ""
    if sys.platform == "darwin":
        try:
            name = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except Exception:
            name = ""
    return name or socket.gethostname().split(".")[0] or "this Mac"


def _profile() -> dict:
    """This Mac's model, chip and hardware UUID (System Information)."""
    if sys.platform != "darwin":
        return {}
    try:
        out = subprocess.run(["system_profiler", "SPHardwareDataType", "-json"], capture_output=True, text=True,
                             timeout=20).stdout
        return (json.loads(out).get("SPHardwareDataType") or [{}])[0]
    except Exception:
        return {}


def _sysctl(key: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return ""


def _platform_uuid() -> str:
    try:
        out = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True,
                             timeout=5).stdout
        for line in out.splitlines():
            if "IOPlatformUUID" in line:
                return line.split("=")[-1].strip().strip('"')
    except Exception:
        pass
    return ""


def hardware_label(model: str, chip: str) -> str:
    """"Mac mini (M4)", "MacBook Air (M1)", "MacBook Pro (Intel)"."""
    model = (model or "Mac").strip()
    chip = (chip or "").strip()
    if chip.startswith("Apple "):
        return f"{model} ({chip[6:]})"
    if "intel" in chip.lower():
        return f"{model} (Intel)"
    return model


def hardware() -> dict:
    """Who this Mac is, from its hardware: a fixed id (the hardware UUID, the same whatever the Mac is
    called, and different on every Mac even when she copied one Mac onto the other) and a name to show,
    its model and chip ("Mac mini (M4)")."""
    if _hw_cache:
        return _hw_cache[0]
    env_name = os.environ.get("PIPFUCCI_COMPUTER_NAME", "")  # tests run two "Macs" on one machine
    if env_name:
        hw = {"id": os.environ.get("PIPFUCCI_COMPUTER_ID") or "test-" + env_name, "name": env_name,
              "computer": env_name, "model": env_name, "chip": ""}
    else:
        pr = _profile()
        model = pr.get("machine_name") or ""
        chip = pr.get("chip_type") or pr.get("cpu_type") or ""
        if not model and sys.platform == "darwin":  # System Information failed: the short way
            m = _sysctl("hw.model")
            model = next((v for k, v in (("MacBookAir", "MacBook Air"), ("MacBookPro", "MacBook Pro"), ("Macmini", "Mac mini"),
                                         ("iMac", "iMac"), ("MacPro", "Mac Pro")) if m.startswith(k)), "Mac")
            chip = chip or _sysctl("machdep.cpu.brand_string")
        uid = pr.get("platform_UUID") or _platform_uuid()
        if not uid:
            import uuid

            uid = "node-%012x" % uuid.getnode()
        name = hardware_label(model, chip) if (model or chip) else _legacy_name()
        hw = {"id": uid, "name": name, "computer": _legacy_name(), "model": model, "chip": chip}
    _hw_cache.append(hw)
    return hw


def computer_name() -> str:
    """The name shown for this Mac: its model and chip, "Mac mini (M4)"."""
    return hardware()["name"]


def computer_id() -> str:
    return hardware()["id"]


def is_me(rec: dict | None, id_key: str = "id", name_key: str = "name") -> bool:
    """Whether a heartbeat, request or status came from this Mac (by hardware id; records from older
    versions carry only the Mac's name)."""
    if not isinstance(rec, dict):
        return False
    if rec.get(id_key):
        return rec[id_key] == computer_id()
    hw = hardware()
    return rec.get(name_key) in (hw["name"], hw["computer"])


def prefs() -> dict:
    from .updater import load_prefs

    p = load_prefs()
    return {"shared": p.get("shared_folder") or "", "run_on": p.get("run_on") or "here",
            "worker": bool(p.get("worker"))}


def sync_root(d: Path) -> Path:
    """The top of the cloud folder that d is in (~/Library/CloudStorage/OneDrive-McGillUniversity), or
    d itself outside the cloud folders. Both Macs then meet in the same place whichever folder inside
    OneDrive each one was pointed at, and experiments anywhere in that OneDrive can be sent."""
    parts = d.parts
    for i in range(len(parts) - 1):
        if parts[i] == "Library" and parts[i + 1] == "CloudStorage" and len(parts) > i + 2:
            return Path(*parts[: i + 3])
    return d


def shared_dir(path: str | None = None) -> Path | None:
    p = path if path is not None else prefs()["shared"]
    if not p:
        return None
    d = Path(p).expanduser()
    if not d.is_dir():
        return None
    root = sync_root(d.resolve())
    return root if root.is_dir() else d.resolve()


def queue_dir(shared: Path, create: bool = False) -> Path:
    q = shared / QUEUE
    if create:
        q.mkdir(exist_ok=True)
    return q


def rel_of(folder: Path, shared: Path | None) -> str | None:
    """The experiment's place inside the shared folder, the same on every Mac; None if outside."""
    if shared is None:
        return None
    try:
        return Path(folder).resolve().relative_to(shared).as_posix()
    except ValueError:
        return None


def write_json(path: Path, obj) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    try:
        tmp.write_text(json.dumps(obj, indent=1))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-%04x" % random.getrandbits(16)


def _version() -> str:
    from . import __version__

    return __version__


def ago(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    s = max(0, int(seconds))
    if s < 90:
        return f"{s} s ago"
    if s < 5400:
        return f"{round(s / 60)} min ago"
    if s < 172800:
        return f"{round(s / 3600)} h ago"
    return f"{round(s / 86400)} days ago"


# ------------------------------------------------------------ who is there
def workers(shared: Path | None) -> list[dict]:
    """Working Macs that have written a heartbeat into the shared folder, most recent first."""
    if shared is None:
        return []
    out = []
    now = time.time()
    for p in queue_dir(shared).glob("worker *.json"):
        d = read_json(p)
        if not isinstance(d, dict) or not d.get("name"):
            continue
        age = now - float(d.get("updated", 0))
        me = is_me(d)
        if me and not d.get("id") and age < ONLINE_S and LOOP["state"] != "listening":
            me = False  # an older Mitosight on a Mac with the same name as this one: it is not this Mac
        out.append({**d, "age_s": round(age), "online": age < ONLINE_S, "seen": ago(age), "me": me})
    return sorted(out, key=lambda d: d["age_s"])


def others(shared: Path | None) -> list[dict]:
    """The other Macs that analyse, the ones that are on first."""
    return sorted((w for w in workers(shared) if not w["me"]),
                  key=lambda w: (not w["online"], w.get("listening") is False, w["age_s"]))


def plan(exp) -> dict | None:
    """Where a heavy job on this experiment runs: None = here; else {shared, rel, target, ...}."""
    pr = prefs()
    if pr["run_on"] != "remote":
        return None
    shared = shared_dir(pr["shared"])
    rel = rel_of(exp.folder, shared)
    if rel is None:
        return None
    ws = others(shared)
    target = ws[0] if ws else None
    return {"shared": shared, "rel": rel, "target": target["name"] if target else "the other Mac",
            "online": bool(target and target["online"]), "seen": target["seen"] if target else "never",
            "version": target.get("version") if target else None}


def plan_info(exp) -> dict:
    """For the window: where Analyse will run and why."""
    pr = prefs()
    if pr["run_on"] != "remote":
        return {"use": False}
    shared = shared_dir(pr["shared"])
    if shared is None:
        return {"use": False, "why": "The shared folder is not set or not found on this Mac (Settings)."}
    if exp is None or rel_of(exp.folder, shared) is None:
        return {"use": False, "why": f"This experiment is not inside the shared folder ({shared.name}), so it is analysed on this Mac."}
    p = plan(exp)
    return {"use": True, "target": p["target"], "online": p["online"], "seen": p["seen"], "version": p["version"],
            "older": bool(p["version"]) and _vt(p["version"]) < _vt(_version())}


def _vt(v: str) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


# ------------------------------------------------------------ results arriving through the sync
def manifest(results_dir: Path) -> dict:
    """What the asking Mac must have before it loads the results: checksums of the main files and
    the name and size of every mask file."""
    files = {}
    for name in KEY_FILES:
        p = results_dir / name
        if p.is_file():
            files[name] = _sha(p)
    masks = {}
    mdir = results_dir / "masks"
    if mdir.is_dir():
        for p in mdir.rglob("*.npz"):
            masks[p.relative_to(mdir).as_posix()] = p.stat().st_size
    return {"files": files, "masks": masks}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:24]


class Arrivals:
    """How much of a manifest has reached this Mac (re-hashes a file only when it changed)."""

    def __init__(self, results_dir: Path, man: dict):
        self.dir, self.man, self.seen = results_dir, man, {}

    def check(self) -> tuple[int, int]:
        have, total = 0, len(self.man.get("files", {})) + len(self.man.get("masks", {}))
        for name, sha in self.man.get("files", {}).items():
            p = self.dir / name
            try:
                st = p.stat()
            except OSError:
                continue
            key = (st.st_size, st.st_mtime_ns)
            if self.seen.get(name, (None,))[0] != key:
                try:
                    self.seen[name] = (key, _sha(p))
                except OSError:
                    continue
            have += self.seen[name][1] == sha
        mdir = self.dir / "masks"
        for rel, size in self.man.get("masks", {}).items():
            try:
                have += (mdir / rel).stat().st_size == size
            except OSError:
                pass
        return have, total


# ------------------------------------------------------------ the asking Mac
def image_list(exp) -> dict:
    """The experiment's images (path inside the experiment folder -> size in bytes), so the working
    Mac starts only once every one of them has arrived through the sync."""
    used = {g for g, ch in (exp.settings.channel_map or {}).items() if ch != "ignore"}
    folder = Path(exp.folder)
    out = {}
    for r in exp.index.get("records", []):
        if used and r.get("group") not in used:
            continue
        p = Path(r["path"])
        try:
            out[p.relative_to(folder).as_posix()] = p.stat().st_size
        except (OSError, ValueError):
            continue
    return out


def submit(exp, job: str, shared: Path) -> str:
    rel = rel_of(exp.folder, shared)
    if rel is None:
        raise ValueError("This experiment is not inside the shared folder.")
    rid = new_id()  # the settings travel in the request; the working Mac writes the experiment's files
    hw = hardware()
    write_json(queue_dir(shared, create=True) / f"{rid}.request.json",
               {"id": rid, "job": job, "rel": rel, "settings": exp.settings.to_dict(), "from": hw["name"],
                "from_id": hw["id"], "version": _version(), "created": time.time(),
                "experiment": exp.settings.experiment_name or exp.folder.name, "images": image_list(exp)})
    return rid


def mine(req: dict | None) -> bool:
    """A request this Mac sent."""
    return is_me(req, "from_id", "from")


def pending(shared: Path | None, rel: str | None) -> dict | None:
    """The newest unfinished request for this experiment (to keep following it after a restart)."""
    if shared is None or rel is None:
        return None
    q = queue_dir(shared)
    if not q.is_dir():
        return None
    for p in sorted(q.glob("*.request.json"), reverse=True):
        r = read_json(p)
        if not isinstance(r, dict) or r.get("rel") != rel or not mine(r):  # the other Mac's work is not followed here
            continue
        if time.time() - float(r.get("created", 0)) > KEEP_DAYS * 86400:
            return None
        st = read_json(q / f"{r['id']}.status.json") or {}
        if st.get("state") in FINISHED and not (st.get("state") == "done" and not r.get("loaded")):
            return None
        if (q / f"{r['id']}.cancel.json").exists():
            return None
        return r
    return None


def waiting_message(shared: Path, rid: str, created: float) -> tuple[str, str]:
    """What the request is waiting for, in words, and the Mac it waits for."""
    ws = others(shared)
    w = ws[0] if ws else None
    if w is None:
        return ("Waiting for a Mac with “Run analyses sent from my other Macs” on (Settings on the Mac mini)",
                "the other Mac")
    who = w["name"]
    note = ""
    if w.get("version") and _vt(w["version"]) < _vt(_version()):
        note = f" ({who} has Mitosight {w['version']}, this Mac {_version()}: update it there)"
    sent = ago(time.time() - created)
    if w.get("listening") is False:
        return (f"Waiting: {who} is not listening ({w.get('reason') or 'its setting is off'}){note}", who)
    if not w["online"] or w["age_s"] > FRESH_S:
        return (f"Waiting for {who}, last checked in {w['seen']}: it starts when that Mac is on, with Mitosight open{note}", who)
    heard_after = float(w.get("updated", 0)) > created + 20  # its heartbeat is newer than the request
    if heard_after and rid not in (w.get("sees") or []):
        return (f"Sent {sent}. Waiting for OneDrive to bring the request to {who}{note}", who)
    if (w.get("busy") and w.get("busy") != rid or w.get("doing")) and w["age_s"] <= FRESH_S:
        what = w.get("doing") or "another analysis"
        return (f"{who} is busy with {what}; this one starts next{note}", who)
    return (f"Sent {sent} to {who}; waiting for it to start{note}", who)


def wait(exp_folder: Path, shared: Path, rid: str, report, cancel: threading.Event) -> dict:
    """Follow a request until its results are on this Mac. Raises Cancelled or RuntimeError."""
    from .experiment import Cancelled

    q = queue_dir(shared)
    me = computer_name()
    cancel_sent = None
    arrivals = None
    req = read_json(q / f"{rid}.request.json") or {}
    created = float(req.get("created", time.time()))
    t0 = time.time()  # this Mac's clock, for "nothing has moved"
    last, last_t = {}, 0.0
    moved, sign = time.time(), None
    while True:
        st = read_json(q / f"{rid}.status.json") or {}
        if st:
            last, last_t = st, time.time()
        elif last and time.time() - last_t < 120:  # the sync is replacing the file: keep the last news
            st = last
        state = st.get("state")
        # movement: any change in the status, or the working Mac checking in while it works on this
        w = next((x for x in others(shared) if x.get("busy") == rid), None)
        now_sign = (st.get("updated"), st.get("stage"), st.get("fraction"), w.get("updated") if w else None)
        if now_sign != sign:
            sign, moved = now_sign, time.time()
        if not cancel.is_set() and cancel_sent is None:
            if state is None and time.time() - max(t0, created) > NO_PICKUP_S:
                info = diagnose(shared, rid, created)
                write_json(q / f"{rid}.cancel.json", {"id": rid, "from": me, "from_id": computer_id(), "at": time.time(),
                                                      "why": "not started within 2 minutes"})
                lim = f"{NO_PICKUP_S / 60:g} minutes" if NO_PICKUP_S >= 60 else f"{NO_PICKUP_S:g} s"
                info["limit"] = lim
                raise Stalled(f"Stopped: {info['who']} did not start the analysis within {lim}. {info['cause']}", info)
            if state in ("claimed", "running") and time.time() - moved > SILENT_S:
                info = diagnose(shared, rid, created)
                info["limit"] = f"{SILENT_S / 60:g} minutes"
                info["cause"] = (f"No news from {st.get('host', 'the other Mac')} for {info['limit']} (it was at "
                                 f"“{st.get('stage', '…')}”). It may be asleep or offline; if it is only sleeping it carries on, "
                                 "and opening this experiment again picks the results up.")
                info["running"] = True
                raise Stalled("Stopped waiting: " + info["cause"], info)
        if cancel.is_set() and cancel_sent is None and state not in FINISHED:
            write_json(q / f"{rid}.cancel.json", {"id": rid, "from": me, "from_id": computer_id(), "at": time.time()})
            cancel_sent = time.time()
        if cancel_sent is not None and (state in FINISHED or time.time() - cancel_sent > 20 or state is None):
            raise Cancelled()
        if state == "failed":
            raise RuntimeError(f"On {st.get('host', 'the other Mac')}: {st.get('error') or 'failed'}")
        if state == "cancelled":
            raise Cancelled()
        if state == "done":
            if arrivals is None:
                arrivals = Arrivals(Path(exp_folder) / _results_dirname(), st.get("manifest") or {})
            have, total = arrivals.check()
            if have >= total:
                return st
            report(stage=f"Getting the results from {st.get('host', 'the other Mac')} through the shared folder",
                   fraction=have / max(1, total), done=have, total=total, unit="files", eta_s=None,
                   where=st.get("host"), remote=True)
        elif state in ("claimed", "running"):
            age = time.time() - float(st.get("updated", time.time()))
            report(stage=st.get("stage") or "Working", fraction=float(st.get("fraction") or 0.0),
                   done=st.get("done"), total=st.get("total"), unit=st.get("unit"), eta_s=st.get("eta_s"),
                   workers=st.get("workers"), where=st.get("host"), remote=True, remote_seen=ago(age))
        else:
            stage, who = waiting_message(shared, rid, created)
            report(stage=stage, fraction=0.0, done=None, total=None, eta_s=None, where=who, remote=True)
        cancel.wait(POLL_S)


def mark_loaded(shared: Path, rid: str) -> None:
    p = queue_dir(shared) / f"{rid}.request.json"
    r = read_json(p)
    if isinstance(r, dict):
        r["loaded"] = time.time()
        write_json(p, r)


def _results_dirname() -> str:
    from .io_incucyte import RESULTS_DIRNAME

    return RESULTS_DIRNAME


# ------------------------------------------------------------ the working Mac
def next_request(shared: Path, me: str | None = None) -> dict | None:
    """The oldest request nobody has taken yet (requests from this Mac itself are left alone)."""
    q = queue_dir(shared)
    if not q.is_dir():
        return None
    for p in sorted(q.glob("*.request.json")):
        r = read_json(p)
        if not isinstance(r, dict) or mine(r) or r.get("job") not in REMOTE_JOBS:
            continue
        sp = q / f"{r['id']}.status.json"
        st = read_json(sp)
        if st is not None:
            # taken by this Mac before a restart and never finished: take it again
            stale = (is_me(st, "host_id", "host") and st.get("state") in ("claimed", "running")
                     and time.time() - float(st.get("updated", 0)) > 120)
            if not stale:
                continue
        if (q / f"{r['id']}.cancel.json").exists():
            write_json(sp, {"id": r["id"], "state": "cancelled", "host": computer_name(), "host_id": computer_id(),
                            "updated": time.time()})
            continue
        return r
    return None


def _dataless(p: Path) -> bool:
    """Only in the cloud: OneDrive (and iCloud) keep a placeholder until the file is opened."""
    try:
        st = p.stat()
    except OSError:
        return False
    return bool(getattr(st, "st_flags", 0) & 0x40000000) or (st.st_size > 0 and getattr(st, "st_blocks", 1) == 0)


def ensure_images(folder: Path, images: dict, rep, cancel: threading.Event, me: str) -> None:
    """Wait until every image of the request has arrived (right size), then download the ones that
    are only in the cloud, a few at a time, with progress."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from .experiment import Cancelled

    items = [(folder / rel, int(size)) for rel, size in (images or {}).items()]
    total = len(items)
    if not total:
        return
    prev, since = -1, time.time()
    while True:
        have = 0
        for p, size in items:
            try:
                have += p.stat().st_size == size
            except OSError:
                pass
        if have == total:
            break
        if have != prev:
            prev, since = have, time.time()
        elif time.time() - since > IMAGES_PATIENCE_S:
            raise RuntimeError(f"{total - have} of the experiment's {total} images have not reached {me} through the "
                               "shared folder for an hour. On the Mac that sent the analysis, check that OneDrive has "
                               "finished uploading them.")
        rep(stage=f"Waiting for the images to arrive through the shared folder ({have} of {total})",
            fraction=have / total, done=have, total=total, unit="images", eta_s=None)
        if cancel.wait(10):
            raise Cancelled()
    todo = [p for p, size in items if size > 0 and _dataless(p)]
    if not todo:
        return
    t0 = time.time()

    def fetch(p: Path) -> None:
        from .io_incucyte import patiently

        def read_all():
            with open(p, "rb") as fh:
                while fh.read(1 << 22):
                    if cancel.is_set():
                        return

        patiently(read_all)

    rep(stage=f"Downloading the images onto {me} (0 of {len(todo)})", fraction=0.0, done=0, total=len(todo),
        unit="images", eta_s=None)
    with ThreadPoolExecutor(max_workers=4) as ex:  # OneDrive times out when asked for too many at once
        futs = [ex.submit(fetch, p) for p in todo]
        for i, f in enumerate(as_completed(futs), 1):
            if cancel.is_set():
                for x in futs:
                    x.cancel()
                raise Cancelled()
            try:
                f.result()
            except OSError as e:
                raise RuntimeError(f"OneDrive did not download an image onto {me} ({e}). Check the internet connection and "
                                   "that OneDrive is running; or in Finder, right-click the experiment folder › Always Keep "
                                   "on This Device, wait until it is downloaded, and try again.") from e
            el = time.time() - t0
            rep(stage=f"Downloading the images onto {me} ({i} of {len(todo)})", fraction=i / len(todo), done=i,
                total=len(todo), unit="images", eta_s=el / i * (len(todo) - i) if i >= 5 else None)


def process(req: dict, shared: Path, report, cancel: threading.Event, workers_n=None) -> Path:
    """Analyse one request here, writing its status for the asking Mac. Returns the experiment folder."""
    from .experiment import Cancelled, Experiment
    from .settings import Settings

    q = queue_dir(shared)
    rid, me = req["id"], computer_name()
    sp = q / f"{rid}.status.json"
    status = {"id": rid, "state": "claimed", "host": me, "host_id": computer_id(), "version": _version(),
              "updated": time.time(), "stage": "Starting", "fraction": 0.0}
    write_json(sp, status)
    last = [0.0]

    def push(force=False, **kw):
        status.update({k: v for k, v in kw.items() if k in ("stage", "fraction", "eta_s", "done", "total", "unit",
                                                             "workers", "state", "error", "manifest")})
        now = time.time()
        if force or now - last[0] >= STATUS_EVERY_S:
            last[0] = now
            status["updated"] = now
            try:
                write_json(sp, status)
            except OSError:
                pass
            if (q / f"{rid}.cancel.json").exists():
                cancel.set()

    def rep(**kw):
        report(**kw)
        push(state="running", **kw)

    folder = shared / req["rel"]
    try:
        t0 = time.time()
        while not folder.is_dir():  # the sync may still be bringing the folder over
            if time.time() - t0 > 600:
                raise RuntimeError(f"{me} cannot find “{req['rel']}” in its copy of the shared folder.")
            rep(stage="Waiting for the experiment to arrive through the shared folder", fraction=0.0)
            if cancel.wait(5):
                raise Cancelled()
        ensure_images(folder, req.get("images") or {}, rep, cancel, me)
        exp = Experiment(folder)
        exp.settings = Settings.from_dict(req.get("settings") or {})
        exp.save()
        method = getattr(exp, REMOTE_JOBS[req["job"]])
        method(progress=rep, cancel=cancel, workers=workers_n)
        push(force=True, stage="Listing the results for the other Mac", fraction=1.0)
        push(force=True, state="done", stage="Done", fraction=1.0, manifest=manifest(exp.results_dir))
        return folder
    except Cancelled:
        push(force=True, state="cancelled", stage="Cancelled")
        raise
    except Exception as e:  # noqa: BLE001
        push(force=True, state="failed", stage="Failed", error=str(e))
        raise


FRESH_S = 90  # a listening Mac checks in every 30 s: older than this, it has stopped listening


def heartbeat(shared: Path, busy: str | None = None, cores: int | None = None, doing: str | None = None,
              listening: bool = True, reason: str = "") -> None:
    """This Mac is there: who it is, what it is doing, and which requests the sync has brought it."""
    hw = hardware()
    q = queue_dir(shared, create=True)
    sees = sorted((p.name.split(".")[0] for p in q.glob("*.request.json")), reverse=True)[:40]
    import platform

    write_json(q / f"worker {_safe(hw['id'])}.json",
               {"name": hw["name"], "id": hw["id"], "computer": hw["computer"], "version": _version(),
                "updated": time.time(), "busy": busy, "doing": doing, "cores": cores, "sees": sees,
                "listening": listening, "reason": reason,
                "diag": {"macos": platform.mac_ver()[0], "shared": str(shared), "chosen": prefs()["shared"],
                         "last_error": LOOP["last_error"], "error_at": LOOP["error_at"], "loops": LOOP["loops"]}})
    for old in {hw["computer"], hw["name"]}:  # the file earlier versions wrote for this Mac
        p = q / f"worker {_safe(old)}.json"
        d = read_json(p) if p.exists() else None
        if isinstance(d, dict) and not d.get("id"):
            try:
                p.unlink()
            except OSError:
                pass


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in " -_'" else "_" for c in name)[:80] or "Mac"


def tidy(shared: Path) -> None:
    """Remove requests finished more than KEEP_DAYS ago, with their status and cancel files."""
    q = queue_dir(shared)
    cutoff = time.time() - KEEP_DAYS * 86400
    for p in q.glob("*.request.json"):
        r = read_json(p) or {}
        if float(r.get("created", time.time())) < cutoff:
            rid = r.get("id") or p.name.split(".")[0]
            for f in (p, q / f"{rid}.status.json", q / f"{rid}.cancel.json"):
                try:
                    f.unlink()
                except OSError:
                    pass


class WorkerLoop(threading.Thread):
    """On the working Mac: heartbeat, and run the next request whenever nothing else is running.
    start_job(name, fn, label) runs fn(report) the same way as a job started in the window."""

    def __init__(self, busy, start_job, cancel_event, on_done=None, alive=lambda: True, doing=lambda: None):
        super().__init__(daemon=True, name="remote-worker")
        self.busy, self.start_job, self.cancel, self.on_done = busy, start_job, cancel_event, on_done
        self.alive, self.doing = alive, doing
        self.stopped = False
        self.current: str | None = None
        self._beat = 0.0
        self._tidied = 0.0

    def run(self) -> None:
        from . import macos

        awake = False
        while not self.stopped and self.alive():
            try:
                pr = prefs()
                shared = shared_dir(pr["shared"]) if pr["worker"] else None
                LOOP["last_loop"] = time.time()
                if shared is None and getattr(self, "_last_shared", None) is not None:
                    try:  # say goodbye, so the other Macs know at once that this one stopped listening
                        heartbeat(self._last_shared, None, os.cpu_count(), listening=False,
                                  reason="“Run analyses sent from my other Macs” was turned off" if not pr["worker"]
                                  else "its shared folder is not found")
                    except Exception:  # noqa: BLE001
                        pass
                    self._last_shared = None
                if shared is None:
                    LOOP.update({"state": "off" if not pr["worker"] else "no-folder", "queue": None,
                                 "reason": "“Run analyses sent from my other Macs” is off" if not pr["worker"]
                                 else ("No shared folder is chosen" if not pr["shared"]
                                       else f"The shared folder is not on this Mac: {pr['shared']}")})
                    if awake:
                        macos.end_activity("remote-worker")
                        awake = False
                    time.sleep(10)
                    continue
                LOOP["queue"] = str(queue_dir(shared))
                self._last_shared = shared
                if not awake:  # keep the Mac from sleeping while it waits for work (the display may sleep)
                    awake = macos.begin_activity("Waiting for analyses from your other Macs", "remote-worker")
                now = time.time()
                if now - self._beat >= HEARTBEAT_S:
                    heartbeat(shared, self.current, os.cpu_count(), None if self.current else self.doing())
                    self._beat = now
                    LOOP["last_beat"] = now
                LOOP["state"], LOOP["reason"] = "listening", ""
                LOOP["loops"] += 1
                if now - self._tidied > 3600:
                    tidy(shared)
                    self._tidied = now
                if not self.busy():
                    self.current = None
                    req = next_request(shared)
                    if req is not None:
                        self._start(req, shared)
            except Exception as e:  # noqa: BLE001 - keep listening whatever happens, and say what went wrong
                traceback.print_exc()
                LOOP.update({"state": "error", "last_error": f"{type(e).__name__}: {e}", "error_at": time.time(),
                             "reason": explain_error(e)})
                self._beat = 0.0  # try the heartbeat again next time round
            time.sleep(5)
        if awake:
            macos.end_activity("remote-worker")

    def _start(self, req: dict, shared: Path) -> None:
        from .updater import load_prefs

        self.current = req["id"]
        heartbeat(shared, self.current, os.cpu_count())
        self._beat = time.time()
        label = f"{req.get('experiment') or req['rel']} (from {req.get('from', 'another Mac')})"

        def fn(report):
            folder = process(req, shared, report, self.cancel, load_prefs().get("workers") or None)
            if self.on_done:
                self.on_done(folder)

        self.start_job("remote", fn, label)


# ------------------------------------------------------------ diagnostics
def explain_error(e: BaseException) -> str:
    """A folder error in words she can act on."""
    if isinstance(e, PermissionError):
        return ("macOS is not letting Mitosight use the shared folder. Open System Settings › Privacy & Security, and "
                "allow Mitosight to access the OneDrive folder (or files and folders); then quit and reopen Mitosight.")
    if isinstance(e, FileNotFoundError):
        return "The shared folder is missing on this Mac: choose it again in Settings."
    if isinstance(e, OSError) and getattr(e, "errno", None) in (28,):
        return "This Mac's disk is full."
    return f"The shared folder could not be used: {type(e).__name__}: {e}"


def _writable(q: Path) -> str | None:
    """None if this Mac can write in the queue folder, else why not."""
    try:
        q.mkdir(exist_ok=True)
        t = q / f".write-test {_safe(computer_id())}.tmp"
        t.write_text("ok")
        ok = t.read_text() == "ok"
        t.unlink()
        return None if ok else "a test file came back different"
    except Exception as e:  # noqa: BLE001
        return explain_error(e)


def diagnose(shared: Path | None, rid: str | None = None, created: float | None = None) -> dict:
    """Why a request is not moving: who it waits for, the likely cause, what to do, and the facts."""
    facts = []
    me = hardware()
    facts.append(f"This Mac: {me['name']} (“{me['computer']}”), Mitosight {_version()}")
    if shared is None:
        return {"who": "the other Mac", "cause": "This Mac has no shared folder.",
                "fix": "Settings › Analyse on another Mac: choose the OneDrive folder.", "facts": facts}
    q = queue_dir(shared)
    facts.append(f"Shared folder: {shared} (chosen: {prefs()['shared']})")
    bad = _writable(q)
    facts.append("This Mac can write in the shared folder" if bad is None else f"This Mac cannot write there: {bad}")
    ws = others(shared)
    for w in ws:
        dg = w.get("diag") or {}
        err = f"; last problem: {dg['last_error']} ({ago(time.time() - float(dg['error_at']))})" if dg.get("last_error") and dg.get("error_at") else ""
        facts.append(f"Other Mac: {w['name']} (“{w.get('computer', '?')}”), Mitosight {w.get('version', '?')}, "
                     f"{'on' if w['online'] else 'not seen'} – last checked in {w['seen']}"
                     f"{', busy' if w.get('busy') else ''}{(', doing ' + w['doing']) if w.get('doing') else ''}"
                     f", sees {len(w.get('sees') or [])} request(s){err}; its shared folder: {dg.get('shared', '?')}")
    if not ws:
        facts.append("No other Mac has ever checked in to this shared folder")
    if rid:
        facts.append(f"Request {rid}, sent {ago(time.time() - (created or time.time()))}")
    w = next((x for x in ws if x["online"]), ws[0] if ws else None)
    who = w["name"] if w else "the Mac mini"
    if bad is not None:
        cause, fix = f"This Mac cannot use the shared folder: {bad}", bad
    elif w is None:
        cause = "No other Mac has checked in to the shared folder."
        fix = (f"On the Mac mini: open Mitosight and update it to {_version()} (earlier versions check in somewhere else), "
               "then Settings › Analyse on another Mac: tick “Run analyses sent from my other Macs” and choose a folder in "
               "the same OneDrive. That section then says whether it is listening, and if not, why. Check that OneDrive "
               "is running there, signed in to the same account and not paused. Then click Copy diagnostics on the Mac "
               "mini too, and send them.")
    elif w.get("listening") is False:
        cause = f"{who} is not listening: {w.get('reason') or 'its setting is off'}."
        fix = f"On {who}: Settings › Analyse on another Mac › tick “Run analyses sent from my other Macs”."
    elif not w["online"] or w["age_s"] > FRESH_S:
        cause = (f"{who} stopped checking in {w['seen']}: it went to sleep or was turned off, Mitosight was closed "
                 "(or its “Run analyses sent from my other Macs” turned off), or OneDrive is paused on it.")
        fix = (f"Wake {who}, open Mitosight on it (Settings › Analyse on another Mac should say “Listening”), and check "
               "that OneDrive is running. In System Settings › Energy, turn on “Prevent automatic sleeping when the "
               "display is off”.")
    elif w.get("version") and _vt(w["version"]) < _vt(_version()):
        cause = f"{who} has an older Mitosight ({w['version']})."
        fix = f"Open Mitosight on {who} and click Update."
    elif (w.get("diag") or {}).get("last_error") and time.time() - float((w.get("diag") or {}).get("error_at") or 0) < 600:
        cause = f"{who} has a problem with the shared folder: {w['diag']['last_error']}."
        fix = f"On {who}, Settings › Analyse on another Mac says what to do."
    elif rid and float(w.get("updated", 0)) > (created or 0) + 20 and rid not in (w.get("sees") or []):
        cause = f"OneDrive has not brought the request to {who} yet."
        fix = ("Check that OneDrive is running and up to date on both Macs (its menu-bar icon), that neither is paused, "
               "and that both are signed in to the same account.")
    elif (w.get("busy") and w.get("busy") != rid) or w.get("doing"):
        cause = f"{who} is busy with {w.get('doing') or 'another analysis'}."
        fix = "Wait for it to finish, or cancel that analysis on it."
    else:
        cause = f"{who} is on and sees the request but did not start it."
        fix = "Send the diagnostics to Abed."
    return {"who": who, "cause": cause, "fix": fix, "facts": facts}


def report_text(shared: Path | None, rid: str | None = None, created: float | None = None, log: Path | None = None) -> str:
    """Everything needed to see why the Macs do not work together, as text to send."""
    import platform

    lines = [f"Mitosight diagnostics, {time.strftime('%Y-%m-%d %H:%M:%S %Z')}", ""]
    d = diagnose(shared, rid, created)
    lines += [f"Likely cause: {d['cause']}", f"What to do: {d['fix']}", ""]
    lines += [f"- {f}" for f in d["facts"]]
    hw = hardware()
    lines += ["", "THIS MAC", f"- model: {hw.get('model')} / {hw.get('chip')} / id {hw['id'][:8]}…",
              f"- macOS {platform.mac_ver()[0] or platform.platform()}", f"- settings: {prefs()}",
              f"- listening loop: {LOOP['state']}{(' – ' + LOOP['reason']) if LOOP['reason'] else ''}"
              f"; last loop {ago(time.time() - LOOP['last_loop']) if LOOP['last_loop'] else 'never'}"
              f"; last check-in {ago(time.time() - LOOP['last_beat']) if LOOP['last_beat'] else 'never'}"
              f"; last problem: {LOOP['last_error'] or 'none'}"]
    if shared is not None:
        q = queue_dir(shared)
        lines += ["", f"SHARED FOLDER QUEUE ({q})"]
        try:
            files = sorted(q.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True) if q.is_dir() else []
        except OSError as e:
            files = []
            lines.append(f"- cannot list it: {explain_error(e)}")
        now = time.time()
        for p in files[:60]:
            try:
                stt = p.stat()
                cloud = " (only in the cloud)" if _dataless(p) else ""
                lines.append(f"- {p.name}: {stt.st_size} bytes, changed {ago(now - stt.st_mtime)}{cloud}")
            except OSError as e:
                lines.append(f"- {p.name}: {e}")
            if p.name.startswith("worker ") or p.name.endswith((".status.json", ".cancel.json")):
                rec = read_json(p)
                if isinstance(rec, dict):
                    rec = {k: v for k, v in rec.items() if k not in ("sees", "manifest", "settings", "images")}
                    lines.append(f"    {json.dumps(rec, default=str)[:600]}")
            elif p.name.endswith(".request.json"):
                rec = read_json(p) or {}
                lines.append(f"    job {rec.get('job')} from {rec.get('from')} for {rec.get('rel')}, "
                             f"{len(rec.get('images') or {})} images, version {rec.get('version')}")
    if log is not None and log.exists():
        try:
            tail = log.read_text(errors="replace").splitlines()[-80:]
            lines += ["", f"END OF THE LOG ({log})"] + tail
        except OSError:
            pass
    return "\n".join(lines)[:60000]
