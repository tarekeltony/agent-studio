"""11-Nov-2026 UI polish (Tarek: "الواجهة محتاجة تحسين وتطوير"): quiet side menu, two-line conversation rows whose
second line follows the title's direction, home agents as pictures. Run: python -m pytest -q test_ui_polish.py"""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def test_rows_have_two_lines_in_the_title_direction():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert '<span class="tx" dir="${titleDir(s.title)}"><span class="t">' in js and '<span class="tm">' in js
        assert 'class="side-search side-filter"' in js


def test_title_direction_follows_the_first_letter():
    js = (WEB / "v3.js").read_text(encoding="utf-8")
    body = re.search(r"function titleDir\(t\) \{(.+?)\}\n", js).group(1)
    assert "\u0600" in body or "u0600" in body


def test_the_side_menu_is_quiet_and_the_css_is_there():
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert "11-Nov UI polish" in css and ".side-search.side-out { margin: 0 8px 1px; border-color: transparent;" in css
    assert ".si .tx {" in css



def test_the_home_page_is_a_working_home_not_a_lone_form():
    # 11-Nov (Tarek: "مساحات فارغة في الأسفل والاعلي كبيرة - التصميم بدائي"): the team, this week and the current
    # reference fill the window; numbers come from measured records; no vertical centring
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert 'class="home-grid"' in js and 'id="homeWeek"' in js and 'id="homeBase"' in js
        assert "function teamHtml(a, lim)" in js and "api('/api/usage/week?days=7')" in js and "api('/api/library')" in js
        assert "Date.now() - S.homeDataAt < 300000" in js            # fetched at most every 5 minutes
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert "11-Nov home spacing" not in css and "margin-block: auto" not in css
    assert ".home-grid { display: grid;" in css and ".wk-bars {" in css and ".team-list {" in css


def test_times_are_cairo_and_twelve_hour():
    # 11-Nov (Tarek: "انا استخدم توقيت القاهرة - صيغة 12 H وليس 24 H")
    js = (WEB / "v3.js").read_text(encoding="utf-8")
    assert "const TZ = 'Africa/Cairo';" in js and "hour12: true" in js and "function hhmm12(t)" in js
    assert "toLocaleTimeString('en-GB'" not in js and "hour: '2-digit', minute: '2-digit' }))" not in js
    en = (WEB / "v3en.js").read_text(encoding="utf-8")
    assert "dayPeriod === 'PM' ? 'PM' : 'AM'" in en
    assert "hour12: true, timeZone: 'Africa/Cairo'" in (WEB / "teams.js").read_text(encoding="utf-8")
