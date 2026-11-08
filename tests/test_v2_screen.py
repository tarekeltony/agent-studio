"""The v2 screen served by the service (08-Nov-2026): /v2 injects the page token and the test-mode flag like the classic
page, its script is a module file (the CSP forbids inline script and inline handlers), and the two screens link to each other."""
import re

from test_studio import c, server  # noqa: F401  (same app, same temp data, same token)


def test_v2_served_with_token_and_no_inline_script():
    r = c.get("/v2")
    assert r.status_code == 200
    html = r.text
    assert f'<meta name="studio-token" content="{server.TOKEN}">' in html
    assert "__STUDIO_TOKEN__" not in html and "__FIXTURE__" not in html
    assert re.search(r"<script>\s", html) is None                    # no inline script block
    assert re.search(r"\son[a-z]+=\"", html) is None                 # no inline event handler
    assert '<script type="module" src="/static/v2.js"></script>' in html
    assert '<html lang="ar" dir="rtl">' in html
    assert "default-src 'self'" in r.headers["content-security-policy"]
    for name, kind in (("v2.js", "javascript"), ("v2.css", "css")):
        f = c.get(f"/static/{name}")
        assert f.status_code == 200 and kind in f.headers["content-type"]


def test_v2_uses_the_real_service_and_keeps_every_classic_action():
    js = c.get("/static/v2.js").text
    assert "eval(" not in js and "new Function" not in js
    # every action of the classic page is reachable in v2 (same API calls)
    for call in ("/api/sessions/${S.sid}/messages", "/api/sessions/${S.sid}/steer", "/api/sessions/${S.sid}/control",
                 "/api/sessions/${S.sid}/settings", "/api/sessions/${S.sid}/proposals", "/api/sessions/delete", "/api/uploads",
                 "/api/route-preview", "/api/voice/listen", "/api/voice/speak", "/api/agents/${a}/check", "/native/open",
                 "/retry", "'retry-reply'", "'stop'", "/open-folder", "/export?format=md", "/api/settings"):
        assert call in js, call
    for act in ("start", "send", "attach", "voice", "hold", "steer", "finish", "pause", "resume", "confirm", "stopmandate",
                "copy-final", "save-settings", "delete-yes", "delete-many-yes", "rename-yes"):
        assert f"case '{act}'" in js, act
    assert "reply_to: S.replyTo" in js                                  # "ask for an edit" sends the reply it refers to
    css = c.get("/static/v2.css").text
    assert ".main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }" in css   # message box stays on screen


def test_classic_and_v2_link_to_each_other():
    page = c.get("/").text
    assert 'id="btnV2"' in page
    js = c.get("/static/app.js").text
    assert "$('btnV2').onclick" in js and "'/v3' + (S.sid ?" in js     # 08-Nov: the Arabic default moved to v3
    assert 'id="btnClassic" href="/"' in c.get("/v2").text
