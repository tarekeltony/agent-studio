"""Stop fix cycle 2 (07-Nov-2026, Codex review of ba6134d): containment is fail-closed, the tree is tracked through a
Job Object completion port (JOB_OBJECT_MSG_NEW_PROCESS / ACTIVE_PROCESS_ZERO) with the process-ID list and held
handles as the proof of an end, children spawned DURING the Stop are caught, Steer registers its launch hold under the
launch lock before it ends anything, and the tree works nested inside the service's own kill-on-close job.
The tree tests start REAL Windows processes. Run: python -m pytest tests -q"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from test_studio import H, c, create, events, wait  # noqa: F401
from test_stop_tree import SlowAdapter, Stub, _K32, ev_of, start_tree, until
from studio import adapters, server
from studio.orchestrator import Cancelled

WIN = os.name == "nt"
REPO = Path(__file__).resolve().parents[1]

# Every process writes its PID; the root keeps creating children (each with a grandchild) until 120 exist, so the
# tree is still growing while the Stop runs.
SPAWNER = r'''
import os, subprocess, sys, time
out, level = sys.argv[1], int(sys.argv[2])
open(os.path.join(out, f"p{os.getpid()}"), "w").close()
def spawn(lv):
    try:
        subprocess.Popen([sys.executable, "-I", __file__, out, str(lv)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=0x08000000)
    except OSError:
        pass
if level == 1:
    spawn(2)                 # every child has a grandchild
while level == 0 and len([n for n in os.listdir(out) if n.startswith("p")]) < 120:
    spawn(1)                 # the root keeps creating children, also while the Stop runs
    time.sleep(0.05)
time.sleep(120)
'''


class _K32Job(_K32):
    def __init__(self):
        super().__init__()
        from ctypes import wintypes
        self.k.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, self.ct.POINTER(wintypes.BOOL)]
        self._wt = wintypes

    def try_open(self, pid):
        return self.k.OpenProcess(0x00100000 | 0x1000, False, int(pid))

    def in_job(self, h, job):
        b = self._wt.BOOL()
        return bool(self.k.IsProcessInJob(h, job, self.ct.byref(b)) and b)


def survivors(out, job):
    """PIDs written by the tree that still name a RUNNING process inside this job (a reused PID outside it is not ours)."""
    k = _K32Job()
    left = []
    for f in Path(out).glob("p*"):
        h = k.try_open(f.name[1:])
        if h:
            try:
                if k.alive(h) and k.in_job(h, job):
                    left.append(f.name)
            finally:
                k.k.CloseHandle(h)
    return left


def start_spawner():
    out = Path(tempfile.mkdtemp(prefix="spawn-"))
    script = out / "spawn.py"
    script.write_text(SPAWNER, encoding="utf-8")
    tree = adapters.ProcessTree()
    proc = subprocess.Popen([sys.executable, "-I", str(script), str(out), "0"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=adapters.NOWIN | tree.creationflags)
    tree.adopt(proc)
    spec = adapters.CallSpec(agent="claude", brief={}, task_id="spawn-test", caller="studio")
    h = adapters.Handle(proc, spec, str(out / "ev.jsonl"), str(out / "brief.json"), lambda e: None, tree)
    return h, out


# ---------------------------------------------------------------- 1) fail-closed containment
@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_no_job_object_means_the_call_is_never_started(monkeypatch):
    monkeypatch.setattr(adapters.ProcessTree, "_create_job", lambda self: None)
    started = []
    monkeypatch.setattr(adapters.subprocess, "Popen", lambda *a, **kw: started.append(a))
    with pytest.raises(adapters.ContainmentError):
        adapters.ProcessTree()
    spec = adapters.CallSpec(agent="claude", brief={"objective": "x"}, task_id="contain-fail", caller="studio")
    with pytest.raises(adapters.ContainmentError) as ei:
        adapters.LiveAdapter().start(spec, lambda e: None)
    assert "was not started" in str(ei.value) and "CreateJobObject" in str(ei.value)
    assert not started, "a process was started although it could not be contained"


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_a_failed_assignment_kills_the_suspended_root_and_raises():
    tree = adapters.ProcessTree()
    tree._assign = lambda hproc: False
    proc = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"],
                            creationflags=adapters.NOWIN | tree.creationflags)
    try:
        with pytest.raises(adapters.ContainmentError):
            tree.adopt(proc)
        assert proc.poll() is not None, "the uncontained root was left running"
        assert not tree.tracked
    finally:
        if proc.poll() is None:
            proc.kill()
        tree.close()


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_a_failed_job_query_never_falls_back_to_the_root(monkeypatch):
    h, k, kids = start_tree(orphan=False)
    real = h.tree._members
    try:
        h.tree._members = lambda: None             # the job can no longer be queried
        assert h.tree.alive() is None and not h.exited()
        h.cancel()
        assert h.proc.wait(10) is not None          # the root is gone ...
        time.sleep(0.5)
        assert not h.exited(), "a failed job query was read as 'the tree ended'"   # ... still not confirmed
        # in the orchestrator the Stop stays unconfirmed while the job cannot be queried
        sid = create(mode="direct", coordinator="codex", request="Say hello.")
        wait(sid)
        r = server.mgr.runner(sid)
        monkeypatch.setattr(r, "settings", lambda: {"stop_verify_s": 0.3})
        with r.lock:
            r.handles["blind"] = h
            r.lingering.add("blind")
        r.cancel()
        time.sleep(1.5)
        assert r.stopping and r.stop_state["state"] == "unverified" and not ev_of(sid, "control.stopped")
        with pytest.raises(Cancelled):
            r.launch(None, None, "late", "late-step", 1)
        h.tree._members = real                     # the query works again: now the end is really checked
        until(lambda: ev_of(sid, "control.stopped"), timeout=15)
        assert h.tree.job is None and h.exited(), "a released (closed) tree must stay 'ended', not turn 'unknown'"
        assert not any(k.alive(x) for x in kids)
    finally:
        h.tree._members = real
        h.tree.terminate()


# ---------------------------------------------------------------- 2) completion port, children born during the Stop
@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_the_completion_port_announces_every_member_and_active_zero():
    h, k, kids = start_tree(orphan=False)
    try:
        until(lambda: h.tree.announced >= 3, timeout=10)     # root, child and grandchild via JOB_OBJECT_MSG_NEW_PROCESS
        assert len(h.tree._procs) >= 3 and not h.tree.zero_seen
        h.cancel()
        until(lambda: h.exited(), timeout=10)
        until(lambda: h.tree.zero_seen, timeout=5)           # JOB_OBJECT_MSG_ACTIVE_PROCESS_ZERO
        assert h.tree._members() == [] and not any(k.alive(x) for x in kids)
    finally:
        h.tree.terminate()


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_children_spawned_during_the_stop_itself_are_caught():
    h, out = start_spawner()
    try:
        until(lambda: len(list(out.glob("p*"))) >= 5, timeout=20)
        real_snapshot = h.tree.snapshot
        calls = []

        def slow_snapshot():                        # widen the gap between "list the members" and "terminate the job"
            real_snapshot()
            calls.append(h.tree.announced)          # processes created so far (JOB_OBJECT_MSG_NEW_PROCESS)
            time.sleep(0.4)                         # the tree keeps spawning inside this gap
        h.tree.snapshot = slow_snapshot
        h.cancel()
        h.tree.snapshot = real_snapshot
        born_during = calls[1] - calls[0] if len(calls) > 1 else 0
        until(lambda: h.exited(), timeout=20)
        assert born_during > 0, "no child was born during the Stop: the test did not exercise the race"
        assert not survivors(out, h.tree.job), "a process born during the Stop survived it"
        assert h.tree._members() == [] and h.tree.announced >= len(list(out.glob("p*")))
    finally:
        h.tree.terminate()


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_ended_needs_the_list_empty_and_every_held_handle_signalled():
    h, k, kids = start_tree(orphan=False)
    k2 = _K32Job()
    live = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(30)"], creationflags=adapters.NOWIN)
    try:
        # a held member whose handle is not signalled keeps the tree "not ended" even once the job list is empty
        with h.tree._mx:
            h.tree._procs[999999] = k2.open(live.pid)
        h.cancel()
        until(lambda: h.tree._members() == [] and h.tree._active() == 0, timeout=10)
        time.sleep(0.3)
        assert h.tree.alive() > 0 and not h.exited(), "ended was reported while a held handle was not signalled"
        live.kill()
        live.wait(10)
        until(lambda: h.exited(), timeout=5)
        assert not any(k.alive(x) for x in kids)
    finally:
        live.kill()
        h.tree.terminate()
    # an announced member that could not be opened and sent no exit message also keeps it "not ended"
    h, k, kids = start_tree(orphan=False)
    try:
        with h.tree._mx:
            h.tree._unheld.add(424242)
        h.cancel()
        until(lambda: h.tree._members() == [], timeout=10)
        time.sleep(0.3)
        assert not h.exited(), "ended was reported while an announced member was unaccounted for"
        with h.tree._mx:
            h.tree._unheld.clear()
        until(lambda: h.exited(), timeout=5)
    finally:
        h.tree.terminate()


# ---------------------------------------------------------------- 3) Steer: hold registered before anything is ended
def test_steer_holds_every_dispatch_until_the_old_tree_ended(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    slow = SlowAdapter()
    monkeypatch.setattr(r.mgr, "adapter", slow)
    r.cancelled = False
    old = Stub()
    seen_at_cancel = {}
    real_cancel = old.cancel

    def cancel():
        seen_at_cancel["held"] = "w-old" in r.held   # the hold must already be in place when the tree is ended
        real_cancel()
    old.cancel = cancel
    with r.lock:
        r.handles["w-old"] = old
    monkeypatch.setattr(r, "running_work", lambda target="all": {"w-old": old})
    r.mandate = {"goal": "x", "members": ["claude"], "since": time.time(), "rounds": 1, "stopped": False,
                 "max_rounds": 6, "minutes": 30}
    res = {}
    try:
        r.steer("new direction")
        assert seen_at_cancel.get("held") is True, "the old tree was ended before the launch hold was registered"
        # the old call returns and is forgotten everywhere else: the hold must NOT depend on lingering/handles
        with r.lock:
            r.handles.pop("w-old", None)
            r.lingering.discard("w-old")
        t1 = threading.Thread(target=lambda: res.setdefault("work", r.launch(None, None, "w-new", "s-work2-claude", 1)))
        t2 = threading.Thread(target=lambda: res.setdefault("other", r.launch(None, None, "o-new", "s-group-codex", 1)))
        t1.start()
        t2.start()
        time.sleep(1.2)
        assert not slow.made, "a dispatch started before the steered tree had ended"
        assert ev_of(sid, "dispatch.held") and old.kills >= 2, "the held tree was not terminated again while waiting"
        old.gone.set()                               # the old tree is finally seen to end
        t1.join(5)
        t2.join(5)
        assert res.get("work") in slow.made and res.get("other") in slow.made and "w-old" not in r.held
    finally:
        r.mandate = None
        with r.lock:
            r.handles.clear()
            r.held.clear()


def test_a_full_stop_also_registers_its_hold_before_ending_anything(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    monkeypatch.setattr(r, "settings", lambda: {"stop_verify_s": 5})
    old = Stub()
    seen = {}
    real_cancel = old.cancel

    def cancel():
        seen.setdefault("held", "s-old" in r.held and r.stopping)
        real_cancel()
    old.cancel = cancel
    with r.lock:
        r.handles["s-old"] = old
    r.cancel()
    assert seen.get("held") is True
    with r.lock:                                     # the call returned and was dropped: the hold stays
        r.handles.pop("s-old", None)
    time.sleep(0.5)
    assert r.stopping and "s-old" in r.held and not ev_of(sid, "control.stopped")
    old.gone.set()
    until(lambda: ev_of(sid, "control.stopped"), timeout=10)


# ---------------------------------------------------------------- nested in the service's own job
NESTED = r'''
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, sys.argv[1])
os.environ["STUDIO_DATA"] = sys.argv[2]
from studio import lifecycle, adapters
res = {"outer": lifecycle.contain_in_job(), "outer_state": lifecycle.STATE["job"]}
out = tempfile.mkdtemp(prefix="nested-")
kid = os.path.join(out, "kid.py")
open(kid, "w").write(r"""
import ctypes, os, subprocess, sys, time
from ctypes import wintypes as wt
level, out = int(sys.argv[1]), sys.argv[2]
open(os.path.join(out, f"p{os.getpid()}"), "w").close()
if level == 1:
    try:      # breakaway is not allowed by either job
        subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"], creationflags=0x01000000 | 0x08000000)
        open(os.path.join(out, "breakaway"), "w").write("allowed")
    except OSError as ex:
        open(os.path.join(out, "breakaway"), "w").write("denied")
    # a CLI that makes its own job and puts its child in it
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wt.HANDLE
    k.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    own = k.CreateJobObjectW(None, None)
    p = subprocess.Popen([sys.executable, "-I", __file__, "2", out], creationflags=0x08000000)
    ok = k.AssignProcessToJobObject(own, int(p._handle))
    open(os.path.join(out, "ownjob"), "w").write("ok" if ok else f"failed {ctypes.get_last_error()}")
