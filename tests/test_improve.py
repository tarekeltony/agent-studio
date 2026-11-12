"""Improve request (12-Nov-2026): optional, shown before use, the original words always kept.
Run: python -m pytest -q test_improve.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_improve_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import improve, server  # noqa: E402

H = {"X-Studio-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "web"


class Fake:
    def __init__(self, reply, transport="ok"):
        self.reply, self.transport, self.spec = reply, transport, None

    def start(self, spec, on_event):
        self.spec = spec
        env = {"transport": self.transport, "result_text": self.reply}
        return type("H", (), {"wait": lambda _s: env})()


def test_the_fastest_model_rewrites_without_tools_or_history_and_keeps_the_request():
    fake = Fake("**الهدف**\n- ملخص \u2014 صفحة واحدة\n```peer-result\n{}\n```")
    out = improve.rewrite(fake, r"عايز ملخص للسياسة في D:\Policies\Travel.docx")
    assert out == "**الهدف**\n- ملخص - صفحة واحدة"                       # no contract block, no em dash
    s = fake.spec
    assert s.model == "haiku" and s.agent == "claude" and s.no_native_history
    assert r"D:\Policies\Travel.docx" in s.brief["objective"] and "NEVER invent" in s.brief["objective"]


def test_bad_input_and_failed_calls_are_refused_clearly(monkeypatch):
    c = TestClient(server.app)
    assert c.post("/api/improve", json={"text": "hi"}, headers=H).status_code == 400
    monkeypatch.setattr(server, "adapter", Fake("", transport="failed"))
    assert c.post("/api/improve", json={"text": "a long enough request here"}, headers=H).status_code == 502
    monkeypatch.setattr(server, "adapter", Fake("**Goal**\n- a clear goal"))
    assert c.post("/api/improve", json={"text": "a long enough request here"}, headers=H).json() == {"text": "**Goal**\n- a clear goal"}


def test_the_page_offers_it_shows_it_first_and_sends_the_original_words():
    for f, words in (("v3.js", "كلامي بالحرف:"), ("v3en.js", "My exact words:")):
        js = (WEB / f).read_text(encoding="utf-8")
        assert 'id="btnImprove" data-act="improve"' in js and "case 'improve-use': return useImproved();" in js
        assert "post('/api/improve', { text })" in js and "e.target.value.trim().length > 280" in js
        assert words in js
