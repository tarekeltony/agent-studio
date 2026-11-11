"""Phone alerts when a conversation needs Tarek or finishes (11-Nov-2026, "ضيف 2 و 3").
The relay read + decryption (mobile/apk/java/LinkPeek.java) was checked that day against both real relays on a
throwaway topic. Here: what the laptop decides to announce.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_phone_alerts.py"""
import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import studio_link as L  # noqa: E402


def link():
    k = L.Link("http://127.0.0.1:1", {"topic": "as/" + "0" * 32, "key": base64.b64encode(b"k" * 32).decode()})
    k.sent = []
    k.pub = lambda ch, obj, retain=False: k.sent.append((ch, obj, retain))
    return k


def state(**st):
    return {"list": [{"id": sid, "title": f"title of {sid}", "status": v[0] if isinstance(v, tuple) else v,
                      "sensitive": isinstance(v, tuple)} for sid, v in st.items()]}


def test_the_first_pass_only_records_where_things_are():
    k = link()
    assert k.alerts_from(state(a="blocked", b="running")) == [] and not k.sent


def test_needing_him_finishing_and_failing_are_announced_and_nothing_else():
    k = link()
    k.alerts_from(state(a="running", b="running", c="running", d="running", e="verified"))
    new = k.alerts_from(state(a="awaiting_confirmation", b="verified", c="failed", d="cancelled", e="verified", f="running"), now=1000)
    assert {(x["sid"], x["kind"]) for x in new} == {("a", "needs"), ("b", "done"), ("c", "problem")}
    ch, msg, retain = k.sent[-1]
    assert ch == "n" and retain is True and msg["k"] == "notify" and msg["n"] == max(x["n"] for x in msg["items"])
    assert k.alerts_from(state(a="awaiting_confirmation", b="verified", c="failed", d="cancelled", e="verified", f="running")) == []
    assert len(k.sent) == 1                                              # no change, nothing sent again
    assert [x["kind"] for x in k.alerts_from(state(a="running", f="paused"))] == []     # he answered; a pause is his own act


def test_a_sensitive_title_is_never_sent():
    k = link()
    k.alerts_from(state(s=("running",)))
    new = k.alerts_from(state(s=("verified",)))
    assert new[0]["title"] == "محادثة حساسة" and "title of s" not in str(k.sent)


def test_the_app_build_carries_the_background_check():
    b = (ROOT / "mobile" / "apk" / "build_apk.py").read_text(encoding="utf-8")
    assert 'android.permission.POST_NOTIFICATIONS' in b and '<service android:name=".Notifier"' in b and "Notifier.schedule(this);" in b
    n = (ROOT / "mobile" / "apk" / "java" / "Notifier.java").read_text(encoding="utf-8")
    assert "setPeriodic(15 * 60 * 1000L)" in n and "first run: only remember where we are" in n
    assert "L.topic + '/n'" in (ROOT / "mobile" / "www" / "app.js").read_text(encoding="utf-8")
