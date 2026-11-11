"""The English screen (08-Nov-2026, "قم ببناء النسخة الانجليزية"): /en serves the same v3 workspace in English (LTR),
generated from the Arabic source by tools/build_en.py, so the two can never drift apart in behaviour."""
import importlib.util
import json
import re
from pathlib import Path

from test_studio import H, c, server  # noqa: F401  (same app, same temp data, same token)

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("build_en", ROOT / "tools" / "build_en.py")
build_en = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_en)
KEEP_ARABIC = {"كلود", "كلاود", "كودكس", "كوديكس", "ديب سيك", "ديبسيك", "هيرمس", "هرمس", "كيمي", "العربي"}   # @mention aliases (DeepSeek, Hermes 10-Nov) and the language's own name
# 11-Nov: the same aliases as the name lists that mark one agent named inside another's reply
KEEP_ARABIC |= {"Claude|كلود|كلاود", "Codex|كودكس|كوديكس", "DeepSeek|ديب ?سيك", "Hermes|هيرمس|هرمس", "Kimi|كيمي"}


def test_english_page_is_served_ltr_with_its_own_script():
    r = c.get("/en")
    assert r.status_code == 200
    html = r.text
    assert '<html lang="en" dir="ltr">' in html
    assert '<script type="module" src="/static/v3en.js"></script>' in html
    assert f'<meta name="studio-token" content="{server.TOKEN}">' in html
    assert re.search(r"<script>\s", html) is None and re.search(r"\son[a-z]+=\"", html) is None
    assert not build_en.AR.search(re.sub(r"<script[\s\S]*?</script>", "", html))   # every visible text is English
    assert c.get("/static/v3en.js").status_code == 200


def test_generated_english_files_match_a_fresh_build():
    (en_js, en_teams), en_html, missing, _ = build_en.build()
    assert not missing, missing[:10]
    assert (ROOT / "web" / "v3en.js").read_text(encoding="utf-8") == en_js
    assert (ROOT / "web" / "v3en.html").read_text(encoding="utf-8") == en_html
    assert (ROOT / "web" / "teamsen.js").read_text(encoding="utf-8") == en_teams     # 09-Nov: the Teams area
    assert "from './teamsen.js'" in en_js and "from './teams.js'" not in en_js
    left = {k for _, _, k in build_en.runs(en_teams, build_en.text_spans(en_teams))}
    assert not left, sorted(left)[:10]


def test_no_arabic_left_in_english_texts_except_the_kept_aliases():
    js = (ROOT / "web" / "v3en.js").read_text(encoding="utf-8")
    left = {k for _, _, k in build_en.runs(js, build_en.text_spans(js))}
    assert left <= KEEP_ARABIC, sorted(left - KEEP_ARABIC)[:10]
    # the code itself is unchanged: same API calls and the same Arabic-aware patterns as the Arabic screen
    ar = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    for call in ("/api/sessions/${S.sid}/messages", "/api/sessions/${S.sid}/control", "/api/settings", "MENTION_RX", "BUILD_RX", "DECIDE_RE"):
        assert (call in ar) == (call in js), call
    assert "'en-GB'" in js and "'ar-EG'" not in js
    # counts: English takes the plural for every count above 2 (the Arabic 11+ form is grammatically singular)
    assert "if (document.documentElement.lang === 'en') return n === 1 ? one : n === 2 ? two : `${n} ${few" in js
    assert not re.search(r"\$\{[^}]*\.length\} (حدث|محادثة|مكالمة|نسخة)", ar)   # raw counts go through nAr


def test_translations_cannot_break_the_code():
    d = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
    bad = {k: v for k, v in d.items() if any(x in v for x in ("'", '"', "`", "<", ">", "\\", "${", "—", "–"))}
    assert not bad, list(bad.items())[:5]


def test_language_setting_is_saved_and_the_start_page_follows_it():
    assert c.put("/api/settings", json={"ui_lang": "en"}, headers=H).json()["ui_lang"] == "en"
    assert c.put("/api/settings", json={"ui_lang": "fr"}, headers=H).json()["ui_lang"] == "en"    # unknown value ignored
    assert c.put("/api/settings", json={"ui_lang": "ar"}, headers=H).json()["ui_lang"] == "ar"
    app_js = c.get("/static/app.js").text
    assert "(lang === 'en' ? '/en' : '/v3')" in app_js
    v3 = c.get("/static/v3.js").text
    assert "seg('_lang'" in v3 and "if (path === '_lang')" in v3
