"""Agents show their 3D character pictures instead of letters (11-Nov-2026, Tarek: "اشكال حقيقية رائعة avatar" -> "نفذ").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_avatars3d.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_av3d_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import server  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
AGENTS = ("claude", "codex", "agy", "hermes", "kimi", "deepseek")


def test_each_agent_picture_exists_and_is_served():
    c = TestClient(server.app)
    for a in AGENTS:
        r = c.get(f"/static/av-{a}.png")
        assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n", a


def test_the_page_uses_the_pictures_and_keeps_the_letter_for_tarek():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "const AV_PIC = new Set(['claude', 'codex', 'agy', 'hermes', 'kimi', 'deepseek']);" in js
        assert '<img src="/static/myth-portrait-${esc(a)}.png"' in js   # 11-Nov: Codex's portraits replaced the first set
        assert "${INI[a] || '?'}" in js
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert ".av.img { background: var(--surface-2); border-radius: 50%;" in css and "prefers-reduced-motion" in css
