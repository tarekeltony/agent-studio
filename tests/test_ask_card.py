"""Tarek's own messages sit in a shaded card (11-Nov-2026, Tarek: "بتصميم مختلف عن ردود الايجينت" -> "نفذ").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_ask_card.py"""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def test_each_message_from_tarek_is_a_card_with_who_on_top():
    for f in ("v3.js", "v3en.js"):
        js = (WEB / f).read_text(encoding="utf-8")
        a = js.index("function askHead")
        body = js[a:js.index("\n}\n", a) + 3]
        assert body.count('<div class="ask-card${u.withdrawn ? ' + "' gone' : ''" + '}">') == 1 and '<div class="ask-who">' in body
        assert body.rstrip().endswith("` : ''}</div>`;\n}")          # the card closes after the meta line
    css = (WEB / "v3.css").read_text(encoding="utf-8")
    assert ".ask-card { background: var(--teal-tint);" in css
    assert ':root[lang="en"] .ask-card .ask-h' in css                # English keeps the reading size too
