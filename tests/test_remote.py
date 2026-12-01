"""Analysing on another Mac through a shared folder: the asking Mac and the working Mac are
simulated in one process by switching the computer name."""
import shutil
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipfucci import remote  # noqa: E402
from pipfucci.demo import make_demo  # noqa: E402
from pipfucci.experiment import Cancelled, Experiment  # noqa: E402


def as_mac(name, hw_id=None, computer=None):
    remote._hw_cache[:] = [{"id": hw_id or "uuid-" + name, "name": name, "computer": computer or name,
                            "model": name, "chip": ""}]


@pytest.fixture()
def shared(tmp_path):
    d = tmp_path / "OneDrive" / "Lab"
    make_demo(d / "Exp 1", wells={"B2": "slow"}, n_frames=13)
    return d.resolve()


def test_request_runs_on_the_other_mac_and_results_arrive(shared):
    folder = shared / "Exp 1"
    as_mac("MacBook")
    exp = Experiment(folder)
    exp.settings.experiment_name = "Palbo run"
    rid = remote.submit(exp, "analysis", shared)
    assert remote.pending(shared, "Exp 1")["id"] == rid
    assert remote.next_request(shared, "MacBook") is None  # never your own request

    as_mac("Mac mini")
    remote.heartbeat(shared, None, 8)
    req = remote.next_request(shared, "Mac mini")
    assert req["id"] == rid and req["settings"]["experiment_name"] == "Palbo run"
    seen = []
    remote.process(req, shared, lambda **kw: seen.append(kw.get("stage")), threading.Event(), 1)
    st = remote.read_json(remote.queue_dir(shared) / f"{rid}.status.json")
    assert st["state"] == "done" and st["host"] == "Mac mini" and st["manifest"]["files"]["cells.pkl"]
    assert st["manifest"]["masks"] and any(seen)
    assert remote.next_request(shared, "Mac mini") is None  # taken

    as_mac("MacBook")
    ws = remote.workers(shared)
    assert ws[0]["name"] == "Mac mini" and ws[0]["online"]
    reports = []
    remote.wait(folder, shared, rid, lambda **kw: reports.append(kw), threading.Event())
    fresh = Experiment(folder)
    assert fresh.has_results and fresh.settings.experiment_name == "Palbo run"
    assert remote.pending(shared, "Exp 1")["id"] == rid  # done but not loaded yet
    remote.mark_loaded(shared, rid)
    assert remote.pending(shared, "Exp 1") is None


def test_results_are_awaited_until_the_sync_brings_them(shared, tmp_path):
    folder = shared / "Exp 1"
    as_mac("MacBook")
    rid = remote.submit(Experiment(folder), "analysis", shared)
    as_mac("Mac mini")
    remote.process(remote.next_request(shared, "Mac mini"), shared, lambda **kw: None, threading.Event(), 1)
    # the asking Mac's copy has not received the new cells table yet
    cells = folder / "PIP-FUCCI results" / "cells.pkl"
    real = cells.read_bytes()
    cells.write_bytes(b"old")
    as_mac("MacBook")
    reports, cancel = [], threading.Event()

    def arrive():
        cells.write_bytes(real)

    timer = threading.Timer(2.5, arrive)
    timer.start()
    remote.wait(folder, shared, rid, lambda **kw: reports.append(kw), cancel)
    assert any("Getting the results" in (r.get("stage") or "") for r in reports)
    assert Experiment(folder).has_results


