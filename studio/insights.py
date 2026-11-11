"""Insights across conversations (09-Nov-2026): search, weekly usage, project handover pack, out-of-bounds report.

All four read the existing store; none of them writes conversation content anywhere except the handover zip, which is
built only from persisted, non-sensitive conversations of one project.

  search(store, q, limit=40)            titles, user and agent messages, file names and file text (Arabic-aware)
  usage_week(store, days=7)             calls, busy seconds and MEASURED tokens per day / per project, per agent
  build_handover(store, project, dest)  zip: latest deliverables, approved decisions, current references, index
  outside_report(store, project)        scope.outside events per agent and folder

Privacy rules shared by all of them:
  * sensitive conversations (sensitive=1) are never searched, never named and never exported; usage and the outside
    report count them without titles or paths;
  * ephemeral conversations keep content in memory only, so they are never searched or exported;
  * fixture (test) conversations are left out of search and usage unless a caller asks for them explicitly.
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

CONTRACT_BLOCK = re.compile(r"```peer-result[\s\S]*?```")
MESSAGE_TYPES = ("user.message", "agent.message")
TEXT_EXT = {".md", ".txt", ".csv", ".json", ".py"}
ZIP_EXT = {".docx", ".xlsx"}
MAX_FILE_BYTES = 2 * 1024 * 1024        # read at most 2 MB of any one file (decompressed, for docx/xlsx)
MAX_FILES = 200                         # at most 200 files examined per query
SNIPPET = 160
PRIVATE = "(private)"                  # usage bucket for sensitive and memory-only conversations (no project name)
HANDOVER_RX = re.compile(r"^handover-[A-Za-z0-9_-]{1,100}\.zip$")


def data_dir(store) -> Path:
    return Path(store._paths["meta"]).parent


def _inside(p: Path, root: Path) -> bool:
    try:
        p = Path(os.path.normcase(str(p.resolve())))
        root = Path(os.path.normcase(str(root.resolve())))
    except OSError:
        return False
    return p == root or root in p.parents


# ---------------------------------------------------------------- Arabic and English normalisation
_ALEF = {"آ": "ا", "أ": "ا", "إ": "ا", "ٱ": "ا"}   # آ أ إ ٱ -> ا
_MAP = {**_ALEF, "ة": "ه", "ى": "ي"}                                    # ة -> ه, ى -> ي
_DROP = set(chr(c) for c in range(0x064B, 0x0653)) | {"ٰ", "ـ"}                  # harakat, dagger alef, tatweel


def normalise_map(text: str):
    """(normalised text, index list): out[i] came from text[idx[i]]. Case-folded, Arabic letter variants unified,
    diacritics and tatweel removed, whitespace runs collapsed to one space."""
    out, idx = [], []
    prev_space = False
    for i, ch in enumerate(text or ""):
        if ch in _DROP:
            continue
        if ch.isspace():
            if prev_space:
                continue
            out.append(" ")
            idx.append(i)
            prev_space = True
            continue
        prev_space = False
        ch = _MAP.get(ch, ch)
        for f in ch.casefold():
            out.append(f)
            idx.append(i)
    return "".join(out), idx


def normalise(text: str) -> str:
    return normalise_map(text)[0].strip()


def _match(text: str, nq: str, terms):
    """(start, end) in the ORIGINAL text of the first hit, or None. The whole phrase wins; otherwise every term must
    appear and the snippet centres on the first term."""
    if not text:
        return None
    nt, idx = normalise_map(text)
    pos = nt.find(nq)
    length = len(nq)
    if pos < 0:
        if len(terms) < 2 or not all(t in nt for t in terms):
            return None
        pos, length = nt.find(terms[0]), len(terms[0])
    start = idx[pos]
    end = idx[pos + length - 1] + 1
    return start, end


def _snippet(text: str, span) -> str:
    start, end = span
    room = max(0, SNIPPET - (end - start)) // 2
    a, b = max(0, start - room), min(len(text), end + room)
    pre, hit, post = text[a:start], text[start:end], text[end:b]
    s = ("..." if a > 0 else "") + pre + "«" + hit + "»" + post + ("..." if b < len(text) else "")
    return re.sub(r"\s+", " ", s).strip()


def strip_contract(text: str) -> str:
    return CONTRACT_BLOCK.sub("", text or "").strip()


# ---------------------------------------------------------------- bounded file text extraction (cached by path + mtime)
_cache: "OrderedDict[str, tuple]" = OrderedDict()
_cache_lock = threading.Lock()
_CACHE_MAX = 400


def _xml_text(raw: bytes) -> str:
    return html.unescape(raw.decode("utf-8", errors="replace"))


def _read_member(z: zipfile.ZipFile, name: str, budget: int) -> bytes:
    try:
        with z.open(name) as f:
            return f.read(max(0, budget))
    except KeyError:
        return b""


def _docx_text(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        raw = _read_member(z, "word/document.xml", MAX_FILE_BYTES).decode("utf-8", errors="replace")
    paras = []
    for para in re.split(r"</w:p>", raw):
        bits = re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", para)
        if bits:
            paras.append(html.unescape("".join(bits)))
    return "\n".join(paras)


def _xlsx_text(p: Path) -> str:
    out, budget = [], MAX_FILE_BYTES
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        raw = _read_member(z, "xl/sharedStrings.xml", budget)
        budget -= len(raw)
        for si in re.findall(rb"<si>([\s\S]*?)</si>", raw):
            out.append(_xml_text(b"".join(re.findall(rb"<t(?:\s[^>]*)?>([^<]*)</t>", si))))
        for n in sorted(x for x in names if re.match(r"xl/worksheets/sheet\d+\.xml$", x)):
            if budget <= 0:
                break
            raw = _read_member(z, n, budget)
            budget -= len(raw)
            # inline strings and literal values; shared-string indexes (t="s") are already covered above
            for cell in re.findall(rb"<c\b([^>]*)>([\s\S]*?)</c>", raw):
                attrs, inner = cell
                if b't="s"' in attrs:
                    continue
                for v in re.findall(rb"<(?:v|t)(?:\s[^>]*)?>([^<]*)</(?:v|t)>", inner):
                    out.append(_xml_text(v))
    return "\n".join(x for x in out if x)


def file_text(path) -> str | None:
    """Text of a supported file (at most 2 MB read), cached by path and modification time; None when unsupported."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in TEXT_EXT and ext not in ZIP_EXT:
        return None
    try:
        st = p.stat()
    except OSError:
        return None
    key = os.path.normcase(str(p))
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            _cache.move_to_end(key)
            return hit[2]
    try:
        if ext in TEXT_EXT:
            with open(p, "rb") as f:
                text = f.read(MAX_FILE_BYTES).decode("utf-8", errors="replace")
        elif ext == ".docx":
            text = _docx_text(p)
        else:
            text = _xlsx_text(p)
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError):
        text = ""
    with _cache_lock:
        _cache[key] = (st.st_mtime_ns, st.st_size, text)
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return text


