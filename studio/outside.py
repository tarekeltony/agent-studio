"""Conversations Tarek had with the agents OUTSIDE Agent Studio (08-Nov-2026): list them, show them, continue one here.

Read-only. Studio only reads each agent's own history (Claude Code and Codex JSONL transcripts, agy's own
conversation_summaries index) and never writes to it. Left out of the list: Studio's own conversations and the agents'
team hand-off workspaces, so it holds Tarek's own conversations; automated (headless) runs are shown only on request.

Continuing one here:
- Claude and agy resume the SAME conversation (claude --resume / agy --conversation, both verified in native.py).
- Codex cannot be resumed outside read mode (ask_peer's verified boundary), and every call has full access since
  08-Nov, so Codex starts a new session that is given the outside conversation's text as context. The screen says so.
"""
import glob
import json
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from . import config, native

HOME = None          # tests point this at a fixture folder; None = the real home folder
SCAN = 300           # newest transcripts looked at per agent
HEAD_BYTES = 262144  # how much of a transcript is read to find its title and first message
CODEX_HEAD_BYTES = 2_000_000
ACTIVE_S = 120       # changed this recently = probably still open in the agent's own window
_cache = {}          # path -> (mtime, size, item)

SKIP = ("<command-", "<local-command", "<system-reminder", "<environment_context", "<user_instructions", "# AGENTS.md",
        "Caveat:", "<task-notification", "<permissions instructions", "<user-prompt-submit-hook")


def home():
    return Path(HOME) if HOME else Path.home()


def _excluded(folder):
    """Studio's own working folders and the team hand-off workspaces are not "outside" conversations."""
    f = (folder or "").replace("\\", "/").rstrip("/").lower()
    data = str(config.DATA).replace("\\", "/").rstrip("/").lower()
    return bool(f) and (f.startswith(data) or "/.ai-context/team/workspaces" in f or "/agentstudio/data" in f)


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text") or "" for x in content
                         if isinstance(x, dict) and x.get("type") in ("text", "input_text", "output_text"))
    return ""


def _human(t):
    t = (t or "").strip()
    return bool(t) and not t.startswith(SKIP)


def _ts(v):
    if isinstance(v, (int, float)):
        return v / 1000 if v > 1e11 else float(v)
    if isinstance(v, str) and v:
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _one_line(t, n=160):
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


# ------------------------------------------------------------------------------------------------------------ Claude
def _claude_item(path):
    nid = Path(path).stem
    if not native.UUID.match(nid):
        return None
    title = first = folder = entry = None
    started = None
    read = 0
    with open(path, "rb") as fh:
        for raw in fh:
            read += len(raw)
            if read > HEAD_BYTES or (first and title):
                break
            if b'"user"' not in raw and b"itle" not in raw and b'"summary"' not in raw:
                continue   # request records and tool output can be megabytes: skip them unparsed
            try:
                o = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            t = o.get("type")
            if t in ("custom-title", "summary", "ai-title") and not title:
                title = o.get("customTitle") or o.get("summary") or o.get("aiTitle")
            elif t == "user" and not first and not o.get("isMeta") and not o.get("isSidechain"):
                folder = folder or o.get("cwd")
                entry = entry or o.get("entrypoint")
                started = started or _ts(o.get("timestamp"))
                txt = _text((o.get("message") or {}).get("content"))
                if _human(txt):
                    first = txt
    if not first:
        return None
    return {"agent": "claude", "id": nid, "title": _one_line(title or first, 90), "first": _one_line(first),
            "folder": folder or "", "started": started, "automated": bool(entry and entry.startswith("sdk")),
            "how": "resume"}


def _claude_turns(path, limit):
    turns = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("isSidechain") or o.get("isMeta") or o.get("type") not in ("user", "assistant"):
                continue
            txt = _text((o.get("message") or {}).get("content")).strip()
            if o["type"] == "user" and not _human(txt):
                continue
            if txt:
                turns.append({"role": "you" if o["type"] == "user" else "agent", "text": txt, "ts": _ts(o.get("timestamp"))})
    return turns[-limit:]


