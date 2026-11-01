import sys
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
    "codex": "Codex CLI. Listed by: codex resume --all --include-non-interactive (Studio sessions start with "
             "\"Agent Studio ·\").",
    "agy": "Antigravity CLI: type /resume inside agy (CLI tab), or open it by its id.",
}
CONTINUATION = {
    "claude": "Studio continues it with plan mode and read-only tools passed again on every call (verified: writes stay blocked).",
    "codex": "Studio continues it with codex exec resume and sandbox_mode=read-only (verified: writes denied). Work mode: "
             "a new session per call.",
    "agy": "Studio continues it with --conversation in default headless mode (verified: writes auto-denied).",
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
            if any(x["native_id"] == nid for x in store.natives(sid)):
                continue
            folder = (t.get("outcome") or {}).get("workspace") or ""
            store.native_upsert(sid, t["agent"], nid, "separate (one per call, before native threads)",
                                f"{t['role']} (round {t['round']})", folder, t["id"], "kept by the agent CLI",
                                "not continued (recorded before native threads)", source="recovered")
            n += 1
    return n