# ---------------------------------------------------------------- session selection
def _session_rows(store):
    cols = [c[0] for c in store.meta.execute("SELECT * FROM sessions LIMIT 0").description]
    return [dict(zip(cols, r)) for r in store.meta.execute("SELECT * FROM sessions ORDER BY updated DESC")]


def _searchable(s, include_fixture=False):
    return (not int(s.get("sensitive") or 0) and s.get("retention") != "ephemeral"
            and (include_fixture or not int(s.get("fixture") or 0)))


# ---------------------------------------------------------------- 1. search
def search(store, q, limit=40, include_fixture=False, project=None):
    q = str(q or "").strip()
    limit = max(1, min(int(limit or 40), 200))
    nq = normalise(q)
    if not nq:
        return {"q": q, "results": [], "searched": {"sessions": 0, "files": 0}, "truncated": False}
    terms = [t for t in nq.split(" ") if t]
    sessions = [s for s in _session_rows(store) if _searchable(s, include_fixture)
                and (project is None or (s.get("project") or "") == project)]
    results = []

    def add(kind, s, text, span, ts, **extra):
        results.append({"kind": kind, "session_id": s["id"], "session_title": s.get("title") or "",
                        "project": s.get("project") or "", "snippet": _snippet(text, span), "ts": ts, **extra})

    by_id = {s["id"]: s for s in sessions}
    for s in sessions:
        title = s.get("title") or ""
        span = _match(title, nq, terms)
        if span:
            add("title", s, title, span, s.get("updated") or s.get("created"))
        # the opening request lives in the first brief; it is the conversation's first message (seq 0)
        try:
            b = store.brief(s["id"], 1) or {}
        except Exception:
            b = {}
        req = str(b.get("request") or "")
        span = _match(req, nq, terms)
        if span:
            add("message", s, req, span, s.get("created"), seq=0, sender="you")
        rows = store.meta.execute("SELECT id, seq, ts, sender FROM events WHERE session_id=? AND type IN (?,?) ORDER BY seq",
                                  (s["id"], *MESSAGE_TYPES)).fetchall()
        if not rows:
            continue
        bodies = {eid: body for eid, body in store.content.execute(
            "SELECT event_id, body FROM event_body WHERE session_id=?", (s["id"],))}
        for eid, seq, ts, sender in rows:
            raw = bodies.get(eid)
            if not raw:
                continue
            try:
                text = strip_contract(str((json.loads(raw) or {}).get("text") or ""))
            except (ValueError, AttributeError):
                continue
            span = _match(text, nq, terms)
            if span:
                add("message", s, text, span, ts, seq=seq, sender=sender)

    # files: the newest version of each (conversation, name), newest first, at most MAX_FILES examined
    deliver = data_dir(store) / "deliverables"
    latest = {}
    if by_id:
        marks = ",".join("?" * len(by_id))
        for row in store.meta.execute(f"SELECT id, session_id, name, version, path, created FROM artifacts "
                                      f"WHERE session_id IN ({marks}) ORDER BY created", tuple(by_id)):
            latest[(row[1], row[2])] = row
    files = sorted(latest.values(), key=lambda r: r[5] or 0, reverse=True)
    truncated = len(files) > MAX_FILES
    examined = 0
    for aid, sid, name, version, path, created in files[:MAX_FILES]:
        s = by_id[sid]
        span = _match(name or "", nq, terms)
        if span:
            add("file_name", s, name, span, created, artifact_id=aid, file_name=name, version=version)
        p = Path(path or "")
        if not path or not _inside(p, deliver) or p.suffix.lower() not in TEXT_EXT | ZIP_EXT:
            continue
        examined += 1
        text = file_text(p)
        span = _match(text or "", nq, terms)
        if span:
            add("file_text", s, text, span, created, artifact_id=aid, file_name=name, version=version)

    results.sort(key=lambda r: (0 if r["kind"] == "title" else 1, -(r["ts"] or 0)))
    if len(results) > limit:
        truncated = True
    return {"q": q, "results": results[:limit], "searched": {"sessions": len(sessions), "files": examined},
            "truncated": truncated}