def test_cancel_before_and_during(shared):
    folder = shared / "Exp 1"
    as_mac("MacBook")
    rid = remote.submit(Experiment(folder), "analysis", shared)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        remote.wait(folder, shared, rid, lambda **kw: None, cancel)
    assert (remote.queue_dir(shared) / f"{rid}.cancel.json").exists()
    as_mac("Mac mini")
    assert remote.next_request(shared, "Mac mini") is None  # cancelled before it was taken
    assert remote.read_json(remote.queue_dir(shared) / f"{rid}.status.json")["state"] == "cancelled"
    # cancelled while running: the working Mac stops
    as_mac("MacBook")
    rid2 = remote.submit(Experiment(folder), "analysis", shared)
    as_mac("Mac mini")
    req = remote.next_request(shared, "Mac mini")
    remote.write_json(remote.queue_dir(shared) / f"{rid2}.cancel.json", {"id": rid2})
    with pytest.raises(Cancelled):
        remote.process(req, shared, lambda **kw: None, threading.Event(), 1)
    assert remote.read_json(remote.queue_dir(shared) / f"{rid2}.status.json")["state"] == "cancelled"


def test_failure_is_reported_to_the_asking_mac(shared, monkeypatch):
    folder = shared / "Exp 1"
    as_mac("MacBook")
    rid = remote.submit(Experiment(folder), "analysis", shared)
    as_mac("Mac mini")

    def boom(self, **kw):
        raise RuntimeError("out of disk space")

    monkeypatch.setattr(Experiment, "run", boom)
    with pytest.raises(RuntimeError):
        remote.process(remote.next_request(shared, "Mac mini"), shared, lambda **kw: None, threading.Event(), 1)
    as_mac("MacBook")
    with pytest.raises(RuntimeError, match="On Mac mini: out of disk space"):
        remote.wait(folder, shared, rid, lambda **kw: None, threading.Event())
    assert remote.pending(shared, "Exp 1") is None


def test_experiments_outside_the_shared_folder_stay_here(shared, tmp_path, monkeypatch):
    monkeypatch.setattr(remote, "prefs", lambda: {"shared": str(shared), "run_on": "remote", "worker": False})
    as_mac("MacBook")
    inside = Experiment(shared / "Exp 1")
    other = tmp_path / "Desktop exp"
    shutil.copytree(shared / "Exp 1", other)
    assert remote.plan(inside)["rel"] == "Exp 1"
    assert remote.plan(Experiment(other)) is None
    info = remote.plan_info(Experiment(other))
    assert not info["use"] and "not inside the shared folder" in info["why"]
    monkeypatch.setattr(remote, "prefs", lambda: {"shared": str(shared), "run_on": "here", "worker": False})
    assert remote.plan(inside) is None


def test_two_macs_with_the_same_name_still_find_each_other(shared):
    """She copied the MacBook onto the Mac mini, so both are called "Sara's Mac": the hardware id tells them apart."""
    folder = shared / "Exp 1"
    as_mac("Mac mini (M4)", "uuid-mini", "Sara's Mac")
    remote.heartbeat(shared, None, 10)
    as_mac("MacBook Air (M1)", "uuid-air", "Sara's Mac")
    rid = remote.submit(Experiment(folder), "analysis", shared)
    assert [w["name"] for w in remote.others(shared)] == ["Mac mini (M4)"]
    assert remote.next_request(shared) is None
    as_mac("Mac mini (M4)", "uuid-mini", "Sara's Mac")
    assert remote.next_request(shared)["id"] == rid
    # the Mac mini never "follows" the MacBook's request itself (that kept it busy, waiting for itself)
    assert remote.pending(shared, "Exp 1") is None
    as_mac("MacBook Air (M1)", "uuid-air", "Sara's Mac")
    assert remote.pending(shared, "Exp 1")["id"] == rid


def test_old_heartbeat_file_is_replaced(shared):
    q = remote.queue_dir(shared, create=True)
    remote.write_json(q / "worker Sara's Mac mini.json", {"name": "Sara's Mac mini", "updated": 1.0})
    as_mac("Mac mini (M4)", "uuid-mini", "Sara's Mac mini")
    remote.heartbeat(shared, None, 10)
    ws = remote.workers(shared)
    assert [w["name"] for w in ws] == ["Mac mini (M4)"] and ws[0]["me"] and ws[0]["id"] == "uuid-mini"


