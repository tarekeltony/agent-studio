"""Native, format-aware structure, comparison and targeted-edit checking for agent-produced files.

Public functions (each returns plain JSON-able data and never raises on a malformed file; problems come back in an
"error" field):

  outline(path, limit=None)                      selectable structure for the UI
  locate(path, locator)                          content at one locator
  diff(old_path, new_path, mask_path=None)       format-aware differences
  check_targeted_edit(old_path, new_path, locator, tolerance=None)
                                                 "change only this" verification
  edit_instructions(path, locator, request_text) instruction block for an agent doing a targeted edit

Locators (always about the OLD file when checking an edit):
  {"kind": "paragraph", "index": N}                       docx, 0-based index in outline order
  {"kind": "cells", "sheet": "Sheet1", "range": "B2:C4"}  xlsx
  {"kind": "slide", "index": N}                           pptx, 0-based slide index (shown to people as slide N+1)
  {"kind": "lines", "start": a, "end": b}                 text, 1-based, inclusive
  {"kind": "region", "x": .., "y": .., "w": .., "h": ..}  images, pixels

PDF is outlined and compared by page text only (layout and images are not compared) and targeted edits are not
checked for PDF. PowerPoint slides are aligned between versions by their text, so moved slides are recognised.

Paragraph indices in a .docx follow document order and include paragraphs inside table cells (tables are walked row
by row, cell by cell; merged cells are listed once). Content controls are walked through.
"""
from __future__ import annotations

import datetime as _dt
import decimal
import difflib
import hashlib
import io
import re
import zipfile
from collections import Counter
from pathlib import Path

DOCX = {".docx", ".docm", ".dotx"}
XLSX = {".xlsx", ".xlsm", ".xltx"}
PPTX = {".pptx"}
PDF = {".pdf"}
IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
LOSSY = {".jpg", ".jpeg", ".webp"}
TEXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".html", ".htm", ".xml", ".svg", ".py", ".js",
        ".mjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".log", ".sql",
        ".sh", ".ps1", ".bat", ".cmd", ".r", ".java", ".c", ".h", ".cpp", ".cs", ".go", ".rs", ".rb", ".php", ".tex",
        ".rst", ".env", ".txt"}

MAX_FILE_BYTES = 200 * 1024 * 1024     # refuse to parse anything larger
MAX_TEXT_BYTES = 20 * 1024 * 1024      # text diff ceiling
MAX_UNIFIED_CHARS = 200_000            # unified diff text returned to the UI
MAX_CHANGES = 2000                     # change entries returned per diff (the summary still counts all)
XLSX_OUTLINE_ROWS, XLSX_OUTLINE_COLS = 200, 40
XLSX_DIFF_CELLS = 1_000_000            # cells compared per sheet before the diff is marked truncated
XLSX_LOCATE_CELLS = 5000
TEXT_OUTLINE_LINES = 5000
DOCX_OUTLINE_PARAS = 5000
IMAGE_MAX_PIXELS = 80_000_000
PPTX_OUTLINE_SLIDES = 500
PDF_OUTLINE_PAGES = 500
PDF_DIFF_PAGES = 2000
PDF_PAGE_CHARS = 4000                  # page text returned per page in the outline

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _w(tag):
    return "{%s}%s" % (W_NS, tag)


