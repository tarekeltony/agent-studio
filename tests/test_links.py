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


def test_file_addresses_and_forward_slash_paths_are_links_too():
    # 12-Nov (Tarek: "الروابط لسه بتظهر (نص) برضه مش رابط قابل للضغط"): file:///C:/... and C:/... forms
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "const FILE_URL = /^file:" in js and "function toPath(t)" in js and "path = toPath(path);" in js
        assert "const full = toPath(href);" in js                          # markdown links to file:/// too


def test_a_markdown_link_to_a_full_path_is_not_broken_by_path_protection():
    """12-Nov (Tarek, screenshot: "حل مشكلة الروابط التي لا تعمل"): Codex wrote [PowerPoint](<C:/.../Deck.pptx>); the path
    inside the link target got wrapped in backticks, so the click said the file is not in the conversation."""
    import json as _json
    import shutil
    import subprocess
    if not shutil.which("node"):
        import pytest
        pytest.skip("node not installed")
    js = (WEB / "v3.js").read_text(encoding="utf-8")
    start = js.index("const PATH_IN =")
    end = js.index("function fileLink(")
    target = "C:/Users/T/AppData/Local/AgentStudio/data/native/s1/codex/Operations_Deck_EN.pptx"
    src = (f"[تحميل PowerPoint](<{target}>) | [PDF]({target[:-4]}pdf) and plain C:/Users/T/notes/a_b.md "
           f"and <{target}>")
    prog = js[start:end] + f"\nconsole.log(JSON.stringify([protectPaths({_json.dumps(src)}), toPath('`' + {_json.dumps(target)} + '`')]));"
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    protected, path = _json.loads(out)
    from urllib.parse import quote
    win = target.replace("/", "\\")
    # link targets travel as #agentpath=<encoded> (the sanitizer drops a "C:" href); none is wrapped in backticks
    assert f"](#agentpath={quote(win, safe='')})" in protected
    assert f"](#agentpath={quote(win[:-4] + 'pdf', safe='')})" in protected
    assert f"[Operations_Deck_EN.pptx](#agentpath=" in protected and "`" + target not in protected
    assert "`C:/Users/T/notes/a_b.md`" in protected          # a plain-text path is still protected
    assert path == target.replace("/", "\\")                    # a stray backtick never reaches the file name