def test_the_working_mac_waits_for_every_image(shared):
    folder = shared / "Exp 1"
    as_mac("MacBook")
    exp = Experiment(folder)
    rid = remote.submit(exp, "analysis", shared)
    req = remote.read_json(remote.queue_dir(shared) / f"{rid}.request.json")
    assert len(req["images"]) == exp.index["n_files"] and all(v > 0 for v in req["images"].values())
    # one image is still on its way through OneDrive
    rel = sorted(req["images"])[5]
    img = folder / rel
    data = img.read_bytes()
    img.write_bytes(data[:100])
    stages = []
    timer = threading.Timer(1.5, lambda: img.write_bytes(data))
    timer.start()
    as_mac("Mac mini")
    cancel = threading.Event()
    remote.ensure_images(folder, req["images"], lambda **kw: stages.append(kw), cancel, "Mac mini")
    timer.join()
    assert stages and "Waiting for the images" in stages[0]["stage"] and stages[0]["total"] == len(req["images"])
    # never arriving: cancel stops the wait
    img.write_bytes(data[:100])
    cancel.set()
    with pytest.raises(Cancelled):
        remote.ensure_images(folder, req["images"], lambda **kw: None, cancel, "Mac mini")
    img.write_bytes(data)


def test_waiting_message_says_what_the_request_waits_for(shared):
    folder = shared / "Exp 1"
    as_mac("MacBook Air (M1)", "uuid-air")
    rid = remote.submit(Experiment(folder), "analysis", shared)
    created = remote.read_json(remote.queue_dir(shared) / f"{rid}.request.json")["created"]
    msg, who = remote.waiting_message(shared, rid, created)
    assert "Run analyses sent from my other Macs" in msg
    as_mac("Mac mini (M4)", "uuid-mini")
    remote.heartbeat(shared, None, 10, doing="an analysis of Exp 2")
    as_mac("MacBook Air (M1)", "uuid-air")
    msg, who = remote.waiting_message(shared, rid, created - 60)  # the Mac mini already sees it
    assert who == "Mac mini (M4)" and "busy with an analysis of Exp 2" in msg
    msg, _ = remote.waiting_message(shared, "20990101-000000-ffff", created - 60)  # not brought over yet
    assert "Waiting for OneDrive to bring the request" in msg


def test_hardware_names():
    assert remote.hardware_label("Mac mini", "Apple M4") == "Mac mini (M4)"
    assert remote.hardware_label("MacBook Air", "Apple M1") == "MacBook Air (M1)"
    assert remote.hardware_label("Mac Studio", "Apple M2 Max") == "Mac Studio (M2 Max)"
    assert remote.hardware_label("MacBook Pro", "Quad-Core Intel Core i7") == "MacBook Pro (Intel)"


def test_both_macs_meet_at_the_top_of_the_onedrive(tmp_path):
    root = tmp_path / "Library" / "CloudStorage" / "OneDrive-McGillUniversity"
    (root / "IP3-35 for new app" / "Exp").mkdir(parents=True)
    (root / "Other").mkdir()
    a = remote.shared_dir(str(root / "IP3-35 for new app"))  # the MacBook picked a subfolder
    b = remote.shared_dir(str(root / "Other"))  # the Mac mini another one
    assert a == b == root.resolve()
    assert remote.rel_of(root / "IP3-35 for new app" / "Exp", a) == "IP3-35 for new app/Exp"
    assert remote.sync_root(tmp_path / "Dropbox" / "Lab") == tmp_path / "Dropbox" / "Lab"  # elsewhere: as chosen