# ------------------------------------------------------------------------------------------------------------- Codex
def _codex_item(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        try:
            meta = (json.loads(fh.readline()).get("payload") or {})
        except ValueError:
            return None
        nid = meta.get("id") or ""
        if not native.UUID.match(nid) or _excluded(meta.get("cwd")):
            return None   # Studio's own and team hand-off sessions: not read further
        first, read = None, 0
        for line in fh:
            read += len(line)
            if read > CODEX_HEAD_BYTES:   # Codex puts its own instructions (often 400 KB) before the first message
                break
            if '"user' not in line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            p = o.get("payload") or {}
            if o.get("type") == "event_msg" and p.get("type") == "user_message" and _human(p.get("message")):
                first = p["message"]
                break
            if o.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "user":
                txt = _text(p.get("content"))
                if _human(txt):
                    first = txt
                    break
    if not first:
        return None
    return {"agent": "codex", "id": nid, "title": _one_line(first, 90), "first": _one_line(first),
            "folder": meta.get("cwd") or "", "started": _ts(meta.get("timestamp")),
            "automated": (meta.get("originator") or "").startswith("codex_exec") or meta.get("source") == "exec",
            "how": "context"}


def _codex_turns(path, limit):
    turns = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            p = o.get("payload") or {}
            if o.get("type") != "response_item" or p.get("type") != "message" or p.get("role") not in ("user", "assistant"):
                continue
            txt = _text(p.get("content")).strip()
            if p["role"] == "user" and not _human(txt):
                continue
            if txt:
                turns.append({"role": "you" if p["role"] == "user" else "agent", "text": txt, "ts": _ts(o.get("timestamp"))})
    return turns[-limit:]


# --------------------------------------------------------------------------------------------------------------- agy
def _agy_db():
    return home() / ".gemini" / "antigravity-cli" / "conversation_summaries.db"


def _agy_rows(where="", args=()):
    db = _agy_db()
    if not db.exists():
        return []
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2)
    try:
        cols = [r[1] for r in con.execute("PRAGMA table_info(conversation_summaries)")]
        want = [c for c in ("conversation_id", "title", "preview", "step_count", "last_modified_time", "workspace_uris",
                            "parent_conversation_id", "nesting_depth", "last_user_input_time") if c in cols]
        rows = con.execute(f"SELECT {', '.join(want)} FROM conversation_summaries {where}", args).fetchall()
        return [dict(zip(want, r)) for r in rows]
    finally:
        con.close()


def _agy_folders(raw):
    """agy stores its workspace folders as a JSON list of file:/// URIs (older rows: comma-separated)."""
    raw = str(raw or "").strip()
    try:
        vals = json.loads(raw) if raw.startswith("[") else raw.split(",")
    except ValueError:
        vals = [raw]
    out = []
    for u in vals:
        u = str(u).strip().strip('"')
        if u.startswith("file:///"):
            u = unquote(u[8:])
        if u:
            out.append(u)
    return out


def _automated_dir(folder):
    """Peer hand-offs run in ~/.ai-context (ask_peer) and probes in the Temp folder: not Tarek's own conversations."""
    f = (folder or "").replace("\\", "/").rstrip("/").lower()
    return f == str(home() / ".ai-context").replace("\\", "/").lower() or "/appdata/local/temp/" in f + "/"


def _agy_item(r):
    nid = r.get("conversation_id") or ""
    if not native.UUID.match(nid) or r.get("parent_conversation_id") or (r.get("nesting_depth") or 0) > 0:
        return None
    folders = _agy_folders(r.get("workspace_uris"))
    if any(_excluded(f) for f in folders):
        return None
    folder = folders[-1] if folders else ""
    preview = r.get("preview") or ""
    loc = _locate("agy", nid)
    updated = _ts(r.get("last_modified_time")) or (loc["mtime"] if loc else None)
    return {"agent": "agy", "id": nid, "title": _one_line(r.get("title") or preview or "agy", 90), "first": _one_line(preview),
            "folder": folder, "started": None, "updated": updated, "automated": any(_automated_dir(f) for f in folders),
            "how": "resume",
            "steps": r.get("step_count")}


