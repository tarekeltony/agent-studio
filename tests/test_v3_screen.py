"""The v3 workspace ("Chapters", 08-Nov-2026): served like v2 (token injected, module script, no inline script), the
default Arabic screen, every action of the earlier screens still reachable through the same API calls, and the chapter
model built only from recorded events (positions, hand-offs and files come from the event log, nothing is invented)."""
import re

from test_studio import H, c, server  # noqa: F401  (same app, same temp data, same token)


def test_v3_served_with_token_and_no_inline_script():
    r = c.get("/v3")
    assert r.status_code == 200
    html = r.text
    assert f'<meta name="studio-token" content="{server.TOKEN}">' in html
    assert "__STUDIO_TOKEN__" not in html and "__FIXTURE__" not in html
    assert re.search(r"<script>\s", html) is None
    assert re.search(r"\son[a-z]+=\"", html) is None
    assert '<script type="module" src="/static/v3.js"></script>' in html
    assert '<html lang="ar" dir="rtl">' in html
    assert "default-src 'self'" in r.headers["content-security-policy"]
    for name, kind in (("v3.js", "javascript"), ("v3.css", "css")):
        f = c.get(f"/static/{name}")
        assert f.status_code == 200 and kind in f.headers["content-type"]
    for region in ('id="sideList"', 'id="pulse"', 'id="conv"', 'id="scrub"', 'id="dock"', 'id="composer"', 'id="ws"', 'id="vSettings"'):
        assert region in html, region


def test_v3_is_the_default_and_v2_stays_reachable():
    js = c.get("/static/app.js").text
    assert "location.replace((lang === 'en' ? '/en' : '/v3') + (" in js   # Arabic by default, English when ui_lang = en
    assert c.get("/en").status_code == 200
    assert c.get("/v2").status_code == 200


def test_v3_keeps_every_action_through_the_real_service():
    js = c.get("/static/v3.js").text
    assert "eval(" not in js and "new Function" not in js
    for call in ("/api/sessions/${S.sid}/messages", "/api/sessions/${S.sid}/steer", "/api/sessions/${S.sid}/control",
                 "/api/sessions/${S.sid}/settings", "/api/sessions/${S.sid}/proposals", "/api/sessions/delete", "/api/uploads",
                 "/api/route-preview", "/api/voice/listen", "/api/voice/speak", "/api/agents/${a}/check", "/native/open",
                 "/retry", "'retry-reply'", "'stop'", "/open-folder", "/export?format=md", "/export?format=json", "/api/settings",
                 "/api/inbox", "/view-ticket", "/remember"):
        assert call in js, call
    for act in ("start", "send", "attach", "voice", "hold", "steer", "finish", "pause", "resume", "confirm", "stopmandate",
                "copy-final", "save-settings", "delete-yes", "delete-many-yes", "rename-yes", "cmore", "outtoggle", "goclassic"):
        assert f"case '{act}'" in js, act
    assert "reply_to: S.replyTo" in js


def test_v3_chapters_come_from_recorded_events_only():
    js = c.get("/static/v3.js").text
    # the conversation model records rounds, hand-offs and files exactly as the event log has them
    assert "case 'round.completed': items.push({ kind: 'round'" in js
    assert "case 'handoff.requested': case 'handoff.started': case 'handoff.resolved': case 'handoff.unavailable'" in js
    assert "case 'artifact.created': items.push({ kind: 'file'" in js
    # every recorded position has a word, including "object" (seen in real sessions)
    assert "object: 'اعترض'" in js
    # one chapter per turn: a new chapter starts at each of Tarek's messages (notes stay inside the turn)
    assert "if (it.kind === 'user' && !it.note) {" in js
    # agent text is only ever rendered through the sanitising renderer
    assert "DOMPurify.sanitize(marked.parse(" in js
    for fn in ("function chapterModel", "function ribbon", "function renderScrub", "function renderDock", "function agentsTab", "function outcomeCard"):
        assert fn in js, fn


def test_v3_layout_rules_that_broke_once():
    css = c.get("/static/v3.css").text
    # at phone width the sidebar is a fixed overlay: explicit columns keep main out of the 0px slot
    assert ".side { grid-column: 1; grid-row: 1; } .main { grid-column: 2; grid-row: 1; } .insp { grid-column: 3; grid-row: 1; }" in css
    # scrubber colours must not reuse component class names (.dec is the decision card)
    assert ".tick.t-dec i" in css and ".tick.dec" not in css
    assert ".main { display: flex; flex-direction: column; min-width: 0; min-height: 0;" in css
    assert ":root[data-theme=\"dark\"]" in css and "prefers-reduced-motion" in css


def test_sending_empties_the_box_even_when_the_composer_is_kept():
    """08-Nov: renderComposer keeps the textarea while nothing around it changed (typing survives streaming), so a send
    that only cleared S.draft left the sent text on screen. Every send path empties the box itself through clearBox."""
    js = c.get("/static/v3.js").text
    assert "function clearBox() {" in js and "b.value = ''" in js.split("function clearBox() {")[1].split("\n")[0]
    for fn in ("async function sendMessage()", "async function sendSteer()"):
        body = js.split(fn)[1].split("\nasync function ")[0].split("\nfunction ")[0]
        assert "clearBox();" in body and "S.draft = ''" not in body, fn


def test_a_pasted_picture_becomes_an_attachment():
    """09-Nov ("لصق الصور من خلال ctrl v لا يعمل داخل التطبيق"): the box took text only. A paste holding pictures and no
    text uploads them like the attach button; text (cells from Excel carry a picture too) still pastes as text."""
    js = c.get("/static/v3.js").text
    paste = js.split("document.addEventListener('paste'")[1].split("\n});")[0]
    assert "ev.target.id !== 'box'" in paste and "ev.preventDefault()" in paste and "uploadFiles(" in paste
    pics = js.split("function pastedPictures(cd) {")[1].split("\n}")[0]
    assert "getData('text/plain')" in pics and "image" in pics
    assert "uploadFiles([...inp.files])" in js                       # the attach button uses the same upload path
    r = c.post("/api/uploads", files={"file": ("pasted-20261109-085733-1.png", b"\x89PNG\r\n", "image/png")}, headers=H)
    assert r.status_code == 200 and r.json()["name"] == "pasted-20261109-085733-1.png"


def test_event_text_is_stored_before_the_event_is_visible():
    """08-Nov: Codex's reply showed "(no text)" until a reload. The live stream reads events without the store lock, and
    the event row used to be committed before its body. The body is now written first; the screen also asks again for
    any event that should carry text but arrived without it."""
    from test_studio import create, wait
    seen, orig = [], server.store._put

    def spy(sid, table, key, body):
        if table == "event":
            seen.append(server.store.meta.execute("SELECT COUNT(*) FROM events WHERE id=?", (key,)).fetchone()[0])
        return orig(sid, table, key, body)

    server.store._put = spy
    try:
        wait(create(mode="direct", coordinator="claude", request="Write one line."))
    finally:
        del server.store._put
    assert seen and not any(seen), "an event row was visible before its text was stored"
    js = c.get("/static/v3.js").text
    assert "if (e.body == null && e.meta && e.meta.has_body) refetchBody(S.sid, e.seq);" in js
    assert "function refetchBody(sid, seq, tries = 0)" in js
