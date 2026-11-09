"""Native artifact outline / diff / targeted-edit checks (09-Nov-2026). Fixtures are generated in temp folders with
python-docx, openpyxl and Pillow; no agents and no server.py import (the router is mounted on a bare FastAPI app)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from docx import Document  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from studio import artifact_diff as ad  # noqa: E402
from studio import artifact_diff_api, config  # noqa: E402


@pytest.fixture()
def tmp():
    return Path(tempfile.mkdtemp(prefix="artdiff-"))


# ---------------------------------------------------------------- fixture builders
PARAS = ["Quarterly report", "Revenue grew in every market.", "Costs were flat.", "Outlook is positive.",
         "Appendix follows."]


def make_docx(path, texts=PARAS, bold_index=None, table=None, comment_on=None):
    d = Document()
    for i, t in enumerate(texts):
        p = d.add_paragraph(style="Heading 1" if i == 0 else None)
        run = p.add_run(t)
        if bold_index == i:
            run.bold = True
        if comment_on == i and hasattr(d, "add_comment"):
            d.add_comment(run, text="Check this figure", author="Reviewer")
    if table:
        tb = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, v in enumerate(row):
                tb.cell(r, c).text = v
    d.save(str(path))
    return path


def make_xlsx(path, b2=10, c3_formula="=B2*2", extra=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws["A1"], ws["B1"], ws["C1"] = "Item", "Qty", "Total"
    ws["A2"], ws["B2"] = "Roses", b2
    ws["C2"] = "=B2*3"
    ws["A3"], ws["B3"] = "Tulips", 5
    ws["C3"] = c3_formula
    ws["D2"] = 0.25
    ws["D2"].number_format = "0%"
    for k, v in (extra or {}).items():
        ws[k] = v
    wb.create_sheet("Notes")["A1"] = "keep me"
    wb.save(str(path))
    return path


def make_png(path, square=None, color=(255, 0, 0, 255), size=(100, 80)):
    im = Image.new("RGBA", size, (255, 255, 255, 255))
    if square:
        ImageDraw.Draw(im).rectangle(square, fill=color)
    im.save(str(path))
    return path


# ---------------------------------------------------------------- docx
def test_docx_outline_has_styles_tables_and_comments(tmp):
    p = make_docx(tmp / "r.docx", table=[["Market", "Sales"], ["KSA", "100"]], comment_on=2)
    o = ad.outline(p)
    assert o["format"] == "docx" and "error" not in o
    paras = o["paragraphs"]
    assert paras[0]["style"] == "Heading 1" and paras[0]["is_heading"] and paras[0]["heading_level"] == 1
    assert paras[1]["text"] == PARAS[1] and not paras[1]["in_table"]
    cell = [x for x in paras if x["in_table"] and x["text"] == "100"][0]
    assert (cell["table"], cell["row"], cell["col"]) == (0, 1, 1)
    if hasattr(Document(), "add_comment"):
        assert o["comments"] and o["comments"][0]["author"] == "Reviewer"
        assert o["comments"][0]["paragraph_index"] == 2


def test_docx_diff_text_change_and_bold_only(tmp):
    old = make_docx(tmp / "old.docx")
    texts = list(PARAS)
    texts[2] = "Costs fell by 4 percent."
    new = make_docx(tmp / "new.docx", texts=texts, bold_index=3)
    d = ad.diff(old, new)
    assert d["format"] == "docx" and "error" not in d, d
    kinds = {(c["kind"], c.get("old_index")) for c in d["changes"]}
    assert ("changed", 2) in kinds
    changed = [c for c in d["changes"] if c["kind"] == "changed"][0]
    assert changed["old_text"] == "Costs were flat." and changed["new_text"] == "Costs fell by 4 percent."
    fmt = [c for c in d["changes"] if c["kind"] == "run_format"]
    assert len(fmt) == 1 and fmt[0]["old_index"] == 3
    assert {"property": "bold", "old": None, "new": True} in fmt[0]["properties"]
    assert d["unchanged_count"] == 3
    assert "formatting changed" in d["summary"] and "paragraph text changed" in d["summary"]


def test_docx_table_cell_change(tmp):
    old = make_docx(tmp / "o.docx", table=[["Market", "Sales"], ["KSA", "100"]])
    new = make_docx(tmp / "n.docx", table=[["Market", "Sales"], ["KSA", "120"]])
    d = ad.diff(old, new)
    tc = [c for c in d["changes"] if c["kind"] == "table_cell"]
    assert tc == [{"kind": "table_cell", "table": 0, "row": 1, "col": 1, "old_text": "100", "new_text": "120",
                   "where": "table 1, row 2, column 2"}]


def test_docx_targeted_edit_clean_and_stray(tmp):
    old = make_docx(tmp / "old.docx")
    clean_texts = list(PARAS)
    clean_texts[2] = "Costs fell slightly."
    clean = make_docx(tmp / "clean.docx", texts=clean_texts)
    r = ad.check_targeted_edit(old, clean, {"kind": "paragraph", "index": 2})
    assert r["ok"] is True and r["target_changed"] is True and r["unexpected"] == [], r

    # formatting-only edit of the target is a change of the target
    bolded = make_docx(tmp / "bold.docx", bold_index=2)
    r = ad.check_targeted_edit(old, bolded, {"kind": "paragraph", "index": 2})
    assert r["ok"] and r["target_changed"]

    # target edited AND another paragraph made bold: not ok, stray location reported
    stray = make_docx(tmp / "stray.docx", texts=clean_texts, bold_index=4)
    r = ad.check_targeted_edit(old, stray, {"kind": "paragraph", "index": 2})
    assert r["ok"] is False and r["target_changed"] is True
    assert [(u["kind"], u["old_index"]) for u in r["unexpected"]] == [("run_format", 4)], r["unexpected"]

    # nothing changed at all
    same = make_docx(tmp / "same.docx")
    r = ad.check_targeted_edit(old, same, {"kind": "paragraph", "index": 2})
    assert r["ok"] is True and r["target_changed"] is False

    # the target grew into two paragraphs: still a clean targeted edit
    grown = make_docx(tmp / "grown.docx", texts=PARAS[:2] + ["Costs fell.", "Mostly in logistics."] + PARAS[3:])
    r = ad.check_targeted_edit(old, grown, {"kind": "paragraph", "index": 2})
    assert r["ok"] and r["target_changed"], r

    # another paragraph's text changed as well
    texts = list(clean_texts)
    texts[0] = "Annual report"
    r = ad.check_targeted_edit(old, make_docx(tmp / "two.docx", texts=texts), {"kind": "paragraph", "index": 2})
    assert not r["ok"] and any(u.get("old_index") == 0 for u in r["unexpected"])


# ---------------------------------------------------------------- xlsx
def test_xlsx_outline_and_diff(tmp):
    old = make_xlsx(tmp / "old.xlsx")
    new = make_xlsx(tmp / "new.xlsx", b2=12, c3_formula="=B3*4")
    o = ad.outline(old)
    data = [s for s in o["sheets"] if s["name"] == "Data"][0]
    c3 = [c for c in data["cells"] if c["cell"] == "C3"][0]
    assert c3["formula"] == "=B2*2" and c3["value"] == "=B2*2"
    d2 = [c for c in data["cells"] if c["cell"] == "D2"][0]
    assert d2["number_format"] == "0%" and d2["formula"] is None

    d = ad.diff(old, new)
    assert d["format"] == "xlsx" and "error" not in d, d
    cells = {c["cell"]: c for c in d["changes"] if c["kind"] == "cell"}
    assert set(cells) == {"B2", "C3"}
    assert cells["B2"]["old_value"] == 10 and cells["B2"]["new_value"] == 12 and cells["B2"]["what"] == ["value"]
    assert cells["C3"]["old_formula"] == "=B2*2" and cells["C3"]["new_formula"] == "=B3*4"
    assert cells["C3"]["what"] == ["formula"]
    assert d["counts"]["values"] == 1 and d["counts"]["formulas"] == 1


def test_xlsx_sheet_and_format_changes(tmp):
    old = make_xlsx(tmp / "old.xlsx")
    new = tmp / "new.xlsx"
    from openpyxl import load_workbook
    wb = load_workbook(str(old))
    wb["Data"]["D2"].number_format = "0.00%"
    del wb["Notes"]
    wb.create_sheet("Summary")
    wb.save(str(new))
    d = ad.diff(old, new)
    kinds = {c["kind"] for c in d["changes"]}
    assert {"sheet_added", "sheet_removed", "cell"} <= kinds
    fmt = [c for c in d["changes"] if c["kind"] == "cell"][0]
    assert fmt["cell"] == "D2" and fmt["what"] == ["number_format"] and fmt["new_number_format"] == "0.00%"


def test_xlsx_targeted_edit_clean_and_stray(tmp):
    old = make_xlsx(tmp / "old.xlsx")
    clean = make_xlsx(tmp / "clean.xlsx", b2=99, c3_formula="=B2*5")
    loc = {"kind": "cells", "sheet": "Data", "range": "B2:C3"}
    r = ad.check_targeted_edit(old, clean, loc)
    assert r["ok"] is True and r["target_changed"] is True and r["unexpected"] == [], r

    stray = make_xlsx(tmp / "stray.xlsx", b2=99, extra={"A3": "Lilies"})
    r = ad.check_targeted_edit(old, stray, loc)
    assert r["ok"] is False and r["target_changed"] is True
    assert [u["where"] for u in r["unexpected"]] == ["Data!A3"]

    # formula converted to a value outside the range
    conv = make_xlsx(tmp / "conv.xlsx", extra={"C2": 30})
    r = ad.check_targeted_edit(old, conv, {"kind": "cells", "sheet": "Data", "range": "B2:B2"})
    assert not r["ok"] and r["unexpected"][0]["cell"] == "C2" and r["unexpected"][0]["new_formula"] is None
    assert r["target_changed"] is False


# ---------------------------------------------------------------- text
def test_text_diff_and_targeted_edit(tmp):
    old = tmp / "a.md"
    old.write_text("# Title\nline two\nline three\nline four\n", encoding="utf-8")
    new = tmp / "b.md"
    new.write_text("# Title\nline 2\nline 2b\nline three\nline four\n", encoding="utf-8")
    d = ad.diff(old, new)
    assert d["format"] == "text" and d["added"] == 2 and d["removed"] == 1
    assert "-line two" in d["unified"] and "+line 2b" in d["unified"]
    assert d["changes"][0]["old_start"] == 2

    r = ad.check_targeted_edit(old, new, {"kind": "lines", "start": 2, "end": 2})
    assert r["ok"] and r["target_changed"], r
    stray = tmp / "c.md"
    stray.write_text("# Title\nline 2\nline three\nline FOUR\n", encoding="utf-8")
    r = ad.check_targeted_edit(old, stray, {"kind": "lines", "start": 2, "end": 2})
    assert not r["ok"] and r["target_changed"]
    assert any(u["old_start"] == 4 for u in r["unexpected"]), r["unexpected"]

    lo = ad.locate(old, {"kind": "lines", "start": 2, "end": 3})
    assert [l["text"] for l in lo["lines"]] == ["line two", "line three"]


# ---------------------------------------------------------------- images
def test_image_diff_known_square_and_region_check(tmp):
    old = make_png(tmp / "a.png")
    new = make_png(tmp / "b.png", square=(10, 20, 19, 29))       # 10x10 = 100 pixels
    mask = tmp / "mask.png"
    d = ad.diff(old, new, mask_path=mask)
    assert d["changed_pixels"] == 100 and d["bbox"] == {"x": 10, "y": 20, "w": 10, "h": 10}
    assert d["changed_percent"] == round(100 * 100 / (100 * 80), 4)
    assert mask.is_file() and Image.open(mask).size == (100, 80)

    r = ad.check_targeted_edit(old, new, {"kind": "region", "x": 5, "y": 15, "w": 20, "h": 20})
    assert r["ok"] and r["target_changed"] and r["changed_inside"] == 100
    r = ad.check_targeted_edit(old, new, {"kind": "region", "x": 50, "y": 50, "w": 10, "h": 10})
    assert not r["ok"] and not r["target_changed"]
    assert r["unexpected"][0]["bbox"] == {"x": 10, "y": 20, "w": 10, "h": 10}

    big = make_png(tmp / "c.png", size=(120, 80))
    d = ad.diff(old, big)
    assert d["changes"][0]["kind"] == "size" and d["changed_pixels"] is None


# ---------------------------------------------------------------- robustness, binary, instructions
def test_malformed_and_binary_are_honest(tmp):
    bad = tmp / "broken.docx"
    bad.write_bytes(b"not a zip at all")
    assert "error" in ad.outline(bad)
    assert "error" in ad.diff(bad, bad)
    r = ad.check_targeted_edit(bad, bad, {"kind": "paragraph", "index": 0})
    assert r["ok"] is False and "error" in r
    assert "error" in ad.outline(tmp / "missing.xlsx")
    badx = tmp / "broken.xlsx"
    badx.write_bytes(b"PK\x03\x04garbage")
    assert "error" in ad.diff(badx, badx)

    pdf1, pdf2 = tmp / "a.pdf", tmp / "b.pdf"                    # damaged PDFs: honest errors, never a raise
    pdf1.write_bytes(b"%PDF-1.4\x00one")
    pdf2.write_bytes(b"%PDF-1.4\x00two")
    o = ad.outline(pdf1)
    assert o["format"] == "pdf" and "error" in o
    assert "error" in ad.diff(pdf1, pdf2)

    bin1, bin2 = tmp / "a.bin", tmp / "b.bin"
    bin1.write_bytes(b"\x00\x01one")
    bin2.write_bytes(b"\x00\x01two")
    o = ad.outline(bin1)
    assert o["format"] == "binary" and len(o["sha256"]) == 64
    d = ad.diff(bin1, bin2)
    assert d["format"] == "binary" and d["identical"] is False
    assert ad.diff(bin1, bin1)["identical"] is True

    docx = make_docx(tmp / "x.docx")
    assert "error" in ad.locate(docx, {"kind": "cells", "sheet": "S", "range": "A1"})
    assert "error" in ad.locate(docx, {"kind": "paragraph", "index": 999})
    assert "error" in ad.locate(docx, {"kind": "nope"})


def test_edit_instructions_are_format_specific(tmp):
    docx = make_docx(tmp / "report.docx", bold_index=1)
    t = ad.edit_instructions(docx, {"kind": "paragraph", "index": 1}, "Make it shorter")
    assert "Edit only paragraph 1 of report.docx" in t and PARAS[1] in t and "bold" in t
    assert "section properties" in t and "same name (report.docx)" in t

    xlsx = make_xlsx(tmp / "book.xlsx")
    t = ad.edit_instructions(xlsx, {"kind": "cells", "sheet": "Data", "range": "B2:C3"}, "Double the quantities")
    assert "Edit only cells B2:C3 on sheet 'Data'" in t and "=B2*2" in t
    assert "do not convert formulas to values" in t.lower() and "data_only" in t

    txt = tmp / "notes.txt"
    txt.write_text("a\nb\nc\n", encoding="utf-8")
    t = ad.edit_instructions(txt, {"kind": "lines", "start": 2, "end": 2}, "fix b")
    assert "Edit only lines 2 to 2 of notes.txt" in t and "byte-for-byte" in t

    for text in (ad.edit_instructions(docx, {"kind": "paragraph", "index": 1}, "x"),
                 ad.edit_instructions(xlsx, {"kind": "cells", "sheet": "Data", "range": "B2"}, "x")):
        assert chr(0x2014) not in text                             # no em-dashes in user-facing strings


# ---------------------------------------------------------------- API
class FakeStore:
    def __init__(self, rows):
        self.rows = {r["id"]: r for r in rows}

    def artifact(self, aid):
        return self.rows.get(aid)

    def artifacts(self, sid):
        return [r for r in self.rows.values() if r["session_id"] == sid]


def test_api_routes(tmp, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp)
    deliv = tmp / "deliverables" / "s1"
    deliv.mkdir(parents=True)
    v1 = make_xlsx(deliv / "v1-book.xlsx")
    v2 = make_xlsx(deliv / "v2-book.xlsx", b2=11, extra={"A3": "Lilies"})
    outside = make_xlsx(tmp.parent / f"{tmp.name}-outside.xlsx")
    rows = [{"id": "a1", "session_id": "s1", "name": "book.xlsx", "version": 1, "path": str(v1)},
            {"id": "a2", "session_id": "s1", "name": "book.xlsx", "version": 2, "path": str(v2)},
            {"id": "evil", "session_id": "s1", "name": "x.xlsx", "version": 1, "path": str(outside)},
            {"id": "other", "session_id": "s2", "name": "book.xlsx", "version": 1, "path": str(v1)}]
    app = FastAPI()
    app.include_router(artifact_diff_api.make_router(FakeStore(rows)))
    c = TestClient(app)

    o = c.get("/api/artifacts/a1/outline").json()
    assert o["format"] == "xlsx" and o["artifact"]["version"] == 1
    d = c.get("/api/artifacts/a2/diff").json()                        # default: previous version
    assert d["old"]["id"] == "a1" and {x["cell"] for x in d["changes"]} == {"B2", "A3"}
    assert c.get("/api/artifacts/a1/diff").status_code == 404        # no earlier version
    assert c.get("/api/artifacts/evil/outline").status_code == 404   # outside DATA/deliverables
    assert c.get("/api/artifacts/nope/outline").status_code == 404
    assert c.get("/api/artifacts/a2/diff?against=other").status_code == 400

    r = c.post("/api/artifacts/a2/check-edit", json={"locator": {"kind": "cells", "sheet": "Data", "range": "B2"}})
    j = r.json()
    assert r.status_code == 200 and j["ok"] is False and j["target_changed"] is True
    assert [u["where"] for u in j["unexpected"]] == ["Data!A3"]
    assert c.post("/api/artifacts/a2/check-edit", json={}).status_code == 400
    bad = c.post("/api/artifacts/a2/check-edit", json={"locator": {"kind": "lines", "start": 1}})
    assert bad.status_code == 422 and "error" in bad.json()

    ins = c.post("/api/artifacts/a1/edit-instructions",
                 json={"locator": {"kind": "cells", "sheet": "Data", "range": "B2"}, "request": "set to 3"}).json()
    assert "Edit only cells B2" in ins["instructions"]
    lo = c.post("/api/artifacts/a1/locate", json={"locator": {"kind": "cells", "sheet": "Data", "range": "C2"}}).json()
    assert lo["cells"][0]["formula"] == "=B2*3"


def test_docx_comment_move_is_reported(tmp):
    if not hasattr(Document(), "add_comment"):
        pytest.skip("python-docx without comment support")
    a = make_docx(tmp / "a.docx", comment_on=2)
    b = make_docx(tmp / "b.docx", comment_on=4)
    d = ad.diff(a, b)
    moved = [c for c in d["changes"] if c["kind"] == "comment_moved"]
    assert moved and moved[0]["old_paragraph_index"] == 2 and moved[0]["new_paragraph_index"] == 4
    r = ad.check_targeted_edit(a, b, {"kind": "paragraph", "index": 2})
    assert r["ok"] is False and r["unexpected"][0]["kind"] == "comment_added"
    c = make_docx(tmp / "c.docx", comment_on=0)
    r = ad.check_targeted_edit(c, make_docx(tmp / "d.docx", comment_on=1), {"kind": "paragraph", "index": 3})
    assert r["ok"] is False and {u["kind"] for u in r["unexpected"]} == {"comment_added", "comment_removed"}


# ---------------------------------------------------------------- pptx
SLIDES = [{"title": "Introduction to the plan", "body": "Why we are here today", "notes": "Welcome everyone"},
          {"title": "Market", "body": "Demand grew in KSA and UAE", "notes": "Mention Q3"},
          {"title": "Costs", "body": "Logistics costs were flat", "notes": "Keep it short",
           "table": [["Item", "Cost"], ["Vans", "100"]]},
          {"title": "Outlook", "body": "Positive for next year", "notes": ""}]


def make_pptx(path, slides=SLIDES):
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    for s in slides:
        sl = prs.slides.add_slide(prs.slide_layouts[1])            # Title and Content
        sl.shapes.title.text = s["title"]
        sl.placeholders[1].text = s["body"]
        sl.notes_slide.notes_text_frame.text = s.get("notes", "")
        if s.get("table"):
            rows = s["table"]
            tb = sl.shapes.add_table(len(rows), len(rows[0]), Inches(1), Inches(4), Inches(4), Inches(1)).table
            for r, row in enumerate(rows):
                for c, v in enumerate(row):
                    tb.cell(r, c).text = v
    prs.save(str(path))
    return path


def edited(**changes):
    """Copy of SLIDES with {"s<index>": {field: value}} applied."""
    out = [dict(s) for s in SLIDES]
    for i, fields in changes.items():
        out[int(i[1:])].update(fields)
    return out


def test_pptx_outline(tmp):
    o = ad.outline(make_pptx(tmp / "deck.pptx"))
    assert o["format"] == "pptx" and "error" not in o, o
    assert o["slide_count"] == 4 and [s["index"] for s in o["slides"]] == [0, 1, 2, 3]
    s2 = o["slides"][2]
    assert s2["title"] == "Costs" and s2["layout"] == "Title and Content" and s2["notes"] == "Keep it short"
    assert s2["pictures"] == 0
    kinds = {sh["kind"] for sh in s2["shapes"]}
    assert "table" in kinds and "placeholder" in kinds
    table = [sh for sh in s2["shapes"] if sh["kind"] == "table"][0]
    assert table["cells"] == [["Item", "Cost"], ["Vans", "100"]]
    body = [sh for sh in s2["shapes"] if sh["text"] == "Logistics costs were flat"][0]
    assert body["name"] and isinstance(body["id"], int) and not body["is_title"]
    assert ad.kind_of(tmp / "deck.pptx") == "pptx" and ad.kind_of(tmp / "x.pdf") == "pdf"


def test_pptx_diff_title_notes_move_and_table(tmp):
    old = make_pptx(tmp / "old.pptx")
    s = edited(s0={"title": "Introduction to our plan"},
               s2={"notes": "Say the number", "table": [["Item", "Cost"], ["Vans", "120"]]})
    new = make_pptx(tmp / "new.pptx", [s[3], s[0], s[1], s[2]])     # Outlook moved to the front
    d = ad.diff(old, new)
    assert d["format"] == "pptx" and "error" not in d, d
    by = {}
    for c in d["changes"]:
        by.setdefault(c["kind"], []).append(c)
    assert [(c["old_index"], c["new_index"]) for c in by["slide_moved"]] == [(3, 0)]
    t = by["title_changed"][0]
    assert (t["old_index"], t["new_index"]) == (0, 1)
    assert t["old_title"] == "Introduction to the plan" and t["new_title"] == "Introduction to our plan"
    nc = by["notes_changed"][0]
    assert nc["old_index"] == 2 and nc["old_notes"] == "Keep it short" and nc["new_notes"] == "Say the number"
    cell = by["table_cell_changed"][0]
    assert (cell["row"], cell["col"], cell["old_text"], cell["new_text"]) == (1, 1, "100", "120")
    assert "slide_added" not in by and "slide_removed" not in by and "shape_text_changed" not in by
    assert d["unchanged_count"] == 1                                 # Market is untouched
    assert "slide moved" in d["summary"] and "speaker notes changed" in d["summary"]
    assert ad.diff(old, make_pptx(tmp / "same.pptx"))["changes"] == []

    body = ad.diff(old, make_pptx(tmp / "body.pptx", edited(s1={"body": "Demand grew in KSA only"})))
    st = [c for c in body["changes"] if c["kind"] == "shape_text_changed"]
    assert len(st) == 1 and st[0]["old_text"] == "Demand grew in KSA and UAE" and st[0]["shape"]

    fewer = ad.diff(old, make_pptx(tmp / "fewer.pptx", SLIDES[:2] + SLIDES[3:]))
    assert [(c["kind"], c["old_index"]) for c in fewer["changes"]] == [("slide_removed", 2)]


def test_pptx_targeted_edit_clean_and_stray(tmp):
    old = make_pptx(tmp / "old.pptx")
    loc = {"kind": "slide", "index": 1}
    clean = make_pptx(tmp / "clean.pptx", edited(s1={"title": "Markets", "body": "Demand doubled"}))
    r = ad.check_targeted_edit(old, clean, loc)
    assert r["ok"] is True and r["target_changed"] is True and r["unexpected"] == [], r

    r = ad.check_targeted_edit(old, make_pptx(tmp / "same.pptx"), loc)
    assert r["ok"] is True and r["target_changed"] is False

    stray = make_pptx(tmp / "stray.pptx", edited(s1={"body": "Demand doubled"}, s3={"notes": "new note"}))
    r = ad.check_targeted_edit(old, stray, loc)
    assert r["ok"] is False and r["target_changed"] is True
    assert [(u["kind"], u["old_index"]) for u in r["unexpected"]] == [("notes_changed", 3)], r["unexpected"]

    s = edited(s1={"body": "Demand doubled"})
    moved = make_pptx(tmp / "moved.pptx", [s[0], s[1], s[3], s[2]])
    r = ad.check_targeted_edit(old, moved, loc)
    assert r["ok"] is False and any(u["kind"] == "slide_moved" for u in r["unexpected"])

    added = make_pptx(tmp / "added.pptx", s + [{"title": "Extra", "body": "More", "notes": ""}])
    r = ad.check_targeted_edit(old, added, loc)
    assert r["ok"] is False and [u["kind"] for u in r["unexpected"]] == ["slide_added"]

    lo = ad.locate(old, loc)
    assert lo["slide"]["title"] == "Market" and lo["slide"]["notes"] == "Mention Q3"
    assert "error" in ad.locate(old, {"kind": "slide", "index": 9})
    assert "error" in ad.locate(old, {"kind": "paragraph", "index": 0})
    t = ad.edit_instructions(old, loc, "Add Kuwait")
    assert "Edit only slide 2 (index 1) of old.pptx" in t and "Demand grew in KSA and UAE" in t
    assert "Mention Q3" in t and "masters" in t and "same name (old.pptx)" in t
    assert chr(0x2014) not in t


def test_pptx_malformed(tmp):
    bad = tmp / "broken.pptx"
    bad.write_bytes(b"PK\x03\x04garbage")
    o = ad.outline(bad)
    assert o["format"] == "pptx" and "error" in o
    assert "error" in ad.diff(bad, bad)
    r = ad.check_targeted_edit(bad, bad, {"kind": "slide", "index": 0})
    assert r["ok"] is False and "error" in r
    assert "error" in ad.locate(bad, {"kind": "slide", "index": 0})
    assert "could not be read" in ad.edit_instructions(bad, {"kind": "slide", "index": 0}, "x")


# ---------------------------------------------------------------- pdf
def make_pdf(path, pages):
    import fitz
    doc = fitz.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), text, fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


PDF_PAGES = ["Quarterly report\nPrepared for the board", "Revenue grew\nCosts were flat\nOutlook positive",
             "Appendix"]


def test_pdf_outline_and_text_change(tmp):
    old = make_pdf(tmp / "old.pdf", PDF_PAGES)
    o = ad.outline(old)
    assert o["format"] == "pdf" and "error" not in o, o
    assert o["page_count"] == 3 and o["truncated"] is False
    p1 = o["pages"][1]
    assert p1["index"] == 1 and "Costs were flat" in p1["text"] and p1["truncated"] is False
    assert (p1["width"], p1["height"]) == (595, 842)

    new = make_pdf(tmp / "new.pdf", [PDF_PAGES[0], "Revenue grew\nCosts fell 4 percent\nOutlook positive",
                                     PDF_PAGES[2]])
    d = ad.diff(old, new)
    assert d["format"] == "pdf" and "error" not in d, d
    assert [c["kind"] for c in d["changes"]] == ["page_text_changed"]
    ch = d["changes"][0]
    assert ch["old_index"] == 1 and ch["new_index"] == 1
    assert ch["blocks"] == [{"kind": "replace", "old_lines": [2, 2], "new_lines": [2, 2],
                             "old_text": "Costs were flat", "new_text": "Costs fell 4 percent"}]
    assert d["unchanged_count"] == 2
    assert "layout" in d["not_compared"] and "images" in d["not_compared"] and "not compared" in d["summary"]

    longer = ad.diff(old, make_pdf(tmp / "longer.pdf", PDF_PAGES + ["Glossary"]))
    assert [c["kind"] for c in longer["changes"]] == ["page_count", "page_added"]
    assert longer["changes"][0] == {"kind": "page_count", "old": 3, "new": 4, "where": "document"}
    assert ad.diff(old, make_pdf(tmp / "same.pdf", PDF_PAGES))["changes"] == []


def test_pdf_targeted_edit_is_refused_honestly(tmp):
    old = make_pdf(tmp / "old.pdf", PDF_PAGES)
    new = make_pdf(tmp / "new.pdf", PDF_PAGES[:2] + ["Appendix B"])
    r = ad.check_targeted_edit(old, new, {"kind": "page", "index": 2})
    assert r["ok"] is False and r["target_changed"] is False and r["unexpected"] == []
    assert r["format"] == "pdf" and "not checked for PDF" in r["error"]
    assert "error" in ad.locate(old, {"kind": "slide", "index": 0})
    for text in (r["error"], ad.diff(old, new)["summary"]):
        assert chr(0x2014) not in text
