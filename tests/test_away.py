"""The "while you were away" card (11-Nov-2026, Tarek: "ضيف 2 و 3").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_away.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_away_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import server  # noqa: E402
sys.stdout.reconfigure(encoding='utf-8')

H = {"X-Studio-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "web"


def test_how_far_he_read_is_kept_with_the_conversation_and_never_reorders_it():
    c = TestClient(server.app)
    sid = server.store.create_session("t", "direct", "claude", "persist", False, {})
    sid = sid if isinstance(sid, str) else sid["id"]
    before = server.store.session(sid)["updated"]
    assert c.post(f"/api/sessions/{sid}/seen", json={"seq": 12}, headers=H).json()["seq"] == 12
    assert c.post(f"/api/sessions/{sid}/seen", json={"seq": 5}, headers=H).json()["seq"] == 12      # never goes back
    s = server.store.session(sid)
    assert s["settings"]["seen"]["seq"] == 12 and s["updated"] == before
    assert c.post(f"/api/sessions/{sid}/seen", json={"seq": "x"}, headers=H).status_code == 400
    assert c.post("/api/sessions/none/seen", json={"seq": 1}, headers=H).status_code == 404


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_card_counts_only_what_is_new_and_only_after_a_real_absence():
    src = (WEB / "v3.js").read_text(encoding="utf-8")
    a, b = src.index("const AWAY_MIN_S"), src.index("function gist(")
    evs = [{"seq": 1, "type": "agent.message", "sender": "claude", "body": {"text": "old"}},
           {"seq": 5, "type": "agent.message", "sender": "codex", "body": {"text": "new one"}},
           {"seq": 6, "type": "agent.message", "sender": "codex", "body": {"text": "new two"}},
           {"seq": 7, "type": "artifact.created", "meta": {"name": "map.html"}},
           {"seq": 8, "type": "artifact.created", "meta": {"name": "map.html"}},
           {"seq": 9, "type": "task.failed", "meta": {}},
           {"seq": 10, "type": "task.blocked", "meta": {"needs": "you"}}]
    probe = ("const stripContract = (t) => t, pendingProposals = () => [];\n" + src[a:b] + f"""
const evs = {json.dumps(evs)}, now = Date.now() / 1000;
const r = awayCompute({{ seq: 4, at: now - 3600 }}, evs, {{ status: 'running' }});
console.log(JSON.stringify([r && [Object.keys(r.by), r.by.codex.n, r.by.codex.last, r.files, r.fails, r.needs, r.firstSeq, r.final],
  awayCompute({{ seq: 4, at: now - 60 }}, evs, {{}}), awayCompute({{ seq: 10, at: now - 3600 }}, evs, {{}}), awayCompute(null, evs, {{}})]));""")
    out = json.loads(subprocess.run(["node", "-e", probe], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert out == [[["codex"], 2, "new two", ["map.html"], 1, 1, 5, False], None, None, None]