# ---------------------------------------------------------------- helpers
def kind_of(path) -> str:
    """docx | xlsx | pptx | pdf | image | text | binary, from the extension, then a light sniff for unknown
    extensions."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in DOCX:
        return "docx"
    if ext in XLSX:
        return "xlsx"
    if ext in PPTX:
        return "pptx"
    if ext in PDF:
        return "pdf"
    if ext in IMAGE:
        return "image"
    if ext in TEXT:
        return "text"
    try:
        with open(p, "rb") as fh:
            head = fh.read(8192)
    except OSError:
        return "binary"
    if not head or b"\x00" in head:
        return "binary"
    try:
        head.decode("utf-8")
        return "text"
    except UnicodeDecodeError:
        # a multi-byte character may be cut at the 8192 boundary
        try:
            head[:-4].decode("utf-8")
            return "text"
        except UnicodeDecodeError:
            return "binary"


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_file(path):
    p = Path(path)
    if not p.is_file():
        raise _Bad("file not found")
    if p.stat().st_size > MAX_FILE_BYTES:
        raise _Bad(f"file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB; not parsed")
    return p


class _Bad(Exception):
    """An expected, user-presentable problem (bad locator, unreadable file)."""


def _err(fmt, exc):
    msg = str(exc) if isinstance(exc, _Bad) else f"{type(exc).__name__}: {exc}"
    return {"format": fmt, "error": msg[:500]}


def _jsonable(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else str(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, _dt.timedelta):
        return v.total_seconds()
    if isinstance(v, decimal.Decimal):
        return str(v)
    text = getattr(v, "text", None)          # openpyxl ArrayFormula / DataTableFormula
    if isinstance(text, str):
        return text
    return str(v)


def _clip(s, n=300):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[: n - 3] + "..."


def _norm_locator(locator):
    if not isinstance(locator, dict) or "kind" not in locator:
        raise _Bad("locator must be an object with a 'kind'")
    k = locator["kind"]
    try:
        if k == "paragraph":
            i = int(locator["index"])
            if i < 0:
                raise _Bad("paragraph index must be 0 or more")
            return {"kind": k, "index": i}
        if k == "slide":
            i = int(locator["index"])
            if i < 0:
                raise _Bad("slide index must be 0 or more")
            return {"kind": k, "index": i}
        if k == "cells":
            from openpyxl.utils.cell import range_boundaries
            rng = str(locator["range"]).replace("$", "").upper().strip()
            c1, r1, c2, r2 = range_boundaries(rng)
            if None in (c1, r1, c2, r2):
                raise _Bad("cell range must name both corners, for example B2:C4")
            return {"kind": k, "sheet": str(locator.get("sheet") or ""), "range": rng,
                    "bounds": (min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2))}
        if k == "lines":
            a, b = int(locator["start"]), int(locator.get("end", locator["start"]))
            if a < 1 or b < a - 1:
                raise _Bad("lines locator needs 1 <= start and end >= start - 1")
            return {"kind": k, "start": a, "end": b}
        if k == "region":
            x, y, w, h = (int(locator[f]) for f in ("x", "y", "w", "h"))
            if x < 0 or y < 0 or w <= 0 or h <= 0:
                raise _Bad("region needs x, y >= 0 and w, h > 0")
            return {"kind": k, "x": x, "y": y, "w": w, "h": h}
    except (KeyError, TypeError, ValueError) as e:
        raise _Bad(f"bad {k} locator: {e}")
    raise _Bad(f"unknown locator kind '{k}'")


def _expect(loc, kinds, fmt):
    if loc["kind"] not in kinds:
        raise _Bad(f"a {fmt} file takes a {' or '.join(kinds)} locator, not '{loc['kind']}'")


# ---------------------------------------------------------------- docx model
def _strip_rsid(el):
    """Copy of an element without revision-session ids (Word rewrites them on every save)."""
    import copy
    el = copy.deepcopy(el)
    for e in el.iter():
        for a in list(e.attrib):
            if "rsid" in a.lower():
                del e.attrib[a]
    return el


def _c14n(el):
    from lxml import etree
    return etree.tostring(_strip_rsid(el), method="c14n")


def _rgb(color):
    try:
        if color is None or color.type is None:
            return None
        if color.rgb is not None:
            return str(color.rgb)
        return str(color.theme_color) if color.theme_color is not None else None
    except Exception:
        return None


def _run_fmt(run):
    f = run.font
    try:
        size = f.size.pt if f.size is not None else None
    except Exception:
        size = None
    try:
        hl = str(f.highlight_color) if f.highlight_color is not None else None
    except Exception:
        hl = None
    u = f.underline
    return {"bold": f.bold, "italic": f.italic, "underline": (str(u) if u not in (None, True, False) else u),
            "strike": f.strike, "font": f.name, "size": size, "color": _rgb(f.color), "highlight": hl,
            "style": (run.style.name if run.style is not None and run.style.name != "Default Paragraph Font" else None)}


def _fmt_key(d):
    return tuple(sorted(d.items()))


def _para_props(p_el):
    """Paragraph-level formatting that is not the style: alignment, numbering, indents, spacing (rsids stripped)."""
    ppr = p_el.find(_w("pPr"))
    if ppr is None:
        return ""
    import copy
    ppr = copy.deepcopy(ppr)
    for drop in ("pStyle", "rPr", "sectPr"):          # style is compared separately; rPr is the paragraph mark
        for e in ppr.findall(_w(drop)):
            ppr.remove(e)
    return _c14n(ppr).decode("utf-8")


class _DocxModel:
    def __init__(self, path):
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.text.run import Run
        self.path = Path(path)
        self.doc = Document(str(path))
        body = self.doc.element.body
        self.paras = []          # list of dicts
        self._Paragraph, self._Run = Paragraph, Run
        self._table_no = 0
        self._walk(body, None)
        self.comments = self._read_comments()
        self.sections = [_c14n(s) for s in body.iter(_w("sectPr"))]
        self.headers = self._headers_footers()
        self.parts = self._part_hashes()

    # walking
    def _walk(self, container, table_ctx):
        for child in container.iterchildren():
            tag = child.tag
            if tag == _w("p"):
                self._add_para(child, table_ctx)
            elif tag == _w("tbl"):
                tno = self._table_no
                self._table_no += 1
                for r, tr in enumerate(child.iterchildren(_w("tr"))):
                    for col, tc in enumerate(tr.iterchildren(_w("tc"))):
                        self._walk(tc, {"table": tno, "row": r, "col": col})
            elif tag in (_w("sdt"),):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self._walk(content, table_ctx)
            elif tag in (_w("customXml"), _w("smartTag"), _w("ins"), _w("moveTo")):
                self._walk(child, table_ctx)

    def _add_para(self, p_el, table_ctx):
        para = self._Paragraph(p_el, self.doc._body)
        try:
            style = para.style.name if para.style is not None else None
        except Exception:
            style = None
        runs = []
        for r_el in p_el.iter(_w("r")):
            run = self._Run(r_el, para)
            t = run.text
            if not t:
                continue
            fmt = _run_fmt(run)
            if runs and runs[-1][1] == _fmt_key(fmt):    # adjacent runs with identical formatting are one span
                runs[-1] = (runs[-1][0] + t, runs[-1][1], runs[-1][2])
            else:
                runs.append((t, _fmt_key(fmt), fmt))
        text = "".join(t for t, _, _ in runs) if runs else para.text
        comment_ids = set()
        for tag in ("commentRangeStart", "commentReference"):
            for e in p_el.iter(_w(tag)):
                cid = e.get(_w("id"))
                if cid is not None:
                    comment_ids.add(cid)
        level = None
        if style:
            m = re.match(r"(?i)heading\s*(\d+)$", style)
            level = int(m.group(1)) if m else (0 if style.lower() == "title" else None)
        rec = {"index": len(self.paras), "style": style, "text": text, "is_heading": level is not None,
               "heading_level": level, "in_table": table_ctx is not None, "pprops": _para_props(p_el),
               "runs": runs, "comment_ids": comment_ids}
        if table_ctx:
            rec.update(table_ctx)
        self.paras.append(rec)

    def _read_comments(self):
        out = []
        anchors = {}
        for p in self.paras:
            for cid in p["comment_ids"]:
                anchors.setdefault(cid, p["index"])
        try:
            with zipfile.ZipFile(self.path) as z:
                names = set(z.namelist())
                if "word/comments.xml" not in names:
                    return out
                data = z.read("word/comments.xml")
        except (zipfile.BadZipFile, KeyError, OSError):
            return out
        from lxml import etree
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True))
        for c in root.iter(_w("comment")):
            cid = c.get(_w("id"))
            text = "\n".join("".join(t.text or "" for t in p.iter(_w("t"))) for p in c.iter(_w("p")))
            out.append({"id": cid, "author": c.get(_w("author")), "initials": c.get(_w("initials")),
                        "date": c.get(_w("date")), "text": text, "paragraph_index": anchors.get(cid)})
        return out

    def _headers_footers(self):
        out = {}
        try:
            for i, s in enumerate(self.doc.sections):
                for kind in ("header", "footer", "first_page_header", "first_page_footer",
                             "even_page_header", "even_page_footer"):
                    hf = getattr(s, kind)
                    if hf.is_linked_to_previous:
                        continue
                    out[f"section {i + 1} {kind.replace('_', ' ')}"] = "\n".join(p.text for p in hf.paragraphs)
        except Exception:
            pass
        return out

    def _part_hashes(self):
        """Canonical hashes of the style and numbering definitions (rsids stripped) to spot document-wide changes."""
        out = {}
        try:
            from lxml import etree
            with zipfile.ZipFile(self.path) as z:
                for name in ("word/styles.xml", "word/numbering.xml"):
                    if name in z.namelist():
                        root = etree.fromstring(z.read(name),
                                                parser=etree.XMLParser(resolve_entities=False, no_network=True))
                        out[name] = hashlib.sha256(_c14n(root)).hexdigest()
        except Exception:
            pass
        return out

    def para_key(self, i):
        p = self.paras[i]
        return (p["text"], p["style"], p["pprops"], tuple((t, k) for t, k, _ in p["runs"]))


def _para_public(p, comments=None, with_runs=False):
    d = {k: p[k] for k in ("index", "style", "text", "is_heading", "heading_level", "in_table")}
    for k in ("table", "row", "col"):
        if k in p:
            d[k] = p[k]
    if with_runs:
        d["runs"] = [{"text": t, **fmt} for t, _, fmt in p["runs"]]
    if comments is not None:
        d["comments"] = [c for c in comments if c["paragraph_index"] == p["index"]]
    return d


def _where(p):
    if p is None:
        return ""
    if p.get("in_table"):
        return f"paragraph {p['index']} (table {p['table'] + 1}, row {p['row'] + 1}, column {p['col'] + 1})"
    return f"paragraph {p['index']}"


def _fmt_delta(old_runs, new_runs):
    """Human list of formatting differences between two run lists with the same text."""
    def per_char(runs):
        out = []
        for t, _, fmt in runs:
            out.extend([fmt] * len(t))
        return out
    a, b = per_char(old_runs), per_char(new_runs)
    deltas = {}
    for fa, fb in zip(a, b):
        for k in set(fa) | set(fb):
            if fa.get(k) != fb.get(k):
                deltas.setdefault(k, (fa.get(k), fb.get(k)))
    return [{"property": k, "old": _jsonable(v[0]), "new": _jsonable(v[1])} for k, v in sorted(deltas.items())]


def _docx_outline(path, limit):
    m = _DocxModel(path)
    limit = limit or DOCX_OUTLINE_PARAS
    paras = [_para_public(p) for p in m.paras[:limit]]
    return {"format": "docx", "paragraph_count": len(m.paras), "truncated": len(m.paras) > limit,
            "paragraphs": paras, "tables": m._table_no,
            "comments": [{k: c[k] for k in ("id", "author", "date", "text", "paragraph_index")} for c in m.comments],
            "headers_footers": m.headers}


def _docx_changes(mo, mn):
    changes = []
    unchanged = 0
    a = [p["text"] for p in mo.paras]
    b = [p["text"] for p in mn.paras]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    idx_map = {}                                           # old paragraph index -> aligned new index
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        idx_map.update(zip(range(i1, i2), range(j1, j2)))
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                po, pn = mo.paras[i], mn.paras[j]
                if mo.para_key(i) == mn.para_key(j):
                    unchanged += 1
                    continue
                base = {"old_index": i, "new_index": j, "text": _clip(pn["text"]),
                        "location": {"kind": "paragraph", "index": i}, "where": _where(po)}
                if po["style"] != pn["style"]:
                    changes.append({"kind": "style", **base, "old_style": po["style"], "new_style": pn["style"]})
                if po["pprops"] != pn["pprops"]:
                    changes.append({"kind": "paragraph_format", **base})
                if [(t, k) for t, k, _ in po["runs"]] != [(t, k) for t, k, _ in pn["runs"]]:
                    changes.append({"kind": "run_format", **base, "properties": _fmt_delta(po["runs"], pn["runs"])})
            continue
        n = max(i2 - i1, j2 - j1)
        for k in range(n):
            i = i1 + k if i1 + k < i2 else None
            j = j1 + k if j1 + k < j2 else None
            po = mo.paras[i] if i is not None else None
            pn = mn.paras[j] if j is not None else None
            if po is not None and pn is not None:
                ch = {"kind": "changed", "old_index": i, "new_index": j, "old_text": po["text"], "new_text": pn["text"],
                      "location": {"kind": "paragraph", "index": i}, "where": _where(po)}
                if po["style"] != pn["style"]:
                    ch.update(old_style=po["style"], new_style=pn["style"])
                changes.append(ch)
            elif po is not None:
                changes.append({"kind": "removed", "old_index": i, "new_index": None, "old_text": po["text"],
                                "style": po["style"], "location": {"kind": "paragraph", "index": i},
                                "where": _where(po)})
            else:
                changes.append({"kind": "added", "old_index": None, "new_index": j, "new_text": pn["text"],
                                "style": pn["style"], "after_old_index": i2 - 1 if i2 > 0 else None,
                                "location": {"kind": "paragraph", "insert_before": i2}, "where": _where(pn)})
    # table cells (by table number, row, column)
    def cells(m):
        d = {}
        for p in m.paras:
            if p.get("in_table"):
                d.setdefault((p["table"], p["row"], p["col"]), []).append(p["text"])
        return {k: "\n".join(v) for k, v in d.items()}
    co, cn = cells(mo), cells(mn)
    for key in sorted(set(co) | set(cn)):
        if co.get(key) != cn.get(key):
            t, r, c = key
            changes.append({"kind": "table_cell", "table": t, "row": r, "col": c, "old_text": co.get(key),
                            "new_text": cn.get(key), "where": f"table {t + 1}, row {r + 1}, column {c + 1}"})
    # comments: matched by (author, text) because ids may be renumbered on save; a matched comment whose anchor
    # paragraph no longer lines up with the aligned paragraph is reported as moved
    def by_key(m):
        d = {}
        for c in m.comments:
            d.setdefault((c["author"], c["text"]), []).append(c["paragraph_index"])
        return d
    old_c, new_c = by_key(mo), by_key(mn)
    for key in list(old_c) + [k for k in new_c if k not in old_c]:
        author, text = key
        olds, news = old_c.get(key, []), new_c.get(key, [])
        for oa, na in zip(olds, news):
            if oa is not None and na is not None and idx_map.get(oa) != na:
                changes.append({"kind": "comment_moved", "author": author, "text": text, "old_paragraph_index": oa,
                                "new_paragraph_index": na, "location": {"kind": "paragraph", "index": oa}})
        for oa in olds[len(news):]:
            changes.append({"kind": "comment_removed", "author": author, "text": text, "old_paragraph_index": oa,
                            "location": {"kind": "paragraph", "index": oa} if oa is not None else None})
        for na in news[len(olds):]:
            changes.append({"kind": "comment_added", "author": author, "text": text, "new_paragraph_index": na})
    for name in sorted(set(mo.headers) | set(mn.headers)):
        if mo.headers.get(name) != mn.headers.get(name):
            changes.append({"kind": "header_footer", "part": name, "old_text": mo.headers.get(name),
                            "new_text": mn.headers.get(name)})
    if mo.sections != mn.sections:
        changes.append({"kind": "section_properties", "note": "page size, margins, orientation or columns changed"})
    for name in sorted(set(mo.parts) | set(mn.parts)):
        if mo.parts.get(name) != mn.parts.get(name):
            changes.append({"kind": "definitions", "part": name,
                            "note": "style or numbering definitions changed; this can alter every paragraph using them"})
    return changes, unchanged


def _docx_diff(old, new):
    mo, mn = _DocxModel(old), _DocxModel(new)
    changes, unchanged = _docx_changes(mo, mn)
    counts = Counter(c["kind"] for c in changes)
    words = {"changed": "paragraph text changed", "added": "paragraph added", "removed": "paragraph removed",
             "style": "style changed", "run_format": "formatting changed", "paragraph_format": "paragraph layout changed",
             "table_cell": "table cell changed", "comment_added": "comment added", "comment_removed": "comment removed",
             "comment_moved": "comment moved",
             "header_footer": "header or footer changed", "section_properties": "section setup changed",
             "definitions": "style or numbering definitions changed"}
    parts = [f"{n} {words.get(k, k)}" for k, n in counts.items()]
    summary = ("No differences in text, formatting, comments or layout." if not changes
               else "Word document: " + ", ".join(parts) + ".")
    return {"format": "docx", "summary": summary, "counts": dict(counts), "changes": changes[:MAX_CHANGES],
            "truncated": len(changes) > MAX_CHANGES, "unchanged_count": unchanged,
            "paragraphs": {"old": len(mo.paras), "new": len(mn.paras)}}


# ---------------------------------------------------------------- xlsx model
def _load_wb(path):
    """(formula workbook, lazy cached-value reader). Only workbooks that contain formulas pay for the second read."""
    import warnings
    from openpyxl import load_workbook
    keep_vba = Path(path).suffix.lower() == ".xlsm"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wf = load_workbook(str(path), data_only=False, keep_vba=keep_vba)
    return wf, _Cached(path)


class _Cached:
    """Last calculated results (data_only), read lazily in read-only mode and closed at once (Windows file locks)."""

    def __init__(self, path):
        self.path, self.sheets = path, {}

    def grid(self, title, max_row, max_col):
        have = self.sheets.get(title)
        if have and have[0] >= max_row and have[1] >= max_col:
            return have[2]
        import warnings
        from openpyxl import load_workbook
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = load_workbook(str(self.path), data_only=True, read_only=True)
        try:
            rows = []
            if title in wb.sheetnames and hasattr(wb[title], "iter_rows"):
                rows = [list(r) for r in wb[title].iter_rows(min_row=1, max_row=max_row, max_col=max_col,
                                                              values_only=True)]
        finally:
            wb.close()
        self.sheets[title] = (max_row, max_col, rows)
        return rows

    def value(self, title, row, col, max_row, max_col):
        rows = self.grid(title, max_row, max_col)
        try:
            return rows[row - 1][col - 1]
        except IndexError:
            return None


def _cell_rec(cf):
    v = cf.value
    formula = None
    if cf.data_type == "f" or (isinstance(v, str) and v.startswith("=")) or hasattr(v, "text"):
        formula = _jsonable(v)
        if isinstance(formula, str) and not formula.startswith("="):
            formula = "=" + formula
    return {"value": _jsonable(v), "formula": formula, "number_format": cf.number_format or "General"}


def _iter_cells(ws, cache, max_row, max_col):
    """[(row, col, coordinate, record)] for non-empty cells (or empty cells with a non-General number format).
    Formula cells also carry "cached", the last calculated result stored in the file (None if never calculated)."""
    from openpyxl.cell.cell import MergedCell
    out, fmax_r, fmax_c = [], 0, 0
    for row in ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col):
        for cf in row:
            if isinstance(cf, MergedCell):         # covered by a merge: no value of its own
                continue
            if cf.value is None and (cf.number_format or "General") == "General":
                continue
            rec = _cell_rec(cf)
            if rec["formula"] is not None:
                fmax_r, fmax_c = max(fmax_r, cf.row), max(fmax_c, cf.column)
            out.append((cf.row, cf.column, cf.coordinate, rec))
    if fmax_r and cache is not None:
        for r, c, _, rec in out:
            if rec["formula"] is not None:
                rec["cached"] = _jsonable(cache.value(ws.title, r, c, fmax_r, fmax_c))
    return out


def _xlsx_outline(path, limit):
    wf, wv = _load_wb(path)
    rows = int(limit or XLSX_OUTLINE_ROWS)
    sheets = []
    for ws in wf.worksheets:
        mr, mc = min(ws.max_row, rows), min(ws.max_column, XLSX_OUTLINE_COLS)
        cells = [{"cell": coord, "row": r, "col": c, **rec} for r, c, coord, rec in _iter_cells(ws, wv, mr, mc)]
        sheets.append({"name": ws.title, "state": ws.sheet_state, "dimensions": ws.dimensions,
                       "max_row": ws.max_row, "max_column": ws.max_column,
                       "truncated": ws.max_row > mr or ws.max_column > mc, "cells": cells,
                       "merged": sorted(str(r) for r in ws.merged_cells.ranges)})
    others = [n for n in wf.sheetnames if n not in {ws.title for ws in wf.worksheets}]
    return {"format": "xlsx", "sheets": sheets, "chart_sheets": others,
            "defined_names": sorted(_defined_names(wf))}


def _defined_names(wb):
    try:
        return list(wb.defined_names.keys())
    except Exception:
        try:
            return [d.name for d in wb.defined_names.definedName]
        except Exception:
            return []


def _sheet_map(ws, cache):
    mr, mc = ws.max_row, ws.max_column
    truncated = False
    if mr * mc > XLSX_DIFF_CELLS:
        mr = max(1, XLSX_DIFF_CELLS // max(mc, 1))
        truncated = True
    return {coord: (r, c, rec) for r, c, coord, rec in _iter_cells(ws, cache, mr, mc)}, truncated


_EMPTY_CELL = {"value": None, "formula": None, "number_format": "General"}


def _norm_val(v):
    return None if v == "" else v


def _xlsx_changes(old, new):
    wfo, wvo = _load_wb(old)
    wfn, wvn = _load_wb(new)
    changes, unchanged, truncated = [], 0, False
    so, sn = wfo.sheetnames, wfn.sheetnames
    for name in so:
        if name not in sn:
            changes.append({"kind": "sheet_removed", "sheet": name, "where": f"sheet {name}"})
    for name in sn:
        if name not in so:
            changes.append({"kind": "sheet_added", "sheet": name, "where": f"sheet {name}"})
    common = [n for n in so if n in sn]
    if [n for n in so if n in common] != [n for n in sn if n in common]:
        changes.append({"kind": "sheet_order", "old": so, "new": sn, "where": "workbook"})
    ws_names_o = {ws.title for ws in wfo.worksheets}
    ws_names_n = {ws.title for ws in wfn.worksheets}
    for name in common:
        if name not in ws_names_o or name not in ws_names_n:
            continue                                   # chart sheets: no cells
        wso, wsn = wfo[name], wfn[name]
        mo, t1 = _sheet_map(wso, wvo)
        mn, t2 = _sheet_map(wsn, wvn)
        truncated = truncated or t1 or t2
        for coord in sorted(set(mo) | set(mn), key=lambda k: (mo.get(k) or mn.get(k))[:2]):
            r, c, ro = mo.get(coord, (None, None, _EMPTY_CELL))
            rn = mn.get(coord, (None, None, _EMPTY_CELL))[2]
            r = r or mn[coord][0]
            c = c or mn[coord][1]
            what = []
            if ro["formula"] != rn["formula"]:
                what.append("formula")
            elif ro["formula"] is None and _norm_val(ro["value"]) != _norm_val(rn["value"]):
                what.append("value")
            if ro["number_format"] != rn["number_format"]:
                what.append("number_format")
            if not what and ro["formula"] is not None and ro.get("cached") != rn.get("cached"):
                what.append("cached_value")
            if not what:
                unchanged += 1
                continue
            changes.append({"kind": "cell", "sheet": name, "cell": coord, "row": r, "col": c, "what": what,
                            "old_value": ro["value"], "new_value": rn["value"],
                            "old_formula": ro["formula"], "new_formula": rn["formula"],
                            "old_cached": ro.get("cached"), "new_cached": rn.get("cached"),
                            "old_number_format": ro["number_format"], "new_number_format": rn["number_format"],
                            "where": f"{name}!{coord}"})
        mgo = {str(x) for x in wso.merged_cells.ranges}
        mgn = {str(x) for x in wsn.merged_cells.ranges}
        for rng in sorted(mgo - mgn):
            changes.append({"kind": "merge_removed", "sheet": name, "range": rng, "where": f"{name}!{rng}"})
        for rng in sorted(mgn - mgo):
            changes.append({"kind": "merge_added", "sheet": name, "range": rng, "where": f"{name}!{rng}"})
    return changes, unchanged, truncated


def _xlsx_diff(old, new):
    changes, unchanged, truncated = _xlsx_changes(old, new)
    cells = [c for c in changes if c["kind"] == "cell"]
    n_formula = sum(1 for c in cells if "formula" in c["what"])
    n_value = sum(1 for c in cells if "value" in c["what"])
    n_fmt = sum(1 for c in cells if "number_format" in c["what"])
    n_cached = sum(1 for c in cells if c["what"] == ["cached_value"])
    other = Counter(c["kind"] for c in changes if c["kind"] != "cell")
    bits = []
    if n_value:
        bits.append(f"{n_value} value{'s' if n_value != 1 else ''} changed")
    if n_formula:
        bits.append(f"{n_formula} formula{'s' if n_formula != 1 else ''} changed")
    if n_fmt:
        bits.append(f"{n_fmt} number format{'s' if n_fmt != 1 else ''} changed")
    if n_cached:
        bits.append(f"{n_cached} recalculated result{'s' if n_cached != 1 else ''}")
    words = {"sheet_added": "sheet added", "sheet_removed": "sheet removed", "sheet_order": "sheet order changed",
             "merge_added": "merged range added", "merge_removed": "merged range removed"}
    bits += [f"{n} {words.get(k, k)}" for k, n in other.items()]
    summary = "No differences in values, formulas, number formats or sheets." if not changes else \
        "Excel workbook: " + ", ".join(bits) + "."
    return {"format": "xlsx", "summary": summary, "changes": changes[:MAX_CHANGES],
            "truncated": truncated or len(changes) > MAX_CHANGES, "unchanged_count": unchanged,
            "counts": {"values": n_value, "formulas": n_formula, "number_formats": n_fmt, "recalculated": n_cached,
                       **dict(other)}}


# ---------------------------------------------------------------- text
def _read_lines(path, cap=MAX_TEXT_BYTES):
    p = Path(path)
    if p.stat().st_size > cap:
        raise _Bad(f"text file is larger than {cap // (1024 * 1024)} MB; not compared")
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    return text.splitlines(keepends=True), text


def _text_outline(path, limit):
    lines, text = _read_lines(path)
    limit = int(limit or TEXT_OUTLINE_LINES)
    return {"format": "text", "line_count": len(lines), "truncated": len(lines) > limit,
            "lines": [{"n": i + 1, "text": l.rstrip("\r\n")} for i, l in enumerate(lines[:limit])],
            "ends_with_newline": text.endswith(("\n", "\r"))}


def _text_diff(old, new):
    a, _ = _read_lines(old)
    b, _ = _read_lines(new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    changes, added, removed, unchanged = [], 0, 0, 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            unchanged += i2 - i1
            continue
        removed += i2 - i1
        added += j2 - j1
        changes.append({"kind": tag, "old_start": i1 + 1, "old_end": i2, "new_start": j1 + 1, "new_end": j2,
                        "old": [l.rstrip("\r\n") for l in a[i1:i2][:200]],
                        "new": [l.rstrip("\r\n") for l in b[j1:j2][:200]],
                        "location": {"kind": "lines", "start": i1 + 1, "end": i2}})
    unified = "".join(difflib.unified_diff(a, b, fromfile=f"old/{Path(old).name}", tofile=f"new/{Path(new).name}"))
    summary = "No line differences." if not changes else \
        f"Text: {added} line{'s' if added != 1 else ''} added, {removed} removed, in {len(changes)} place{'s' if len(changes) != 1 else ''}."
    return {"format": "text", "summary": summary, "changes": changes[:MAX_CHANGES],
            "truncated": len(changes) > MAX_CHANGES or len(unified) > MAX_UNIFIED_CHARS,
            "unchanged_count": unchanged, "added": added, "removed": removed,
            "unified": unified[:MAX_UNIFIED_CHARS]}


# ---------------------------------------------------------------- images
def _open_image(path):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = IMAGE_MAX_PIXELS
    im = Image.open(str(path))
    im.load()
    return im


def _image_outline(path, _limit=None):
    im = _open_image(path)
    return {"format": "image", "width": im.width, "height": im.height, "mode": im.mode,
            "image_format": im.format, "frames": getattr(im, "n_frames", 1)}


def _diff_mask(a, b, tolerance):
    """L-mode mask, 255 where any RGBA channel differs by more than tolerance."""
    from PIL import ImageChops
    d = ImageChops.difference(a.convert("RGBA"), b.convert("RGBA"))
    r, g, bl, al = d.split()
    m = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(bl, al))
    return m.point(lambda v: 255 if v > tolerance else 0)


def _auto_tol(path, tolerance):
    if tolerance is not None:
        return max(0, int(tolerance))
    return 12 if Path(path).suffix.lower() in LOSSY else 0


def _image_diff(old, new, mask_path=None, tolerance=None):
    a, b = _open_image(old), _open_image(new)
    tol = max(_auto_tol(old, tolerance), _auto_tol(new, tolerance))
    base = {"format": "image", "old_size": [a.width, a.height], "new_size": [b.width, b.height],
            "old_mode": a.mode, "new_mode": b.mode, "tolerance": tol}
    if a.size != b.size:
        return {**base, "summary": f"Image size changed from {a.width}x{a.height} to {b.width}x{b.height}; "
                                    "pixels are only compared when sizes match.",
                "changes": [{"kind": "size", "old": [a.width, a.height], "new": [b.width, b.height]}],
                "unchanged_count": 0, "changed_pixels": None, "changed_percent": None, "bbox": None}
    mask = _diff_mask(a, b, tol)
    changed = mask.histogram()[255]
    total = a.width * a.height
    bbox = mask.getbbox()
    pct = round(100.0 * changed / total, 4) if total else 0.0
    out = {**base, "changed_pixels": changed, "changed_percent": pct, "unchanged_count": total - changed,
           "bbox": ({"x": bbox[0], "y": bbox[1], "w": bbox[2] - bbox[0], "h": bbox[3] - bbox[1]} if bbox else None)}
    changes = []
    if a.mode != b.mode:
        changes.append({"kind": "mode", "old": a.mode, "new": b.mode})
    if changed:
        changes.append({"kind": "pixels", "changed_pixels": changed, "changed_percent": pct,
                        "location": {"kind": "region", **out["bbox"]}})
    if mask_path and changed:
        mask.save(str(mask_path), format="PNG")
        out["mask_path"] = str(mask_path)
    out["changes"] = changes
    out["summary"] = ("No pixel differences" + (f" above tolerance {tol}" if tol else "") + "."
                      if not changed else
                      f"Image: {pct}% of pixels changed ({changed} of {total}), inside x={bbox[0]}, y={bbox[1]}, "
                      f"w={bbox[2] - bbox[0]}, h={bbox[3] - bbox[1]}.")
    if getattr(a, "n_frames", 1) > 1 or getattr(b, "n_frames", 1) > 1:
        out["note"] = "animated image: only the first frame is compared"
    return out


# ---------------------------------------------------------------- pptx model
def _xml_fp(el, strip_text=True, drop_tags=()):
    """Short canonical fingerprint of an XML element. Text runs (a:t) are blanked when strip_text, geometry and
    relationship ids are dropped (rIds are renumbered on save; pictures and charts are compared by content)."""
    import copy
    from lxml import etree
    el = copy.deepcopy(el)
    for tag in drop_tags:
        for x in list(el.iter(tag)):
            if x.getparent() is not None:
                x.getparent().remove(x)
    for e in el.iter():
        if not isinstance(e.tag, str):
            continue
        if strip_text and e.tag == _a("t"):
            e.text = None
        for a in list(e.attrib):
            if a.startswith("{%s}" % R_NS):
                del e.attrib[a]
        if e.tag == _p("cNvPr"):
            e.attrib.pop("id", None)
            e.attrib.pop("name", None)
    return hashlib.sha256(etree.tostring(el, method="c14n")).hexdigest()[:20]


def _a(tag):
    return "{%s}%s" % (A_NS, tag)


def _p(tag):
    return "{%s}%s" % (P_NS, tag)


def _emu(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


class _PptxModel:
    def __init__(self, path):
        from pptx import Presentation
        self.path = Path(path)
        self.prs = Presentation(str(path))
        self.slide_size = [_emu(self.prs.slide_width), _emu(self.prs.slide_height)]
        self.slides = [self._slide(i, s) for i, s in enumerate(self.prs.slides)]
        self.masters = self._masters_fp()

    def _slide(self, i, slide):
        try:
            layout = slide.slide_layout.name
        except Exception:
            layout = None
        try:
            title_shape = slide.shapes.title
        except Exception:
            title_shape = None
        title_id = title_shape.shape_id if title_shape is not None else None
        shapes = []
        self._walk(slide.shapes, "", title_id, shapes)
        notes = ""
        try:
            if slide.has_notes_slide:
                tf = slide.notes_slide.notes_text_frame
                notes = tf.text if tf is not None else ""
        except Exception:
            notes = ""
        title = title_shape.text_frame.text if title_shape is not None and title_shape.has_text_frame else ""
        sld = slide._element
        spt = sld.find(_p("cSld") + "/" + _p("spTree"))
        props = _xml_fp(sld, strip_text=False, drop_tags=(_p("spTree"),)) if spt is not None else None
        return {"index": i, "slide_id": slide.slide_id, "layout": layout, "title": title, "shapes": shapes,
                "notes": notes, "pictures": sum(1 for s in shapes if s["kind"] == "picture"), "props_fp": props}

    def _walk(self, shapes, prefix, title_id, out):
        from pptx.enum.shapes import MSO_SHAPE_TYPE
        from pptx.shapes.picture import Picture
        for sh in shapes:
            try:
                stype = sh.shape_type
            except Exception:
                stype = None
            if stype == MSO_SHAPE_TYPE.GROUP:
                self._walk(sh.shapes, f"{prefix}{sh.name} > ", title_id, out)
                continue
            rec = {"id": sh.shape_id, "name": prefix + sh.name, "is_title": sh.shape_id == title_id and not prefix,
                   "text": "", "box": [_emu(sh.left), _emu(sh.top), _emu(sh.width), _emu(sh.height)],
                   "fp": _xml_fp(sh._element, drop_tags=(_a("xfrm"), _p("xfrm")))}
            if getattr(sh, "has_table", False) and sh.has_table:
                rec["kind"] = "table"
                rec["cells"] = [[c.text for c in row.cells] for row in sh.table.rows]
            elif getattr(sh, "has_chart", False) and sh.has_chart:
                rec["kind"] = "chart"
                try:
                    rec["chart_fp"] = _xml_fp(sh.chart._chartSpace, strip_text=False)
                except Exception:
                    rec["chart_fp"] = None
            elif isinstance(sh, Picture):
                rec["kind"] = "picture"
                try:
                    rec["image_sha1"] = sh.image.sha1
                except Exception:
                    rec["image_sha1"] = None
            elif sh.is_placeholder:
                rec["kind"] = "placeholder"
            elif sh.has_text_frame:
                rec["kind"] = "text"
            else:
                rec["kind"] = str(stype).split(".")[-1].split(" ")[0].lower() if stype is not None else "shape"
            if sh.has_text_frame:
                rec["text"] = sh.text_frame.text
            out.append(rec)

    def _masters_fp(self):
        """Canonical fingerprints of the slide masters, their layouts and their themes (deck-wide design)."""
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT
        out = {}
        try:
            for mi, m in enumerate(self.prs.slide_masters):
                out[f"master {mi + 1}"] = _xml_fp(m._element, strip_text=False)
                for li, lay in enumerate(m.slide_layouts):
                    out[f"master {mi + 1} layout {lay.name or li + 1}"] = _xml_fp(lay._element, strip_text=False)
                try:
                    theme = m.part.part_related_by(RT.THEME)
                    out[f"master {mi + 1} theme"] = hashlib.sha256(theme.blob).hexdigest()[:20]
                except Exception:
                    pass
        except Exception:
            pass
        return out

    def slide_key(self, i):
        s = self.slides[i]
        return (s["layout"], s["props_fp"], s["notes"],
                tuple((sh["id"], sh["name"], sh["kind"], sh["text"], tuple(map(tuple, sh.get("cells") or [])),
                       tuple(sh["box"]), sh["fp"], sh.get("image_sha1"), sh.get("chart_fp")) for sh in s["shapes"]))

    def signature(self, i):
        s = self.slides[i]
        bits = [s["title"]]
        for sh in s["shapes"]:
            if sh["is_title"]:
                continue
            bits.append(sh["text"])
            for row in sh.get("cells") or []:
                bits.append("\t".join(row))
        return "\n".join(bits)


def _shape_public(sh):
    d = {k: sh[k] for k in ("id", "name", "kind", "text", "is_title")}
    if "cells" in sh:
        d["cells"] = sh["cells"]
    return d


def _slide_public(s, with_boxes=False):
    d = {k: s[k] for k in ("index", "slide_id", "layout", "title", "notes", "pictures")}
    d["shapes"] = [_shape_public(sh) | ({"box": sh["box"]} if with_boxes else {}) for sh in s["shapes"]]
    return d


def _pptx_outline(path, limit):
    m = _PptxModel(path)
    limit = int(limit or PPTX_OUTLINE_SLIDES)
    return {"format": "pptx", "slide_count": len(m.slides), "truncated": len(m.slides) > limit,
            "slide_size": m.slide_size, "slides": [_slide_public(s) for s in m.slides[:limit]]}


def _ratio(a, b):
    a, b = a[:3000], b[:3000]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sm.ratio() if sm.real_quick_ratio() >= 0.4 and sm.quick_ratio() >= 0.4 else 0.0


def _lis_members(seq):
    """Positions of one longest strictly increasing subsequence of seq."""
    import bisect
    tails, tails_pos, prev = [], [], [None] * len(seq)
    for i, v in enumerate(seq):
        k = bisect.bisect_left(tails, v)
        if k == len(tails):
            tails.append(v)
            tails_pos.append(i)
        else:
            tails[k] = v
            tails_pos[k] = i
        prev[i] = tails_pos[k - 1] if k else None
    out, i = set(), tails_pos[-1] if tails_pos else None
    while i is not None:
        out.add(i)
        i = prev[i]
    return out


def _align_slides(mo, mn):
    """old index -> new index. Text-equal runs first, then identical slides anywhere (moves), then same position in
    a changed block, then the most similar remaining slide."""
    so = [mo.signature(i) for i in range(len(mo.slides))]
    sn = [mn.signature(j) for j in range(len(mn.slides))]
    pairs, blocks = {}, []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, so, sn, autojunk=False).get_opcodes():
        if tag == "equal":
            pairs.update(zip(range(i1, i2), range(j1, j2)))
        else:
            blocks.append((i1, i2, j1, j2))
    used = set(pairs.values())
    free_new = {}
    for j in range(len(sn)):
        if j not in used:
            free_new.setdefault(sn[j], []).append(j)
    for i in range(len(so)):
        if i not in pairs and free_new.get(so[i]):
            j = free_new[so[i]].pop(0)
            pairs[i] = j
            used.add(j)
    for i1, i2, j1, j2 in blocks:
        for k in range(min(i2 - i1, j2 - j1)):
            i, j = i1 + k, j1 + k
            if i not in pairs and j not in used and _ratio(so[i], sn[j]) >= 0.4:
                pairs[i] = j
                used.add(j)
    for i in range(len(so)):
        if i in pairs:
            continue
        best, best_r = None, 0.6
        for j in range(len(sn)):
            if j in used:
                continue
            r = _ratio(so[i], sn[j])
            if r >= best_r:
                best, best_r = j, r
        if best is not None:
            pairs[i] = best
            used.add(best)
    return pairs


def _match_shapes(a, b):
    """Pairs of shapes between two versions of a slide: same id and name, then same name, then same id."""
    pairs, ua, ub = [], list(range(len(a))), list(range(len(b)))
    for key in (lambda s: (s["id"], s["name"]), lambda s: s["name"], lambda s: s["id"]):
        rest_a = []
        for i in ua:
            hit = next((j for j in ub if key(b[j]) == key(a[i])), None)
            if hit is None:
                rest_a.append(i)
            else:
                pairs.append((i, hit))
                ub.remove(hit)
        ua = rest_a
    return pairs, ua, ub


def _slide_changes(so, sn, i, j):
    base = {"old_index": i, "new_index": j, "location": {"kind": "slide", "index": i}, "where": f"slide {i + 1}"}
    out = []
    if so["layout"] != sn["layout"]:
        out.append({"kind": "layout_changed", **base, "old_layout": so["layout"], "new_layout": sn["layout"]})
    if so["title"] != sn["title"]:
        out.append({"kind": "title_changed", **base, "old_title": so["title"], "new_title": sn["title"]})
    pairs, gone, new = _match_shapes(so["shapes"], sn["shapes"])
    for a, b in pairs:
        ha, hb = so["shapes"][a], sn["shapes"][b]
        sb = {**base, "shape": hb["name"], "shape_id": hb["id"]}
        fmt_changed = ha["fp"] != hb["fp"]
        if ha["text"] != hb["text"] and not (ha["is_title"] and hb["is_title"]):
            out.append({"kind": "shape_text_changed", **sb, "old_text": _clip(ha["text"], 2000),
                        "new_text": _clip(hb["text"], 2000), "format_changed": fmt_changed})
        elif fmt_changed and not (ha["is_title"] and hb["is_title"] and ha["text"] != hb["text"]):
            out.append({"kind": "shape_format_changed", **sb,
                        "note": "fonts, colours, fills, effects or text structure changed"})
        ca, cb = ha.get("cells"), hb.get("cells")
        if ca is not None or cb is not None:
            ca, cb = ca or [], cb or []
            for r in range(max(len(ca), len(cb))):
                ra = ca[r] if r < len(ca) else []
                rb = cb[r] if r < len(cb) else []
                for c in range(max(len(ra), len(rb))):
                    va = ra[c] if c < len(ra) else None
                    vb = rb[c] if c < len(rb) else None
                    if va != vb:
                        out.append({"kind": "table_cell_changed", **sb, "row": r, "col": c,
                                    "old_text": va, "new_text": vb})
        if ha["box"] != hb["box"]:
            out.append({"kind": "shape_geometry_changed", **sb, "old_box": ha["box"], "new_box": hb["box"]})
        if ha.get("image_sha1") != hb.get("image_sha1"):
            out.append({"kind": "picture_changed", **sb})
        if ha.get("chart_fp") != hb.get("chart_fp"):
            out.append({"kind": "chart_changed", **sb})
    for a in gone:
        h = so["shapes"][a]
        out.append({"kind": "shape_removed", **base, "shape": h["name"], "shape_id": h["id"], "shape_kind": h["kind"],
                    "old_text": _clip(h["text"], 2000)})
    for b in new:
        h = sn["shapes"][b]
        out.append({"kind": "shape_added", **base, "shape": h["name"], "shape_id": h["id"], "shape_kind": h["kind"],
                    "new_text": _clip(h["text"], 2000)})
    if so["notes"] != sn["notes"]:
        out.append({"kind": "notes_changed", **base, "old_notes": _clip(so["notes"], 2000),
                    "new_notes": _clip(sn["notes"], 2000)})
    if so["props_fp"] != sn["props_fp"]:
        out.append({"kind": "slide_format_changed", **base, "note": "background, transition or animation changed"})
    return out


def _pptx_changes(mo, mn):
    pairs = _align_slides(mo, mn)
    changes, unchanged = [], 0
    ordered = sorted(pairs.items())
    in_order = _lis_members([j for _, j in ordered])
    moved = {ordered[k][0] for k in range(len(ordered)) if k not in in_order}
    for i in range(len(mo.slides)):
        so = mo.slides[i]
        if i not in pairs:
            changes.append({"kind": "slide_removed", "old_index": i, "new_index": None, "title": so["title"],
                            "location": {"kind": "slide", "index": i}, "where": f"slide {i + 1}"})
            continue
        j = pairs[i]
        if i in moved:
            changes.append({"kind": "slide_moved", "old_index": i, "new_index": j, "title": mn.slides[j]["title"],
                            "location": {"kind": "slide", "index": i},
                            "where": f"slide {i + 1} moved to position {j + 1}"})
        sc = _slide_changes(so, mn.slides[j], i, j)
        changes += sc
        if not sc and i not in moved:
            unchanged += 1
    used = set(pairs.values())
    for j in range(len(mn.slides)):
        if j not in used:
            changes.append({"kind": "slide_added", "old_index": None, "new_index": j, "title": mn.slides[j]["title"],
                            "where": f"new slide {j + 1}"})
    if mo.slide_size != mn.slide_size:
        changes.append({"kind": "slide_size_changed", "old": mo.slide_size, "new": mn.slide_size,
                        "where": "presentation"})
    for name in sorted(set(mo.masters) | set(mn.masters)):
        if mo.masters.get(name) != mn.masters.get(name):
            changes.append({"kind": "masters_changed", "part": name, "where": name,
                            "note": "slide master, layout or theme changed; this can alter every slide using it"})
    return changes, unchanged


_PPTX_WORDS = {"slide_added": "slide added", "slide_removed": "slide removed", "slide_moved": "slide moved",
               "title_changed": "title changed", "shape_text_changed": "shape text changed",
               "shape_format_changed": "shape formatting changed", "shape_geometry_changed": "shape moved or resized",
               "shape_added": "shape added", "shape_removed": "shape removed",
               "table_cell_changed": "table cell changed", "notes_changed": "speaker notes changed",
               "layout_changed": "layout changed", "picture_changed": "picture replaced",
               "chart_changed": "chart changed", "slide_format_changed": "slide background or transition changed",
               "slide_size_changed": "slide size changed", "masters_changed": "master, layout or theme changed"}


def _pptx_diff(old, new):
    mo, mn = _PptxModel(old), _PptxModel(new)
    changes, unchanged = _pptx_changes(mo, mn)
    counts = Counter(c["kind"] for c in changes)
    parts = [f"{n} {_PPTX_WORDS.get(k, k)}" for k, n in counts.items()]
    summary = ("No differences in slides, text, tables, notes, layouts or formatting." if not changes
               else "PowerPoint: " + ", ".join(parts) + ".")
    return {"format": "pptx", "summary": summary, "counts": dict(counts), "changes": changes[:MAX_CHANGES],
            "truncated": len(changes) > MAX_CHANGES, "unchanged_count": unchanged,
            "slides": {"old": len(mo.slides), "new": len(mn.slides)},
            "note": "Embedded chart data, media and animations timing are compared only by fingerprint."}


# ---------------------------------------------------------------- pdf (PyMuPDF: fast, reading-order text with
# positions, page geometry, and clear errors on damaged or encrypted files)
def _open_pdf(path):
    import fitz
    doc = fitz.open(str(path), filetype="pdf")
    if doc.needs_pass:
        doc.close()
        raise _Bad("the PDF is password protected; its text cannot be read")
    return doc


def _pdf_pages(path, max_pages):
    """[(text, width, height, rotation)] for up to max_pages pages, plus the real page count."""
    with _open_pdf(path) as doc:
        n = doc.page_count
        out = []
        for i in range(min(n, max_pages)):
            pg = doc.load_page(i)
            out.append((pg.get_text("text", sort=True), round(pg.rect.width, 2), round(pg.rect.height, 2),
                        pg.rotation))
        meta = {k: v for k, v in (doc.metadata or {}).items() if k in ("title", "author", "producer") and v}
    return out, n, meta


def _pdf_outline(path, limit):
    pages, n, meta = _pdf_pages(path, int(limit or PDF_OUTLINE_PAGES))
    return {"format": "pdf", "page_count": n, "truncated": n > len(pages), "metadata": meta,
            "pages": [{"index": i, "text": _clip(t, PDF_PAGE_CHARS), "truncated": len(t) > PDF_PAGE_CHARS,
                       "width": w, "height": h, "rotation": rot}
                      for i, (t, w, h, rot) in enumerate(pages)],
            "note": "Text only, in reading order; layout and images are not shown."}


def _pdf_blocks(a, b):
    la, lb = a.splitlines(), b.splitlines()
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if tag != "equal":
            out.append({"kind": tag, "old_lines": [i1 + 1, i2], "new_lines": [j1 + 1, j2],
                        "old_text": _clip("\n".join(la[i1:i2]), 1000), "new_text": _clip("\n".join(lb[j1:j2]), 1000)})
    return out


def _pdf_diff(old, new):
    po, no, _ = _pdf_pages(old, PDF_DIFF_PAGES)
    pn, nn, _ = _pdf_pages(new, PDF_DIFF_PAGES)
    changes, unchanged = [], 0
    if no != nn:
        changes.append({"kind": "page_count", "old": no, "new": nn, "where": "document"})
    ta, tb = [p[0] for p in po], [p[0] for p in pn]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                if po[i][1:] != pn[j][1:]:
                    changes.append({"kind": "page_size_changed", "old_index": i, "new_index": j,
                                    "old_size": list(po[i][1:3]), "new_size": list(pn[j][1:3]),
                                    "where": f"page {i + 1}"})
                else:
                    unchanged += 1
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            i = i1 + k if i1 + k < i2 else None
            j = j1 + k if j1 + k < j2 else None
            if i is not None and j is not None:
                blocks = _pdf_blocks(ta[i], tb[j])
                changes.append({"kind": "page_text_changed", "old_index": i, "new_index": j,
                                "blocks": blocks[:200], "blocks_truncated": len(blocks) > 200,
                                "where": f"page {i + 1}" + (f" (now page {j + 1})" if i != j else "")})
            elif i is not None:
                changes.append({"kind": "page_removed", "old_index": i, "new_index": None,
                                "old_text": _clip(ta[i], 1000), "where": f"page {i + 1}"})
            else:
                changes.append({"kind": "page_added", "old_index": None, "new_index": j,
                                "new_text": _clip(tb[j], 1000), "where": f"new page {j + 1}"})
    counts = Counter(c["kind"] for c in changes)
    words = {"page_count": "page count changed", "page_text_changed": "page text changed",
             "page_added": "page added", "page_removed": "page removed", "page_size_changed": "page size changed"}
    caveat = "Only text and page sizes are compared; layout, fonts and images are not compared."
    summary = (f"No text differences. {caveat}" if not changes else
               "PDF: " + ", ".join(f"{n} {words.get(k, k)}" for k, n in counts.items()) + f". {caveat}")
    return {"format": "pdf", "summary": summary, "counts": dict(counts), "changes": changes[:MAX_CHANGES],
            "truncated": len(changes) > MAX_CHANGES or max(no, nn) > PDF_DIFF_PAGES, "unchanged_count": unchanged,
            "pages": {"old": no, "new": nn}, "compared": ["text", "page count", "page size"],
            "not_compared": ["layout", "images", "fonts", "colours", "annotations"]}


# ---------------------------------------------------------------- binary
def _binary_outline(path, _limit=None):
    p = Path(path)
    ext = p.suffix.lower()
    note = "No native outline for this file type; only its size and fingerprint are shown."
    if ext == ".ppt":
        note = "Legacy .ppt has no native outline; save it as .pptx to compare slides. Only size and fingerprint shown."
    return {"format": "binary", "size": p.stat().st_size, "sha256": _sha256(p), "note": note}


def _binary_diff(old, new):
    ho, hn = _sha256(old), _sha256(new)
    so, sn = Path(old).stat().st_size, Path(new).stat().st_size
    same = ho == hn
    return {"format": "binary", "identical": same, "old_sha256": ho, "new_sha256": hn, "old_size": so, "new_size": sn,
            "summary": ("Files are byte-for-byte identical." if same else
                        f"Files differ (size {so} to {sn} bytes). No native comparison exists for this type, "
                        "so only the fingerprint can be compared."),
            "changes": [] if same else [{"kind": "bytes", "old_sha256": ho, "new_sha256": hn}],
            "unchanged_count": 1 if same else 0}


# ---------------------------------------------------------------- public: outline / locate / diff
def outline(path, limit=None):
    fmt = "unknown"
    try:
        p = _check_file(path)
        fmt = kind_of(p)
        fn = {"docx": _docx_outline, "xlsx": _xlsx_outline, "pptx": _pptx_outline, "pdf": _pdf_outline,
              "text": _text_outline, "image": _image_outline, "binary": _binary_outline}[fmt]
        out = fn(p, limit)
        out.setdefault("name", p.name)
        return out
    except Exception as e:
        return _err(fmt, e)


def _locate_docx(m, loc):
    i = loc["index"]
    if i >= len(m.paras):
        raise _Bad(f"paragraph {i} does not exist (the document has {len(m.paras)})")
    return {"format": "docx", "locator": loc, "paragraph": _para_public(m.paras[i], m.comments, with_runs=True)}


def _locate_xlsx(path, loc):
    wf, wv = _load_wb(path)
    sheet = loc["sheet"] or wf.worksheets[0].title
    if sheet not in wf.sheetnames:
        raise _Bad(f"sheet '{sheet}' does not exist (sheets: {', '.join(wf.sheetnames)})")
    ws = wf[sheet]
    if not hasattr(ws, "iter_rows"):
        raise _Bad(f"'{sheet}' is a chart sheet and has no cells")
    c1, r1, c2, r2 = loc["bounds"]
    if (c2 - c1 + 1) * (r2 - r1 + 1) > XLSX_LOCATE_CELLS:
        raise _Bad(f"range is larger than {XLSX_LOCATE_CELLS} cells")
    from openpyxl.cell.cell import MergedCell
    from openpyxl.utils import get_column_letter
    cells = []
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            cf = ws.cell(row=r, column=c)
            if isinstance(cf, MergedCell):
                cells.append({"cell": f"{get_column_letter(c)}{r}", "row": r, "col": c, "merged": True, **_EMPTY_CELL})
                continue
            rec = _cell_rec(cf)
            if rec["formula"] is not None:
                rec["cached"] = _jsonable(wv.value(sheet, r, c, r2, c2))
            cells.append({"cell": cf.coordinate, "row": r, "col": c, **rec})
    return {"format": "xlsx", "locator": {k: v for k, v in loc.items() if k != "bounds"} | {"sheet": sheet},
            "cells": cells}


def _locate_slide(m, loc):
    i = loc["index"]
    if i >= len(m.slides):
        raise _Bad(f"slide index {i} does not exist (the presentation has {len(m.slides)} slides, index 0 to "
                   f"{len(m.slides) - 1})")
    return {"format": "pptx", "locator": loc, "slide_count": len(m.slides),
            "slide": _slide_public(m.slides[i], with_boxes=True)}


def _locate_lines(path, loc):
    lines, _ = _read_lines(path)
    a, b = loc["start"], min(loc["end"], len(lines))
    if a > len(lines) + 1:
        raise _Bad(f"line {a} does not exist (the file has {len(lines)})")
    return {"format": "text", "locator": loc, "line_count": len(lines),
            "lines": [{"n": n, "text": lines[n - 1].rstrip("\r\n")} for n in range(a, b + 1)]}


def _clamp_region(im, loc):
    x, y = min(loc["x"], im.width), min(loc["y"], im.height)
    x2, y2 = min(loc["x"] + loc["w"], im.width), min(loc["y"] + loc["h"], im.height)
    if x2 <= x or y2 <= y:
        raise _Bad(f"region lies outside the {im.width}x{im.height} image")
    return x, y, x2, y2


def _locate_region(path, loc):
    from PIL import ImageStat
    im = _open_image(path)
    x, y, x2, y2 = _clamp_region(im, loc)
    crop = im.convert("RGBA").crop((x, y, x2, y2))
    stat = ImageStat.Stat(crop)
    return {"format": "image", "locator": loc, "region": {"x": x, "y": y, "w": x2 - x, "h": y2 - y},
            "clamped": (x2 - x, y2 - y) != (loc["w"], loc["h"]), "image_size": [im.width, im.height],
            "mean_rgba": [round(v, 1) for v in stat.mean], "sha256": hashlib.sha256(crop.tobytes()).hexdigest()}


def locate(path, locator):
    fmt = "unknown"
    try:
        p = _check_file(path)
        fmt = kind_of(p)
        loc = _norm_locator(locator)
        if fmt == "docx":
            _expect(loc, ["paragraph"], "Word")
            return _locate_docx(_DocxModel(p), loc)
        if fmt == "xlsx":
            _expect(loc, ["cells"], "Excel")
            return _locate_xlsx(p, loc)
        if fmt == "pptx":
            _expect(loc, ["slide"], "PowerPoint")
            return _locate_slide(_PptxModel(p), loc)
        if fmt == "pdf":
            raise _Bad("PDF pages cannot be targeted; use the outline to read page text")
        if fmt == "text":
            _expect(loc, ["lines"], "text")
            return _locate_lines(p, loc)
        if fmt == "image":
            _expect(loc, ["region"], "image")
            return _locate_region(p, loc)
        raise _Bad("this file type has no native structure, so it cannot be located into")
    except Exception as e:
        return _err(fmt, e)


def diff(old_path, new_path, mask_path=None, tolerance=None):
    fmt = "unknown"
    try:
        po, pn = _check_file(old_path), _check_file(new_path)
        fo, fn = kind_of(po), kind_of(pn)
        fmt = fn
        if fo != fn:
            out = _binary_diff(po, pn)
            out["summary"] = f"The file type changed ({fo} to {fn}); only fingerprints are compared. " + out["summary"]
            out["format"] = f"{fo}->{fn}"
            return out
        if fmt == "docx":
            return _docx_diff(po, pn)
        if fmt == "xlsx":
            return _xlsx_diff(po, pn)
        if fmt == "pptx":
            return _pptx_diff(po, pn)
        if fmt == "pdf":
            return _pdf_diff(po, pn)
        if fmt == "text":
            return _text_diff(po, pn)
        if fmt == "image":
            return _image_diff(po, pn, mask_path=mask_path, tolerance=tolerance)
        return _binary_diff(po, pn)
    except Exception as e:
        return _err(fmt, e)


# ---------------------------------------------------------------- public: check_targeted_edit
def _seq_check(old_keys, new_keys, s, e):
    """Everything before old[s] and after old[e-1] must be identical (the target old[s:e] may grow or shrink).
    Returns (ok, target_changed, outside_opcodes) where outside_opcodes are difflib blocks not confined to the target."""
    tail = len(old_keys) - e
    ok = (len(new_keys) >= s + tail and old_keys[:s] == new_keys[:s]
          and (tail == 0 or old_keys[e:] == new_keys[len(new_keys) - tail:]))
    if ok:
        return True, old_keys[s:e] != new_keys[s:len(new_keys) - tail], []
    sm = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    target_changed, outside = False, []
    for op in sm.get_opcodes():
        tag, i1, i2, j1, j2 = op
        if tag == "equal":
            continue
        inside = (s <= i1 and i2 <= e) if i2 > i1 else (s <= i1 <= e)
        touches = (i1 < e and i2 > s) if i2 > i1 else (s <= i1 <= e)
        if touches:
            target_changed = True
        if not inside:
            outside.append(op)
    return False, target_changed, outside


def _check_docx(old, new, loc):
    mo, mn = _DocxModel(old), _DocxModel(new)
    n = loc["index"]
    if n >= len(mo.paras):
        raise _Bad(f"paragraph {n} does not exist (the document has {len(mo.paras)})")
    ko = [mo.para_key(i) for i in range(len(mo.paras))]
    kn = [mn.para_key(j) for j in range(len(mn.paras))]
    ok, target_changed, outside = _seq_check(ko, kn, n, n + 1)
    unexpected = []
    if not ok:
        # describe stray changes with the full docx differ, keeping only those outside the target
        changes, _ = _docx_changes(mo, mn)
        for c in changes:
            if c["kind"] in ("table_cell", "comment_added", "comment_removed", "comment_moved", "header_footer",
                             "section_properties", "definitions"):
                continue                                   # judged separately below
            oi = c.get("old_index")
            if oi == n:
                continue
            if c["kind"] == "added" and c["location"].get("insert_before") in (n, n + 1):
                continue                                   # the target grew into new paragraphs next to it
            unexpected.append(c)
        if not unexpected:                                 # alignment ambiguity: fall back to the raw blocks
            for tag, i1, i2, j1, j2 in outside:
                unexpected.append({"kind": tag, "old_range": [i1, i2], "new_range": [j1, j2],
                                   "where": f"paragraphs {i1} to {max(i1, i2 - 1)}"})
    # comments anchored outside the target
    tgt_text = mo.paras[n]["text"]
    def cmt(m, skip):                                      # outside paragraphs are unchanged, so their text anchors
        return Counter((c["author"], c["text"],
                        m.paras[c["paragraph_index"]]["text"] if c["paragraph_index"] is not None else None)
                       for c in m.comments if c["paragraph_index"] not in skip)
    new_target = set(range(n, n + 1 + max(0, len(mn.paras) - len(mo.paras)))) if ok else \
        {p["index"] for p in mn.paras if p["text"] == tgt_text} | {n}
    co, cn = cmt(mo, {n}), cmt(mn, new_target)
    for (a, t, on), k in (co - cn).items():
        unexpected.append({"kind": "comment_removed", "author": a, "text": t, "anchor_text": _clip(on, 120),
                           "where": "comment outside the target"})
    for (a, t, on), k in (cn - co).items():
        unexpected.append({"kind": "comment_added", "author": a, "text": t, "anchor_text": _clip(on, 120),
                           "where": "comment outside the target"})
    for name in sorted(set(mo.headers) | set(mn.headers)):
        if mo.headers.get(name) != mn.headers.get(name):
            unexpected.append({"kind": "header_footer", "part": name, "where": name})
    if mo.sections != mn.sections:
        unexpected.append({"kind": "section_properties", "where": "section setup (page size, margins, columns)"})
    warnings = [f"{name} changed: style or numbering definitions apply to the whole document"
                for name in sorted(set(mo.parts) | set(mn.parts)) if mo.parts.get(name) != mn.parts.get(name)]
    return {"format": "docx", "ok": not unexpected, "target_changed": bool(target_changed),
            "target": _where(mo.paras[n]), "unexpected": unexpected[:MAX_CHANGES], "warnings": warnings}


def _check_xlsx(old, new, loc):
    changes, _, truncated = _xlsx_changes(old, new)
    from openpyxl import load_workbook  # noqa: F401  (import errors surface here, not later)
    c1, r1, c2, r2 = loc["bounds"]
    sheet = loc["sheet"]
    if not sheet:
        import warnings as _wn
        with _wn.catch_warnings():
            _wn.simplefilter("ignore")
            wb = load_workbook(str(old), read_only=True)
            sheet = wb.sheetnames[0]
            wb.close()
    from openpyxl.utils.cell import range_boundaries
    target_changed, unexpected, info = False, [], []
    for c in changes:
        if c["kind"] == "cell":
            inside = c["sheet"] == sheet and c1 <= c["col"] <= c2 and r1 <= c["row"] <= r2
            if inside:
                target_changed = True
            elif c["what"] == ["cached_value"]:
                info.append(f"{c['where']} shows a recalculated result (formula unchanged)")
            else:
                unexpected.append(c)
        elif c["kind"] in ("merge_added", "merge_removed"):
            mc1, mr1, mc2, mr2 = range_boundaries(c["range"])
            if c["sheet"] == sheet and c1 <= mc1 and mc2 <= c2 and r1 <= mr1 and mr2 <= r2:
                target_changed = True
            else:
                unexpected.append(c)
        else:
            unexpected.append(c)
    out = {"format": "xlsx", "ok": not unexpected, "target_changed": target_changed,
           "target": f"{sheet}!{loc['range']}", "unexpected": unexpected[:MAX_CHANGES], "info": info[:200]}
    if truncated:
        out["warnings"] = ["a sheet was larger than the comparison limit; cells past the limit were not checked"]
    return out


def _check_pptx(old, new, loc):
    mo, mn = _PptxModel(old), _PptxModel(new)
    n = loc["index"]
    if n >= len(mo.slides):
        raise _Bad(f"slide index {n} does not exist (the presentation has {len(mo.slides)} slides)")
    ko = [mo.slide_key(i) for i in range(len(mo.slides))]
    kn = [mn.slide_key(j) for j in range(len(mn.slides))]
    same_shape = len(ko) == len(kn) and all(ko[i] == kn[i] for i in range(len(ko)) if i != n)
    target_changed = same_shape and ko[n] != kn[n]
    unexpected = []
    changes, _ = _pptx_changes(mo, mn)
    if not same_shape:
        # the target may have been rewritten beyond recognition: its removal plus one slide added at its position
        # is still the target
        removed_target = any(c["kind"] == "slide_removed" and c["old_index"] == n for c in changes)
        for c in changes:
            if c["kind"] in ("slide_size_changed", "masters_changed"):
                continue                                   # judged below for both cases
            if c["kind"] == "slide_moved":
                unexpected.append(c)                       # order must stay, the target included
                continue
            if c.get("old_index") == n:
                target_changed = True
                continue
            if c["kind"] == "slide_added" and removed_target and c["new_index"] == n:
                target_changed = True
                continue
            unexpected.append(c)
        if not unexpected:
            unexpected.append({"kind": "unaligned", "where": "slides outside the target differ (order, shape ids or "
                                                             "hidden properties)"})
    for c in changes:
        if c["kind"] in ("slide_size_changed", "masters_changed"):
            unexpected.append(c)
    return {"format": "pptx", "ok": not unexpected, "target_changed": bool(target_changed),
            "target": f"slide {n + 1} (index {n})", "unexpected": unexpected[:MAX_CHANGES]}


def _check_text(old, new, loc):
    a, _ = _read_lines(old)
    b, _ = _read_lines(new)
    s, e = loc["start"] - 1, min(loc["end"], len(a))
    if s > len(a):
        raise _Bad(f"line {loc['start']} does not exist (the file has {len(a)})")
    ok, target_changed, outside = _seq_check(a, b, s, e)
    unexpected = []
    for tag, i1, i2, j1, j2 in outside:
        unexpected.append({"kind": tag, "old_start": i1 + 1, "old_end": i2, "new_start": j1 + 1, "new_end": j2,
                           "old": [l.rstrip("\r\n") for l in a[i1:i2][:50]],
                           "new": [l.rstrip("\r\n") for l in b[j1:j2][:50]],
                           "where": f"lines {i1 + 1} to {max(i1 + 1, i2)}" if i2 > i1 else f"inserted before line {i1 + 1}"})
    if not ok and not unexpected:
        unexpected.append({"kind": "unaligned", "where": "lines outside the target differ"})
    return {"format": "text", "ok": ok, "target_changed": bool(target_changed),
            "target": f"lines {loc['start']} to {loc['end']}", "unexpected": unexpected[:MAX_CHANGES]}


def _check_image(old, new, loc, tolerance):
    a, b = _open_image(old), _open_image(new)
    if a.size != b.size:
        return {"format": "image", "ok": False, "target_changed": True, "target": "region",
                "unexpected": [{"kind": "size", "old": list(a.size), "new": list(b.size),
                                "where": "whole image (size changed)"}]}
    tol = max(_auto_tol(old, tolerance), _auto_tol(new, tolerance))
    mask = _diff_mask(a, b, tol)
    x, y, x2, y2 = _clamp_region(a, loc)
    inside = mask.crop((x, y, x2, y2)).histogram()[255]
    from PIL import ImageDraw
    outside_mask = mask.copy()
    ImageDraw.Draw(outside_mask).rectangle((x, y, x2 - 1, y2 - 1), fill=0)
    out_count = outside_mask.histogram()[255]
    unexpected = []
    if out_count:
        bb = outside_mask.getbbox()
        unexpected.append({"kind": "pixels", "changed_pixels": out_count,
                           "bbox": {"x": bb[0], "y": bb[1], "w": bb[2] - bb[0], "h": bb[3] - bb[1]},
                           "where": f"pixels outside the region, within x={bb[0]}, y={bb[1]}, "
                                    f"w={bb[2] - bb[0]}, h={bb[3] - bb[1]}"})
    if a.mode != b.mode:
        unexpected.append({"kind": "mode", "old": a.mode, "new": b.mode, "where": "colour mode of the whole image"})
    return {"format": "image", "ok": not unexpected, "target_changed": inside > 0, "tolerance": tol,
            "target": f"region x={x}, y={y}, w={x2 - x}, h={y2 - y}", "changed_inside": inside,
            "unexpected": unexpected}


def check_targeted_edit(old_path, new_path, locator, tolerance=None):
    """Verifies a "change only this" edit. The locator addresses the OLD file."""
    fmt = "unknown"
    try:
        po, pn = _check_file(old_path), _check_file(new_path)
        fo, fn = kind_of(po), kind_of(pn)
        fmt = fo
        if fo != fn:
            raise _Bad(f"the file type changed ({fo} to {fn}); a targeted edit must keep the format")
        if fmt == "pdf":
            raise _Bad("targeted edits are not checked for PDF: agents usually regenerate a PDF as a whole, so a "
                       "change-only-this check would not be reliable. Use the comparison (diff) to review the "
                       "text changes instead.")
        loc = _norm_locator(locator)
        if fmt == "docx":
            _expect(loc, ["paragraph"], "Word")
            return _check_docx(po, pn, loc)
        if fmt == "xlsx":
            _expect(loc, ["cells"], "Excel")
            return _check_xlsx(po, pn, loc)
        if fmt == "pptx":
            _expect(loc, ["slide"], "PowerPoint")
            return _check_pptx(po, pn, loc)
        if fmt == "text":
            _expect(loc, ["lines"], "text")
            return _check_text(po, pn, loc)
        if fmt == "image":
            _expect(loc, ["region"], "image")
            return _check_image(po, pn, loc, tolerance)
        raise _Bad("this file type has no native structure, so a targeted edit cannot be verified; "
                   "only whether the whole file changed can be checked")
    except Exception as e:
        return {**_err(fmt, e), "ok": False, "target_changed": False, "unexpected": []}


# ---------------------------------------------------------------- public: edit_instructions
def _q(s, n=1500):
    return '"' + _clip(s, n).replace("\n", " / ") + '"'


def _describe_fmt(runs):
    bits = []
    for r in runs[:12]:
        props = [k if v is True else f"{k} {v}" for k, v in r.items()
                 if k != "text" and v not in (None, False)]
        bits.append(f"{_q(r['text'], 80)}: {', '.join(props) if props else 'inherits the style'}")
    more = f" (and {len(runs) - 12} more spans)" if len(runs) > 12 else ""
    return "; ".join(bits) + more


def edit_instructions(path, locator, request_text):
    """A format-specific instruction block for an agent asked to change only one element of an existing file."""
    p = Path(path)
    name = p.name
    request = (request_text or "").strip() or "(no request text given)"
    try:
        loc = _norm_locator(locator)
    except Exception as e:
        return (f"Targeted edit of {name} could not be prepared: {e}. Ask the user which part of the file to change "
                "before editing anything.")
    found = locate(path, locator)
    if "error" in found:
        return (f"Targeted edit of {name}: the selected part could not be read ({found['error']}). Do not edit the "
                "file; report this back so the user can pick the part again.")
    fmt = found["format"]
    common_end = (f"\n\nSave the result as a new file with exactly the same name ({name}) and the same format. "
                  "Do not rename, convert or re-export it. When done, state precisely what you changed.")
    if fmt == "docx":
        para = found["paragraph"]
        where = _where(para)
        lines = [f"Edit only {where} of {name}.",
                 f"Request: {request}",
                 "",
                 "Current content of the target:",
                 f"- Style: {para['style'] or 'default'}" + (" (a heading)" if para["is_heading"] else ""),
                 f"- Text: {_q(para['text'])}",
                 f"- Run formatting: {_describe_fmt(para['runs']) if para['runs'] else 'no runs'}"]
        if para.get("comments"):
            lines.append("- Comments on this paragraph: " +
                         "; ".join(f"{c['author']}: {_q(c['text'], 200)}" for c in para["comments"]))
        lines += ["",
                  "Rules:",
                  f"- Change only {where}. Every other paragraph must keep its exact text, style and run formatting "
                  "(bold, italic, underline, font, size, colour).",
                  "- Preserve all styles, comments, numbering and lists, tables, headers and footers, images, fields, "
                  "and section properties (page size, margins, orientation, columns).",
                  "- Open the existing file and edit it in place (for example with python-docx: change the runs of "
                  "this one paragraph, keeping run formatting unless the request is about formatting). "
                  "Do not rebuild the document from scratch and do not change style definitions.",
                  "- If the request needs more than one paragraph, insert the new paragraphs directly after this one "
                  "and nowhere else."]
        return "\n".join(lines) + common_end
    if fmt == "xlsx":
        sheet = found["locator"]["sheet"]
        rng = found["locator"]["range"]
        shown = found["cells"][:60]
        cell_lines = []
        for c in shown:
            desc = f"{c['cell']} = {_q(c['formula'] if c['formula'] else c['value'], 200)}"
            if c["formula"]:
                desc += f" (formula; last calculated result {_q(c.get('cached'), 80)})"
            if c["number_format"] != "General":
                desc += f", number format {c['number_format']}"
            cell_lines.append("- " + desc)
        if len(found["cells"]) > 60:
            cell_lines.append(f"- ... and {len(found['cells']) - 60} more cells in the range")
        lines = [f"Edit only cells {rng} on sheet '{sheet}' of {name}.",
                 f"Request: {request}",
                 "",
                 "Current content of the target:"] + cell_lines + [
                 "",
                 "Rules:",
                 f"- Every cell outside {sheet}!{rng} must keep its exact value, formula and number format, and every "
                 "other sheet must stay identical.",
                 "- Keep formulas as formulas. Do not convert formulas to values anywhere, do not paste calculated "
                 "results over formulas, and keep cell references intact.",
                 "- Keep sheet names and order, merged cells, column widths, row heights, defined names, data "
                 "validation, conditional formatting, charts and pivot tables.",
                 "- If you use openpyxl, load the workbook WITHOUT data_only=True (saving a data_only workbook "
                 "destroys every formula)" + (" and with keep_vba=True" if p.suffix.lower() == ".xlsm" else "") +
                 ". Do not recreate the workbook from scratch.",
                 "- Inside the range, use formulas where the request implies a calculation."]
        return "\n".join(lines) + common_end
    if fmt == "pptx":
        s = found["slide"]
        where = f"slide {s['index'] + 1} (index {s['index']})"
        lines = [f"Edit only {where} of {name} (the presentation has {found['slide_count']} slides).",
                 f"Request: {request}",
                 "",
                 "Current content of the target:",
                 f"- Layout: {s['layout'] or 'unknown'}",
                 f"- Title: {_q(s['title'])}"]
        for sh in s["shapes"][:40]:
            if sh["is_title"]:
                continue
            desc = f"- Shape '{sh['name']}' ({sh['kind']})"
            if sh.get("cells"):
                desc += ": table " + " / ".join(" | ".join(r) for r in sh["cells"][:12])
            elif sh["text"]:
                desc += f": {_q(sh['text'], 600)}"
            lines.append(_clip(desc, 1800))
        if len(s["shapes"]) > 40:
            lines.append(f"- ... and {len(s['shapes']) - 40} more shapes")
        lines.append(f"- Speaker notes: {_q(s['notes'], 800) if s['notes'] else 'none'}")
        lines += ["",
                  "Rules:",
                  f"- Change only {where}. Every other slide must keep its exact text, shapes, tables, pictures, "
                  "positions, formatting and speaker notes.",
                  "- Keep the slide order. Do not add, delete, duplicate or move slides.",
                  "- Keep the slide's layout and do not change slide masters, layouts, the theme, fonts, colours or "
                  "the slide size.",
                  "- Keep the speaker notes of this slide unless the request is about them.",
                  "- Open the existing file and edit it in place (for example with python-pptx: change the text of "
                  "the runs in the shapes of this one slide, keeping run formatting). Do not rebuild the "
                  "presentation from scratch."]
        return "\n".join(lines) + common_end
    if fmt == "text":
        a, b = loc["start"], loc["end"]
        body = "\n".join(f"{l['n']:>5} | {l['text']}" for l in found["lines"][:400])
        lines = [f"Edit only lines {a} to {b} of {name} (the file has {found['line_count']} lines).",
                 f"Request: {request}",
                 "",
                 "Current content of the target:",
                 body or "(empty range: insert at this position)",
                 "",
                 "Rules:",
                 f"- Lines 1 to {a - 1} and everything after line {b} must stay byte-for-byte identical, including "
                 "indentation, line endings and the final newline.",
                 "- The target lines may become more or fewer lines if the request needs it.",
                 "- Do not reformat, reorder or re-indent anything outside the target."]
        return "\n".join(lines) + common_end
    if fmt == "image":
        r = found["region"]
        lines = [f"Edit only the region x={r['x']}, y={r['y']}, width={r['w']}, height={r['h']} of {name} "
                 f"(image {found['image_size'][0]}x{found['image_size'][1]}).",
                 f"Request: {request}",
                 "",
                 "Rules:",
                 "- Every pixel outside the region must stay identical. Keep the image size, colour mode and format.",
                 "- Do not resize, crop, recompress with a different quality, or re-generate the whole image."]
        return "\n".join(lines) + common_end
    return (f"{name} has no native structure that can be targeted. Ask the user what to change; any edit will be "
            "checked only as a whole-file change.")
