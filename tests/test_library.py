"""The library, general references, the SAP extract in use and "save as reference" (11-Nov-2026, Tarek: "نفذ - واضف
ليهم تاريخ اخر نسخة SAP معتمدين عليها فى المعلومات").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_library.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_lib_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import references, server  # noqa: E402

H = {"X-Studio-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "web"


def test_the_sap_extract_in_use_is_the_newest_by_the_date_in_its_name(tmp_path, monkeypatch):
    for n in ("master sheet 25-10-2026.xlsx", "master sheet 11-11-2026.xlsx", "master sheet 09-8-2026.xlsx",
              "Master Sheet 12042026.xlsx", "master sheet 31-02-2026.xlsx", "notes.xlsx"):
        (tmp_path / n).write_bytes(b"")
    monkeypatch.setattr(server, "SAP_DIR", tmp_path)
    b = server.sap_baseline()
    assert (b["date"], b["file"]) == ("11-Nov-2026", "master sheet 11-11-2026.xlsx")
    monkeypatch.setattr(server, "SAP_DIR", tmp_path / "missing")
    assert server.sap_baseline() is None and server._sap_reference() is None


def test_general_references_and_the_sap_date_reach_every_conversation(tmp_path, monkeypatch):
    (tmp_path / "master sheet 11-11-2026.xlsx").write_bytes(b"")
    monkeypatch.setattr(server, "SAP_DIR", tmp_path)
    c = TestClient(server.app)
    assert c.post("/api/projects/*/references", json={"title": "Company fact A", "kind": "guideline"}, headers=H).status_code == 200
    assert c.post("/api/projects/Ops/references", json={"title": "Ops rule", "kind": "decision"}, headers=H).status_code == 200
    names = lambda p: [r["name"] for r in references.for_project(p)]  # noqa: E731
    assert names("")[0].startswith("SAP master sheet of 11-Nov-2026") and "Company fact A" in names("")
    assert "Ops rule" not in names("") and {"Company fact A", "Ops rule"} <= set(names("Ops"))
    lib = c.get("/api/library", headers=H).json()
    assert lib["sap"]["date"] == "11-Nov-2026" and "House rules" in lib["house_rules"]
    assert {r["project"] for r in lib["references"]} >= {"*", "Ops"}


def test_saving_a_final_answer_as_a_reference_is_tareks_own_act():
    c = TestClient(server.app)
    made = server.store.create_session("q", "direct", "claude", "keep", False, {})
    sid = made if isinstance(made, str) else made["id"]
    secret = server.store.create_session("s", "direct", "claude", "keep", True, {})
    secret = secret if isinstance(secret, str) else secret["id"]
    assert c.post(f"/api/sessions/{secret}/reference", json={"title": "Z", "scope": "*"}, headers=H).status_code == 409
    r = c.post(f"/api/sessions/{sid}/reference", json={"title": "Decision X", "scope": "*", "content": "text"}, headers=H)
    assert r.status_code == 200 and r.json()["project"] == "*" and r.json()["source"].startswith("saved by Tarek")
    assert c.post(f"/api/sessions/{sid}/reference", json={"title": "Y", "scope": "Other project"}, headers=H).status_code == 400
    assert c.post(f"/api/sessions/{sid}/reference", json={"title": "Y"}).status_code in (401, 403)     # no token: refused


def test_the_page_has_the_library_and_tidy_dialog_fields():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "async function openLibrary()" in js and "data-act=\"ref-final\"" in js
        assert '<label class="fld">' in js[js.index("function branchDialog"):js.index("async function startBranch")]
    assert 'id="goLib"' in (WEB / "v3.html").read_text(encoding="utf-8")
    assert ".modal .mb label:not(.chk) { display: flex; flex-direction: column;" in (WEB / "v3.css").read_text(encoding="utf-8")
