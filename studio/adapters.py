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

# Job Object completion-port messages (winnt.h)
JOB_MSG_ACTIVE_PROCESS_ZERO = 4
JOB_MSG_NEW_PROCESS = 6
JOB_MSG_EXIT_PROCESS = 7
JOB_MSG_ABNORMAL_EXIT_PROCESS = 8
_SETTLE_S = 0.05            # an "all ended" reading must hold this long (two separate readings) before it is believed


class ContainmentError(RuntimeError):
    """The call's process tree could not be put under a Job Object. The call is NOT started (fail-closed)."""


class ProcessTree:
    """The whole process tree of one call, contained and tracked by a Windows Job Object (standard library ctypes).

    Fail-closed (Stop fix cycle 2, 07-Nov): if the job, its completion port or the assignment of the root cannot be set
    up, the call is not started at all (ContainmentError). A failed query never falls back to watching the root: the
    tree then counts as "not seen to end" and the Stop stays unconfirmed.

    The root starts SUSPENDED, is assigned to the job, then resumed, so every child and grandchild is in the job from
    birth. The job is associated with an I/O completion port BEFORE the root is assigned. A pump thread receives
    JOB_OBJECT_MSG_NEW_PROCESS for every member and opens a SYNCHRONIZE handle to it at once (kept only if
    IsProcessInJob confirms it on that handle, so a reused PID is never taken for ours; while we hold the handle the
    PID cannot be reused). JOB_OBJECT_MSG_ACTIVE_PROCESS_ZERO is recorded. The tree counts as ended only when ALL hold,
    on two readings at least _SETTLE_S apart: QueryInformationJobObject(JobObjectBasicProcessIdList) is empty, the
    job's ActiveProcesses is 0, every process handle we hold is signalled, and no member announced by the port is left
    unaccounted for (could not be opened and has sent no exit message). Windows documents that port messages are not
    guaranteed, so they add members but never replace the list and handle checks."""

    def __init__(self):
        self.tracked = False
        self.job = None
        self.port = None
        self.error = ""
        self.zero_seen = False           # JOB_OBJECT_MSG_ACTIVE_PROCESS_ZERO received
        self.announced = 0               # JOB_OBJECT_MSG_NEW_PROCESS messages received
        self._procs = {}                 # pid -> process handle, opened while the process was verified in our job
        self._unheld = set()             # announced members we could not open and that sent no exit message yet
        self._unsure = {}                # pid -> handle whose IsProcessInJob failed: kept, counted, re-checked
        self._clear_since = None
        self.ended = False               # set once the whole tree was SEEN ended; final (nothing can re-enter an empty job)
        self._closing = False
        self._mx = threading.Lock()
        self._port_lock = threading.Lock()   # held from dequeuing a port message until it is processed
        self._pump_t = None
        if os.name != "nt":
            raise ContainmentError("process containment needs Windows Job Objects (not Windows)")
        try:
            self._bind()
            self._make_job()
        except ContainmentError:
            self.close()
            raise
        except Exception as ex:          # pragma: no cover (ctypes missing)
            self.close()
            raise ContainmentError(f"{type(ex).__name__}: {ex}")

    def _bind(self):
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        H, D, B, P = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_void_p
        sig = {"CreateJobObjectW": (H, [P, wintypes.LPCWSTR]), "AssignProcessToJobObject": (B, [H, H]),
               "TerminateJobObject": (B, [H, wintypes.UINT]), "QueryInformationJobObject": (B, [H, ctypes.c_int, P, D, P]),
               "SetInformationJobObject": (B, [H, ctypes.c_int, P, D]), "CloseHandle": (B, [H]),
               "OpenProcess": (H, [D, B, D]), "IsProcessInJob": (B, [H, H, ctypes.POINTER(B)]),
               "WaitForSingleObject": (D, [H, D]), "CreateIoCompletionPort": (H, [H, H, ctypes.c_size_t, D]),
               "GetQueuedCompletionStatus": (B, [H, ctypes.POINTER(D), ctypes.POINTER(ctypes.c_size_t),
                                                 ctypes.POINTER(ctypes.c_size_t), D]),
               "PostQueuedCompletionStatus": (B, [H, D, ctypes.c_size_t, ctypes.c_size_t])}
        for name, (res, args) in sig.items():
            fn = getattr(k32, name)
            fn.restype, fn.argtypes = res, args
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [H]
        ntdll.NtResumeProcess.restype = ctypes.c_long
        self._ct, self._wt, self._k32, self._ntdll = ctypes, wintypes, k32, ntdll

        class Acct(ctypes.Structure):     # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
            _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                        ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                        ("TotalPageFaultCount", D), ("TotalProcesses", D), ("ActiveProcesses", D),
                        ("TotalTerminatedProcesses", D)]

        class PidList(ctypes.Structure):  # JOBOBJECT_BASIC_PROCESS_ID_LIST
            _fields_ = [("Assigned", D), ("InList", D), ("Ids", ctypes.c_size_t * 2048)]

        class Port(ctypes.Structure):     # JOBOBJECT_ASSOCIATE_COMPLETION_PORT
            _fields_ = [("CompletionKey", P), ("CompletionPort", H)]

        class Basic(ctypes.Structure):    # JOBOBJECT_BASIC_LIMIT_INFORMATION
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", D), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", D),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", D), ("SchedulingClass", D)]

        class Ext(ctypes.Structure):      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_ulonglong * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]
        self._Acct, self._PidList, self._Port, self._Ext = Acct, PidList, Port, Ext

    def _fail(self, what):
        raise ContainmentError(f"{what} failed (Windows error {self._ct.get_last_error()})")

    def _create_job(self):
        return self._k32.CreateJobObjectW(None, None)

    def _make_job(self):
        k, ct = self._k32, self._ct
        job = self._create_job()
        if not job:
            self._fail("CreateJobObject")
        self.job = job
        ext = self._Ext()
        ext.Basic.LimitFlags = 0x2000     # KILL_ON_JOB_CLOSE; no BREAKAWAY_OK, no SILENT_BREAKAWAY_OK: nobody leaves
        if not k.SetInformationJobObject(job, 9, ct.byref(ext), ct.sizeof(ext)):
            self._fail("SetInformationJobObject(limits)")
        port = k.CreateIoCompletionPort(self._wt.HANDLE(-1), None, 0, 1)
        if not port:
            self._fail("CreateIoCompletionPort")
        self.port = port
        assoc = self._Port(None, port)
        if not k.SetInformationJobObject(job, 7, ct.byref(assoc), ct.sizeof(assoc)):
            self._fail("SetInformationJobObject(JOBOBJECT_ASSOCIATE_COMPLETION_PORT)")
        self._pump_t = threading.Thread(target=self._pump, daemon=True)
        self._pump_t.start()

    @property
    def creationflags(self):
        return CREATE_SUSPENDED

    def _assign(self, hproc):
        return self._k32.AssignProcessToJobObject(self.job, hproc)

    def adopt(self, proc):
        """Put the (suspended) root in the job, then let it run. If the job cannot take it, the root is killed while
        still suspended (it has created nothing yet) and the call is not started."""
        hproc = int(proc._handle)
        if not self._assign(hproc):
            self.error = f"AssignProcessToJobObject failed (Windows error {self._ct.get_last_error()})"
            self._kill_unstarted(proc)
            raise ContainmentError(self.error)
        self.tracked = True
        with self._mx:                    # the root, held from the start (suspended, so surely ours)
            self._hold(int(proc.pid))
        st = self._ntdll.NtResumeProcess(hproc)
        if st < 0:
            self.error = f"NtResumeProcess failed (NTSTATUS {st & 0xFFFFFFFF:#x})"
            self.terminate()
            raise ContainmentError(self.error)

    @staticmethod
    def _kill_unstarted(proc):
        try:
            proc.kill()
            proc.wait(10)
        except Exception:
            pass

    # ------------------------------------------------------------- completion port
    def _pump(self):
        while not self._closing:
            with self._port_lock:
                self._take(100)

    def _take(self, timeout_ms):
        """Handle one port message (returns False when none arrived within timeout_ms). Caller holds _port_lock, so
        no check can run while a message is dequeued but not yet processed."""
        ct, wt = self._ct, self._wt
        port = self.port
        if not port or self._closing:
            return False
        msg, key, ov = wt.DWORD(), ct.c_size_t(), ct.c_size_t()
        ok = self._k32.GetQueuedCompletionStatus(port, ct.byref(msg), ct.byref(key), ct.byref(ov), timeout_ms)
        if not ok and not ov.value:
            return False                  # timeout, or the port was closed
        m, pid = int(msg.value), int(ov.value)
        with self._mx:
            if m == JOB_MSG_NEW_PROCESS:
                self.announced += 1
                self._hold(pid, announced=True)
            elif m in (JOB_MSG_EXIT_PROCESS, JOB_MSG_ABNORMAL_EXIT_PROCESS):
                self._unheld.discard(pid)
            elif m == JOB_MSG_ACTIVE_PROCESS_ZERO:
                self.zero_seen = True
        return True

    def drain(self):
        """Process every message already queued (used by checks, so a member announced just before is counted)."""
        with self._port_lock:
            while self._take(0):
                pass

    def _hold(self, pid, announced=False):
        """Open and keep a handle to a member (caller holds _mx). Kept only if IsProcessInJob confirms it ON THAT
        HANDLE. Not openable: gone already (ERROR_INVALID_PARAMETER) is fine; any other reason leaves it unaccounted."""
        if pid in self._procs or pid in self._unsure or not self.job:
            return
        k = self._k32
        h = k.OpenProcess(0x00100000 | 0x1000, False, pid)        # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            if self._ct.get_last_error() != 87:
                self._unheld.add(pid)
            return
        self._classify(pid, h)
        self._unheld.discard(pid)

    def _classify(self, pid, h):
        """Keep h if IsProcessInJob confirms it, close it if that says no (a reused PID: the member it once named has
        already ended). If the check itself FAILS, the handle is kept and counted as unaccounted until a re-check
        answers or the handle is seen signalled (caller holds _mx)."""
        k = self._k32
        inside = self._wt.BOOL()
        if not k.IsProcessInJob(h, self.job, self._ct.byref(inside)):
            if k.WaitForSingleObject(h, 0) == 0:     # whatever it was, it has ended
                self._unsure.pop(pid, None)
                k.CloseHandle(h)
            else:
                self._unsure[pid] = h
            return
        self._unsure.pop(pid, None)
        if inside:
            self._procs[pid] = h
        else:
            k.CloseHandle(h)

    # ------------------------------------------------------------- checks
    def _members(self):
        """PIDs now listed in the job, or None if the query failed (fail-closed)."""
        lst = self._PidList()
        if not self.job or not self._k32.QueryInformationJobObject(self.job, 3, self._ct.byref(lst),
                                                                   self._ct.sizeof(lst), None):
            return None
        return [int(p) for p in lst.Ids[:lst.InList]]

    def _active(self):
        info = self._Acct()
        if not self.job or not self._k32.QueryInformationJobObject(self.job, 1, self._ct.byref(info),
                                                                   self._ct.sizeof(info), None):
            return None
        return int(info.ActiveProcesses)

    def snapshot(self):
        """Hold a handle to every process now listed in the job (a second source beside the port)."""
        if not self.tracked or not self.job:
            return
        self.drain()
        with self._mx:
            for pid in self._members() or []:
                self._hold(pid)

    def count(self):
        """Processes of this tree not seen to have ended, from ONE reading; None if any query failed."""
        if not self.tracked or not self.job:
            return None
        with self._port_lock:             # no message may be dequeued and unprocessed during this reading
            return self._count()

    def _count(self):
        while self._take(0):
            pass
        with self._mx:
            pids = self._members()
            if pids is None:
                return None
            for pid in pids:
                self._hold(pid)
            active = self._active()
            if active is None:
                return None
        while self._take(0):              # members announced while we read the list
            pass
        with self._mx:
            for pid, h in list(self._unsure.items()):
                self._classify(pid, h)
            pending = 0
            for h in self._procs.values():
                r = self._k32.WaitForSingleObject(h, 0)
                if r == 0x102:            # WAIT_TIMEOUT: still running
                    pending += 1
                elif r != 0:              # WAIT_FAILED: cannot tell, so it is not ended
                    return None
            return max(len(pids), active, pending) + len(self._unheld) + len(self._unsure)

    def alive(self):
        """0 only when the whole tree is seen ended on two readings at least _SETTLE_S apart; else the number still
        running (1 while a first "all ended" reading settles); None when the job could not be queried. Once seen ended
        it stays ended, also after close() (the release of the job handle must not turn a proven end into "unknown")."""
        if self.ended:
            return 0
        n = self.count()
        if n is None:
            self._clear_since = None
            return None
        if n:
            self._clear_since = None
            return n
        now = time.monotonic()
        if self._clear_since is None:
            self._clear_since = now
            return 1
        if now - self._clear_since >= _SETTLE_S:
            self.ended = True
            return 0
        return 1

    def terminate(self):
        """End every process in the job (by job handle, never by PID). Members are captured before and after, so the
        check waits for each of them to be really gone, not just for the job's counter."""
        if self.tracked and self.job:
            self.snapshot()
            with self._mx:
                if self.job and not self._k32.TerminateJobObject(self.job, 1):
                    self.error = f"TerminateJobObject failed (Windows error {self._ct.get_last_error()})"
            self.snapshot()

    def close(self):
        """Close the job (kill-on-close ends anything still in it), the port and every handle. Idempotent."""
        self._closing = True
        with self._mx:
            procs, self._procs = {**self._procs, **self._unsure}, {}
            self._unsure = {}
            job, self.job = self.job, None
            port, self.port = self.port, None
        k = getattr(self, "_k32", None)
        if not k:
            return
        if port:
            k.PostQueuedCompletionStatus(port, 0, 0, 0)    # wake the pump so it sees _closing
            if self._pump_t and self._pump_t is not threading.current_thread():
                self._pump_t.join(2)
            k.CloseHandle(port)
        for h in procs.values():
            k.CloseHandle(h)
        if job:
            k.CloseHandle(job)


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
    events_full: bool = False       # 11-Nov: live step descriptions are not blanked for a sensitive-data brief
    native: bool = False            # 12-Nov: the "/" menu: the objective reaches the CLI exactly as written (ask_peer --native)

    def validate(self):
        if self.agent not in config.ALL_AGENTS:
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
                if time.time() - self._buf_t > 0.15:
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
            if self._buf and time.time() - self._buf_t > 0.15:
                self._flush()
            time.sleep(0.1)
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
        """True only once the WHOLE tree is seen to have ended (see ProcessTree.alive). A failed job query is "not
        seen to end", never a fallback to the root alone. Only a handle built without a tree (tests) watches the root."""
        if self.tree is None:
            return self.proc.poll() is not None
        return self.tree.alive() == 0

    def cancel(self):
        """Terminates this call's whole process tree (ask_peer and the agent CLI under it). With a Job Object every
        process in the job is ended by handle, so a reused PID is never touched; untracked, taskkill /T by PID only
        while the root has not exited (after that its PID may already belong to another process)."""
        self.cancelled = True
        if self.tree is not None:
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
            if spec.events_full:
                cmd += ["--events-full"]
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
        if spec.native:      # 12-Nov: a skill, command or MCP request run by the agent's own mechanism, no template
            cmd.append("--native")
        env = {k: v for k, v in os.environ.items() if k not in ("PEER_DEPTH", "PEER_SELF")}  # the service is not a peer
        env["PYTHONIOENCODING"] = "utf-8"
        try:      # fail-closed: no Job Object, no call (the agent is never started outside one)
            tree = ProcessTree()
        except ContainmentError as ex:
            raise ContainmentError(f"the agent was not started: its processes could not be contained ({ex})") from None
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                    text=True, encoding="utf-8", errors="replace", env=env, cwd=str(config.DATA / "tmp"),
                                    creationflags=NOWIN | tree.creationflags)
        except Exception:
            tree.close()
            raise
        try:
            tree.adopt(proc)
        except ContainmentError as ex:
            tree.close()
            raise ContainmentError(f"the agent was not started: its processes could not be contained ({ex})") from None
        return Handle(proc, spec, str(ev_path), str(brief_path), on_event, tree)


def load_adapter():
    """Live by default. Test fixtures load only when STUDIO_TEST_FIXTURES=1 and are labelled in every session."""
    if os.environ.get("STUDIO_TEST_FIXTURES") == "1":
        sys.path.insert(0, str(config.ROOT / "tests" / "fixtures"))
        import fake_adapters  # noqa: E402
        return fake_adapters.FakeAdapter()
    return LiveAdapter()
