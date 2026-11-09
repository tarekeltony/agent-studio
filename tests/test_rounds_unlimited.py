"""Max rounds "بلا حدود" (Tarek, 08-Nov-2026): max_rounds = 0 means no ceiling. The rounds then come from the request
(any count it names, Arabic or English, words or digits) or the default 2; the call cap and the time limit still apply."""
from test_studio import H, c, server  # noqa: F401  (same app, same temp data, same token)
from studio import plan, router


def test_settings_accept_no_limit_and_still_clamp_numbers():
    assert c.put("/api/settings", json={"max_rounds": 0}, headers=H).json()["max_rounds"] == 0
    assert c.put("/api/settings", json={"max_rounds": 500}, headers=H).json()["max_rounds"] == 99   # 09-Nov: one limit (99) for screen, parser and service
    assert c.put("/api/settings", json={"max_rounds": 3}, headers=H).json()["max_rounds"] == 3


def test_request_can_name_any_number_of_rounds():
    assert plan.parse("اتناقشوا 12 جولة")["rounds"] == 12
    assert plan.parse("اتناقشوا سبع جولات")["rounds"] == 7
    assert plan.parse("discuss for nine rounds")["rounds"] == 9
    assert plan.parse("We had two rounds of interviews; ideas please")["rounds"] is None
    assert plan.parse("In round 2 everyone critiques")["rounds"] is None


def test_no_ceiling_means_the_requested_rounds_are_planned():
    route = {"participants": ["claude", "codex", "agy"], "pattern": "discussion", "rounds": 12}
    assert router.planned_calls(route, {"max_rounds": 0}) == 3 * 12 + 2
    assert router.planned_calls(route, {"max_rounds": 8}) == 3 * 8 + 2


def test_settings_page_offers_the_no_limit_switch():
    js = c.get("/static/v3.js").text
    assert 'data-setsw="_roundsFree"' in js and "setPath('max_rounds', on ? 0 : 3)" in js
