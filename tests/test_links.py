"""Links and file paths in replies open on click (12-Nov-2026, Tarek: "اضف خاصية تحويل الروابط الي روابط قابلة للضغط
عليها"). The open route only accepts files inside the allowed folders and only opens document types; nothing really
opens here (os.startfile and Explorer are replaced). Run: python -m pytest -q test_links.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_links_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import config, server  # noqa: E402

H = {"X-Studio-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "web"


def client(monkeypatch):
    calls = []
    monkeypatch.setattr(server.os, "startfile", lambda p: calls.append(("open", p)), raising=False)
    monkeypatch.setattr(server.subprocess, "Popen", lambda args, **k: calls.append(("reveal", args[-1])))
    return TestClient(server.app), calls


def test_a_report_in_an_agent_folder_opens_and_a_script_is_only_shown(monkeypatch):
    c, calls = client(monkeypatch)
    ws = config.DATA / "native" / "s1" / "claude"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "map_v5.html").write_text("<p>x</p>", encoding="utf-8")
    (ws / "run.ps1").write_text("echo", encoding="utf-8")
    assert c.post("/api/open-path", json={"path": str(ws / "map_v5.html")}, headers=H).json() == {"opened": "map_v5.html"}
    assert c.post("/api/open-path", json={"path": str(ws / "run.ps1")}, headers=H).json() == {"revealed": "run.ps1"}
    assert c.post("/api/open-path", json={"path": str(ws / "map_v5.html"), "reveal": True}, headers=H).json() == {"revealed": "map_v5.html"}
    assert [k for k, _ in calls] == ["open", "reveal", "reveal"]


def test_outside_missing_and_relative_paths_are_refused(monkeypatch):
    c, calls = client(monkeypatch)
    outside = Path(tempfile.mkdtemp(prefix="as_out_")) / "x.html"
    outside.write_text("x", encoding="utf-8")
    assert c.post("/api/open-path", json={"path": str(outside)}, headers=H).status_code == 403
    assert c.post("/api/open-path", json={"path": str(config.DATA / "native" / "nope.html")}, headers=H).status_code == 404
    assert c.post("/api/open-path", json={"path": r"..\x.html"}, headers=H).status_code == 400
    assert c.post("/api/open-path", json={"path": str(config.DATA / "native" / ".." / "settings.json")}, headers=H).status_code in (403, 404)
    assert not calls


def test_the_page_turns_paths_and_addresses_into_links():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "function linkify(div)" in js and "linkify(div);" in js and "data-agentpath" in js
        assert "post('/api/open-path', { path })" in js and 'data-art-open="${esc(id)}"' in js
        assert "marked.parse(protectPaths(src))" in js   # a plain-text path keeps every backslash (\_ is not eaten)


def test_the_side_character_line_is_not_shown_copied_or_spoken():
    # 12-Nov (Tarek: "انت ملاحظ حاجة ؟"): each reply ended with "تحديث مفيد: ..." repeating its own conclusion
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert r"const COMPANION_LINE = /^[ \t]*\**تحديث مفيد\**[ \t]*:.*$/gmu;" in js
        assert r".replace(COMPANION_LINE, '').replace(/\n{3,}/g, '\n\n').trim(); }" in js     # shown and copied
        assert "return String(t || '').replace(COMPANION_LINE, ' ')" in js                     # never read aloud
        assert r"const match = chunk.match(/^\s*تحديث مفيد\s*:\s*(.+)$/u);" in js          # the companion still reads it live
