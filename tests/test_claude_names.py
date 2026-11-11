"""Claude's models show their real version (11-Nov-2026, Tarek: "اسماء موديلات كلود لا تظهر بشكل واضح").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_claude_names.py"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import models  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"


def test_each_nickname_is_labelled_with_its_version(monkeypatch):
    monkeypatch.setattr(models, "claude_versions", lambda: {"opus": (5, 5), "fable": (5, 2), "sonnet": (5, 5), "haiku": (5, 5)})
    c = models._claude()
    assert [(m["id"], m["label"]) for m in c["models"]] == [
        ("opus", "Opus 5.5"), ("fable", "Fable 5.2"), ("sonnet", "Sonnet 5.5"), ("haiku", "Haiku 5.5")]
    assert c["labels"]["claude-fable-5-2"] == "Fable 5.2"


def test_unreadable_program_falls_back_to_the_old_wording(monkeypatch):
    monkeypatch.setattr(models, "claude_versions", lambda: {})
    assert models._claude()["models"][0] == {"id": "opus", "label": "Opus (latest)"}


def test_the_scan_ignores_dated_and_longer_ids(tmp_path, monkeypatch):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"x claude-opus-4-20250514 y claude-sonnet-4-5-20250929 z claude-opus-5-5 claude-fable-5-1 claude-fable-5-2[1m] ")
    monkeypatch.setattr(models.shutil, "which", lambda n: str(exe))
    models._cv.update(key=None, fam={})
    assert models.claude_versions() == {"opus": (5, 5), "fable": (5, 2)}


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_page_shows_clear_names_everywhere():
    src = (WEB / "v3.js").read_text(encoding="utf-8")
    a, b = src.index("function modelName"), src.index("function mtagText")
    probe = ("const S = { models: { claude: { labels: { opus: 'Opus 5.5' } } } };\n" + src[a:b]
             + "\nconsole.log(JSON.stringify(['opus', 'claude-opus-4-8', 'claude-sonnet-5-5[1m]', 'gpt-6.1-sol'].map(modelName)));")
    out = subprocess.run(["node", "-e", probe], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert json.loads(out) == ["Opus 5.5", "Opus 4.8", "Sonnet 5.5 (1M)", "gpt-6.1-sol"]
