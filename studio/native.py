"""Each agent's OWN conversation history: where it is, whether it exists, how to open it.

Read-only. Studio never edits an agent's history files or indexes; it only checks that a transcript exists (to report
honestly) and builds the documented commands that open it. Verified behaviour on this machine (01-Nov-2026):
- Claude Code: headless (-p) sessions are saved but left out of the /resume picker by design; `claude --resume <id>`
  opens one from any folder; `claude --desktop --resume <id>` is the documented way into Claude Desktop.
- Codex CLI: exec sessions are saved; they appear in `codex resume --all --include-non-interactive`;
  `codex resume <id>` opens one.
- agy: conversations appear in agy's /resume picker (CLI tab); `agy --conversation <id>` opens one.
"""
import glob
import os
import re
import shutil
import subprocess
from pathlib import Path

HOME = Path.home()
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
WHERE = {
    "claude": "Claude Code (terminal). Not listed in the /resume picker: Claude Code leaves headless sessions out of it "
              "by design. Open it by its id.",
    "codex": "Codex CLI. Listed by: codex resume --all --include-non-interactive (labelled by the first line: "
             "\"Agent Studio · <title>\" for conversations started since 01-Nov-2026, the request text before that).",
    "agy": "Antigravity CLI: type /resume inside agy (CLI tab), or open it by its id. agy names conversations itself "
           "from their content (Studio's title is not used), so look for the time shown here.",
    "deepseek": "DeepSeek Harness, kept in AgentStudio/dsh-home/sessions under LOCALAPPDATA (Agent Studio's own copy of "
                "dsh, not a terminal you open). It is continued from Agent Studio only.",
    "hermes": "Hermes Agent, in Hermes' own session store (hidden from its pickers: Studio calls are tagged 'tool'). "
              "Each Studio call is a new Hermes session; what Hermes learns goes to its own long-term memory.",
    "kimi": "Kimi Code CLI, in Agent Studio's own Kimi home (AgentStudio/kimi-home under LOCALAPPDATA), not your own "
            "Kimi Code sessions. It is continued from Agent Studio only.",
}
CONTINUATION = {
    "claude": "Studio continues it with plan mode and read-only tools passed again on every call (verified: writes stay blocked).",
    "codex": "Studio continues it with codex exec resume and sandbox_mode=read-only (verified: writes denied). Work mode: "
             "a new session per call.",
    "agy": "Studio continues it with --conversation in default headless mode (verified: writes auto-denied).",
    "deepseek": "Studio continues it with dsh headless --session-id in the same folder, workspace-write sandbox (writes "
                "confined to its folder; reads not confined on Windows).",
    "hermes": "Not continued: Hermes ids are not UUIDs, so each call is a new Hermes session with the conversation context "
              "passed in (ask_peer can resume one with --resume-session; a resumed session keeps the tools it started with).",
    "kimi": "Studio continues it with kimi -S in the same folder (verified 10-Nov: the resumed session remembered its "
            "earlier work); full access, approvals off.",
}


def exe(name):
    cands = {"claude": [shutil.which("claude"), str(HOME / ".local/bin/claude.exe")],
             "codex": [shutil.which("codex.cmd"), shutil.which("codex"), str(HOME / "AppData/Roaming/npm/codex.cmd")],
             "agy": [shutil.which("agy"), str(HOME / "AppData/Local/agy/bin/agy.exe")]}[name]
    return next((c for c in cands if c and os.path.isfile(c)), None)


FIXTURE_LOCATOR = None   # tests only: fake transcripts, so fixture runs never touch real agent histories


