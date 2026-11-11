import sys
"""Agent replies are easier to tell apart (11-Nov-2026, Tarek: "تمميز رد كل ايجينت عن الثاني" -> "نفذ").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_agent_marks.py"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
sys.stdout.reconfigure(encoding='utf-8')

WEB = Path(__file__).resolve().parents[1] / "web"


def test_codex_agy_and_kimi_no_longer_share_a_teal():
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert "--codex: #2B2F33; --agy: #0F7C8C;" in css and "--kimi: #5A7A1E;" in css
    assert "--codex: #C9CED3; --agy: #6CC6D6;" in css and "--kimi: #B5CC7A;" in css
    assert ".contrib > .ch { background: color-mix(" in css


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
@pytest.mark.parametrize("page", ["v3.js", "v3en.js"])
def test_other_agents_named_in_a_reply_are_marked(page):
    src = (WEB / page).read_text(encoding="utf-8")
    a, b = src.index("const AGENT_NAMES"), src.index("function contrib(it)")
    cases = [["<p>ملاحظة كودكس يا كلود و Claude Code و @Kimi</p>", "agy"],
             ["<p>أنا agy</p><pre><code>Codex</code></pre><a href='x'>Kimi</a> ديب سيك", "agy"],
             ["<p>Claudette و Codexes و كلودي</p>", "kimi"]]
    probe = src[a:b] + f"\nconsole.log(JSON.stringify({json.dumps(cases, ensure_ascii=False)}.map(([h, s]) => agentRefs(h, s))));"
    out = json.loads(subprocess.run(["node", "-e", probe], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert out[0] == ('<p>ملاحظة <span class="aref codex">كودكس</span> يا <span class="aref claude">كلود</span> و '
                      '<span class="aref claude">Claude</span> Code و @Kimi</p>')
    assert out[1] == "<p>أنا agy</p><pre><code>Codex</code></pre><a href='x'>Kimi</a> <span class=\"aref deepseek\">ديب سيك</span>"
    assert out[2] == cases[2][0]                                     # longer words are not names
