"""Evidence-based, version-bound reviews (09-Nov-2026).

Tarek: "Expand 'Reviewed' into an explicit record of what was checked, by whom, and against which version ... Agent
agreement alone must not count as proof of correctness. Do not display invented confidence percentages ... Bind reviews to
the exact artifact version or content hash. If the artifact changes, invalidate the affected review or rerun the necessary
checks."

One row per (deliverable version, criterion, reviewer):
  status    passed | partial | failed | not_checked
  reviewer  an agent ("codex") or an automated check ("check:opens", "check:formula-errors", ...)
  evidence  what the reviewer pointed to; a "met" claim WITHOUT evidence is recorded as partial, never passed
  sha256    the exact content the row is about; a newer version of the same file makes older rows stale (kept, shown as
            "for v2; v3 not checked")
Automated checks are deterministic and honest about their reach: they prove a file opens and has no broken formulas, not
that its content is right. Checks that cannot be automated (citations, business correctness) are recorded as not_checked
with the reason, so the screen never implies more than was checked.
"""
import json
import re
import time
import uuid
import zipfile
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY, session_id TEXT, artifact_id TEXT, name TEXT, version INTEGER,
  sha256 TEXT, target TEXT, criterion TEXT, status TEXT, reviewer TEXT, evidence TEXT, task_id TEXT, created REAL,
  stale INTEGER DEFAULT 0, stale_reason TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS rv_s ON reviews(session_id, name, created);
