"""Improve request (12-Nov-2026): Codex rewrites (Tarek's choice), Claude Haiku when Codex is busy or fails; shown
before use; the original words always kept. Run: python -m pytest -q test_improve.py"""
import os
import sys
import tempfile
import threading
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_improve_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import improve, server  # noqa: E402

H = {"X-Studio-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "web"


class Fake:
    """Answers per agent: {'codex': (transport, text), 'claude': (...)}; remembers the specs."""
    def __init__(self, **by_agent):
        self.by, self.specs = by_agent, []

    def start(self, spec, on_event):
        self.specs.append(spec)
        transport, text = self.by.get(spec.agent, ("failed", ""))
        env = {"transport": transport, "result_text": text}
        return type("H", (), {"wait": lambda _s: env})()


def test_codex_rewrites_at_low_effort_without_history_and_keeps_the_request():
    fake = Fake(codex=("ok", "**الهدف**\n- ملخص \u2014 صفحة واحدة\n```peer-result\n{}\n```"))
    out, by = improve.rewrite(fake, r"عايز ملخص للسياسة في D:\Policies\Travel.docx")
    assert (out, by) == ("**الهدف**\n- ملخص - صفحة واحدة", "codex")          # no contract block, no em dash
    s = fake.specs[0]
    assert s.agent == "codex" and s.effort == "low" and s.no_native_history
    assert r"D:\Policies\Travel.docx" in s.brief["objective"] and "NEVER invent" in s.brief["objective"]


def test_claude_steps_in_when_codex_fails_or_stays_busy(monkeypatch):
    fake = Fake(codex=("failed", ""), claude=("ok", "**Goal**\n- clear"))
    assert improve.rewrite(fake, "a long enough request here") == ("**Goal**\n- clear", "claude")
    assert [s.agent for s in fake.specs] == ["codex", "claude"] and fake.specs[1].model == "haiku"
    busy = threading.Semaphore(1)
    busy.acquire()                                      # Codex is working in a conversation
    monkeypatch.setattr(improve, "CODEX_WAIT_S", 0.05)
    fake2 = Fake(codex=("ok", "should not be used"), claude=("ok", "**Goal**\n- by claude"))
    assert improve.rewrite(fake2, "a long enough request here", codex_lock=busy)[1] == "claude"
    assert [s.agent for s in fake2.specs] == ["claude"]  # Codex was never started in parallel


def test_the_route_refuses_bad_input_and_says_who_improved(monkeypatch):
    c = TestClient(server.app)
    assert c.post("/api/improve", json={"text": "hi"}, headers=H).status_code == 400
    monkeypatch.setattr(server, "adapter", Fake())
    assert c.post("/api/improve", json={"text": "a long enough request here"}, headers=H).status_code == 502
    monkeypatch.setattr(server, "adapter", Fake(codex=("ok", "**Goal**\n- a clear goal")))
    assert c.post("/api/improve", json={"text": "a long enough request here"}, headers=H).json() == {"text": "**Goal**\n- a clear goal", "by": "codex"}


def test_the_page_offers_it_shows_it_first_and_sends_the_original_words():
    for f, words in (("v3.js", "كلامي بالحرف:"), ("v3en.js", "My exact words:")):
        js = (WEB / f).read_text(encoding="utf-8")
        assert 'id="btnImprove" data-act="improve"' in js and "case 'improve-use': return useImproved();" in js
        assert "post('/api/improve', { text })" in js and "e.target.value.trim().length > 280" in js
        assert words in js and "r.by === 'claude'" in js
        # 12-Nov (Tarek: "موجود فقط فى بداية كل محادثة جديدة"): also in the reply box of an open conversation
        composer = js[js.index("function renderComposer()"):js.index("function cmoreHtml(")]
        assert 'class="ibtn imp" id="btnImprove" data-act="improve"' in composer