# ---------------------------------------------------------------- 2. weekly usage
def measured_tokens(usage):
    """Tokens the agent CLI itself reported for this call, or None (no measurement). Same rule as evaluation.py:
    a test fixture's numbers are not a measurement."""
    u = usage or {}
    if not isinstance(u, dict) or "FIXTURE" in str(u.get("cost_source") or "").upper():
        return None
    v = u.get("tokens")
    if isinstance(v, dict):
        v = sum(int(v.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                             "cache_creation_input_tokens"))
    if isinstance(u.get("usage"), dict) and u["usage"].get("total_tokens") is not None:
        v = u["usage"]["total_tokens"]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v)


def _cell():
    return {"calls": 0, "busy": 0.0, "ended": 0, "open": 0, "tok": 0, "tok_calls": 0, "no_tok": 0}


def _label(c):
    return {
        "calls": {"value": c["calls"], "label": "measured", "source": "task records"},
        "busy_seconds": {"value": round(c["busy"], 1), "label": "measured" if c["ended"] else "unavailable",
                         "source": "task start and end times", "calls_without_end": c["open"]},
        "tokens": {"value": c["tok"] if c["tok_calls"] else None,
                   "label": "measured" if c["tok_calls"] else "unavailable",
                   "source": "usage reported by the agent CLI" if c["tok_calls"] else "no call reported a measured value",
                   "measured_calls": c["tok_calls"], "no_measurement": c["no_tok"]},
    }