elif level == 0:
    subprocess.Popen([sys.executable, "-I", __file__, "1", out], creationflags=0x08000000)
time.sleep(120)
""")
tree = adapters.ProcessTree()
proc = subprocess.Popen([sys.executable, "-I", kid, "0", out], creationflags=adapters.NOWIN | tree.creationflags)
tree.adopt(proc)
t0 = time.time()
while not (os.path.exists(os.path.join(out, "ownjob")) and len([n for n in os.listdir(out) if n.startswith("p")]) >= 3):
    if time.time() - t0 > 30:
        break
    time.sleep(0.05)
res["members_before"] = len(tree._members() or [])
res["breakaway"] = open(os.path.join(out, "breakaway")).read() if os.path.exists(os.path.join(out, "breakaway")) else "?"
res["ownjob"] = open(os.path.join(out, "ownjob")).read() if os.path.exists(os.path.join(out, "ownjob")) else "?"
tree.terminate()
t0 = time.time()
while tree.alive() != 0 and time.time() - t0 < 20:
    time.sleep(0.05)
res["ended"] = tree.alive() == 0
import ctypes
from ctypes import wintypes as wt
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.OpenProcess.restype = wt.HANDLE
k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
k.IsProcessInJob.argtypes = [wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.BOOL)]
left = []
for n in os.listdir(out):
    if n.startswith("p"):
        h = k.OpenProcess(0x00100000 | 0x1000, False, int(n[1:]))
        b = wt.BOOL()
        if h and k.WaitForSingleObject(h, 0) == 0x102 and k.IsProcessInJob(h, tree.job, ctypes.byref(b)) and b:
            left.append(n)
res["survivors"] = left
res["pids"] = len([n for n in os.listdir(out) if n.startswith("p")])
print(json.dumps(res))
'''


@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_the_tree_works_nested_inside_the_service_kill_on_close_job(tmp_path):
    script = tmp_path / "nested.py"
    script.write_text(NESTED, encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    p = subprocess.run([sys.executable, "-I", str(script), str(REPO), str(data)], capture_output=True, text=True,
                       timeout=90, creationflags=adapters.NOWIN)
    assert p.returncode == 0, p.stderr[-1500:]
    res = json.loads(p.stdout.strip().splitlines()[-1])
    assert res["outer"] is True and "kill-on-close" in res["outer_state"], res      # same as the live service
    assert res["pids"] >= 3 and res["members_before"] >= 3, res
    assert res["breakaway"] == "denied", res                 # a CLI cannot leave the job
    assert res["ownjob"] == "ok", res                        # a CLI's own job nests inside ours
    assert res["ended"] is True and res["survivors"] == [], res


# ---------------------------------------------------------------- fix cycle 3 (Codex review of f773bf8)
@pytest.mark.skipif(not WIN, reason="Windows Job Object")
def test_unprocessed_port_message_or_failed_membership_check_never_confirms_the_stop():
    h, k, kids = start_tree(orphan=False)
    tree = h.tree

    class NoMembership:                    # IsProcessInJob fails; everything else is the real kernel32
        def __init__(self, real):
            self.real = real

        def __getattr__(self, name):
            return getattr(self.real, name)

        @staticmethod
        def IsProcessInJob(*a):
            return 0
    real = tree._k32
    try:
        until(lambda: tree.announced >= 3, timeout=10)
        # a message dequeued but not processed yet: no reading may complete meanwhile
        got = {}
        with tree._port_lock:
            t = threading.Thread(target=lambda: got.setdefault("n", tree.count()))
            t.start()
            time.sleep(0.3)
            assert "n" not in got, "a check completed while a port message was still being processed"
        t.join(5)
        assert got.get("n", 0) >= 3
        with tree._mx:                     # forget the held handles, so every member is classified again
            for x in tree._procs.values():
                real.CloseHandle(x)
            tree._procs.clear()
        tree._k32 = NoMembership(real)
        assert tree.alive() and len(tree._unsure) >= 3, "a member whose membership check failed was dropped"
        assert not h.exited()
        held = list(tree._unsure.values())
        tree._k32 = real
        tree.terminate()                   # (TerminateJobObject on the real kernel32)
        tree._k32 = NoMembership(real)     # the check still fails: only signalled handles may end the tree
        until(lambda: h.exited(), timeout=15)
        assert not tree._unsure and not any(k.alive(x) for x in kids)
        assert held
    finally:
        tree._k32 = real
        tree.terminate()


def test_a_work_call_prepared_before_a_steer_is_not_launched_with_the_old_direction(monkeypatch):
    sid = create(mode="direct", coordinator="codex", request="Say hello.")
    wait(sid)
    r = server.mgr.runner(sid)
    slow = SlowAdapter()
    monkeypatch.setattr(r.mgr, "adapter", slow)
    monkeypatch.setattr(r, "running_work", lambda target="all": {})
    r.cancelled = False
    r.mandate = {"goal": "x", "members": ["claude"], "since": time.time(), "rounds": 1, "stopped": False,
                 "max_rounds": 6, "minutes": 30}
    try:
        with r.lock:
            prepared = ("claude", r.steer_gen.get("claude", 0))    # what call() records with the brief
        r.steer("new direction")
        with pytest.raises(Cancelled):
            r.launch(None, None, "w-stale", "s-work1-claude", 1, prepared=prepared)
        assert not slow.made, "a call prepared before the Steer was launched with the old direction"
        assert "w-stale" in r.steered and "claude" in r.reopen     # re-dispatched with the Steer, not failed
        assert any(m.get("steer") and "claude" not in m.get("delivered", []) for m in r.inbox)
        fresh = ("claude", r.steer_gen["claude"])                  # prepared after the Steer: starts
        assert r.launch(None, None, "w-new", "s-work2-claude", 1, prepared=fresh) in slow.made
    finally:
        r.mandate = None
        with r.lock:
            r.handles.clear()
            r.held.clear()
