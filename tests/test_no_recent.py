"""The home page has no "Pick up where you left off" list (11-Nov-2026, Tarek: "احذف جزء Pick up where you left off
من الواجهة"); the rest of the home page still draws."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def test_the_recent_list_is_gone_and_the_home_page_still_draws():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "homeRecent" not in js and "Pick up where you left off" not in js
        assert "if (S.view !== 'home' || !$('homeNeeds')) return;" in js and 'id="homeNeeds"' in js