def test_a_request_nobody_starts_is_stopped_with_a_reason(shared, monkeypatch):
    monkeypatch.setattr(remote, "NO_PICKUP_S", 1)
    monkeypatch.setattr(remote, "POLL_S", 0.2)
    as_mac("MacBook Air (M1)", "uuid-air")
    rid = remote.submit(Experiment(shared / "Exp 1"), "analysis", shared)
    with pytest.raises(remote.Stalled) as e:
        remote.wait(shared / "Exp 1", shared, rid, lambda **kw: None, threading.Event())
    assert "No other Mac has checked in" in e.value.info["cause"] and "Mac mini" in e.value.info["fix"]
    assert (remote.queue_dir(shared) / f"{rid}.cancel.json").exists()
    # the Mac mini, coming up later, does not start it
    as_mac("Mac mini (M4)", "uuid-mini")
    assert remote.next_request(shared) is None
    assert remote.read_json(remote.queue_dir(shared) / f"{rid}.status.json")["state"] == "cancelled"


def test_diagnosis_names_the_likely_cause(shared):
    as_mac("Mac mini (M4)", "uuid-mini")
    remote.LOOP.update({"last_error": "PermissionError: [Errno 1] Operation not permitted", "error_at": __import__("time").time()})
    remote.heartbeat(shared, None, 10)
    remote.LOOP.update({"last_error": None, "error_at": None})
    as_mac("MacBook Air (M1)", "uuid-air")
    rid = remote.submit(Experiment(shared / "Exp 1"), "analysis", shared)
    d = remote.diagnose(shared, rid, __import__("time").time())
    assert d["who"] == "Mac mini (M4)" and "problem with the shared folder" in d["cause"]
    assert any("Mac mini (M4)" in f and "Operation not permitted" in f for f in d["facts"])
    text = remote.report_text(shared, rid, __import__("time").time())
    assert "Likely cause" in text and "SHARED FOLDER QUEUE" in text and f"{rid}.request.json" in text
    assert "PermissionError" in remote.explain_error(PermissionError(1, "x")) or "Privacy" in remote.explain_error(PermissionError(1, "x"))


def test_older_mac_with_the_same_name_is_not_mistaken_for_this_one(shared):
    import time as _t

    q = remote.queue_dir(shared, create=True)
    remote.write_json(q / "worker Isabella's Mac.json", {"name": "Isabella's Mac", "updated": _t.time()})  # old version
    as_mac("MacBook Air (M1)", "uuid-air", "Isabella's Mac")
    remote.LOOP["state"] = "off"  # this Mac is not listening, so the fresh record is the other Mac
    assert [w["name"] for w in remote.others(shared)] == ["Isabella's Mac"]


def test_a_mac_that_stopped_listening_says_so(shared):
    import time as _t

    as_mac("Mac mini (M4)", "uuid-mini")
    remote.heartbeat(shared, None, 10, listening=False, reason="“Run analyses sent from my other Macs” was turned off")
    as_mac("MacBook Air (M1)", "uuid-air")
    rid = remote.submit(Experiment(shared / "Exp 1"), "analysis", shared)
    d = remote.diagnose(shared, rid, _t.time())
    assert "not listening" in d["cause"] and "turned off" in d["cause"]
    msg, who = remote.waiting_message(shared, rid, _t.time())
    assert who == "Mac mini (M4)" and "not listening" in msg


def test_slow_cloud_reads_are_retried(monkeypatch):
    from pipfucci import io_incucyte as io

    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise OSError(60, "Operation timed out")
        return "image"

    assert io.patiently(flaky, waits=(0, 0, 0)) == "image" and len(calls) == 3
    with pytest.raises(FileNotFoundError):  # other errors are not waited for
        io.patiently(lambda: (_ for _ in ()).throw(FileNotFoundError(2, "gone")), waits=(0, 0))


def test_saves_at_the_same_moment_do_not_collide(tmp_path):
    from pipfucci.settings import load_json, save_json

    errors = []

    def save(i):
        try:
            for k in range(30):
                save_json(tmp_path / "recent.json", {"who": i, "k": k})
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    th = [threading.Thread(target=save, args=(i,)) for i in range(6)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert not errors and load_json(tmp_path / "recent.json")["k"] == 29
    assert not list(tmp_path.glob(".*.tmp"))
