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
VALID_MODES = {"read", "work", "full"}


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

    def __init__(self, proc, spec, ev_path, brief_path, on_event):
        self.proc, self.spec, self.ev_path, self.brief_path = proc, spec, ev_path, brief_path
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

    def exited(self):
        """True once the root process has an exit code (the Stop check also waits for the call's pipes to close)."""
        return self.proc.poll() is not None

    def cancel(self):
        """Terminates this call's whole process tree (ask_peer and the agent CLI under it)."""
        self.cancelled = True
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, creationflags=NOWIN)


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
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                                encoding="utf-8", errors="replace", env=env, cwd=str(config.DATA / "tmp"),
                                creationflags=NOWIN)
        return Handle(proc, spec, str(ev_path), str(brief_path), on_event)


def load_adapter():
    """Live by default. Test fixtures load only when STUDIO_TEST_FIXTURES=1 and are labelled in every session."""
    if os.environ.get("STUDIO_TEST_FIXTURES") == "1":
        sys.path.insert(0, str(config.ROOT / "tests" / "fixtures"))
        import fake_adapters  # noqa: E402
        return fake_adapters.FakeAdapter()
    return LiveAdapter()
