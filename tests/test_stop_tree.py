"""Stop fix cycle 1 (07-Nov-2026, Codex review of 182850a): the whole process tree is tracked by a Windows Job Object,
a time limit never lifts the Stop, and the launch decision and the registration of a new process share one lock.
The tree tests start REAL Windows processes (a root, a child and a grandchild). Run: python -m pytest tests -q"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from test_studio import H, c, create, events, wait  # noqa: F401
from studio import adapters, server
from studio.orchestrator import Cancelled

WIN = os.name == "nt"
TREE = r'''
import os, subprocess, sys, time
level, out = int(sys.argv[1]), sys.argv[2]
with open(os.path.join(out, f"pid{level}"), "w") as f:
    f.write(str(os.getpid()))
if level < 2:
    subprocess.Popen([sys.executable, "-I", __file__, str(level + 1), out], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
if level == 0 and len(sys.argv) > 3:
    time.sleep(0.5)
    sys.exit(0)          # the root leaves: child and grandchild live on, orphaned, holding none of its pipes
time.sleep(120)
'''


def until(fn, timeout=25, step=0.05):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("condition not reached")


def ev_of(sid, typ):
    return [e for e in events(sid) if e["type"] == typ]


class _K32:
    """Process liveness by HANDLE (opened while the process is known to be ours, so a reused PID cannot fool it)."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.OpenProcess.restype = wintypes.HANDLE
        self.k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.k.WaitForSingleObject.restype = wintypes.DWORD
        self.k.CloseHandle.argtypes = [wintypes.HANDLE]

    def open(self, pid):
        h = self.k.OpenProcess(0x00100000 | 0x1000, False, int(pid))   # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        assert h, f"cannot open pid {pid}"
        return h

    def alive(self, h):
        return self.k.WaitForSingleObject(h, 0) == 0x102                # WAIT_TIMEOUT: still running


def start_tree(orphan=True):
    out = Path(tempfile.mkdtemp(prefix="tree-"))
    script = out / "tree.py"
    script.write_text(TREE, encoding="utf-8")
    tree = adapters.ProcessTree()
    args = [sys.executable, "-I", str(script), "0", str(out)] + (["orphan"] if orphan else [])
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                            creationflags=adapters.NOWIN | tree.creationflags)
    tree.adopt(proc)
    k = _K32()
    pids = until(lambda: all((out / f"pid{i}").exists() and (out / f"pid{i}").read_text() for i in range(3))
                 and [int((out / f"pid{i}").read_text()) for i in range(3)])
    handles = [k.open(p) for p in pids[1:]]          # child and grandchild
    spec = adapters.CallSpec(agent="claude", brief={}, task_id="tree-test", caller="studio")
    h = adapters.Handle(proc, spec, str(out / "ev.jsonl"), str(out / "brief.json"), lambda e: None, tree)
    return h, k, handles


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_job_object_sees_children_and_grandchildren_after_the_root_exited():
    h, k, kids = start_tree(orphan=True)
    try:
        assert h.tree_tracked, h.tree.error
        h.wait()                                       # the root exited and its pipes closed ...
        assert h.proc.poll() is not None
        assert all(k.alive(x) for x in kids)           # ... while child and grandchild still run
        assert h.tree.alive() >= 2 and not h.exited(), "the tree was reported ended while two processes still ran"
        h.cancel()
        until(lambda: h.exited(), timeout=10)
        assert h.tree.alive() == 0
        assert not any(k.alive(x) for x in kids), "a child or grandchild survived the Stop"
    finally:
        h.tree.terminate()


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_cancel_ends_the_tree_by_job_handle_never_by_pid(monkeypatch):
    bystander = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"],
                                 creationflags=adapters.NOWIN)
    h, k, kids = start_tree(orphan=False)
    ran = []
    real_run = subprocess.run
    monkeypatch.setattr(adapters.subprocess, "run", lambda *a, **kw: ran.append(a) or real_run(*a, **kw))
    try:
        assert h.tree_tracked and h.tree.alive() >= 3
        h.cancel()
        until(lambda: h.exited(), timeout=10)
        assert not ran, "taskkill by PID was used although the tree is tracked by its job"
        assert not any(k.alive(x) for x in kids) and h.proc.wait(5) is not None
        assert bystander.poll() is None, "a process outside the job was touched"
        # untracked fallback: once the root has exited its PID may belong to someone else, so it is never targeted
        h2 = adapters.Handle(bystander, h.spec, h.ev_path, h.brief_path, lambda e: None, None)
        h2.proc = subprocess.Popen([sys.executable, "-I", "-c", "pass"], creationflags=adapters.NOWIN)
        h2.proc.wait(10)
        h2.cancel()
        assert not ran, "taskkill targeted the PID of a process that had already exited"
    finally:
        h.tree.terminate()
        bystander.kill()


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_stop_is_confirmed_only_when_the_real_tree_is_empty():
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    h, k, kids = start_tree(orphan=True)
    try:
        h.wait()
        with r.lock:
            r.handles["tree-test"] = h
            r.lingering.add("tree-test")              # returned, tree still alive
        r.cancel()
        done = until(lambda: ev_of(sid, "control.stopped"), timeout=20)[0]
        assert not any(k.alive(x) for x in kids), "the stop was confirmed while a grandchild still ran"
        assert done["meta"]["verified"] is True and "tree-test" in done["meta"]["ended"]
        assert not r.stopping and "tree-test" not in r.handles
    finally:
        h.tree.terminate()


