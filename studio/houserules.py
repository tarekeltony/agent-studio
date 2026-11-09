"""Tarek's house rules as automatic file checks (09-Nov-2026).

The same rules are given to every agent in its brief (BRIEF) and checked on every saved file version (checks()), so a
breach shows up under the file before Tarek reads it, with a one-click request for the owner agent to fix it. Each
rule comes from a standing instruction of his:
  - no em-dash, ever (an en-dash is fine; "--" is not)                                  04-May-2026
  - the Arabic brand name is فلاورد, never فلورد                                       18-Oct-2026
  - new grade codes only; a legacy code is FLAGGED and he decides (never converted)     05-Oct-2026
  - proposed job titles: no bracketed or dash specialisms, no slash titles, seniority abbreviated and leading
    (Sr., Jr., Asst.), except Technology, which keeps its own spelling                  09-Aug and 14-Oct-2026
  - Floward files: the Floward brand linter (single source Developer/floward-brand); its en-dash finding is ignored
    because he accepts en-dashes
A check that cannot run says "not_checked"; nothing here edits a file.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config

PREFIX = "House rule: "
EM = "—"
WRONG_AR = "فلورد"          # the wrong Arabic spelling of Floward
RIGHT_AR = "فلاورد"
LEGACY_SLASH = re.compile(r"(?<![A-Za-z0-9/])(GS/[AB]|BI/[ABC]|SP/[AB]|SC/A)(?![A-Za-z0-9/])")
LEGACY_BARE = {"GS", "SU", "TL", "BE", "BI", "SP", "SC"}
GRADE_HDR = re.compile(r"grade|band|الدرجة", re.I)
TITLE_HDR = re.compile(r"title|المسمى", re.I)
SPELLED = re.compile(r"^(Senior|Junior|Assistant)\b")
SPECIALISM = re.compile(r"\([^)]*\)|\s[-–—]\s\S")
BRAND_LINT = config.HOME / "Developer" / "floward-brand" / "lint" / "floward_brand_lint.py"
TEXT_EXT = (".md", ".txt", ".csv", ".html", ".htm")
OFFICE_EXT = (".docx", ".pptx", ".xlsx", ".xlsm")

BRIEF = ("## House rules for anything you write (every saved file is checked against them)\n"
         "- Never use the em-dash character; use a colon, a comma, parentheses or an en-dash (and never two hyphens).\n"
         f"- The Arabic brand name is {RIGHT_AR}, never {WRONG_AR}.\n"
         "- Grades use the new codes (F1 to F4, P1 to P4, M1 to M4, L1 to L3, X1 to X2). If you meet a legacy code (GS/B, "
         "SU, BE, BI/C, SP/A, SC and similar), point it out and do not convert it: Tarek decides.\n"
         "- Proposed job titles: no bracketed or dash specialisms, no slash titles, and seniority abbreviated and leading "
         "(Sr., Jr., Asst.), except Technology titles, which keep their own word order and spelling.")


def _clip(s, n=80):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def extract(path):
    """(segments, cells): segments = [(where, text)] for every text in the file; cells = [(where, header, value)]
    for spreadsheet cells, the header being the first filled cell of that column."""
    p = Path(path)
    ext = p.suffix.lower()
    segs, cells = [], []
    if ext == ".docx":
        import docx
        d = docx.Document(str(p))
        for i, para in enumerate(d.paragraphs):
            if para.text.strip():
                segs.append((f"paragraph {i + 1}", para.text))
        for t, tb in enumerate(d.tables):
            for r, row in enumerate(tb.rows):
                for c, cell in enumerate(row.cells):
                    if cell.text.strip():
                        segs.append((f"table {t + 1} row {r + 1} col {c + 1}", cell.text))
        for s in d.sections:
            for part in (s.header, s.footer):
                for para in part.paragraphs:
                    if para.text.strip():
                        segs.append(("header or footer", para.text))
    elif ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(str(p))
        for i, slide in enumerate(prs.slides):
            for sh in slide.shapes:
                if getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip():
                    segs.append((f"slide {i + 1}", sh.text_frame.text))
                if getattr(sh, "has_table", False):
                    for row in sh.table.rows:
                        for cell in row.cells:
                            if cell.text.strip():
                                segs.append((f"slide {i + 1} table", cell.text))
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
                segs.append((f"slide {i + 1} notes", slide.notes_slide.notes_text_frame.text))
    elif ext in (".xlsx", ".xlsm"):
        import openpyxl
        from openpyxl.utils import get_column_letter
        wb = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
        try:
            for ws in wb.worksheets:
                headers = {}
                for r, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    if r > 20000:
                        break
                    for c, v in enumerate(row, start=1):
                        if not isinstance(v, str) or not v.strip():
                            continue
                        where = f"{ws.title}!{get_column_letter(c)}{r}"
                        segs.append((where, v))
                        if c not in headers:
                            headers[c] = v
                        else:
                            cells.append((where, headers[c], v))
        finally:
            wb.close()
    elif ext in TEXT_EXT:
        for i, line in enumerate(Path(p).read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            if line.strip():
                segs.append((f"line {i}", line))
    return segs, cells


_lint_cache = {}


def brand_lint(path):
    """(criterion, status, evidence) from the Floward brand linter, cached per file version."""
    p = Path(path)
    key = (str(p), p.stat().st_mtime_ns)
    if key in _lint_cache:
        return _lint_cache[key]
    crit_name = PREFIX + "the Floward brand linter passes"
    if not BRAND_LINT.is_file():
        res = (crit_name, "not_checked", f"linter not found at {BRAND_LINT}")
    else:
        out = Path(tempfile.mkdtemp(prefix="brandlint-")) / "out.json"
        try:
            subprocess.run([sys.executable, str(BRAND_LINT), str(p), "--json", str(out)], capture_output=True,
                           timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(out.read_text(encoding="utf-8"))
            # TON-01 also counts en-dashes, which Tarek accepts; the em-dash rule covers the real ban
            f = [x for x in data.get("findings") or [] if x.get("rule") != "TON-01"]
            order = {"critical": 0, "error": 1, "warn": 2}
            f.sort(key=lambda x: order.get(x.get("severity"), 3))
            if not f:
                res = (crit_name, "passed", "no brand findings")
            else:
                res = (crit_name, "failed" if f[0].get("severity") == "critical" else "partial",
                       "; ".join(f"{x.get('rule')} ({x.get('severity')}): {x.get('msg')}" for x in f[:6]))
        except (OSError, ValueError, subprocess.SubprocessError) as ex:
            res = (crit_name, "not_checked", f"the linter did not run ({type(ex).__name__})")
    _lint_cache[key] = res
    return res


def checks(path):
    """[(criterion, status, evidence)] for one saved file. Office and text files only; others return []."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in OFFICE_EXT + TEXT_EXT:
        return []
    try:
        segs, cells = extract(p)
    except Exception as ex:          # an unreadable file is already reported by the format checks
        return [(PREFIX + "house rules", "not_checked", f"the text could not be read ({type(ex).__name__})")]
    out = []
    em = [(w, t) for w, t in segs if EM in t or " -- " in t]
    out.append((PREFIX + "no em-dashes", "failed" if em else "passed",
                ("; ".join(f"{w}: {_clip(t)}" for w, t in em[:4]) + (f" and {len(em) - 4} more" if len(em) > 4 else ""))
                if em else f"{len(segs)} text blocks checked"))
    if any(re.search(r"[؀-ۿ]", t) for _, t in segs):
        bad = [(w, t) for w, t in segs if WRONG_AR in t]
        out.append((PREFIX + f"Arabic brand spelling {RIGHT_AR}", "failed" if bad else "passed",
                    "; ".join(f"{w}: {_clip(t)}" for w, t in bad[:4]) if bad else "no wrong spelling found"))
    legacy = [(w, m.group(1)) for w, t in segs for m in LEGACY_SLASH.finditer(t)]
    legacy += [(w, v.strip()) for w, h, v in cells if GRADE_HDR.search(str(h)) and v.strip() in LEGACY_BARE]
    if legacy:
        codes = sorted({c for _, c in legacy})
        out.append((PREFIX + "new grade codes only", "partial",
                    f"legacy codes {', '.join(codes)} at " + ", ".join(w for w, _ in legacy[:6])
                    + (f" and {len(legacy) - 6} more" if len(legacy) > 6 else "")
                    + ". Flagged only: Tarek decides whether to convert them."))
    titles = [(w, v.strip()) for w, h, v in cells if TITLE_HDR.search(str(h))]
    if titles:
        issues = []
        for w, v in titles:
            if SPECIALISM.search(v):
                issues.append(f"{w} specialism in title: {_clip(v, 50)}")
            elif "/" in v:
                issues.append(f"{w} slash title: {_clip(v, 50)}")
            elif SPELLED.match(v):
                issues.append(f"{w} seniority spelled out: {_clip(v, 50)}")
        out.append((PREFIX + "job titles follow the title standards", "partial" if issues else "passed",
                    ("; ".join(issues[:6]) + (f" and {len(issues) - 6} more" if len(issues) > 6 else "")
                     + ". Technology keeps its own spelling; only specialism suffixes apply there.") if issues
                    else f"{len(titles)} titles checked"))
    if ext in OFFICE_EXT and any(re.search(r"floward", t, re.I) or RIGHT_AR in t or WRONG_AR in t for _, t in segs):
        out.append(brand_lint(p))
    return out


def correction_request(name, rows):
    """The message to the owner agent for the house-rule findings of one file version (empty when none)."""
    lines = [f"- {r['criterion'][len(PREFIX):]}: {r['evidence']}" for r in rows
             if r["criterion"].startswith(PREFIX) and r["status"] in ("failed", "partial")]
    if not lines:
        return ""
    return (f"The automatic house-rule checks found problems in {name}. Fix them and save it again as a new version with "
            "the same name. Change nothing else. For legacy grade codes, do not convert them: list them for Tarek.\n"
            + "\n".join(lines))
