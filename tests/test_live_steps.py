import sys
"""Live steps, explained (10-Nov-2026, Tarek: "خلي الخطوات بشكل مشروح بحيث افهم ايه هى الخطوة دي اصلا وهدفها ايه"):
each tool call shows what it does and why in plain words, the technical detail small underneath.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_live_steps.py"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
sys.stdout.reconfigure(encoding='utf-8')

WEB = Path(__file__).resolve().parents[1] / "web"
# evaluates a slice of the app's OWN page script from this repo (no outside input) to test its step functions in node
PROBE = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const a = src.indexOf('function stepField'), b = src.indexOf('function stepsHtml');
eval(src.slice(a, b).replace('const SHELL_STEPS', 'globalThis.SHELL_STEPS'));
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map(([t, s]) => explainStep(t, s))));
"""


def explain(js, cases):
    out = subprocess.run(["node", "-e", PROBE, str(WEB / js), json.dumps(cases)], capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout
    return json.loads(out)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_steps_are_explained_with_their_purpose():
    j = json.dumps
    r = explain("v3.js", [
        ["Bash", j({"command": "python -m pytest -q", "description": "أشغّل الاختبارات عشان أتأكد إن التعديل ما بوّظش حاجة"})],
        ["Bash", j({"command": "git status --short"})],
        ["Read", j({"file_path": "C:/x/studio/router.py"})],
        ["Grep", '{"pattern": "def decide", "path": "stu...'],
        ["shell", "python tools/build_en.py --check"],
        ["Bash", ""],
    ])
    assert r[0] == {"plain": "أشغّل الاختبارات عشان أتأكد إن التعديل ما بوّظش حاجة", "tech": "python -m pytest -q"}
    assert "عشان" in r[1]["plain"] and r[1]["tech"] == "git status --short"
    assert "router.py" in r[2]["plain"] and "عشان" in r[2]["plain"]
    assert "def decide" in r[3]["plain"]            # a cut-off tool input still gives its search word
    assert "build_en.py" in r[4]["plain"]
    assert r[5] == {"plain": "بيشغّل أمر على الجهاز", "tech": ""}   # sensitive: no input, only the kind of step


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_english_page_explains_in_english():
    r = explain("v3en.js", [["Bash", json.dumps({"command": "git status --short"})]])
    assert r[0]["plain"].startswith("Checking what changed")


def test_the_brief_asks_for_plain_step_descriptions():
    src = (Path(__file__).resolve().parents[1] / "studio" / "orchestrator.py").read_text(encoding="utf-8")
    assert "Tarek watches your steps live" in src and "why it is needed" in src


def test_step_descriptions_are_not_blanked_unless_he_marked_the_conversation_sensitive():
    """11-Nov (Tarek: "ما زلت لا اعرف ما يفعله الايجينت"): a brief touching employee data made the bridge blank every
    step description. Checked that day with two real calls: without --events-full the Read step arrived empty, with it
    the file path arrived."""
    from pathlib import Path as _P
    root = _P(__file__).resolve().parents[1]
    assert 'events_full=not s.get("sensitive")' in (root / "studio" / "orchestrator.py").read_text(encoding="utf-8")
    ad = (root / "studio" / "adapters.py").read_text(encoding="utf-8")
    assert "events_full: bool = False" in ad and 'cmd += ["--events-full"]' in ad