"""
STATUSES = ("passed", "partial", "failed", "not_checked")
EXCEL_ERRORS = re.compile(r"^#(REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|NULL!|SPILL!|CALC!)")


EMPTY_EVIDENCE = {"", "yes", "ok", "okay", "true", "met", "done", "n/a", "na", "none", "-", "pass", "passed", "looks good",
                  "agreed", "agree", "confirmed", "correct"}


def has_evidence(ev):
    """Evidence is something to point at, not a restated verdict ('yes', 'met', 'looks good' do not count)."""
    e = str(ev or "").strip().lower().rstrip(".!")
    return len(e) >= 4 and e not in EMPTY_EVIDENCE


def ensure(store):
    with store.lock:
        store.meta.executescript(SCHEMA)
        store.meta.commit()


def add(store, sid, *, name, version, sha256, criterion, status, reviewer, evidence="", artifact_id=None, target="file",
        task_id=None):
    assert status in STATUSES, status
    if not reviewer.startswith("check:") and store.ephemeral(sid):
        # a sensitive conversation keeps no content on disk: the agent's criterion and evidence texts are content
        criterion, evidence = "(criterion not retained: sensitive conversation)", "(evidence not retained)"
    rid = uuid.uuid4().hex[:12]
    with store.lock:
        store.meta.execute("INSERT INTO reviews(id, session_id, artifact_id, name, version, sha256, target, criterion, status, "
                           "reviewer, evidence, task_id, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (rid, sid, artifact_id, name, version, sha256, target, str(criterion)[:500], status, reviewer,
                            str(evidence or "")[:2000], task_id, time.time()))
        store.meta.commit()
    return rid


def rows(store, sid):
    cols = [c[0] for c in store.meta.execute("SELECT * FROM reviews LIMIT 0").description]
    return [dict(zip(cols, r)) for r in store.meta.execute("SELECT * FROM reviews WHERE session_id=? ORDER BY created", (sid,))]


def invalidate_older(store, sid, name, new_version, new_sha):
    """A new version of `name` arrived: reviews of other content become stale (kept for the record)."""
    with store.lock:
        cur = store.meta.execute("UPDATE reviews SET stale=1, stale_reason=? WHERE session_id=? AND name=? AND sha256!=? "
                                 "AND stale=0", (f"the file changed after this review (now v{new_version})", sid, name, new_sha))
        store.meta.commit()
        return cur.rowcount


# ------------------------------------------------------------------------------------------- automated, by file type
def auto_checks(path):
    """[(criterion, status, evidence)] for a file. Deterministic; says what it could not check."""
    p = Path(path)
    out = []
    ext = p.suffix.lower()
    try:
        size = p.stat().st_size
    except OSError:
        return [("the file exists", "failed", "file not found on disk")]
    if size == 0:
        return [("the file has content", "failed", "0 bytes")]
    try:
        if ext == ".docx":
            import docx
            d = docx.Document(str(p))
            paras = [x for x in d.paragraphs if x.text.strip()]
            out.append(("the file opens as a Word document", "passed", f"{len(paras)} non-empty paragraphs, {len(d.tables)} tables"))
            out.append(("the document is not empty", "passed" if paras or d.tables else "failed",
                        f"{len(paras)} paragraphs with text"))
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(str(p), data_only=True)
            errs, cells = [], 0
            for ws in wb.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        if cell.value is not None:
                            cells += 1
                            if isinstance(cell.value, str) and EXCEL_ERRORS.match(cell.value):
                                errs.append(f"{ws.title}!{cell.coordinate} {cell.value}")
            out.append(("the file opens as an Excel workbook", "passed", f"{len(wb.worksheets)} sheets, {cells} filled cells"))
            out.append(("no formula errors in saved values", "failed" if errs else "passed",
                        ("; ".join(errs[:8]) + (f" and {len(errs) - 8} more" if len(errs) > 8 else "")) if errs else
                        "no #REF!, #DIV/0!, #VALUE!, #NAME?, #N/A in cached values (formulas never recalculated by "
                        "Excel show no cached value and are not checked)"))
        elif ext == ".pptx":
            with zipfile.ZipFile(p) as z:
                slides = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
            out.append(("the file opens as a PowerPoint deck", "passed" if slides else "failed", f"{len(slides)} slides"))
        elif ext == ".pdf":
            head = p.read_bytes()[:8]
            out.append(("the file is a PDF", "passed" if head.startswith(b"%PDF") else "failed", f"header {head[:5]!r}"))
        elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
            from PIL import Image
            with Image.open(p) as im:
                im.verify()
                dims = f"{im.size[0]} x {im.size[1]}"
            out.append(("the image opens", "passed", dims))
        elif ext == ".json":
            json.loads(p.read_text(encoding="utf-8"))
            out.append(("the JSON is valid", "passed", "parsed without errors"))
        elif ext == ".py":
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
            out.append(("the Python code compiles", "passed", "no syntax errors"))
            out.append(("the code behaves as required", "not_checked",
                        "tests are not run automatically on agent files; ask a reviewer to run them"))
        elif ext in (".md", ".txt", ".csv", ".html", ".htm", ".js", ".css", ".sql"):
            txt = p.read_text(encoding="utf-8", errors="replace")
            out.append(("the file has text", "passed" if txt.strip() else "failed", f"{len(txt)} characters"))
            links = re.findall(r"https?://[^\s)>\]]+", txt)
            if links:
                out.append(("each cited source supports its claim", "not_checked",
                            f"{len(links)} links found; Agent Studio does not open them to check the claims"))
        else:
            out.append(("the file type can be checked", "not_checked", f"no automated check for {ext or 'this type'}"))
    except Exception as ex:      # a file that fails to open is a failed check, never a crash
        out.append(("the file opens", "failed", f"{type(ex).__name__}: {str(ex)[:200]}"))
    if config.app_settings().get("house_rules", True):      # 09-Nov: Tarek's standing rules, checked on every file
        from . import houserules
        out += houserules.checks(p)
    return out


def run_auto(store, sid, artifact):
    ensure(store)
    invalidate_older(store, sid, artifact["name"], artifact["version"], artifact["sha256"])
    for crit, status, ev in auto_checks(artifact["path"]):
        add(store, sid, name=artifact["name"], version=artifact["version"], sha256=artifact["sha256"], criterion=crit,
            status=status, reviewer="check:" + _slug(crit), evidence=ev, artifact_id=artifact["id"], task_id=artifact.get("task_id"))


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]


def record_verifier(store, sid, artifact, verifier_agent, task_id, criteria, verdict):
    """The verifier agent's criteria, bound to the exact final version it saw. 'met' without evidence is only partial."""
    ensure(store)
    if store.meta.execute("SELECT 1 FROM reviews WHERE session_id=? AND task_id=? AND sha256=?",
                          (sid, task_id, artifact["sha256"])).fetchone():
        return      # already recorded for this verification of this exact content
    for c in criteria or []:
        if not isinstance(c, dict):
            continue
        met, ev = c.get("met"), str(c.get("evidence") or "").strip()
        status = ("not_checked" if met is None else "failed" if met is False else
                  "passed" if has_evidence(ev) else "partial")
        if status == "partial":
            ev = (ev + " " if ev else "") + "(said met, but gave no evidence: agreement alone is not proof)"
        add(store, sid, name=artifact["name"], version=artifact["version"], sha256=artifact["sha256"],
            criterion=c.get("criterion") or "(unnamed criterion)", status=status, reviewer=verifier_agent, evidence=ev,
            artifact_id=artifact["id"], target="final", task_id=task_id)
    if not criteria:
        add(store, sid, name=artifact["name"], version=artifact["version"], sha256=artifact["sha256"],
            criterion="the deliverable meets Tarek's request", status="partial" if str(verdict).upper() == "PASS" else
            ("failed" if str(verdict).upper() == "FAIL" else "not_checked"), reviewer=verifier_agent,
            evidence=f"verdict {verdict or 'none'} without per-criterion evidence", artifact_id=artifact["id"],
            target="final", task_id=task_id)


def view(store, sid):
    """For the screen: the latest version of each file with its current reviews, plus stale ones, plus counts."""
    ensure(store)
    rs = rows(store, sid)
    latest = {}
    for a in store.artifacts(sid):
        if a["name"] not in latest or a["version"] > latest[a["name"]]["version"]:
            latest[a["name"]] = a
    out = []
    for name, a in latest.items():
        cur = [r for r in rs if r["name"] == name and r["sha256"] == a["sha256"] and not r["stale"]]
        stale = [r for r in rs if r["name"] == name and (r["stale"] or r["sha256"] != a["sha256"])]
        counts = {s: sum(1 for r in cur if r["status"] == s) for s in STATUSES}
        from . import houserules
        out.append({"artifact_id": a["id"], "name": name, "version": a["version"], "sha256": a["sha256"],
                    "owner": a.get("owner"), "house_fix": houserules.correction_request(name, cur),
                    "reviews": cur, "stale": stale[-20:], "counts": counts,
                    "agent_reviewed": any(not r["reviewer"].startswith("check:") for r in cur),
                    "status": ("failed" if counts["failed"] else "partial" if counts["partial"] or counts["not_checked"] else
                               "passed" if cur else "not_checked")})
    return out
