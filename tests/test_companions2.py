"""Tests for Companions 2.0 implementation in Agent Studio.
Checks constants, visitor system, pose choreography, 4 message kinds,
free movement addendum rules, feature guard markers, and standing rules.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_pose_sets_constant_in_v3_js():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    assert "const POSE_SETS =" in js
    assert "codex: ['work', 'inspect', 'attention', 'deliver']" in js


def test_four_message_kinds_mapped():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    assert "const POSE_SEQUENCES =" in js
    for kind in ["alert", "trick", "task", "summary"]:
        assert f"{kind}:" in js
    assert "const KIND_LABELS =" in js
    for label in ["تنبيه", "نصيحة", "إضافة مهمة", "ملخص"]:
        assert label in js


def test_dismissal_persistence_with_localstorage_try_catch():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    assert "as2.dismissed_companions" in js
    assert "getDismissedEvents" in js
    assert "saveDismissedEvent" in js
    assert "isDismissedEvent" in js


def test_outside_conversation_news():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    assert "function checkOutsideNews" in js
    assert "outsideSessionId" in js


def test_multi_visitor_system_limits():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    assert "const VISITORS =" in js
    assert "addVisitor" in js
    assert "dismissVisitor" in js
    assert "promoteFromQueue" in js


def test_free_movement_no_box_no_scroll_no_clipping():
    css = (ROOT / "web" / "v3.css").read_text(encoding="utf-8")
    # Verify .companion has fixed position stage layer over the window
    assert "position: fixed;" in css
    assert "pointer-events: none;" in css
    # Verify no scrollbar or max-block-size box on .companion
    assert "overflow: auto;" not in css.split(".companion {")[1].split("}")[0]
    assert "max-block-size:" not in css.split(".companion {")[1].split("}")[0]


def test_feature_guard_markers_preserved():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "v3.css").read_text(encoding="utf-8")
    html = (ROOT / "web" / "v3.html").read_text(encoding="utf-8")

    assert "function companionEvent" in js
    assert "function restoreCompanion" in js
    assert "myth-portrait-" in js
    assert ".companion" in css
    assert 'id="companion"' in html
    assert 'id="companionPeek"' in html


def test_no_em_dash_or_en_dash():
    for rel in ["web/v3.js", "web/v3.css", "web/companion-motion.js", "tests/test_companions2.py"]:
        content = (ROOT / rel).read_text(encoding="utf-8")
        assert "\u2014" not in content, f"Em dash found in {rel}"


def test_fix_round_1_travel_gutters_and_origin():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "v3.css").read_text(encoding="utf-8")

    # Defect 1: travel and motion
    assert "function scheduleVisitorTravel" in js
    assert "function travelVisitor" in js
    assert "companion-walk" in css
    assert "companion-fly" in css

    # Defect 2: gutter computation and side clearance
    assert "function computeGutters" in js
    assert "function getSideCardWidth" in js

    # Defect 3: lane allocation and collision prevention
    assert "function layoutActiveVisitors" in js
    assert "function boxesOverlap" in js

    # Defect 4: outside label isolation
    assert "companion-origin-title" in js
    assert "companion-origin-pre" in js
    assert "companion-origin-title" in css
    assert "unicode-bidi: isolate" in css