def locate(agent, native_id):
    """Path, size and mtime of the agent's own transcript for this id (None if it does not exist)."""
    if not native_id or not UUID.match(native_id):
        return None
    if FIXTURE_LOCATOR is not None:
        return FIXTURE_LOCATOR(agent, native_id)
    if agent == "claude":
        hits = glob.glob(str(HOME / ".claude" / "projects" / "*" / f"{native_id}.jsonl"))
    elif agent == "codex":
        hits = glob.glob(str(HOME / ".codex" / "sessions" / "*" / "*" / "*" / f"rollout-*{native_id}.jsonl"))
        hits += glob.glob(str(HOME / ".codex" / "archived_sessions" / f"*{native_id}*.jsonl"))
    elif agent == "kimi":      # Agent Studio's own Kimi home (10-Nov): sessions/<workdir>/session_<uuid>/state.json
        root = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "AgentStudio" / "kimi-home" / "sessions"
        hits = glob.glob(str(root / "*" / f"session_{native_id}" / "state.json"))
    elif agent == "deepseek":
        root = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "AgentStudio" / "dsh-home" / "sessions"
        hits = glob.glob(str(root / "*" / f"session-{native_id}" / "session.*"))
    else:
        p = HOME / ".gemini" / "antigravity-cli" / "conversations" / f"{native_id}.db"
        hits = [str(p)] if p.exists() else []
    if not hits:
        return None
    st = os.stat(hits[0])
    return {"path": hits[0], "bytes": st.st_size, "mtime": st.st_mtime}


def fingerprint(agent, native_id):
    loc = locate(agent, native_id)
    return [loc["bytes"], round(loc["mtime"], 3)] if loc else None


def commands(agent, native_id):
    """The documented commands for the user (copyable). Never built from anything but a validated id."""
    if not native_id or not UUID.match(native_id):
        return {}
    if agent == "claude":
        return {"open": f"claude --resume {native_id}", "copy": f"claude --resume {native_id} --fork-session",
                "desktop": f"claude --desktop --resume {native_id}"}
    if agent == "codex":
        return {"open": f"codex resume {native_id}", "list": "codex resume --all --include-non-interactive"}
    if agent in ("deepseek", "kimi"):
        return {}      # no terminal session to open: continued from Agent Studio only
    return {"open": f"agy --conversation {native_id}", "list": "agy, then type /resume"}


def open_in_terminal(agent, native_id, variant="open"):
    """Open the agent's own interactive session in a new console window, in the home folder (no folder-trust prompt).
    Fixed executables and argument lists; the id must be a UUID. Returns the argv that was started."""
    if agent not in ("claude", "codex", "agy") or not native_id or not UUID.match(native_id):
        raise ValueError("invalid agent or session id")
    path = exe(agent)
    if not path:
        raise FileNotFoundError(f"{agent} CLI not found")
    if agent == "claude":
        argv = [path, "--resume", native_id] + (["--fork-session"] if variant == "copy" else [])
    elif agent == "codex":
        argv = [path, "resume", native_id]
    else:
        argv = [path, "--conversation", native_id]
    if argv[0].lower().endswith(".cmd"):          # npm shims are batch files: run them through cmd /k explicitly
        argv = [os.environ.get("COMSPEC", "cmd.exe"), "/k"] + argv
    subprocess.Popen(argv, cwd=str(HOME), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10),
                     close_fds=True)
    return argv


def backfill(store):
    """Map native ids already recorded on old tasks (each old call was its own native session in its own folder).
    Ephemeral sessions are skipped: nothing about them is made durable here."""
    n = 0
    for (sid, retention) in store.meta.execute("SELECT id, retention FROM sessions").fetchall():
        if retention == "ephemeral":
            continue
        for t in store.tasks(sid):
            nid = t.get("runtime_session")
            if not nid or not UUID.match(nid):
                continue
            at = t.get("ended") or t.get("started") or t.get("created")
            have = [x for x in store.natives(sid) if x["native_id"] == nid]
            if have:
                if have[0].get("source") == "recovered" and at and have[0]["last_used"] > at + 60:   # earlier backfill stamped its own time
                    with store.lock:
                        store.meta.execute("UPDATE native_threads SET created=?, last_used=? WHERE id=?", (at, at, have[0]["id"]))
                        store.meta.commit()
                continue
            folder = (t.get("outcome") or {}).get("workspace") or ""
            store.native_upsert(sid, t["agent"], nid, "separate (one per call, before native threads)",
                                f"{t['role']} (round {t['round']})", folder, t["id"], "kept by the agent CLI",
                                "not continued (recorded before native threads)", source="recovered", at=at)
            n += 1
    return n
