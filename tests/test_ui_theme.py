"""UI redesign: design tokens, light and dark themes, fixed status bar and a saved theme toggle."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def test_two_themes_status_bar_and_saved_toggle():
    css = (WEB / "app.css").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")

    # both themes exist with the agreed Floward values
    light = re.search(r":root \{(.*?)\n\}", css, re.S).group(1)
    dark = re.search(r':root\[data-theme="dark"\] \{(.*?)\n\}', css, re.S).group(1)
    for v in ("#00313C", "#F0E9E0", "#BC8A7E", "#F1CEB3", "#717C7D"):
        assert v in light
    for v in ("--bg: #0B1F24", "--surface: #12292F", "--ink: #F0E9E0"):
        assert v in dark
    # the scales exist and colours outside the token blocks are tokens, not scattered hex values; no gradients
    for t in ("--sp-1: 4px", "--sp-2: 8px", "--sp-3: 12px", "--sp-4: 16px", "--sp-5: 24px", "--sp-6: 32px", "--fs-base", "--r-lg", "--shadow-2"):
        assert t in light
    rest = css.replace(light, "").replace(dark, "")
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", rest)
    assert "gradient" not in css

    # fixed status bar across the bottom, filled for every agent and the session
    assert 'id="statusBar"' in html and 'role="status"' in html
    assert ".app > .statusbar { grid-column: 1 / -1; grid-row: 2; }" in css
    assert "data-sb-agent" in js and "data-sb-session" in js and "renderStatusBar();" in js

    # the toggle exists, saves the choice and restores it
    assert 'id="btnTheme"' in html
    assert "pref('theme', t)" in js and "applyTheme(pref('theme')" in js
