"""Side panels resize with the mouse (11-Nov-2026, Tarek: "اضف ميزة تكبير وتصغير حجم ال panels على الجوانب عن طريق الماوس").
Dragging itself was checked in a real browser (Arabic and English, 100% and 120% text). Here: saving and limits.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_panel_resize.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_panels_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import server  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
H = {"X-Studio-Token": "test-token"}


def test_widths_are_saved_and_kept_in_range():
    c = TestClient(server.app)
    put = lambda p: c.put("/api/settings", json={"ui_panels": p}, headers=H).json()["ui_panels"]  # noqa: E731
    assert put({"side": 350, "insp": 500}) == {"side": 350, "insp": 500}
    assert put({"side": 5000}) == {"side": 480, "insp": 500}           # one panel at a time keeps the other
    assert put({"insp": 10}) == {"side": 480, "insp": 300}
    assert put({"side": "wide", "insp": None}) == {"side": 480, "insp": 300}   # junk ignored
    assert c.get("/api/settings", headers=H).json()["ui_panels"] == {"side": 480, "insp": 300}


def test_both_panels_get_a_handle_and_the_middle_keeps_room():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "panelGrip('side'); panelGrip('insp');" in js and "const MAIN_MIN = 520;" in js
        assert "if (S.appSt && S.appSt.ui_panels) applyPanels(S.appSt.ui_panels);" in js   # survives a restart
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert ".grip { position: absolute;" in css and "@media (max-width: 900px) { .grip { display: none; } }" in css
