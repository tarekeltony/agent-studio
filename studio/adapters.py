"""Agent adapters. The ONLY place that launches processes.

LiveAdapter runs ~/.ai-context/scripts/ask_peer.py as a direct child of this service (never one agent launching
another: an agy-launched Codex hit 'CreateProcessAsUserW failed: 5' because Codex's sandbox cannot create its
restricted child inside agy's restricted process). ask_peer keeps every safety check: sensitive-data screen,
execution-boundary check, narrow tool lockdown, recursion block, timeout kill_tree, tripwire, redacted log.

Commands are argument lists built from validated options. There is no shell and no free-form command input.
"""
import json
import re
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from . import config

NOWIN = 0x08000000
CREATE_SUSPENDED = 0x00000004
VALID_MODES = {"read", "work", "full"}


class ProcessTree:
    """The whole process tree of one call, tracked by a Windows Job Object (standard library ctypes only).

    The root is started SUSPENDED, put in a new job, then resumed, so every child and grandchild it ever creates is in
    the job from birth. The job is held by handle, not by PID, so a reused PID can never be mistaken for ours or be
    terminated by us. ``alive()`` is the number of processes still in the job (0 = the whole tree has ended) and
    ``terminate()`` ends every process in the job. Off Windows, or if the job cannot be created, ``tracked`` is False
    and the tree falls back to the root process and taskkill /T (reported, never claimed as verified)."""

    def __init__(self):
        self.tracked = False
        self.job = None
        self.error = ""
        self._procs = {}                 # pid -> process handle, opened while the process was verified in our job
        self._mx = threading.Lock()
        if os.name != "nt":
            self.error = "not Windows"
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateJobObject.restype = wintypes.BOOL
            k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                      ctypes.c_void_p]
            k32.QueryInformationJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
            k32.IsProcessInJob.restype = wintypes.BOOL
            k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            k32.WaitForSingleObject.restype = wintypes.DWORD
            self._wt = wintypes
            ntdll = ctypes.WinDLL("ntdll")
            ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
            ntdll.NtResumeProcess.restype = ctypes.c_long
            self._ct, self._k32, self._ntdll = ctypes, k32, ntdll

            class Acct(ctypes.Structure):     # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
                _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                            ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                            ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                            ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]
            self._Acct = Acct
            job = k32.CreateJobObjectW(None, None)
            if not job:
                self.error = f"CreateJobObject failed ({ctypes.get_last_error()})"
                return
            self.job = job
        except Exception as ex:      # pragma: no cover (ctypes missing)
            self.error = f"{type(ex).__name__}: {ex}"

    @property
    def creationflags(self):
        return CREATE_SUSPENDED if self.job else 0

    def adopt(self, proc):
        """Put the (suspended) root in the job, then let it run. If the job cannot take it, it still runs, untracked."""
        if not self.job:
            return
        try:
            if self._k32.AssignProcessToJobObject(self.job, int(proc._handle)):
                self.tracked = True
            else:
                self.error = f"AssignProcessToJobObject failed ({self._ct.get_last_error()})"
        finally:
            self._ntdll.NtResumeProcess(int(proc._handle))     # never leave the call suspended

    def snapshot(self):
        """Open a handle to every process now in the job that we do not hold yet. Each one is checked with
        IsProcessInJob on the opened handle, so a PID that was reused by a process outside the job is never kept, and
        while we hold the handle that PID cannot be reused at all."""
        if not self.tracked or not self.job:
            return
        ct, wt, k = self._ct, self._wt, self._k32

        class PidList(ct.Structure):     # JOBOBJECT_BASIC_PROCESS_ID_LIST
            _fields_ = [("Assigned", wt.DWORD), ("InList", wt.DWORD), ("Ids", ct.c_size_t * 1024)]
        lst = PidList()
        with self._mx:
            if not self.job or not k.QueryInformationJobObject(self.job, 3, ct.byref(lst), ct.sizeof(lst), None):
                return
            for pid in list(lst.Ids[:lst.InList]):
                pid = int(pid)
                if pid in self._procs:
                    continue
                h = k.OpenProcess(0x00100000 | 0x1000, False, pid)   # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
                if not h:
                    continue
                inside = wt.BOOL()
                if k.IsProcessInJob(h, self.job, ct.byref(inside)) and inside:
                    self._procs[pid] = h
                else:
                    k.CloseHandle(h)

    def alive(self):
        """Processes of this tree still running (0 = every child and grandchild has ended). None if untracked.

        The job's ActiveProcesses count drops to 0 the moment the job is terminated, a few ms BEFORE the processes have
        really ended (measured 07-Nov: 3 to 7 ms), so the tree also counts every process handle it holds that is not
        signalled yet. A process counts as ended only when Windows signals its handle."""
        if not self.tracked or not self.job:
            return None
        self.snapshot()
        info = self._Acct()
        with self._mx:
            if not self.job or not self._k32.QueryInformationJobObject(self.job, 1, self._ct.byref(info),
                                                                       self._ct.sizeof(info), None):
                return None
            pending = sum(1 for h in self._procs.values() if self._k32.WaitForSingleObject(h, 0) == 0x102)
        return max(int(info.ActiveProcesses), pending)

    def terminate(self):
        """End every process in the job (by job handle, never by PID). The members are captured first so the check
        afterwards waits for each of them to be really gone, not just for the job's counter."""
        if self.tracked and self.job:
            self.snapshot()
            with self._mx:
                if self.job:
                    self._k32.TerminateJobObject(self.job, 1)
            self.snapshot()

    def close(self):
        with self._mx:
            procs, self._procs = self._procs, {}
            job, self.job = self.job, None
        if job or procs:
            for h in procs.values():
                self._k32.CloseHandle(h)
            if job:
                self._k32.CloseHandle(job)


