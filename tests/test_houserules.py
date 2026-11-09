"""House rules: Tarek's standing rules checked on every saved file and given to every agent (09-Nov-2026)."""
import docx
import openpyxl

from test_studio import H, c, calls_for, create, wait  # noqa: F401
from studio import houserules as HR

EM = "—"
WRONG = "فلورد"
RIGHT = "فلاورد"


def status(rows, word):
    return next(r for r in rows if word in r[0])


def test_word_file_with_an_em_dash_and_the_wrong_arabic_spelling(tmp_path):
    p = tmp_path / "note.docx"
    d = docx.Document()
    d.add_paragraph("Plan " + EM + " draft")
    d.add_paragraph("خطة " + WRONG + " للربع الجاي")
    d.save(p)
    rows = HR.checks(p)
    assert status(rows, "em-dashes")[1] == "failed" and "paragraph 1" in status(rows, "em-dashes")[2]
    assert status(rows, "Arabic brand spelling")[1] == "failed"


def test_clean_text_passes_and_en_dashes_are_fine(tmp_path):
    p = tmp_path / "ok.md"
    p.write_text("Plan – draft\n" + RIGHT + " حلوة\n", encoding="utf-8")
    rows = HR.checks(p)
    assert status(rows, "em-dashes")[1] == "passed" and status(rows, "Arabic brand spelling")[1] == "passed"


def test_legacy_grades_are_flagged_not_failed_and_titles_follow_the_standards(tmp_path):
    p = tmp_path / "roles.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Job Title", "Grade"])
    ws.append(["Sr. Software Engineer (Backend)", "GS/B"])
    ws.append(["Senior Analyst", "SU"])
    ws.append(["Scrum Master/Agile Coach", "M2"])
    ws.append(["Sr. Data Analyst", "P3"])
    wb.save(p)
    rows = HR.checks(p)
    g = status(rows, "new grade codes")
    assert g[1] == "partial" and "GS/B" in g[2] and "SU" in g[2] and "Tarek decides" in g[2]
    t = status(rows, "title standards")
    assert t[1] == "partial" and "specialism" in t[2] and "slash" in t[2] and "spelled out" in t[2]
    assert "Sr. Data Analyst" not in t[2]


def test_a_saved_agent_file_gets_house_rule_reviews_and_a_correction_field():
    sid = create(request="[fixture:artifact] write it", mode="direct", coordinator="claude")
    wait(sid)
    files = c.get(f"/api/sessions/{sid}/reviews", headers=H).json()["files"]
    crits = [r["criterion"] for f in files for r in f["reviews"]]
    assert any(x.startswith(HR.PREFIX) for x in crits)
    assert all("house_fix" in f and "owner" in f for f in files)


def test_work_briefs_carry_the_house_rules():
    sid = create(request="Draft the quarterly note", mode="direct", coordinator="claude")
    wait(sid)
    assert "House rules for anything you write" in calls_for(sid)[0][2]["objective"]
