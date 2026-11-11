"""Project reference workspaces (09-Nov-2026).

Tarek: "Turn projects into maintained reference workspaces: reference documents, approved decisions, terminology,
templates and guidelines, with source, date, version and applicability; states current, superseded, withdrawn, needs
review. When a new reference replaces an older one, record that relationship and prevent automatic use of the superseded
version in new work (example: once the new Floward brand identity is approved, agents should not reuse the previous one).
Surface conflicting references rather than silently choosing one. Preserve my approval requirement ... Agents must not
approve their own conclusions or promote them into authoritative project facts."

Only Tarek's own requests (the token-holding screen) create or change references; an agent cannot reach these routes.
Agents only ever SEE current references (for_project), through the task state; superseded, withdrawn and needs-review
entries are listed for Tarek but never given to agents as applicable. Two current references of the same kind and topic
are a conflict: both are shown to agents marked CONFLICT, and Tarek sees the conflict to resolve.
"""
import json
import re
import time
import uuid

KINDS = ("document", "decision", "terminology", "template", "guideline")
STATUSES = ("current", "superseded", "withdrawn", "needs_review")
SCHEMA = """
CREATE TABLE IF NOT EXISTS project_refs(id TEXT PRIMARY KEY, project TEXT, kind TEXT, title TEXT, topic TEXT, content TEXT,
  path TEXT, source TEXT, ref_date TEXT, version TEXT, applies_to TEXT, status TEXT, supersedes TEXT, superseded_by TEXT,
  history TEXT, created REAL, updated REAL);
CREATE INDEX IF NOT EXISTS pref_p ON project_refs(project, status);
"""
_store = None
GLOBAL = "*"               # 11-Nov: general references apply to every conversation, with or without a project
baseline_provider = None   # set by server.py: the SAP extract in use, as one more reference agents see


def bind(store):
    global _store
    _store = store
    with store.lock:
        store.meta.executescript(SCHEMA)
        store.meta.commit()


def _topic(title, topic=""):
    t = (topic or title or "").lower()
    return re.sub(r"\s+", " ", re.sub(r"\b(v\d+(\.\d+)*|version \d+|\d{4}[-/]\d{2}([-/]\d{2})?)\b", " ", t)).strip()[:120]


def _cols():
    return [c[0] for c in _store.meta.execute("SELECT * FROM project_refs LIMIT 0").description]


def _row(r, cols):
    d = dict(zip(cols, r))
    d["history"] = json.loads(d.get("history") or "[]")
    return d


def get(rid):
    r = _store.meta.execute("SELECT * FROM project_refs WHERE id=?", (rid,)).fetchone()
    return _row(r, _cols()) if r else None


def list_project(project, include_all=True):
    cols = _cols()
    q = "SELECT * FROM project_refs WHERE project=?" + ("" if include_all else " AND status='current'") + " ORDER BY created"
    return [_row(r, cols) for r in _store.meta.execute(q, (project,))]


def create(project, *, kind, title, content="", path="", source="", ref_date="", version="", applies_to="", topic="",
           supersedes=None, status="current"):
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    title = " ".join(str(title or "").split())[:200]
    if not title or not project:
        raise ValueError("a reference needs a project and a title")
    if supersedes and not get(supersedes):
        raise KeyError("the reference to replace does not exist")
    rid = uuid.uuid4().hex[:12]
    now = time.time()
    with _store.lock:
        _store.meta.execute("INSERT INTO project_refs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (rid, project, kind, title, _topic(title, topic), str(content or "")[:20000], str(path or "")[:500],
                             str(source or "")[:300], str(ref_date or "")[:40], str(version or "")[:40],
                             str(applies_to or "")[:500], status, "", "",
                             json.dumps([{"at": now, "action": "created", "status": status}]), now, now))
        _store.meta.commit()
    if supersedes:
        supersede(supersedes, rid)
    return get(rid)


def _set(rid, action, **kw):
    r = get(rid)
    if not r:
        raise KeyError(rid)
    hist = r["history"] + [{"at": time.time(), "action": action, **{k: v for k, v in kw.items() if k != "content"}}]
    sets = "".join(f"{k}=?, " for k in kw)
    with _store.lock:
        _store.meta.execute(f"UPDATE project_refs SET {sets}history=?, updated=? WHERE id=?",
                            (*kw.values(), json.dumps(hist), time.time(), rid))
        _store.meta.commit()
    return get(rid)


def update(rid, **fields):
    allowed = {k: v for k, v in fields.items() if k in ("title", "content", "path", "source", "ref_date", "version",
                                                         "applies_to", "kind", "status", "topic")}
    if "status" in allowed and allowed["status"] not in STATUSES:
        raise ValueError("bad status")
    if "kind" in allowed and allowed["kind"] not in KINDS:
        raise ValueError("bad kind")
    if "topic" in allowed or "title" in allowed:
        cur = get(rid) or {}
        allowed["topic"] = _topic(allowed.get("title") or cur.get("title"), allowed.get("topic", ""))
    return _set(rid, "edited", **allowed)


def supersede(old_id, new_id):
    """`new_id` replaces `old_id`: the old one is no longer used in new work; the link is kept both ways."""
    if old_id == new_id:
        raise ValueError("a reference cannot supersede itself")
    if not get(new_id) or not get(old_id):
        raise KeyError("unknown reference")
    _set(old_id, "superseded", status="superseded", superseded_by=new_id)
    return _set(new_id, "supersedes", supersedes=old_id)


def conflicts(project):
    """Current references of the same kind and topic: Agent Studio does not choose between them."""
    groups = {}
    for r in list_project(project, include_all=False):
        groups.setdefault((r["kind"], r["topic"]), []).append(r)
    return [{"kind": k, "topic": t, "ids": [r["id"] for r in rs], "titles": [r["title"] for r in rs]}
            for (k, t), rs in groups.items() if len(rs) > 1]


def list_all():
    cols = _cols()
    return [_row(r, cols) for r in _store.meta.execute("SELECT * FROM project_refs ORDER BY project, created")]


def for_project(project):
    """What agents may use: current references only, conflicting ones flagged. Called by taskstate.
    11-Nov: general references (project "*") and the SAP extract in use come first, for every conversation."""
    if _store is None:
        return []
    out = []
    if baseline_provider:
        try:
            b = baseline_provider()
            if b:
                out.append(b)
        except Exception:
            pass
    scopes = [GLOBAL] + ([project] if project and project != GLOBAL else [])
    clash = {i for p in scopes for c in conflicts(p) for i in c["ids"]}
    for r in [x for p in scopes for x in list_project(p, include_all=False)]:
        out.append({"kind": r["kind"], "name": r["title"] + (" [CONFLICT: another current reference covers the same topic; "
                                                             "ask Tarek which applies]" if r["id"] in clash else ""),
                    "path": r["path"] or None, "version": r["version"] or None, "status": "current",
                    "source": r["source"], "date": r["ref_date"], "applies_to": r["applies_to"],
                    "content": r["content"][:1500] if r["content"] else ""})
    return out