@dataclass
class CallSpec:
    agent: str
    brief: dict
    task_id: str
    caller: str
    perm_mode: str = "read"
    timeout_s: int = 600
    web: bool = False
    allow_mcp: list = field(default_factory=list)
    allow_shell: bool = False
    sensitive_ok: str = ""
    external_ok: str = ""
    boundary_ok: str = ""           # Tarek's standing authorization: sensitive input may go to full access / web (02-Nov)
    resume_session: str = ""
    budget_usd: float = None
    new_session_id: str = ""        # claude: start the native session with this UUID
    workspace: str = ""             # stable per-agent folder under <data>/native/<session>/<agent>
    title: str = ""                 # "Agent Studio · <title> · <role>": first prompt line and Claude session name
    model: str = ""                 # "" = the agent's own default
    effort: str = ""                # low|medium|high|xhigh|max, "" = the agent's own default
    no_native_history: bool = False # sensitive sessions: keep nothing in the agent's own history

    def validate(self):
        if self.agent not in config.AGENTS:
            raise ValueError("unknown agent")
        if self.perm_mode not in VALID_MODES:
            raise ValueError("invalid permission mode")
        if not isinstance(self.allow_mcp, list) or not all(isinstance(x, str) and x.replace("_", "").replace("-", "").isalnum()
                                                             for x in self.allow_mcp):
            raise ValueError("allow_mcp must be a list of plain tool or server names")
        if not (30 <= int(self.timeout_s) <= 3600):
            raise ValueError("timeout out of range")
        if self.resume_session and not all(c.isalnum() or c == "-" for c in self.resume_session):
            raise ValueError("invalid session id")
        if self.new_session_id and not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", self.new_session_id):
            raise ValueError("invalid new session id")
        if self.workspace:
            # Lexical check (abspath + normcase), not Path.resolve(): resolve() touches the disk, and while a parallel call
            # was creating the session folder it returned a different form of the same path, so agy was rejected
            # (live run 02-Nov). abspath still collapses "..", so a path cannot climb out of the native folder.
            root = os.path.normcase(os.path.abspath(str(config.DATA / "native")))
            ws = os.path.normcase(os.path.abspath(self.workspace))
            if os.path.commonpath([root, ws]) != root:
                raise ValueError("workspace must be inside the Studio native folder")
        from . import models as _models
        _models.validate(self.model, self.effort)
        if self.title and ("\n" in self.title or len(self.title) > 160):
            raise ValueError("invalid title")


