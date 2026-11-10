"""'Hermes leads' start option (10-Nov-2026, Tarek): Hermes receives the task, splits it into workstreams for the other
agents and integrates the result. It is the existing team pattern with Hermes as coordinator; other modes are unchanged.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_hermes_lead.py"""
from pathlib import Path

from studio import router

WEB = Path(__file__).resolve().parents[1] / "web"


def test_team_with_hermes_as_coordinator_plans_and_integrates():
    r = router.decide("ابني خطة إطلاق كاملة للمنتج الجديد", mode="team", coordinator="hermes")
    assert r["pattern"] == "team" and r["coordinator"] == "hermes"
    assert r["roles"]["hermes"].startswith("coordinator")
    others = [a for a in r["participants"] if a != "hermes"]
    assert others and all(r["roles"][a].startswith("workstream owner") for a in others)


def test_the_card_maps_to_team_with_hermes_and_keeps_the_other_modes():
    for name in ("v3.js", "v3en.js"):
        js = (WEB / name).read_text(encoding="utf-8")
        assert "['hermes_lead'," in js
        assert "o.mode === 'hermes_lead' ? { mode: 'team', coordinator: 'hermes' }" in js
        assert "...sendMode(o)" in js and "mode: o.mode, coordinator: o.coordinator, attachments" not in js
        for k in ("auto", "group", "review", "discussion", "team", "direct"):
            assert f"['{k}'," in js