# -------------------------------------------------------------------------------------------------------------- list
def _locate(agent, nid):
    """Like native.locate, but under home() (tests use a fixture folder)."""
    h = home()
    if agent == "claude":
        hits = glob.glob(str(h / ".claude" / "projects" / "*" / f"{nid}.jsonl"))
    elif agent == "codex":
        hits = glob.glob(str(h / ".codex" / "sessions" / "*" / "*" / "*" / f"rollout-*{nid}.jsonl"))
    else:
        p = h / ".gemini" / "antigravity-cli" / "conversations" / f"{nid}.db"
        hits = [str(p)] if p.exists() else []
    if not hits:
        return None
    return {"path": hits[0], "mtime": os.path.getmtime(hits[0])}


def _files(agent):
    h = home()
    if agent == "claude":
        pat = str(h / ".claude" / "projects" / "*" / "*.jsonl")
    else:
        pat = str(h / ".codex" / "sessions" / "*" / "*" / "*" / "rollout-*.jsonl")
    out = []
    for p in glob.glob(pat):
        try:
            out.append((os.path.getmtime(p), p))
        except OSError:
            pass
    return sorted(out, reverse=True)[:SCAN]


def _cached(path, mtime, parse):
    size = os.path.getsize(path)
    c = _cache.get(path)
    if c and c[0] == mtime and c[1] == size:
        return c[2]
    try:
        item = parse(path)
    except OSError:
        item = None
    _cache[path] = (mtime, size, item)
    return item


def items(studio_ids=(), agent=None, q="", automated=False, limit=80):
    """Outside conversations, newest first. studio_ids: native ids Studio itself created (left out)."""
    skip, now, out, hidden = set(studio_ids), time.time(), [], 0
    for a in ([agent] if agent else config.AGENTS):
        found = []
        if a in ("claude", "codex"):
            for mtime, p in _files(a):
                it = _cached(p, mtime, _claude_item if a == "claude" else _codex_item)
                if it:
                    found.append(dict(it, updated=mtime))
        elif a == "agy":   # Hermes (10-Nov) keeps its sessions in its own database: not listed here
            try:
                found = [x for x in (_agy_item(r) for r in _agy_rows()) if x]
            except sqlite3.Error:
                found = []
        for it in found:
            if it["id"] in skip or _excluded(it["folder"]):
                continue
            if it["automated"] and not automated:
                hidden += 1
                continue
            if q and q.lower() not in (it["title"] + " " + it["first"] + " " + it["folder"]).lower():
                continue
            it["active"] = bool(it.get("updated") and now - it["updated"] < ACTIVE_S)
            out.append(it)
    out.sort(key=lambda x: x.get("updated") or 0, reverse=True)
    return {"items": out[:limit], "total": len(out), "automated_hidden": hidden}


def item(agent, nid):
    """One outside conversation by agent and id, read from the agent's own history; None if it does not exist."""
    if agent not in config.AGENTS or not native.UUID.match(nid or ""):
        return None
    if agent == "agy":
        try:
            rows = _agy_rows("WHERE conversation_id = ?", (nid,))
        except sqlite3.Error:
            rows = []
        it = _agy_item(rows[0]) if rows else None
        return it
    loc = _locate(agent, nid)
    if not loc:
        return None
    it = (_claude_item if agent == "claude" else _codex_item)(loc["path"])
    if it:
        it.update(updated=loc["mtime"], path=loc["path"])
    return it


def turns(agent, nid, limit=40):
    """The last turns of an outside conversation (Claude, Codex). agy keeps its conversations in its own internal
    format, so only its summary index is read: its preview is returned instead of turns."""
    it = item(agent, nid)
    if not it:
        return None, []
    if agent == "agy":
        return it, []
    return it, (_claude_turns if agent == "claude" else _codex_turns)(it["path"], limit)


def context_text(agent, nid, max_chars=12000):
    """The outside conversation as plain text for an agent that cannot resume it (oldest first, newest kept)."""
    it, ts = turns(agent, nid, limit=60)
    if not it:
        return ""
    who = config.AGENT_LABEL[agent]
    lines = [f"{'Tarek' if t['role'] == 'you' else who}: {t['text'].strip()}" for t in ts]
    text = "\n\n".join(lines)
    if len(text) > max_chars:
        text = "[earlier part left out]\n\n" + text[-max_chars:]
    return text or (f"(summary from {who}'s own index) {it['title']}: {it['first']}" if it else "")
