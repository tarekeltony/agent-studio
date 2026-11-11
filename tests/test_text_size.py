"""Text size control (11-Nov-2026, Tarek: "اريد اضافة التحكم فى حجم الخط").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_text_size.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_textsize_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import server  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
H = {"X-Studio-Token": "test-token"}


def test_the_size_is_saved_in_settings_and_kept_in_range():
    c = TestClient(server.app)
    assert c.put("/api/settings", json={"ui_text_size": 1.2}, headers=H).json()["ui_text_size"] == 1.2
    assert c.get("/api/settings", headers=H).json()["ui_text_size"] == 1.2
    assert c.put("/api/settings", json={"ui_text_size": 9}, headers=H).json()["ui_text_size"] == 1.45
    assert c.put("/api/settings", json={"ui_text_size": 0.1}, headers=H).json()["ui_text_size"] == 0.85
    assert c.put("/api/settings", json={"ui_text_size": "big"}, headers=H).json()["ui_text_size"] == 0.85   # junk ignored
    assert c.put("/api/settings", json={"max_rounds": 3}, headers=H).json()["ui_text_size"] == 0.85         # other saves keep it


def test_the_screen_scales_and_still_fits_the_window():
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert "html { zoom: var(--z); }" in css and ".app { height: calc(100vh / var(--z)); }" in css
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        assert "const TEXT_STEPS = [0.85, 0.9, 1, 1.1, 1.2, 1.3, 1.45];" in js
        assert "if (S.appSt && S.appSt.ui_text_size) applyTextSize(S.appSt.ui_text_size);" in js   # survives a restart
    for f in ("v3.html", "v3en.html"):
        assert 'id="goText"' in (WEB / f).read_text(encoding="utf-8")
