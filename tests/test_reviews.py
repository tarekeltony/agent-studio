"""Evidence-based, version-bound reviews (09-Nov-2026): what was checked, by whom, against which exact version; a change
makes the old review stale and a recheck reviews the new content; agreement without evidence is not proof."""
import time

import openpyxl

from test_studio import H, c, create, events, server, wait  # noqa: F401
from studio import reviews


def idle(sid, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if not s["live"]["busy"] and not s["live"]["queued_messages"] and s["status"] not in ("running", "created"):
            return s
        time.sleep(0.1)
    raise AssertionError("still busy")


def final_file(sid):
    return next(f for f in c.get(f"/api/sessions/{sid}/reviews", headers=H).json()["files"] if f["name"] == "final_result.md")


def test_a_verified_final_has_per_criterion_reviews_bound_to_its_version():
    sid = create(request="Assess the plan", mode="review")
    s = wait(sid)
    assert s["status"] == "verified"
    f = final_file(sid)
    agent_rows = [r for r in f["reviews"] if not r["reviewer"].startswith("check:")]
    assert agent_rows and all(r["sha256"] == f["sha256"] for r in agent_rows)
    assert {r["status"] for r in agent_rows} == {"passed"} and all(r["evidence"] for r in agent_rows)
    assert any(r["reviewer"].startswith("check:") for r in f["reviews"])    # automated file check too


def test_editing_a_reviewed_deliverable_makes_its_review_stale_and_recheck_reviews_the_new_version():
    sid = create(request="Assess the plan", mode="review")
    wait(sid)
    v1 = final_file(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "Shorten it to three lines.", "target": "all",
                                                      "kind": "correction"}, headers=H)
    assert r.status_code == 200
    s = idle(sid)
    v2 = final_file(sid)
    assert v2["version"] > v1["version"] and v2["sha256"] != v1["sha256"]
    assert not [r for r in v2["reviews"] if not r["reviewer"].startswith("check:")], "the new version has no agent review"
    assert any(not r["reviewer"].startswith("check:") for r in v2["stale"]), "the old review is kept, marked stale"
    assert s["status"] != "verified"          # revised after verification: not shown as verified
    assert c.post(f"/api/sessions/{sid}/control", json={"action": "recheck"}, headers=H).status_code == 200
    s = idle(sid)
    v2b = final_file(sid)
    assert v2b["sha256"] == v2["sha256"]
    assert [r for r in v2b["reviews"] if not r["reviewer"].startswith("check:")], "the recheck reviewed this exact content"
    assert s["status"] == "verified"


def test_agreement_without_evidence_is_not_proof(tmp_path):
    sid = create(request="Write it", mode="direct", coordinator="claude")
    wait(sid)
    art = {"id": "x1", "name": "memo.md", "version": 1, "sha256": "abc"}
    reviews.record_verifier(server.store, sid, art, "codex", "t-1",
                            [{"criterion": "has a title", "met": True, "evidence": "yes"},
                             {"criterion": "totals add up", "met": True, "evidence": "row 4: 120 + 80 = 200 matches total"},
                             {"criterion": "tone", "met": None, "evidence": "cannot judge"},
                             {"criterion": "dates", "met": False, "evidence": "date in line 2 is wrong"}], "PASS")
    st = {r["criterion"]: r["status"] for r in reviews.rows(server.store, sid) if r["task_id"] == "t-1"}
    assert st == {"has a title": "partial", "totals add up": "passed", "tone": "not_checked", "dates": "failed"}


def test_automated_checks_by_file_type(tmp_path):
    wb = openpyxl.Workbook()
    wb.active["A1"] = 5
    wb.active["A2"] = "#DIV/0!"
    x = tmp_path / "t.xlsx"
    wb.save(x)
    got = {crit: status for crit, status, _ in reviews.auto_checks(x)}
    assert got["the file opens as an Excel workbook"] == "passed" and got["no formula errors in saved values"] == "failed"
    bad = tmp_path / "broken.docx"
    bad.write_bytes(b"not a zip")
    assert any(s == "failed" for _, s, _ in reviews.auto_checks(bad))
    md = tmp_path / "n.md"
    md.write_text("See https://example.org/report for the figure.", encoding="utf-8")
    got = {crit: status for crit, status, _ in reviews.auto_checks(md)}
    assert got["each cited source supports its claim"] == "not_checked"      # honest: links are not opened