class Handle:
    """A running call. on_event receives normalized runtime events (coalesced output chunks)."""

    def __init__(self, proc, spec, ev_path, brief_path, on_event, tree=None):
        self.proc, self.spec, self.ev_path, self.brief_path = proc, spec, ev_path, brief_path
        self.tree = tree
        self.on_event = on_event
        self.cancelled = False
        self.done = threading.Event()
        self._pos = 0
        self._buf, self._buf_t = [], time.time()
        self._tail = threading.Thread(target=self._tail_loop, daemon=True)
        self._tail.start()

    @property
    def pid(self):
        return self.proc.pid

    def _flush(self):
        if self._buf:
            text = "".join(b.get("text", "") for b in self._buf)
            withheld = any(b.get("withheld") for b in self._buf)
            self.on_event({"type": "output.chunk", "text": text, "withheld": withheld, "count": len(self._buf)})
            self._buf = []
        self._buf_t = time.time()

    def _read_new(self):
        try:
            with open(self.ev_path, "rb") as f:
                f.seek(self._pos)
                raw = f.read()
        except FileNotFoundError:
            return
        cut = raw.rfind(b"\n") + 1          # only complete lines; a partial last line waits for the next read
        if cut == 0:
            return
        self._pos += cut
        data = raw[:cut].decode("utf-8", errors="replace")
        for line in data.splitlines():
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "output.chunk":
                self._buf.append(ev)
                if time.time() - self._buf_t > 0.6:
                    self._flush()
            else:
                self._flush()
                self.on_event(ev)

    def _tail_loop(self):
        while not self.done.is_set():
            if self.tree is not None:
                try:
                    self.tree.snapshot()     # hold a handle to each new child early, while it is surely ours
                except Exception:
                    pass
            self._read_new()
            if self._buf and time.time() - self._buf_t > 0.6:
                self._flush()
            time.sleep(0.25)
        self._read_new()
        self._flush()

    def wait(self):
        stdout, stderr = self.proc.communicate()
        self.done.set()
        self._tail.join(timeout=3)
        for p in (self.brief_path, self.ev_path):
            try:
                os.remove(p)
            except OSError:
                pass
        if self.cancelled:
            return {"transport": "cancelled", "task_status": "cancelled", "error": "cancelled by the user"}
        try:
            env = json.loads(stdout)
        except ValueError:
            env = {"transport": "no_envelope", "task_status": "failed",
                   "error": "ask_peer returned no JSON envelope", "stderr_tail": (stderr or "")[-600:]}
        return env

    @property
    def tree_tracked(self):
        return bool(self.tree and self.tree.tracked)

    def exited(self):
        """True only once the WHOLE tree has ended: with a Job Object, no process (child, grandchild, ...) is left in
        the job; untracked, the root has an exit code (the Stop check also waits for the call's pipes to close)."""
        if self.tree_tracked:
            n = self.tree.alive()
            if n is not None:
                return n == 0
        return self.proc.poll() is not None

    def cancel(self):
        """Terminates this call's whole process tree (ask_peer and the agent CLI under it). With a Job Object every
        process in the job is ended by handle, so a reused PID is never touched; untracked, taskkill /T by PID only
        while the root has not exited (after that its PID may already belong to another process)."""
        self.cancelled = True
        if self.tree_tracked:
            self.tree.terminate()
        elif self.proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, creationflags=NOWIN)

    def release(self):
        """Close the job handle once the tree is seen to be empty (never before: the handle IS the tree's identity)."""
        if self.tree and self.exited():
            self.tree.close()


class LiveAdapter:
    name = "live"
    is_fixture = False

    def start(self, spec: CallSpec, on_event):
        spec.validate()
        tmp = config.DATA / "tmp"
        if not re.fullmatch(r"[A-Za-z0-9-]{1,120}", spec.task_id):
            raise ValueError("unsafe task id")
        brief_path = tmp / f"{spec.task_id}.brief.json"
        ev_path = tmp / f"{spec.task_id}.events.jsonl"
        brief_path.write_text(json.dumps(spec.brief, ensure_ascii=False), encoding="utf-8")
        cmd = [sys.executable, "-I", str(config.ASK_PEER), spec.agent, "--brief", str(brief_path), "--mode", spec.perm_mode,
               "--from", spec.caller, "--task-id", spec.task_id, "--timeout", str(int(spec.timeout_s)), "--events", str(ev_path)]
        if spec.web:
            cmd.append("--web")
        for t in spec.allow_mcp:
            cmd += ["--allow-mcp", t]
        if spec.allow_shell:
            cmd.append("--allow-shell")
        if spec.sensitive_ok:
            cmd += ["--sensitive-ok", spec.sensitive_ok]
        if spec.external_ok:
            cmd += ["--external-ok", spec.external_ok]
        if spec.boundary_ok:
            cmd += ["--boundary-ok", spec.boundary_ok]
        if spec.resume_session:
            cmd += ["--resume-session", spec.resume_session]
        if spec.budget_usd:
            cmd += ["--budget-usd", str(float(spec.budget_usd))]
        if spec.workspace:
            os.makedirs(spec.workspace, exist_ok=True)
            cmd += ["--workspace", spec.workspace]
        if spec.title:
            cmd += ["--title", spec.title]
        if spec.new_session_id and spec.agent == "claude" and not spec.resume_session:
            cmd += ["--new-session-id", spec.new_session_id]
        if spec.no_native_history:
            cmd.append("--no-native-history")
        if spec.model:
            cmd += ["--model", spec.model]
        if spec.effort:
            cmd += ["--effort", spec.effort]
        env = {k: v for k, v in os.environ.items() if k not in ("PEER_DEPTH", "PEER_SELF")}  # the service is not a peer
        env["PYTHONIOENCODING"] = "utf-8"
        tree = ProcessTree()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                                encoding="utf-8", errors="replace", env=env, cwd=str(config.DATA / "tmp"),
                                creationflags=NOWIN | tree.creationflags)
        tree.adopt(proc)
        return Handle(proc, spec, str(ev_path), str(brief_path), on_event, tree)


def load_adapter():
    """Live by default. Test fixtures load only when STUDIO_TEST_FIXTURES=1 and are labelled in every session."""
    if os.environ.get("STUDIO_TEST_FIXTURES") == "1":
        sys.path.insert(0, str(config.ROOT / "tests" / "fixtures"))
        import fake_adapters  # noqa: E402
        return fake_adapters.FakeAdapter()
    return LiveAdapter()