def usage_week(store, days=7, now=None):
    days = max(1, min(int(days or 7), 90))
    now = now or time.time()
    d0 = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    since = d0.timestamp() - (days - 1) * 86400
    rows = store.meta.execute(
        "SELECT t.agent, t.started, t.ended, t.created, t.usage, COALESCE(s.project, ''), "
        "COALESCE(s.sensitive, 0) OR COALESCE(s.retention, '') = 'ephemeral' "
        "FROM tasks t JOIN sessions s ON s.id = t.session_id WHERE COALESCE(s.fixture, 0) = 0 "
        "AND COALESCE(t.started, t.created) >= ?", (since,)).fetchall()
    by_day, by_project, totals = {}, {}, {}
    sensitive_calls = 0
    for agent, started, ended, created, usage, project, sensitive in rows:
        t0 = started or created
        day = datetime.fromtimestamp(t0).strftime("%Y-%m-%d")
        try:
            u = json.loads(usage or "{}")
        except ValueError:
            u = {}
        tok = measured_tokens(u)
        sensitive_calls += 1 if sensitive else 0
        # 09-Nov (Codex review): a private (sensitive or memory-only) conversation never reveals its project name
        pkey = PRIVATE if sensitive else project
        for c in (by_day.setdefault(day, {}).setdefault(agent, _cell()),
                  by_project.setdefault(pkey, {}).setdefault(agent, _cell()),
                  totals.setdefault(agent, _cell())):
            c["calls"] += 1
            if started and ended:
                c["busy"] += max(0.0, ended - started)
                c["ended"] += 1
            else:
                c["open"] += 1
            if tok is None:
                c["no_tok"] += 1
            else:
                c["tok"] += tok
                c["tok_calls"] += 1
    all_days = [datetime.fromtimestamp(since + i * 86400 + 3600).strftime("%Y-%m-%d") for i in range(days)]
    return {
        "days": days, "since": since, "until": now,
        "by_day": [{"date": d, "agents": {a: _label(c) for a, c in sorted(by_day.get(d, {}).items())}} for d in all_days],
        "by_project": [{"project": "" if p == PRIVATE else p, "private": p == PRIVATE,
                        "agents": {a: _label(c) for a, c in sorted(ag.items())}} for p, ag in sorted(by_project.items())],
        "totals": {a: _label(c) for a, c in sorted(totals.items())},
        "sensitive_calls_included": sensitive_calls,
        "excluded": "test fixture conversations",
        "labels": {"measured": "read from task records or reported by the agent CLI for that call",
                   "unavailable": "no call in this cell carried a measured value; nothing is estimated"},
        "money": {"value": None, "label": "unavailable", "note": "money is never estimated"},
    }


# ---------------------------------------------------------------- 3. handover pack
def _slug(s, n=40):
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", str(s or "")).strip("-")[:n]
    return s or "project"


def _when(ts):
    return datetime.fromtimestamp(ts).strftime("%d-%b-%Y %I:%M %p") if ts else ""   # 11-Nov: 12-hour (Tarek)


def _safe_name(name, used):
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", Path(str(name or "file")).name).strip(" .") or "file"
    out, i = base, 2
    while out.lower() in used:
        stem, ext = os.path.splitext(base)
        out, i = f"{stem} ({i}){ext}", i + 1
    used.add(out.lower())
    return out


