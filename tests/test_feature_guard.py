"""No feature of either session is dropped from the tree (11-Nov-2026: a whole-file install removed five of them).
Run: cd tests && python -m pytest -q -p no:cacheprovider test_feature_guard.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import feature_guard  # noqa: E402


def test_every_listed_feature_is_in_the_tree():
    assert feature_guard.missing(ROOT) == []


def test_a_dropped_feature_is_named(tmp_path):
    gone = feature_guard.missing(tmp_path)
    assert "web/v3.js: library" in gone and "studio/sidechat.py: file" in gone