class Stub:
    """A call whose process tree does not end until the test lets it."""

    def __init__(self, ends_on_cancel=False):
        self.cancelled, self.kills, self.gone = False, 0, threading.Event()
        self.ends_on_cancel = ends_on_cancel

    def cancel(self):
        self.cancelled = True
        self.kills += 1
        if self.ends_on_cancel:
            self.gone.set()

    def exited(self):
        return self.gone.is_set()

    def wait(self):
        self.gone.wait(30)
        return {"transport": "cancelled", "task_status": "cancelled"}


def test_a_time_limit_never_lifts_the_stop(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    monkeypatch.setattr(r, "settings", lambda: {"stop_verify_s": 0.3, "stop_give_up_s": 0.5})
    stub = Stub()
    with r.lock:
        r.handles["stuck"] = stub
        r.lingering.add("stuck")                        # its call returned; the tree has not ended
    r.cancel()
    time.sleep(2.5)                                     # far past both the verify and the old give-up limit
    assert r.stopping, "the time limit lifted the stop while a process still ran"
    assert r.stop_state["state"] == "unverified" and r.stop_state["waiting"] == ["stuck"]
    assert not ev_of(sid, "control.stopped")
    assert not any(e["meta"].get("final") for e in ev_of(sid, "control.stop_unverified")), "new work was allowed again"
    assert stub.kills >= 3, "the remaining tree was not terminated again"
    with pytest.raises(Cancelled):
        r.launch(None, None, "late", "late-step", 1)
    with pytest.raises(ValueError):
        r.steer("new direction")
    stub.gone.set()                                     # the tree finally ends
    until(lambda: ev_of(sid, "control.stopped"), timeout=10)
    assert not r.stopping and r.stop_state["state"] == "stopped" and r.stop_state["verified"]


class SlowAdapter:
    """start() takes a while, so a Stop lands while the process is being created."""

    def __init__(self):
        self.entered, self.made = threading.Event(), []

    def start(self, spec, on_event):
        self.entered.set()
        time.sleep(0.4)
        h = Stub(ends_on_cancel=True)
        self.made.append(h)
        return h


def test_a_stop_during_a_launch_never_misses_the_new_process(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    slow = SlowAdapter()
    monkeypatch.setattr(r.mgr, "adapter", slow)
    res = {}

    def go():
        try:
            res["h"] = r.launch(None, None, "race-1", "race-step", 1)
        except Cancelled:
            res["h"] = None
    t = threading.Thread(target=go)
    t.start()
    slow.entered.wait(5)
    r.cancel()                                          # pressed while the process is being created
    t.join(5)
    assert res["h"] is slow.made[0]
    r.returned("race-1", res["h"])                      # what call() does once the call returns
    assert res["h"].cancelled, "a process started during the Stop was not in its snapshot and kept running"
    until(lambda: ev_of(sid, "control.stopped"), timeout=10)
    # after the Stop: every dispatch is refused at launch and the adapter is never asked to start anything
    n = len(slow.made)
    with r.lock:
        r.stopping = True
    with pytest.raises(Cancelled):
        r.launch(None, None, "race-2", "race-step", 1)
    with r.lock:
        r.stopping = False
    assert len(slow.made) == n


def test_stop_mandate_refuses_every_new_work_dispatch(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    slow = SlowAdapter()
    monkeypatch.setattr(r.mgr, "adapter", slow)
    r.cancelled = False
    r.mandate = {"goal": "x", "members": ["claude"], "since": time.time(), "rounds": 1, "stopped": False,
                 "max_rounds": 6, "minutes": 30}
    try:
        assert r.stop_mandate() is True
        with pytest.raises(Cancelled):
            r.launch(None, None, "w", f"{sid[-6:]}-g1-work2-claude", 1)
        with pytest.raises(Cancelled):
            r.launch(None, None, "w2", f"{sid[-6:]}-g1-work2-claude-codex", 1)   # a substitute for the same turn
        assert not slow.made, "a work turn started after Stop mandate"
        h = r.launch(None, None, "retry", f"{sid[-6:]}-g1-work2-claude-retry-ab12", 1)  # Tarek's own retry still runs
        assert h is slow.made[0]
    finally:
        r.mandate = None
        with r.lock:
            r.handles.clear()


def test_a_steered_turn_restarts_only_after_its_old_tree_ended(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    slow = SlowAdapter()
    monkeypatch.setattr(r.mgr, "adapter", slow)
    r.cancelled = False
    old = Stub()
    old.cancel()                                        # interrupted by a Steer; its tree has not ended yet
    old.kills = 0
    with r.lock:
        r.handles["old"] = old
        r.lingering.add("old")
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("h", r.launch(None, None, "new", "s-work2-claude", 1)))
    r.mandate = {"goal": "x", "members": ["claude"], "since": time.time(), "rounds": 1, "stopped": False,
                 "max_rounds": 6, "minutes": 30}
    try:
        t.start()
        time.sleep(1.0)
        assert not slow.made, "the steered turn restarted while its old process tree still ran"
        assert old.kills >= 1 and ev_of(sid, "dispatch.held")
        old.gone.set()
        t.join(5)
        assert res["h"] is slow.made[0] and "old" not in r.handles
    finally:
        r.mandate = None
        with r.lock:
            r.handles.clear()