def build_handover(store, project, dest_dir):
    from . import references   # bound by server.py at import time
    project = str(project or "").strip()
    if not project:
        raise ValueError("a handover pack needs a project")
    deliver = data_dir(store) / "deliverables"
    sessions = [s for s in _session_rows(store) if (s.get("project") or "") == project]
    if not sessions:
        raise KeyError("no conversations in this project")
    sensitive = [s for s in sessions if int(s.get("sensitive") or 0)]
    ephemeral = [s for s in sessions if not int(s.get("sensitive") or 0) and s.get("retention") == "ephemeral"]
    keep = {s["id"]: s for s in sessions if not int(s.get("sensitive") or 0) and s.get("retention") != "ephemeral"}

    # latest version of each deliverable by name, across the project's kept conversations
    latest = {}
    for sid in keep:
        for a in store.artifacts(sid):
            cur = latest.get(a["name"])
            if cur is None or (a["created"] or 0) >= (cur["created"] or 0):
                latest[a["name"]] = a
    files, missing, used = [], [], set()
    for name, a in sorted(latest.items(), key=lambda kv: kv[0].lower()):
        p = Path(a["path"] or "")
        if not a["path"] or not _inside(p, deliver) or not p.is_file():
            missing.append(name)
            continue
        files.append({"name": name, "zip_path": "deliverables/" + _safe_name(name, used), "version": a["version"],
                      "date": _when(a["created"]), "created": a["created"], "sha256": a["sha256"], "bytes": a["bytes"],
                      "verification": a["verification"] or "", "artifact_id": a["id"], "session_id": a["session_id"],
                      "session_title": keep[a["session_id"]]["title"] or "", "_path": p})

    decisions = []
    for sid, s in keep.items():
        for pr in store.proposals(sid):
            if pr["status"] != "approved":
                continue
            text = ""
            for e in store.meta.execute("SELECT id FROM events WHERE id=? AND session_id=?", (pr["source_event_id"], sid)):
                body = store._get(sid, "event", e[0]) or {}
                text = strip_contract(str(body.get("text") or ""))[:4000]
            decisions.append({"title": pr["title"] or "(title not retained)", "text": text,
                              "approved_by": pr["decision_actor"] or "", "approved_at": _when(pr["decided_at"]),
                              "decided": pr["decided_at"] or 0, "session_id": sid, "session_title": s["title"] or "",
                              "artifact_id": pr["artifact_id"], "version": pr["version"]})
    decisions.sort(key=lambda d: d["decided"])

    try:
        refs = references.list_project(project, include_all=False)
    except Exception:
        refs = []

    # documents
    stamp = time.strftime("%d-%b-%Y %I:%M %p")
    dmd = [f"# Decisions: {project}", "", f"Approved proposals, oldest first. Built {stamp}.", ""]
    for i, d in enumerate(decisions, 1):
        dmd += [f"## {i}. {d['title']}", "", f"- Approved by: {d['approved_by']}", f"- Approved on: {d['approved_at']}",
                f"- Source conversation: {d['session_title']} ({d['session_id']})"]
        if d["artifact_id"]:
            dmd.append(f"- File: {d['artifact_id']} version {d['version']}")
        dmd += ["", d["text"] or "(source message text not retained)", ""]
    if not decisions:
        dmd.append("No approved proposals in this project.")
    rmd = [f"# References: {project}", "", f"Current references only. Built {stamp}.", ""]
    for r in refs:
        rmd += [f"## {r['title']}", "", f"- Kind: {r['kind']}", f"- Version: {r['version'] or 'not stated'}",
                f"- Date: {r['ref_date'] or 'not stated'}", f"- Source: {r['source'] or 'not stated'}",
                f"- Applies to: {r['applies_to'] or 'not stated'}"]
        if r["path"]:
            rmd.append(f"- Path: {r['path']}")
        if r["content"]:
            rmd += ["", r["content"]]
        rmd.append("")
    if not refs:
        rmd.append("No current references in this project.")

    excl_note = []
    if sensitive:
        excl_note.append(f"{len(sensitive)} sensitive conversation(s) left out")
    if ephemeral:
        excl_note.append(f"{len(ephemeral)} conversation(s) kept in memory only left out")
    if missing:
        excl_note.append(f"{len(missing)} file(s) no longer on disk: " + ", ".join(missing))

    imd = [f"# Handover pack: {project}", "", f"Built {stamp} from {len(keep)} conversation(s).", ""]
    imd += ["## Deliverables (latest version of each)", ""]
    imd += [f"- [{f['name']}]({f['zip_path']}) version {f['version']}, {f['date']}, from \"{f['session_title']}\""
            + (f", verification: {f['verification']}" if f["verification"] else "") for f in files] or ["None."]
    imd += ["", f"## Decisions ({len(decisions)})", "", "See [decisions.md](decisions.md)."]
    imd += [f"- {d['title']} (approved {d['approved_at']} by {d['approved_by']}, from \"{d['session_title']}\")"
            for d in decisions]
    imd += ["", f"## References ({len(refs)})", "", "See [references.md](references.md)."]
    imd += [f"- {r['title']} ({r['kind']}, {r['ref_date'] or 'no date'})" for r in refs]
    imd += ["", "## Conversations", ""]
    imd += [f"- {s['title'] or s['id']} ({_when(s['created'])})" for s in sorted(keep.values(), key=lambda x: x["created"] or 0)]
    if excl_note:
        imd += ["", "## Not included", ""] + [f"- {x}" for x in excl_note]

    e = html.escape
    rows_f = "".join(f"<tr><td><a href=\"{e(f['zip_path'])}\">{e(f['name'])}</a></td><td>{f['version']}</td>"
                     f"<td>{e(f['date'])}</td><td>{e(f['session_title'])}</td><td>{e(f['verification'])}</td></tr>"
                     for f in files) or "<tr><td colspan=5>None.</td></tr>"
    rows_d = "".join(f"<tr><td>{e(d['title'])}</td><td>{e(d['approved_by'])}</td><td>{e(d['approved_at'])}</td>"
                     f"<td>{e(d['session_title'])}</td></tr>" for d in decisions) or "<tr><td colspan=4>None.</td></tr>"
    rows_r = "".join(f"<tr><td>{e(r['title'])}</td><td>{e(r['kind'])}</td><td>{e(r['version'] or '')}</td>"
                     f"<td>{e(r['ref_date'] or '')}</td><td>{e(r['source'] or '')}</td></tr>" for r in refs) \
        or "<tr><td colspan=5>None.</td></tr>"
    rows_s = "".join(f"<li>{e(s['title'] or s['id'])} ({e(_when(s['created']))})</li>"
                     for s in sorted(keep.values(), key=lambda x: x["created"] or 0))
    excl_html = ("<h2>Not included</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in excl_note) + "</ul>") if excl_note else ""
    index_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Handover pack</title>
<style>
:root{{--bg:#ffffff;--fg:#1d2327;--muted:#5f6b73;--line:#d9dee2}}
@media (prefers-color-scheme: dark){{:root{{--bg:#14181b;--fg:#e8ecef;--muted:#9aa6ae;--line:#2c3439}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,"Segoe UI",Tahoma,sans-serif;margin:0 auto;max-width:980px;padding:24px 16px}}
h1{{font-size:24px}} h2{{font-size:18px;margin-top:28px}} p.m{{color:var(--muted)}}
table{{border-collapse:collapse;width:100%}} th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:start;vertical-align:top}}
th{{color:var(--muted);font-weight:600}} a{{color:inherit}}
</style></head><body>
<h1>Handover pack: {e(project)}</h1>
<p class="m">Built {e(stamp)} from {len(keep)} conversation(s).</p>
<h2>Deliverables (latest version of each)</h2>
<table><tr><th>File</th><th>Version</th><th>Date</th><th>Source conversation</th><th>Verification</th></tr>{rows_f}</table>
<h2>Decisions ({len(decisions)})</h2><p class="m">Full text in <a href="decisions.md">decisions.md</a>.</p>
<table><tr><th>Decision</th><th>Approved by</th><th>Approved on</th><th>Source conversation</th></tr>{rows_d}</table>
<h2>References ({len(refs)})</h2><p class="m">Full text in <a href="references.md">references.md</a>.</p>
<table><tr><th>Reference</th><th>Kind</th><th>Version</th><th>Date</th><th>Source</th></tr>{rows_r}</table>
<h2>Conversations</h2><ul>{rows_s}</ul>
{excl_html}
</body></html>
"""

    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    name = f"handover-{_slug(project)}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.zip"
    tmp = dest / (name + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", index_html)
        z.writestr("index.md", "\n".join(imd) + "\n")
        z.writestr("decisions.md", "\n".join(dmd) + "\n")
        z.writestr("references.md", "\n".join(rmd) + "\n")
        for f in files:
            z.write(f["_path"], f["zip_path"])
    os.replace(tmp, dest / name)
    return {
        "name": name, "download": f"/api/handover/{name}",
        "files": [{k: v for k, v in f.items() if not k.startswith("_") and k != "created"} for f in files],
        "decisions": len(decisions), "references": len(refs), "conversations": len(keep),
        "excluded": {"sensitive_sessions": len(sensitive), "memory_only_sessions": len(ephemeral), "missing_files": missing},
    }


def handover_path(store, name):
    """Path of a built pack, or None when the name is unsafe or the file is not inside DATA/exports."""
    if not HANDOVER_RX.match(str(name or "")):
        return None
    root = data_dir(store) / "exports"
    p = root / name
    if not _inside(p, root) or not p.is_file():
        return None
    return p


# ---------------------------------------------------------------- 4. out-of-bounds report
def _folder(path):
    p = str(path).replace("/", "\\").rstrip("\\")
    head, _, last = p.rpartition("\\")
    return head if head and "." in last else p


def outside_report(store, project):
    project = str(project or "").strip()
    sessions = {s["id"]: s for s in _session_rows(store) if (s.get("project") or "") == project}
    agents, sens_events, sens_sessions, total = {}, 0, set(), 0
    if sessions:
        marks = ",".join("?" * len(sessions))
        rows = store.meta.execute(f"SELECT session_id, ts, sender, meta FROM events WHERE type='scope.outside' "
                                  f"AND session_id IN ({marks}) ORDER BY ts", tuple(sessions)).fetchall()
    else:
        rows = []
    for sid, ts, sender, meta in rows:
        try:
            m = json.loads(meta or "{}")
        except ValueError:
            m = {}
        agent = m.get("agent") or sender or "unknown"
        a = agents.setdefault(agent, {"agent": agent, "events": 0, "folders": {}, "sensitive_events": 0})
        a["events"] += 1
        total += 1
        if int(sessions[sid].get("sensitive") or 0) or sessions[sid].get("retention") == "ephemeral":   # Codex 09-Nov
            a["sensitive_events"] += 1
            sens_events += 1
            sens_sessions.add(sid)
            continue
        for p in m.get("paths") or []:
            f = a["folders"].setdefault(_folder(p).lower(), {"folder": _folder(p), "count": 0, "first": ts, "last": ts,
                                                             "session_ids": []})
            f["count"] += 1
            f["first"], f["last"] = min(f["first"], ts), max(f["last"], ts)
            if sid not in f["session_ids"]:
                f["session_ids"].append(sid)
    out = []
    for a in sorted(agents.values(), key=lambda x: -x["events"]):
        a["folders"] = sorted(a["folders"].values(), key=lambda f: (-f["count"], f["folder"].lower()))
        out.append(a)
    return {"project": project, "conversations": len(sessions), "events": total, "agents": out,
            "sensitive": {"events": sens_events, "conversations": len(sens_sessions),
                          "note": "counted only; paths in sensitive conversations are not shown"},
            "note": "observed after the fact, not blocked: a tool call touched a path outside the project's folders"}


# ---------------------------------------------------------------- 5. usual step times (09-Nov-2026)
def role_kind(role):
    """'round 2: critique and revision' -> 'critique and revision'; 'workstream owner (w2)' -> 'workstream owner'."""
    r = re.sub(r"^round \d+:\s*", "", str(role or "").strip().lower())
    return re.sub(r"\s*\([^)]*\)\s*$", "", r).strip()


def task_timing(store, days=30, min_runs=5, now=None):
    """Median wall time of finished calls per agent and kind of step, from the last `days` days. Measured only: a kind
    with fewer than `min_runs` finished calls gives no figure. Test (fixture) conversations are left out."""
    since = (now or time.time()) - days * 86400
    rows = store.meta.execute(
        "SELECT t.agent, t.role, t.ended - t.started FROM tasks t JOIN sessions s ON s.id = t.session_id "
        "WHERE COALESCE(s.fixture, 0) = 0 AND t.status = 'completed' AND t.started IS NOT NULL AND t.ended IS NOT NULL "
        "AND t.ended > t.started AND t.started >= ?", (since,)).fetchall()
    groups, per_agent = {}, {}
    for agent, role, secs in rows:
        groups.setdefault((agent, role_kind(role)), []).append(secs)
        per_agent.setdefault(agent, []).append(secs)

    def med(v):
        v = sorted(v)
        return round(v[len(v) // 2], 1)
    return {"days": days, "min_runs": min_runs, "label": "measured",
            "by_kind": [{"agent": a, "kind": k, "median_s": med(v), "n": len(v)}
                        for (a, k), v in sorted(groups.items()) if len(v) >= min_runs],
            "by_agent": {a: {"median_s": med(v), "n": len(v)} for a, v in sorted(per_agent.items()) if len(v) >= min_runs}}
