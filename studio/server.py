"""Local web service. Loopback only, per-start session token, Host and Origin validation, no shell endpoint.

All mutation endpoints require the X-Studio-Token header (or ?token= for EventSource/downloads) AND a same-origin
request. File access is limited to uploads, approved roots and registered deliverables.
"""
import asyncio
import copy
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse

from . import (capabilities, config, health, lifecycle, modehint, models, native, outside, privacy, references, reviews, router,
               scopes, taskstate, voice)
from .adapters import CallSpec, load_adapter
from .orchestrator import Manager, collab_request
from .store import ProposalError, Store

# pop, not get: agent CLIs are child processes of this service and must not inherit the API token.
TOKEN = os.environ.pop("STUDIO_TOKEN_OVERRIDE", None) or secrets.token_urlsafe(32)
store = Store()
adapter = load_adapter()
mgr = Manager(store, adapter)
if not getattr(adapter, "is_fixture", False):   # warm the outside-history list so its page opens at once (read-only)
    threading.Thread(target=lambda: outside.items(), name="outside-warm", daemon=True).start()
if not getattr(adapter, "is_fixture", False):
    models.warm()          # agy's model list is slow to fetch: start it now, in the background
    capabilities.start()   # 12-Nov: the "/" menu: discover skills, commands, plugins, MCP now; re-check every 60 s
app = FastAPI(title="Agent Studio", docs_url=None, redoc_url=None, openapi_url=None)
SETTINGS_FILE = config.DATA / "settings.json"


def allowed_hosts():
    return {f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}", "testserver"}


@app.middleware("http")
async def guard(request: Request, call_next):
    host = request.headers.get("host", "")
    if host not in allowed_hosts():                        # DNS-rebinding protection
        return PlainTextResponse("host not allowed", status_code=403)
    path = request.url.path
    if path.startswith("/api/"):
        tok = request.headers.get("x-studio-token") or request.query_params.get("token")
        if not tok or not secrets.compare_digest(tok, TOKEN):
            return JSONResponse({"error": "missing or invalid studio token"}, status_code=401)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if origin and origin not in {f"http://127.0.0.1:{config.PORT}", f"http://localhost:{config.PORT}"}:
                return JSONResponse({"error": "cross-origin request refused"}, status_code=403)
            if request.headers.get("sec-fetch-site") in ("cross-site",):
                return JSONResponse({"error": "cross-site request refused"}, status_code=403)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if path.startswith("/view/"):   # an agent's file shown in the page: sandboxed, no network, no navigation out of the app
        resp.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                                   "img-src data: blob:; font-src data:; media-src data: blob:; frame-ancestors 'self'"
                                                   + ("" if resp.headers.get("content-type", "").startswith("application/pdf") else "; sandbox allow-scripts"))
        return resp
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                               "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
    return resp


def load_settings():
    try:
        st = copy.deepcopy({**config.DEFAULT_SETTINGS, **json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))})
        st["modes"], st["full_access_standing"] = dict(config.FULL_MODES), True   # 08-Nov: always full access
        return st
    except Exception:
        return copy.deepcopy(config.DEFAULT_SETTINGS)   # deep copy: nested modes/allow_mcp must never be shared between sessions


def clean_settings(d, session=False):
    st = load_settings()
    if session:   # a conversation stores only its OWN model choices; the rest follows Settings live
        st["agent_models"] = copy.deepcopy(config.DEFAULT_SETTINGS["agent_models"])
    for k in ("max_rounds", "max_parallel", "timeout_s", "confirm_calls", "max_calls_hard"):
        if k in d and d[k] is not None:
            st[k] = int(d[k])
    st["max_rounds"] = 0 if st["max_rounds"] <= 0 else max(1, min(st["max_rounds"], config.ROUNDS_CAP))   # 0 = no ceiling (Tarek 08-Nov)
    if d.get("ui_text_size") is not None:   # 11-Nov (Tarek: "اريد اضافة التحكم فى حجم الخط"): the screen's size, 85%..145%
        try:
            st["ui_text_size"] = round(max(0.85, min(1.45, float(d["ui_text_size"]))), 2)
        except (TypeError, ValueError):
            pass
    if isinstance(d.get("ui_panels"), dict):   # 11-Nov (Tarek: "تكبير وتصغير حجم ال panels ... عن طريق الماوس"): widths in px
        cur = dict(st.get("ui_panels") or {})
        for k, lo, hi in (("side", 200, 480), ("insp", 300, 760)):
            try:
                cur[k] = int(max(lo, min(hi, float(d["ui_panels"][k]))))
            except (KeyError, TypeError, ValueError):
                pass
        st["ui_panels"] = cur
    if isinstance(d.get("ui_companions"), bool) and not session:
        st["ui_companions"] = d["ui_companions"]
    st["max_parallel"] = max(1, min(st["max_parallel"], 3))
    st["timeout_s"] = max(60, min(st["timeout_s"], 3600))
    st["max_calls_hard"] = max(1, min(st.get("max_calls_hard", 40), 80))
    for k, lo, hi in (("discussion_minutes", 1, 15), ("discussion_max_turns", 2, 30), ("mandate_max_rounds", 1, 12),
                      ("mandate_minutes", 5, 120)):
        if d.get(k) is not None:
            st[k] = max(lo, min(int(d[k]), hi))
    if "claude_budget_usd" in d:
        st["claude_budget_usd"] = float(d["claude_budget_usd"]) if d["claude_budget_usd"] not in (None, "") else None
    if isinstance(d.get("projects"), list):   # Tarek's projects: a name and the criteria every answer in it must meet
        seen, out = set(), []
        for pj in d["projects"][:40]:
            if isinstance(pj, dict):
                name = " ".join(str(pj.get("name") or "").split())[:60]
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    row = {"name": name, "criteria": str(pj.get("criteria") or "").strip()[:1500]}
                    sc = scopes.clean(pj.get("scope"))
                    if sc:      # 09-Nov: execution scope (studio/scopes.py); absent when the project has none
                        row["scope"] = sc
                    out.append(row)
        st["projects"] = out
    if "web" in d:
        st["web"] = bool(d["web"])
    if "resume_sessions" in d:
        st["resume_sessions"] = bool(d["resume_sessions"])
    for k in ("auto_join", "chat_parallel_open", "house_rules", "deepseek_enabled", "hermes_enabled", "auto_organize"):   # Settings > Advanced
        if k in d:
            st[k] = bool(d[k])
    if "group_handoff_turns" in d:      # 10-Nov: room for the agents to talk among themselves (0-20 turns)
        try:
            st["group_handoff_turns"] = max(0, min(int(d["group_handoff_turns"]), 20))
        except (TypeError, ValueError):
            raise HTTPException(400, "group_handoff_turns must be a whole number")
    if "chat_reaction_turns" in d:
        try:
            st["chat_reaction_turns"] = max(0, min(int(d["chat_reaction_turns"]), 6))
        except (TypeError, ValueError):
            raise HTTPException(400, "chat_reaction_turns must be a whole number")
    if isinstance(d.get("roles"), dict):   # 09-Nov: which agent fills each role (writer, analyst, designer, reviewer)
        st["roles"] = {**router.DEFAULT_ROLES, **{k: v for k, v in d["roles"].items()
                                                   if k in router.DEFAULT_ROLES and v in config.ALL_AGENTS}}
    if "voice_egyptian_tashkeel" in d:
        st["voice_egyptian_tashkeel"] = bool(d["voice_egyptian_tashkeel"])
    st["full_access_standing"] = True   # 08-Nov: full access for every conversation, no switch
    if "sensitive_check" in d:
        st["sensitive_check"] = bool(d["sensitive_check"])
    if "voice_fast_replies" in d:
        st["voice_fast_replies"] = bool(d["voice_fast_replies"])
    if "chat_fast_replies" in d:
        st["chat_fast_replies"] = bool(d["chat_fast_replies"])
    if isinstance(d.get("chat_fast_models"), dict):
        for a, v in d["chat_fast_models"].items():
            if a in config.AGENTS and isinstance(v, dict):
                m, e = str(v.get("model") or "").strip(), str(v.get("effort") or "").strip()
                try:
                    models.validate(m, e)
                except ValueError as ex:
                    raise HTTPException(400, f"{config.AGENT_LABEL[a]}: {ex}")
                st.setdefault("chat_fast_models", copy.deepcopy(config.DEFAULT_SETTINGS["chat_fast_models"]))[a] = {"model": m, "effort": e}
    if d.get("ui_list_by") in ("time", "project"):   # 11-Nov: the side list by time (default) or by project
        st["ui_list_by"] = d["ui_list_by"]
    if d.get("ui_lang") in ("ar", "en"):
        st["ui_lang"] = d["ui_lang"]
    if d.get("voice_engine") in ("gemini", "local"):
        st["voice_engine"] = d["voice_engine"]
    if isinstance(d.get("voice_gemini_names"), dict):
        names = {n for n, _ in voice.GEMINI_VOICES}
        cur = dict(st.get("voice_gemini_names") or config.DEFAULT_SETTINGS["voice_gemini_names"])
        for a, n in d["voice_gemini_names"].items():
            if a in config.AGENTS and n in names:
                cur[a] = n
        st["voice_gemini_names"] = cur
    if isinstance(d.get("voices"), dict):
        for a, cid in d["voices"].items():
            if a in config.AGENTS and any(c["id"] == cid for c in voice.CANDIDATES[a]):
                st.setdefault("voices", copy.deepcopy(config.DEFAULT_SETTINGS["voices"]))[a] = cid
    if isinstance(d.get("agent_models"), dict):
        for a, v in d["agent_models"].items():
            if a in config.ALL_AGENTS and isinstance(v, dict):
                m, e = str(v.get("model") or "").strip(), str(v.get("effort") or "").strip()
                try:
                    models.validate(m, e)
                except ValueError as ex:
                    raise HTTPException(400, f"{config.AGENT_LABEL[a]}: {ex}")
                st.setdefault("agent_models", copy.deepcopy(config.DEFAULT_SETTINGS["agent_models"]))[a] = {"model": m, "effort": e}
    st["modes"] = dict(config.FULL_MODES)   # 08-Nov: a requested read / own-folder mode is ignored
    if isinstance(d.get("allow_mcp"), dict):
        for a, lst in d["allow_mcp"].items():
            if a in config.AGENTS and isinstance(lst, list):
                st["allow_mcp"][a] = [x for x in lst if isinstance(x, str) and re.fullmatch(r"[\w\-]{1,120}", x)]
    if isinstance(d.get("approved_roots"), list):
        st["approved_roots"] = [str(Path(p)) for p in d["approved_roots"] if isinstance(p, str) and Path(p).is_dir()]
    return st


# ---------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
def index():
    html = (config.WEB / "index.html").read_text(encoding="utf-8")
    fixture = getattr(adapter, "is_fixture", False)
    return html.replace("__STUDIO_TOKEN__", TOKEN).replace("__FIXTURE__", "1" if fixture else "0")


def _screen(name: str) -> HTMLResponse:
    """An Arabic screen page: same token injection as the classic page; its scripts are files, never inline."""
    p = config.WEB / name
    if not p.is_file():
        raise HTTPException(404)
    fixture = getattr(adapter, "is_fixture", False)
    html = p.read_text(encoding="utf-8").replace("__STUDIO_TOKEN__", TOKEN).replace("__FIXTURE__", "1" if fixture else "0")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/v2", response_class=HTMLResponse)
def v2_screen():
    """The v2 screen (rail + home + conversation + workspace): kept as a fallback for v3."""
    return _screen("v2.html")


@app.get("/v3", response_class=HTMLResponse)
def v3_screen():
    """The v3 workspace ("Chapters"): sidebar, one chapter per turn, inspector on demand. The default screen."""
    return _screen("v3.html")


@app.get("/en", response_class=HTMLResponse)
def v3_english():
    """The same v3 workspace in English (LTR), generated from the Arabic source by tools/build_en.py."""
    return _screen("v3en.html")


@app.get("/static/{name}")
def static(name: str):
    if not re.fullmatch(r"[\w.\-]+\.(css|js|svg|png)", name):
        raise HTTPException(404)
    p = config.WEB / name
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/static/vendor/{name}")
def static_vendor(name: str):
    """Vendored libraries (marked, DOMPurify): served locally, never from a CDN."""
    if not re.fullmatch(r"[\w.\-]+\.(js|mjs|woff2)", name):
        raise HTTPException(404)
    p = config.WEB / "vendor" / name
    if not p.is_file():
        raise HTTPException(404)
    kind = "font/woff2" if name.endswith(".woff2") else "text/javascript"   # fonts (Noto Sans Arabic, OFL) are local too
    return FileResponse(p, media_type=kind, headers={"Cache-Control": "max-age=86400" if kind == "font/woff2" else "no-cache"})


# ---------------------------------------------------------------- health and settings
@app.get("/api/health")
def api_health(force: int = 0):
    return {"agents": health.snapshot(bool(force)), "adapter": adapter.name, "fixture": getattr(adapter, "is_fixture", False),
            "bind": f"{config.HOST}:{config.PORT}", "lifecycle": dict(lifecycle.STATE), "data": str(config.DATA)}


# ---------------------------------------------------------------- desktop lifecycle (used by the desktop shell)
on_shutdown_request = None        # set by run_studio.py: tells uvicorn to stop
_shutting = threading.Event()


def busy_sessions():
    return [{"id": sid, "title": (store.session(sid) or {}).get("title", "")}
            for sid, r in list(mgr.runners.items()) if r.active]


def shutdown_all(reason):
    """Cancel every running session (owned process trees are terminated), then stop the service.
    Completed work stays saved; cancelled sessions show as cancelled, never as completed."""
    if _shutting.is_set():
        return
    _shutting.set()
    for sid, r in list(mgr.runners.items()):
        if r.busy:
            try:
                r.ev("service.stopping", meta={"reason": reason, "note": "the app is closing: running agent calls are stopped"})
                r.cancel()
            except Exception:
                pass
    deadline = time.time() + 15
    while time.time() < deadline and any(r.busy for r in mgr.runners.values()):
        time.sleep(0.2)
    if on_shutdown_request:
        on_shutdown_request()


@app.get("/api/live")
def api_live():
    b = busy_sessions()
    return {"busy": b, "count": len(b)}


@app.post("/api/shutdown")
def api_shutdown(body: dict = None):
    threading.Thread(target=shutdown_all, args=("closed from the desktop app",), daemon=True).start()
    return {"ok": True, "cancelling": len(busy_sessions())}


@app.post("/api/agents/{agent}/check")
def api_check(agent: str):
    if agent not in config.AGENTS:
        raise HTTPException(404)
    tid = f"check-{agent}-{uuid.uuid4().hex[:6]}"
    events = []
    # 15-Nov: Kimi Code has no headless read-only mode (ask_peer refuses kimi --mode read), and Studio runs Kimi with
    # full access in every conversation (Tarek), so its connection check uses the same mode it really runs in.
    spec = CallSpec(agent=agent, brief={"objective": "Connection check. Reply with the single word READY. Do not use tools."},
                    task_id=tid, caller="studio-health", timeout_s=180, perm_mode="full" if agent == "kimi" else "read")
    h = adapter.start(spec, events.append)
    env = h.wait()
    model = next((e.get("model") for e in events if e.get("type") == "runtime.session"), None)
    ok = env.get("transport") == "ok" and "READY" in (env.get("result_text") or "").upper()
    return {"agent": agent, "connected": ok, "transport": env.get("transport"), "task_status": env.get("task_status"),
            "duration_s": env.get("duration_s"), "model_reported": model, "usage": env.get("usage"),
            "error": env.get("error") or (env.get("stderr_tail") or "")[-200:], "task_id": tid}


# ---------------------------------------------------------------- voice (local speech worker only)
@app.get("/api/voice/status")
def voice_status():
    st = load_settings()
    return {"worker": voice.worker_ok(), "worker_url": voice.WORKER, "chosen": st.get("voices") or config.DEFAULT_SETTINGS["voices"],
            "candidates": voice.CANDIDATES, "engine": st.get("voice_engine", "gemini"),
            "gemini_names": st.get("voice_gemini_names") or config.DEFAULT_SETTINGS["voice_gemini_names"],
            "gemini_voices": [{"id": n, "label": l} for n, l in voice.GEMINI_VOICES]}


@app.post("/api/voice/gemini_sample")
async def voice_gemini_sample(request: Request):
    """Settings preview of a Gemini voice, saying the agent's fixed sample line (no conversation content)."""
    d = await request.json()
    agent, name = d.get("agent"), d.get("name")
    if agent not in config.AGENTS or name not in {n for n, _ in voice.GEMINI_VOICES}:
        raise HTTPException(400, "unknown agent or voice")
    st = load_settings()
    try:
        wav = await asyncio.to_thread(voice.gemini_tts, voice.SAMPLE[agent], st.get("voice_gemini_model"), name)
    except Exception as ex:
        raise HTTPException(503, f"Gemini voice unavailable: {type(ex).__name__}")
    return Response(wav, media_type="audio/wav")


def _voice_call(fn, *a):
    try:
        return fn(*a)
    except voice.VoiceError as ex:
        raise HTTPException(503 if "not running" in str(ex) else 400, str(ex))


@app.get("/api/voice/preview/{agent}/{cid}")
def voice_preview(agent: str, cid: str):
    if agent not in config.AGENTS:
        raise HTTPException(404)
    return Response(_voice_call(voice.preview, agent, cid), media_type="audio/wav")


@app.post("/api/voice/redo/{agent}/{cid}")
def voice_redo(agent: str, cid: str):
    if agent not in config.AGENTS:
        raise HTTPException(404)
    _voice_call(voice.redo, agent, cid)
    return {"ok": True}


@app.post("/api/voice/speak")
async def voice_speak(request: Request):
    d = await request.json()
    agent = d.get("agent")
    if agent not in config.AGENTS:
        raise HTTPException(400, "unknown agent")
    st = load_settings()
    cid = (st.get("voices") or {}).get(agent) or config.DEFAULT_SETTINGS["voices"][agent]
    text = str(d.get("text") or "")
    # Egyptian diacritics via Gemini only when the SERVER can tie this text to an agent reply of a non-sensitive
    # conversation (by its task id; the conversation the page names is never trusted). Otherwise speech stays local.
    model, gemini = None, None
    if d.get("task_id"):
        tsid, stored = store.task_message(str(d["task_id"]))
        sess = store.session(tsid) if tsid else None
        piece = voice.flat(text)       # the page speaks a reply sentence by sentence: each piece must be part of it
        tripped = bool(sess) and any((t.get("outcome") or {}).get("sensitive_signals") for t in store.tasks(tsid))
        if sess and not sess.get("sensitive") and not tripped and stored and piece and piece in voice.flat(stored):
            if st.get("voice_egyptian_tashkeel"):
                model = st.get("voice_tashkeel_model")
            if st.get("voice_engine", "gemini") == "gemini":
                names = st.get("voice_gemini_names") or config.DEFAULT_SETTINGS["voice_gemini_names"]
                gemini = {"model": st.get("voice_gemini_model"), "name": names.get(agent) or "Charon"}
    wav, note = await asyncio.to_thread(_voice_call, voice.speak, agent, text, cid, model, gemini)
    return Response(wav, media_type="audio/wav", headers={"X-Tashkeel": note})


@app.post("/api/voice/listen")
async def voice_listen(file: UploadFile = File(...), session_id: str = Form(""), interim: int = Form(0)):
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "recording too long")
    st = load_settings()
    sess = store.session(session_id) if session_id else None
    tripped = bool(sess) and any((t.get("outcome") or {}).get("sensitive_signals") for t in store.tasks(session_id))
    use_gem = st.get("voice_engine", "gemini") == "gemini" and not (sess and (sess.get("sensitive") or tripped))
    fname = re.sub(r"[^\w.]", "_", file.filename or "speech.webm")
    model = st.get("voice_tashkeel_model") or "gemini-3.1-flash-lite"
    return await asyncio.to_thread(_voice_call, voice.listen_smart, data, fname, use_gem, model, bool(interim))


@app.post("/api/voice/ack")
async def voice_ack(request: Request):
    """Fast spoken Egyptian acknowledgement while the agents run in the background (never for sensitive sessions)."""
    d = await request.json()
    sid = str(d.get("session_id") or "")
    sess = store.session(sid) if sid else None
    tripped = bool(sess) and any((t.get("outcome") or {}).get("sensitive_signals") for t in store.tasks(sid))
    st = load_settings()
    if (sess and (sess.get("sensitive") or tripped)) or st.get("voice_engine", "gemini") != "gemini":
        return Response(status_code=204)
    names = st.get("voice_gemini_names") or config.DEFAULT_SETTINGS["voice_gemini_names"]
    try:
        wav, _ = await asyncio.to_thread(
            voice.quick_ack,
            str(d.get("text") or ""),
            st.get("voice_tashkeel_model") or "gemini-3.1-flash-lite",
            st.get("voice_gemini_model") or "gemini-3.8-flash-lite-tts",
            names.get("agy") or "Kore",
        )
    except Exception:
        return Response(status_code=204)
    return Response(wav, media_type="audio/wav")


@app.get("/api/models")
def get_models():
    return models.catalog()


@app.get("/api/settings")
def get_settings():
    return load_settings()


@app.get("/api/deepseek")
def deepseek_info():
    """10-Nov: the optional DeepSeek agent: installed, key saved (never the key itself), turned on, ready."""
    return config.deepseek_status()


@app.get("/api/kimi")
def kimi_info():
    """10-Nov: the Kimi member: CLI installed, API key saved (never the key itself), ready."""
    return config.kimi_status()


@app.get("/api/hermes")
def hermes_info():
    """10-Nov: the optional Hermes agent: installed, turned on, ready."""
    return config.hermes_status()


@app.put("/api/settings")
async def put_settings(request: Request):
    st = clean_settings(await request.json())
    SETTINGS_FILE.write_text(json.dumps(st, indent=1), encoding="utf-8")
    return st


@app.post("/api/route-preview")
async def route_preview(request: Request):
    d = await request.json()
    r = router.decide(d.get("request", ""), d.get("attachments") or [], d.get("mode", "auto"), d.get("coordinator", "auto"),
                      d.get("constraints", ""), d.get("acceptance", ""), auto_join=bool(load_settings().get("auto_join", True)),
                      unavailable=[a for a in config.AGENTS if mgr.limited(a)], roles=load_settings().get("roles"))
    r["planned_calls"] = router.planned_calls(r, load_settings())
    r["collab"] = r.get("pattern") == "group" and collab_request(d.get("request", ""), r.get("participants") or [])
    if r["collab"]:   # drafts + merge + checks
        r["planned_calls"] = 2 * len(r.get("participants") or [])
    r["estimate"] = store.time_estimate(r["pattern"])
    try:      # 09-Nov: a mode suggested only from measured evaluation trials; Tarek accepts or rejects it
        r["mode_hint"] = modehint.suggest(d.get("request", ""))
    except Exception:
        r["mode_hint"] = None
    return r


# ---------------------------------------------------------------- uploads and sources
@app.post("/api/uploads")
async def upload(file: UploadFile = File(...), session_hint: str = Form("new")):
    name = re.sub(r"[^\w.\- ]", "_", Path(file.filename or "file").name)[:120]
    d = config.DATA / "uploads" / time.strftime("%Y%m%d") / uuid.uuid4().hex[:8]
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    data = await file.read()
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "file larger than 50 MB")
    p.write_bytes(data)
    return {"path": str(p), "name": name, "bytes": len(data)}


@app.post("/api/sources/by-path")
async def source_by_path(request: Request):
    d = await request.json()
    p = Path(d.get("path", "")).resolve()
    roots = [Path(r).resolve() for r in load_settings()["approved_roots"]]
    if not p.is_file() or not any(str(p).lower().startswith(str(r).lower() + os.sep) for r in roots):
        raise HTTPException(403, "only files inside an approved root (Settings) can be attached by path")
    return {"path": str(p), "name": p.name, "bytes": p.stat().st_size}


OFFICE_EXT = (".xlsx", ".xls", ".docx", ".pptx", ".pdf")   # ask_peer cannot check these files' contents


def check_attachments(atts):
    roots = [config.DATA / "uploads"] + [Path(r) for r in load_settings()["approved_roots"]]
    out = []
    for a in atts or []:
        p = Path(a.get("path", "")).resolve()
        if not p.is_file() or not any(str(p).lower().startswith(str(r.resolve()).lower()) for r in roots):
            raise HTTPException(403, f"attachment outside uploads and approved roots: {p.name}")
        out.append({"path": str(p), "name": p.name, "bytes": p.stat().st_size})
    return out


# ---------------------------------------------------------------- sessions
@app.get("/api/sessions")
def list_sessions(q: str = "", status: str = "all"):
    out = []
    for s in store.sessions(q or None, status):
        out.append({k: s[k] for k in ("id", "title", "created", "updated", "status", "mode", "coordinator", "retention",
                                       "sensitive", "fixture", "content_available")} | {"pinned": int(s.get("pinned") or 0), "project": s.get("project") or ""})
    return out


@app.post("/api/sessions")
async def create_session(request: Request):
    d = await request.json()
    req = (d.get("request") or "").strip()
    if not req:
        raise HTTPException(400, "request is empty")
    mode = d.get("mode", "auto")
    coord = d.get("coordinator", "auto")
    if mode not in ("auto", "group", "team", "review", "discussion", "direct") or coord not in ("auto", *config.ALL_AGENTS):
        raise HTTPException(400, "invalid mode or coordinator")
    nat = None
    if d.get("native"):   # 12-Nov: a new "direct" conversation whose first call runs the chosen native item
        nat = _native_request(d, req, sess={"sensitive": bool(d.get("sensitive")), "settings": d.get("settings") or {},
                                            "retention": d.get("retention") or ("ephemeral" if d.get("sensitive") else "persist")})
        mode, coord = "direct", nat[0]["agent"]
        d = {**d, "attachments": nat[4]}
    wanted = [a for a in dict.fromkeys([coord, *router.mentions(req)]) if a in config.OPTIONAL_AGENTS]
    if wanted:   # 10-Nov: DeepSeek and Hermes never in a sensitive or memory-only conversation, and only when turned on
        sens = bool(d.get("sensitive"))
        eph = (d.get("retention") or ("ephemeral" if sens else "persist")) == "ephemeral"
        why = next((w for w in (config.optional_refusal(a, sens, eph) for a in wanted) if w), "")
        if why:
            raise HTTPException(409, why)
    if mode == "direct" and coord == "auto":
        coord = "auto"
    st = clean_settings(d.get("settings") or {}, session=True)
    st["spoken_first"] = bool(d.get("spoken"))      # first message said by voice: replies in spoken style
    title = None
    cn = d.get("continue_native")
    if cn:   # 08-Nov: continue a conversation Tarek had with this agent outside Agent Studio
        it = outside.item(str((cn or {}).get("agent") or ""), str((cn or {}).get("native_id") or ""))
        if not it:
            raise HTTPException(404, "that conversation is not in the agent's own history")
        mode, coord = "direct", it["agent"]
        st["continue_native"] = {k: it.get(k) for k in ("agent", "id", "title", "folder", "how")}
        title = ("↩ " + it["title"])[:80]
    # Modes without an enforced write boundary (Codex work, any full, Claude work + shell) need an explicit,
    # per-session acknowledgement: a dropdown default must never silently select them.
    unenforced = [f"{a} {m}" for a, m in st["modes"].items() if m == "full" or (a == "codex" and m == "work")]
    office = [Path(str(a.get("path") or a.get("name") or "")).name for a in (d.get("attachments") or [])
              if str(a.get("path") or a.get("name") or "").lower().endswith(OFFICE_EXT)]
    standing = bool(load_settings().get("full_access_standing", True))   # Tarek 02-Nov: no acknowledgement, files allowed
    if office and (unenforced or st.get("web")) and not standing:
        # ask_peer never sends an Excel/Word/PowerPoint/PDF file (contents cannot be checked) to an agent without an
        # enforced boundary or with web search: say so before anything runs instead of stopping at the first call.
        who = ", ".join(config.AGENT_LABEL[x.split()[0]] for x in unenforced) or "the agents"
        raise HTTPException(400, f"{', '.join(office)} cannot go to {who} with "
                                 + (("full access" if any(x.endswith(" full") for x in unenforced) else "Codex in its own "
                                     "folder") if unenforced else "web search on") + ": Excel, Word, PowerPoint and PDF "
                                 "files only go to agents set to read only or (Claude and agy) their own folder. Change that "
                                 "in Options, or remove the file.")
    if unenforced and not d.get("unenforced_ack") and not standing:
        raise HTTPException(400, f"{', '.join(unenforced)} has no enforced write boundary. Tick the acknowledgement for "
                                 "this session, or use read mode (enforced for all three agents).")
    st["unenforced_ack"] = bool(unenforced)
    st["sensitive_authorization"] = (d.get("sensitive_authorization") or "").strip()[:300]
    st["external_authorization"] = (d.get("external_authorization") or "").strip()[:300]
    # Sensitive sessions keep nothing in the agents' own histories unless Tarek explicitly authorises durable storage.
    st["native_history_authorization"] = (d.get("native_history_authorization") or "").strip()[:300]
    sensitive = bool(d.get("sensitive")) or bool(st["sensitive_authorization"])
    retention = d.get("retention") if d.get("retention") in ("persist", "ephemeral") else None
    if sensitive and retention == "persist" and not d.get("persistence_approved"):
        retention = "ephemeral"
    project = " ".join(str(d.get("project") or "").split())[:60]
    if nat:
        st["native_start"] = {k: nat[0].get(k) for k in ("id", "name", "title", "kind", "agent", "status", "token")}
    sid = mgr.create(req, mode, coord, d.get("constraints", ""), d.get("acceptance", ""),
                     check_attachments(d.get("attachments")), st, sensitive, retention, title=title,
                     confirmed=bool(d.get("confirmed")), start=not project and not nat)
    if project:   # 09-Nov: filed under its project BEFORE the first call, so the project's scope and references apply
        store.set_session_meta(sid, project=project)
    if nat:       # the first call runs the native item exactly as written, not the "direct" template
        getattr(mgr, "_pending_start", {}).pop(sid, None)
        try:
            mgr.runner(sid).post_native(nat[0], nat[1], nat[3], nat[2], first=True)
        except ValueError as ex:
            raise HTTPException(409, str(ex))
        capabilities.record_use(nat[0]["id"])
    elif project:
        mgr.begin(sid)
    return {"id": sid}


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    # live state FIRST: a run writes its outcome before it stops being busy, so "not busy" read here guarantees the
    # outcome read next is the final one (reading the outcome first could pair an old outcome with "not busy")
    r = mgr.runners.get(sid)
    live = {"busy": bool(r and r.active), "paused": bool(r and r.paused),
            "mandate": r.mandate_view() if r else None,
            "stop": (dict(r.stop_state) if r and r.stop_state else None),
            "queued_messages": [{"target": m["target"], "kind": m["kind"], "seq": m["event_seq"]} for m in (r.inbox if r else [])]}
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    if s.get("routing"):
        s["routing"]["members"] = router.members(s["routing"], bool(s.get("sensitive")), config.native_auth(s["settings"]),
                                                 s.get("retention") == "ephemeral")
    s["settings"] = {k: v for k, v in s["settings"].items() if k not in ("sensitive_authorization", "external_authorization",
                                                                           "native_history_authorization")} | {
        "sensitive_authorized": bool(s["settings"].get("sensitive_authorization")),
        "external_authorized": bool(s["settings"].get("external_authorization")),
        "native_history_authorized": bool(s["settings"].get("native_history_authorization"))}
    s["tasks"] = store.tasks(sid)
    s["artifacts"] = store.artifacts(sid)
    s["proposals"] = store.proposals(sid)
    s["brief"] = store.brief(sid)
    s["brief_versions"] = store.brief_versions(sid)
    s["original_brief"] = store.brief(sid, 1)
    s["last_seq"] = store.last_seq(sid)
    s["live"] = live
    return s


# ---------------------------------------------------------------- project references, privacy, scopes (09-Nov)
references.bind(store)


@app.get("/api/privacy")
def get_privacy():
    """What a sensitive conversation actually guarantees, area by area (studio/privacy.py)."""
    return privacy.guarantees()


@app.get("/api/projects/{project}/scope")
def get_scope(project: str):
    sc = scopes.for_project(load_settings(), project)
    return {"project": project, "scope": sc,
            "enforcement": [{"part": p, "value": v, "how": h} for p, v, h in scopes.enforcement(sc)]}


# 11-Nov (Tarek: "اضف ليهم تاريخ اخر نسخة SAP معتمدين عليها فى المعلومات"): the SAP extract in use = the newest
# "master sheet DD-MM-YYYY.xlsx" in his SAP folder, by the date in its name. Only the name, date and path are used.
SAP_DIR = Path(os.environ.get("STUDIO_SAP_DIR") or r"D:\Consultant Projects\Floward\_10_SAP_SuccessFactors")
_SAP_RX = re.compile(r"^master sheet[ _-]*(\d{1,2})[-.]?(\d{1,2})[-.]?(\d{4})\.xlsx$", re.I)


def sap_baseline():
    import datetime
    best = None
    try:
        names = os.listdir(SAP_DIR)
    except OSError:
        return None
    for n in names:
        m = _SAP_RX.match(n)
        if not m:
            continue
        try:
            day = datetime.date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            continue
        if not best or day > best[0]:
            best = (day, n)
    if not best:
        return None
    return {"date": best[0].strftime("%d-%b-%Y"), "file": best[1], "path": str(SAP_DIR / best[1])}


def _sap_reference():
    b = sap_baseline()
    return b and {"kind": "data baseline", "name": f"SAP master sheet of {b['date']} (the latest extract: employee facts come from "
                  "this one; say this date when you quote headcount, grades or departments)", "path": b["path"],
                  "version": b["date"], "status": "current", "source": "SAP SuccessFactors extract", "date": b["date"],
                  "applies_to": "Floward employee data", "content": ""}


references.baseline_provider = _sap_reference


@app.post("/api/improve")
async def improve_request(request: Request):
    """12-Nov: "Improve request" on the new-task box: a clearer structured version for Tarek to accept or edit."""
    d = await request.json()
    try:
        text, by = await asyncio.to_thread(__import__("studio.improve", fromlist=["rewrite"]).rewrite, adapter,
                                           d.get("text") or "", 120, mgr.slots.get("codex"))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    except RuntimeError as ex:
        return JSONResponse({"error": "failed", "detail": str(ex)}, status_code=502)
    return {"text": text, "by": by}


@app.get("/api/library")
def library():
    """Everything agents rely on as reference, in one place (Tarek's own screen only)."""
    refs = references.list_all()
    return {"sap": sap_baseline(), "references": refs, "house_rules": __import__("studio.houserules", fromlist=["BRIEF"]).BRIEF,
            "conflicts": {p: references.conflicts(p) for p in sorted({r["project"] for r in refs})},
            "projects": [p.get("name") for p in (load_settings().get("projects") or []) if p.get("name")]}


@app.post("/api/sessions/{sid}/reference")
async def save_reference(sid: str, request: Request):
    """11-Nov: Tarek saves a final answer as a reference himself (general or the conversation's project)."""
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    if s.get("sensitive") or s.get("retention") == "ephemeral":
        return JSONResponse({"error": "sensitive", "detail": "a sensitive or memory-only conversation is never stored as a "
                             "reference"}, status_code=409)
    d = await request.json()
    scope = d.get("scope") or references.GLOBAL
    if scope != references.GLOBAL and scope != (s.get("project") or "").strip():
        raise HTTPException(400, "scope must be general or this conversation's project")
    try:
        r = references.create(scope, kind=d.get("kind") or "decision", title=d.get("title"),
                              content=PEER_BLOCK_RX.sub("", str(d.get("content") or "")).strip(),
                              source=f"saved by Tarek in Agent Studio: {s.get('title') or sid}",
                              ref_date=time.strftime("%d-%b-%Y"))
    except (ValueError, KeyError) as ex:
        raise HTTPException(400, str(ex))
    taskstate.forget()
    store.add_event(sid, "reference.saved", sender="you", meta={"reference_id": r["id"], "project": scope})
    return r


@app.get("/api/projects/{project}/references")
def list_refs(project: str):
    return {"references": references.list_project(project), "conflicts": references.conflicts(project)}


@app.post("/api/projects/{project}/references")
async def add_ref(project: str, request: Request):
    """Only Tarek's own screen reaches this (token + same origin): agents cannot promote their conclusions to references."""
    d = await request.json()
    try:
        r = references.create(project, kind=d.get("kind") or "document", title=d.get("title"), content=d.get("content") or "",
                              path=d.get("path") or "", source=d.get("source") or "", ref_date=d.get("date") or "",
                              version=d.get("version") or "", applies_to=d.get("applies_to") or "",
                              topic=d.get("topic") or "", supersedes=d.get("supersedes") or None,
                              status=d.get("status") or "current")
    except (ValueError, KeyError) as ex:
        raise HTTPException(400, str(ex))
    taskstate.forget()
    return r


@app.put("/api/references/{rid}")
async def edit_ref(rid: str, request: Request):
    d = await request.json()
    try:
        r = references.update(rid, **d)
    except KeyError:
        raise HTTPException(404)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    taskstate.forget()
    return r


@app.post("/api/references/{rid}/supersede")
async def supersede_ref(rid: str, request: Request):
    d = await request.json()
    try:
        r = references.supersede(rid, d.get("by"))
    except KeyError:
        raise HTTPException(404)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    taskstate.forget()
    return r


# ---------------------------------------------------------------- branches: explore alternatives (09-Nov)
@app.post("/api/sessions/{sid}/branch")
async def make_branch(sid: str, request: Request):
    """A new conversation that starts from this one at event `seq` with that point's task state (instructions, decisions,
    references, files). The main path is untouched; nothing in it is overwritten."""
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    d = await request.json()
    seq = int(d.get("seq") or store.last_seq(sid))
    label = " ".join(str(d.get("label") or "").split())[:60] or "alternative"
    req = str(d.get("request") or "").strip()
    if not req:
        raise HTTPException(400, "say what this alternative should explore")
    st = clean_settings(d.get("settings") or {}, session=True)
    nid = mgr.create(req, d.get("mode") or "auto", d.get("coordinator") or "auto", "", d.get("acceptance") or "",
                     check_attachments(d.get("attachments")), st, bool(s.get("sensitive")), None,
                     title=("\u2442 " + label + ": " + (s.get("title") or ""))[:80], confirmed=bool(d.get("confirmed")),
                     start=False)
    store.set_branch(nid, sid, seq, label)
    if s.get("project"):
        store.set_session_meta(nid, project=s["project"])
    store.add_event(nid, "branch.created", sender="you", meta={"parent": sid, "at_seq": seq, "label": label})
    store.add_event(sid, "branch.started", sender="you", meta={"branch": nid, "at_seq": seq, "label": label})
    taskstate.forget(nid)
    mgr.begin(nid)
    return {"id": nid}


@app.get("/api/sessions/{sid}/branches")
def list_branches(sid: str):
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    root = s.get("parent_id") or sid
    out = []
    for b in [root] + store.branches(root):
        x = store.session(b)
        if x:
            out.append({"id": b, "title": x["title"], "status": x["status"], "main": b == root,
                        "label": x.get("branch_label") or ("main path" if b == root else ""), "at_seq": x.get("branch_seq"),
                        "final_task": (x.get("outcome") or {}).get("final_task")})
    return {"main": root, "branches": out}


def _final_artifact(sid):
    return next((a for a in sorted(store.artifacts(sid), key=lambda a: -a["version"]) if a["name"] == "final_result.md"), None)


@app.post("/api/sessions/{sid}/branches/compare")
async def compare_branches(sid: str, request: Request):
    """Compare alternatives on shared criteria: a real agent compares the final results side by side (a new direct
    conversation, so neither path is changed)."""
    d = await request.json()
    ids = [x for x in (d.get("ids") or []) if store.session(x)]
    crit = [str(c).strip() for c in (d.get("criteria") or []) if str(c).strip()][:12]
    if len(ids) < 2 or not crit:
        raise HTTPException(400, "pick at least two paths and at least one criterion")
    atts = []
    for x in ids:
        fin = _final_artifact(x)
        if not fin:
            raise HTTPException(409, f"'{store.session(x)['title']}' has no final result yet")
        atts.append({"path": fin["path"], "name": f"{(store.session(x).get('branch_label') or 'main path')}.md"})
    req = ("Compare these alternative results (one file per path) against the SAME criteria. For each criterion give a short "
           "verdict per path with the evidence (quote or cite the line). Do not pick an overall winner from speed or "
           "agreement; say where the evidence is thin. Criteria:\n" + "\n".join(f"- {c}" for c in crit))
    sens = any(store.session(x).get("sensitive") for x in ids)   # never move sensitive content into a kept conversation
    nid = mgr.create(req, "direct", d.get("agent") or "claude", "", "\n".join(crit), atts,
                     clean_settings({}, session=True), sens, "ephemeral" if sens else None,
                     title="\u2442 comparison of alternatives", confirmed=True)
    store.add_event(nid, "branch.compare", sender="you", meta={"paths": ids, "criteria": crit})
    return {"id": nid}


@app.post("/api/sessions/{sid}/adopt")
async def adopt_branch(sid: str, request: Request):
    """Adopt a whole alternative or selected parts into this (main) path: it becomes a PROPOSAL here, with provenance;
    nothing is decided until Tarek approves it."""
    d = await request.json()
    src = store.session(d.get("from") or "")
    if not store.session(sid) or not src:
        raise HTTPException(404)
    if src.get("sensitive") and not store.session(sid).get("sensitive"):
        raise HTTPException(409, "the alternative is a sensitive conversation; its content cannot be adopted into a kept one")
    parts = str(d.get("parts") or "").strip()
    fin = _final_artifact(src["id"])
    e = store.add_event(sid, "branch.adopt_proposed", sender="you", meta={
        "from": src["id"], "from_title": src["title"], "label": src.get("branch_label"), "parts": parts or "all",
        "artifact": fin and {"id": fin["id"], "version": fin["version"], "sha256": fin["sha256"]}, "has_body": True},
        body={"text": ("Adopt from '" + (src.get("branch_label") or src["title"]) + "': " + (parts or "the whole alternative"))})
    ev = store.events(sid, after=e["seq"] - 1, limit=1)[0]
    title = ("Adopt " + (("these parts: " + parts) if parts else "the whole alternative") + " from '"
             + (src.get("branch_label") or src["title"]) + "'")[:480]
    try:
        p = store.add_proposal(sid, ev["id"], title, "you", None)
    except Exception as ex:
        raise HTTPException(400, str(ex))
    return {"proposal": p, "provenance": {"from": src["id"], "artifact": fin and fin["id"]}}


# ---------------------------------------------------------------- reviews bound to exact versions (09-Nov)
@app.get("/api/sessions/{sid}/reviews")
def get_reviews(sid: str):
    if not store.session(sid):
        raise HTTPException(404)
    return {"files": reviews.view(store, sid)}


# ---------------------------------------------------------------- what the team knows (task state, 09-Nov)
@app.get("/api/sessions/{sid}/state")
def get_state(sid: str, upto: int = 0, scope: str = ""):
    """The shared task state (studio/taskstate.py). scope=blind|chat|full also returns the exact text such a call gets."""
    if not store.session(sid):
        raise HTTPException(404)
    st = taskstate.build(store, sid, upto or None)
    out = dict(st, summary=taskstate.summary(st))
    if scope in ("blind", "chat", "full"):
        out["rendered"] = taskstate.render(st, scope)
    return out


@app.post("/api/sessions/{sid}/state/items")
async def edit_state(sid: str, request: Request):
    """Tarek marks one of his instructions: supersede (by a later one), withdraw, restore, edit (new wording, the old one
    stays in its history) or standing (applies to everything from now on). Never deletes what he wrote."""
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    d = await request.json()
    act, seq = d.get("action"), d.get("seq")
    if act not in taskstate.EDIT_ACTIONS or not isinstance(seq, int):
        raise HTTPException(400, "action must be one of " + ", ".join(taskstate.EDIT_ACTIONS) + " with a message number")
    st = taskstate.build(store, sid)
    if not any(i["seq"] == seq for i in st["instructions"]):
        raise HTTPException(404, "that message is not one of your instructions in this conversation")
    text = str(d.get("text") or "").strip()[:8000]
    if act == "edit" and not text:
        raise HTTPException(400, "the new wording is empty")
    by = d.get("by_seq") if isinstance(d.get("by_seq"), int) else None
    e = store.add_event(sid, "state.edited", kind="user", sender="you",
                        meta={"target_seq": seq, "action": act, "by_seq": by, "value": bool(d.get("value", True)),
                              "has_body": True},
                        body={"text": text if act == "edit" else "", "reason": str(d.get("reason") or "")[:500]})
    taskstate.forget(sid)
    return {"ok": True, "seq": e["seq"], "summary": taskstate.summary(taskstate.build(store, sid))}


# ---------------------------------------------------------------- conversations held outside Agent Studio (08-Nov)
def _studio_native_ids():
    with store.lock:
        return [r[0] for r in store.meta.execute("SELECT DISTINCT native_id FROM native_threads").fetchall()]


@app.get("/api/outside")
def outside_list(agent: str = "", q: str = "", automated: int = 0):
    """Tarek's conversations with each agent outside Studio, read from the agents' own histories (read-only)."""
    if agent and agent not in config.AGENTS:
        raise HTTPException(400, "unknown agent")
    return outside.items(_studio_native_ids(), agent or None, q.strip()[:200], bool(automated))


@app.get("/api/outside/{agent}/{nid}")
def outside_one(agent: str, nid: str):
    it, turns = outside.turns(agent, nid, 30)
    if not it:
        raise HTTPException(404, "not in the agent's own history")
    return {"item": {k: v for k, v in it.items() if k != "path"},
            "turns": [dict(t, text=t["text"][:6000]) for t in turns]}


@app.get("/api/sessions/{sid}/native")
def get_native(sid: str):
    """Agent history panel: each agent's own conversations for this Studio session (ids, existence, how to open)."""
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    agents = {}
    for n in store.natives(sid):
        loc = native.locate(n["agent"], n["native_id"])
        agents.setdefault(n["agent"], []).append({
            "native_id": n["native_id"], "kind": n["kind"], "label": n["label"], "calls": len(n["task_ids"]),
            "task_ids": n["task_ids"], "created": n["created"], "last_used": n["last_used"], "source": n["source"],
            "folder": n["folder"], "folder_exists": bool(n["folder"]) and Path(n["folder"]).exists(),
            "saved_natively": bool(loc), "transcript": loc["path"] if loc else None,
            "status": "saved in the agent's own history" if loc else
                      "not found in the agent's history (removed by its own retention, or never saved)",
            "where": native.WHERE[n["agent"]], "commands": native.commands(n["agent"], n["native_id"]),
            "continuation": n["continuation"]})
    sensitive = bool(s["sensitive"])
    native_on = not sensitive or bool((s["settings"] or {}).get("native_history_authorization"))
    agy_on = bool(config.native_auth(s["settings"] or {}))
    return {"agents": agents, "studio_history": "saved in Agent Studio" if s["retention"] == "persist" else
            "ephemeral: kept in memory only, lost when the app closes",
            "native_history": "on: each agent keeps its own copy" if native_on else
            ("off for this sensitive session for Claude and Codex; agy keeps its own copy (your standing authorization, "
             "it cannot run without one)" if agy_on else
             "off for this sensitive session: agents keep no copy (agy cannot run without one, so it is not used)"),
            "export": f"/api/sessions/{sid}/export?format=md",
            "retention_note": "Each agent applies its own retention to its copy (Claude Code: 30 days by default). Studio's "
                              "transcript export is the durable copy."}


@app.post("/api/sessions/{sid}/native/open")
async def open_native(sid: str, request: Request):
    """Open one of THIS session's recorded native conversations in the agent's own terminal interface.
    Not a shell endpoint: fixed executables, the id must be a UUID recorded for this session and agent."""
    d = await request.json()
    agent, nid, variant = d.get("agent"), d.get("native_id"), d.get("variant", "open")
    if agent not in config.AGENTS or variant not in ("open", "copy") or not isinstance(nid, str) or not native.UUID.match(nid):
        raise HTTPException(400, "invalid request")
    if not any(n["agent"] == agent and n["native_id"] == nid for n in store.natives(sid)):
        raise HTTPException(404, "that conversation is not recorded for this session")
    try:
        argv = native.open_in_terminal(agent, nid, variant)
    except (ValueError, FileNotFoundError) as ex:
        raise HTTPException(400, str(ex))
    store.add_event(sid, "native.opened", sender="you", meta={"agent": agent, "native_id": nid, "variant": variant,
                    "note": "opened in a new terminal window with the agent's normal interactive permissions"})
    shown = [Path(x).name if x.lower().endswith((".exe", ".cmd")) else x for x in argv]
    return {"ok": True, "command": " ".join(shown)}


@app.get("/api/sessions/{sid}/events")
def get_events(sid: str, after: int = 0):
    if not store.session(sid):
        raise HTTPException(404)
    return store.events(sid, after)


@app.get("/api/sessions/{sid}/stream")
async def stream(sid: str, request: Request, after: int = 0, limit: int = 0):
    """SSE. Resumes after Last-Event-ID (or ?after=), so reconnects never duplicate events. ?limit=N closes after N
    events (used by tests and one-shot clients; browsers leave it unset)."""
    if not store.session(sid):
        raise HTTPException(404)
    last = int(request.headers.get("last-event-id") or after or 0)

    async def gen():
        nonlocal last
        yield "retry: 2000\n\n"
        idle, sent = 0, 0
        while True:
            if await request.is_disconnected():
                break
            evs = store.events(sid, last, limit=500)
            for e in evs:
                last = e["seq"]
                sent += 1
                yield f"id: {e['seq']}\nevent: studio\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
                if limit and sent >= limit:
                    return
            if not evs:
                idle += 1
                if idle % 30 == 0:
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.4)
            else:
                idle = 0
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/sessions/{sid}/messages")
async def post_message(sid: str, request: Request):
    d = await request.json()
    if not store.session(sid):
        raise HTTPException(404)
    target = d.get("target", "coordinator")
    kind = d.get("kind", "message")
    if target not in ("coordinator", "all", *config.ALL_AGENTS) or kind not in ("message", "source", "correction", "constraint", "question", "note"):
        raise HTTPException(400, "invalid target or kind")
    wanted = [a for a in dict.fromkeys([target, *router.mentions(d.get("text") or "")]) if a in config.OPTIONAL_AGENTS]
    if kind != "note" and wanted:
        ss = store.session(sid)
        why = next((w for w in (config.optional_refusal(a, bool(ss.get("sensitive")), ss.get("retention") == "ephemeral")
                                for a in wanted) if w), "")
        if why:
            raise HTTPException(409, why)
    text = (d.get("text") or "").strip()
    if d.get("native"):   # 12-Nov: the "/" menu: one call that runs the agent's own skill, command or MCP server
        return _post_native(sid, d, text)
    if kind == "note":   # hold mode: saved in the conversation, NO agent is called; it goes out with the next real message
        if d.get("attachments"):
            raise HTTPException(400, "attach files to a real message, not to a note")
        if not text:
            raise HTTPException(400, "empty note")
        e = mgr.runner(sid).post_note(text, spoken=bool(d.get("spoken")))
        return {"seq": e["seq"], "note": True}
    at = router.mentions(text)
    if at:   # an @mention decides who receives the message, whatever the To chip says
        target = at[0] if len(at) == 1 else ",".join(at)
    atts = check_attachments(d.get("attachments"))
    if atts:
        b = store.brief(sid)
        nb = {k: v for k, v in b.items() if k != "version"}
        nb["attachments"] = (nb.get("attachments") or []) + atts
        store.put_brief(sid, b["version"] + 1, nb)
        store.add_event(sid, "source.added", sender="you", meta={"files": [a["name"] for a in atts], "brief_version": b["version"] + 1})
        text = (text + "\n" if text else "") + "New source file(s) attached: " + ", ".join(a["name"] for a in atts)
    if not text:
        raise HTTPException(400, "empty message")
    e = mgr.runner(sid).post_user(target, kind, text, d.get("reply_to"), spoken=bool(d.get("spoken")))
    return {"seq": e["seq"]}


# ---------------------------------------------------------------- the "/" menu (12-Nov): native skills, commands, MCP
@app.get("/api/capabilities")
def get_capabilities(agent: str = "", kind: str = "", q: str = "", context: str = "", category: str = "",
                     ready: int = 0, limit: int = 60):
    if len(q) > 200 or len(context) > 4000:
        raise HTTPException(400, "the search text is too long")
    if category and category not in capabilities.CATEGORIES:
        raise HTTPException(400, "unknown category")
    return capabilities.query(agent, kind, q, context, category, bool(ready), limit)


@app.post("/api/capabilities/refresh")
def refresh_capabilities():
    snap = capabilities.refresh()
    return {"ok": True, "total": len(snap["items"]), "generated": snap["generated"], "errors": snap["errors"]}


@app.post("/api/capabilities/favorite")
async def favorite_capability(request: Request):
    d = await request.json()
    cid = str(d.get("id") or "")
    if not capabilities.item(cid):
        raise HTTPException(404, "that skill or tool is not available any more")
    return {"favorites": capabilities.set_favorite(cid, bool(d.get("on", True)))}


def _native_request(d, text, agent_ok=None, sess=None):
    """Resolve {native: {id, args}} -> (item, prompt, allow_mcp, display text, attachments). Refuses (409) an item that
    is not ready (needs setup / not supported); an unverified one runs and stays labelled."""
    n = d.get("native")
    if not isinstance(n, dict):
        raise HTTPException(400, "native must be {id, args}")
    it = capabilities.item(str(n.get("id") or ""))
    if not it:
        raise HTTPException(404, "that skill or tool is not available any more")
    ok, why = capabilities.runnable(it)
    if not ok:
        raise HTTPException(409, why)
    if it["agent"] in config.OPTIONAL_AGENTS:
        why = config.optional_refusal(it["agent"])
        if why:
            raise HTTPException(409, why)
    if agent_ok is not None and not agent_ok(it["agent"]):
        raise HTTPException(409, f"{config.AGENT_LABEL[it['agent']]} is not a member of this conversation")
    if sess and sess.get("sensitive"):
        # 12-Nov: refuse up front what ask_peer would refuse after the message is already in the conversation
        lab = config.AGENT_LABEL[it["agent"]]
        if it["agent"] in config.OPTIONAL_AGENTS:
            why = config.optional_refusal(it["agent"], True, sess.get("retention") == "ephemeral")
            if why:
                raise HTTPException(409, f"{lab} cannot run in this sensitive conversation ({why})")
        if it["agent"] in ("agy", "hermes", "kimi", "deepseek") and not config.native_auth(sess.get("settings") or {}, it["agent"]):
            raise HTTPException(409, f"{lab} always keeps its own history, and this sensitive conversation has no history "
                                     "authorization for it. Allow it in the conversation options, or use Claude or Codex.")
    args = str(n.get("args") if n.get("args") is not None else "").strip()[:20000]
    atts = check_attachments(d.get("attachments"))
    if atts:   # the files go with the command as their paths, in Tarek's own words
        args = (args + "\n\n" if args else "") + "Files: " + "; ".join(str(a.get("path") or a.get("name")) for a in atts)
    if it["kind"] == "mcp" and not args:
        raise HTTPException(400, f"write what {config.AGENT_LABEL[it['agent']]} should do with {it['name']}")
    prompt, allow = capabilities.prompt_for(it, args)
    return it, prompt, allow, (text or prompt), atts


def _post_native(sid, d, text):
    s = store.session(sid)
    r = mgr.runner(sid)
    it, prompt, allow, display, atts = _native_request(d, text, agent_ok=lambda a: a in r.members_now(), sess=s)
    if atts:
        b = store.brief(sid)
        nb = {k: v for k, v in b.items() if k != "version"}
        nb["attachments"] = (nb.get("attachments") or []) + atts
        store.put_brief(sid, b["version"] + 1, nb)
        store.add_event(sid, "source.added", sender="you", meta={"files": [a["name"] for a in atts], "brief_version": b["version"] + 1})
    try:
        e = r.post_native(it, prompt, display, allow)
    except ValueError as ex:
        raise HTTPException(409, str(ex))
    capabilities.record_use(it["id"])
    return {"seq": e["seq"], "native": {"id": it["id"], "agent": it["agent"], "status": it["status"]},
            "sensitive": bool(s.get("sensitive"))}


@app.post("/api/sessions/{sid}/messages/{seq}/withdraw")
async def withdraw_message(sid: str, seq: int):
    """12-Nov: take back a queued message before any agent received it."""
    if not store.session(sid):
        raise HTTPException(404)
    ok, why = mgr.runner(sid).withdraw_user(seq)
    if not ok:
        raise HTTPException(409 if why == "already_sent" else 404,
                            "an agent already received it" if why == "already_sent" else "that message is not waiting")
    return {"ok": True}


@app.patch("/api/sessions/{sid}/settings")
async def update_session_settings(sid: str, request: Request):
    """Tarek changes a conversation while it runs: per-agent access, model/effort, web search. Applies from the next
    agent call; calls already running keep what they started with. Modes without an enforced write boundary need the
    same explicit acknowledgement as at start."""
    d = await request.json()
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    st = copy.deepcopy(s.get("settings") or {})
    changed = []
    if st.get("modes") != config.FULL_MODES:   # 08-Nov: every conversation has full access; older ones are brought up
        st["modes"], st["unenforced_ack"] = dict(config.FULL_MODES), True
    if isinstance(d.get("agent_models"), dict):
        own = copy.deepcopy(st.get("agent_models") or config.DEFAULT_SETTINGS["agent_models"])
        for a, v in d["agent_models"].items():
            if a in config.ALL_AGENTS and isinstance(v, dict):
                m, e = str(v.get("model") or "").strip(), str(v.get("effort") or "").strip()
                try:
                    models.validate(m, e)
                except ValueError as ex:
                    raise HTTPException(400, f"{config.AGENT_LABEL[a]}: {ex}")
                old = own.get(a) or {}
                if (old.get("model") or "", old.get("effort") or "") != (m, e):
                    own[a] = {"model": m, "effort": e}
                    changed.append(f"{config.AGENT_LABEL[a]}: {m or 'model as in Settings'}, {e or 'effort as in Settings'}")
        st["agent_models"] = own
    if "web" in d and bool(d["web"]) != bool(st.get("web")):
        st["web"] = bool(d["web"])
        changed.append("web search " + ("allowed" if st["web"] else "off"))
    if d.get("max_calls_hard") not in (None, ""):
        cap = max(1, min(int(d["max_calls_hard"]), 80))
        if cap != int(st.get("max_calls_hard") or load_settings().get("max_calls_hard", 40)):
            st["max_calls_hard"] = cap
            changed.append(f"call limit for this conversation: {cap}")
    if changed:
        store.update_session(sid, settings=st)
        store.add_event(sid, "settings.changed", sender="you", meta={"changes": changed,
                        "note": "applies from the next agent call; calls already running keep their settings"})
    return {"changed": changed}


@app.post("/api/sessions/{sid}/mode")
async def change_mode(sid: str, request: Request):
    """10-Nov (Tarek: "هل بالامكان اضافة امكانية التعديل حتي اثناء الجلسات"): change the way of working inside a
    conversation; his next message runs in it."""
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    d = await request.json()
    mode, coord = d.get("mode", "auto"), d.get("coordinator", "auto")
    if mode not in ("auto", "group", "team", "review", "discussion", "direct") or coord not in ("auto", *config.ALL_AGENTS):
        raise HTTPException(400, "invalid mode or coordinator")
    if coord in config.OPTIONAL_AGENTS:
        why = config.optional_refusal(coord, bool(s.get("sensitive")), s.get("retention") == "ephemeral")
        if why:
            raise HTTPException(409, why)
    try:
        route = mgr.change_mode(sid, mode, coord)
    except ValueError as ex:
        raise HTTPException(409, str(ex))
    return {"pattern": route["pattern"], "coordinator": route["coordinator"], "participants": route["participants"]}


@app.post("/api/sessions/{sid}/brief")
async def update_brief(sid: str, request: Request):
    d = await request.json()
    v = mgr.runner(sid).update_brief(d.get("constraints"), d.get("acceptance"))
    return {"version": v}


@app.post("/api/sessions/{sid}/control")
async def control(sid: str, request: Request):
    d = await request.json()
    act = d.get("action")
    r = mgr.runner(sid)
    if act == "pause":
        r.pause()
    elif act == "resume":
        r.resume()
    elif act == "cancel":
        r.cancel()
    elif act == "synthesize":
        r.request_synthesis()
    elif act == "recheck":      # 09-Nov: verify the current final version again (reviews are bound to exact content)
        if r.busy or r.stopping:
            raise HTTPException(409, "the conversation is busy or stopping; check again when it is idle")
        r.start(recheck=True)
    elif act == "stop_mandate":
        r.stop_mandate()
    elif act == "confirm":
        mgr.confirm(sid)
    else:
        raise HTTPException(400, "unknown action")
    return {"ok": True}


@app.post("/api/sessions/{sid}/steer")
async def steer(sid: str, request: Request):
    """Tarek redirects the running standing mandate without ending it (only while it runs)."""
    d = await request.json()
    if not store.session(sid):
        raise HTTPException(404)
    target = d.get("target") or "all"
    if target not in ("all", *config.AGENTS):
        raise HTTPException(400, "invalid target")
    try:
        e = mgr.runner(sid).steer(d.get("text") or "", target, interrupt=bool(d.get("interrupt", True)))
    except ValueError as ex:
        raise HTTPException(409, str(ex))
    return {"seq": e["seq"]}


@app.post("/api/sessions/{sid}/tasks/{task_id}/retry")
async def retry_task(sid: str, task_id: str, request: Request):
    """Run ONE stopped or failed agent call again (same agent, or another one Tarek picks) without restarting the
    conversation; the redone work then updates the final answer."""
    if not store.session(sid):
        raise HTTPException(404)
    d = await request.json()
    agent = d.get("agent") or None
    if agent is not None and agent not in config.AGENTS:
        raise HTTPException(400, "unknown agent")
    try:
        spec = mgr.runner(sid).retry(task_id, agent)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "agent": spec["agent"]}


@app.post("/api/sessions/{sid}/tasks/{task_id}/stop")
async def stop_reply(sid: str, task_id: str):
    if not store.session(sid):
        raise HTTPException(404)
    try:
        mgr.runner(sid).stop_reply(task_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/sessions/{sid}/tasks/{task_id}/retry-reply")
async def retry_reply(sid: str, task_id: str):
    if not store.session(sid):
        raise HTTPException(404)
    try:
        agent = mgr.runner(sid).retry_reply(task_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "agent": agent}


@app.get("/api/agents/limits")
def agent_limits():
    """Agents currently out of quota, with the reset time their provider gave."""
    return {a: {"until": v["until"], "note": v["note"]} for a in config.AGENTS if (v := mgr.limited(a))}


@app.delete("/api/agents/limits/{agent}")
def clear_agent_limit(agent: str):
    """Tarek upgraded the plan or the quota came back early: use this agent again right away."""
    if agent not in config.AGENTS:
        raise HTTPException(404)
    mgr.clear_limit(agent)
    return {"ok": True}


@app.get("/api/sessions/{sid}/export")
def export(sid: str, format: str = "md"):
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    evs = store.events(sid)
    if format == "json":
        data = {"session": s, "brief_versions": [store.brief(sid, v) for v in store.brief_versions(sid)],
                "tasks": store.tasks(sid), "artifacts": store.artifacts(sid), "events": evs}
        return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{sid}.json"'})
    lines = [f"# {s['title']}", "", f"- Session: {sid}", f"- Status: {s['status']}", f"- Pattern: {s['mode']}, coordinator {s['coordinator']}",
             f"- Retention: {s['retention']}", ""]
    b = store.brief(sid, 1)
    if b:
        lines += ["## Original request", b.get("request", ""), "", "## Acceptance criteria", b.get("acceptance") or "(none)", ""]
    else:
        lines += ["## Original request", "(content not retained)", ""]
    for e in evs:
        if e["type"] in ("agent.message", "user.message", "final.result", "assignment.dispatched"):
            who = e["sender"]
            txt = (e.get("body") or {}).get("text") if e.get("body") else "(content not retained)"
            lines += [f"### [{e['seq']}] {who} to {e['recipient'] or '-'} ({e['type']}, {e['msg_type'] or ''}, round {e['round']})", txt or "", ""]
        elif e["type"].startswith(("task.", "control.", "brief.", "artifact.")):
            lines.append(f"- [{e['seq']}] {e['type']} {json.dumps(e['meta'], ensure_ascii=False)[:300]}")
    return PlainTextResponse("\n".join(lines), headers={"Content-Disposition": f'attachment; filename="{sid}.md"'})


@app.delete("/api/sessions/{sid}")
def delete_session(sid: str, keep_deliverables: int = 1):
    r = mgr.runners.get(sid)
    if r and r.busy:
        raise HTTPException(409, "cancel the session before deleting it")
    if not keep_deliverables:
        import shutil
        shutil.rmtree(config.DATA / "deliverables" / sid, ignore_errors=True)
    store.delete_session(sid)
    mgr.runners.pop(sid, None)
    return {"deleted": sid, "deliverables_kept": bool(keep_deliverables)}


from . import autoname  # noqa: E402  (11-Nov: conversations name and file themselves)
from . import sidechat  # noqa: E402  (11-Nov: a private side note to one agent)


@app.post("/api/sessions/{sid}/seen")
async def mark_seen(sid: str, request: Request):
    """11-Nov: how far Tarek has read this conversation (for the "while you were away" card). Kept in the
    conversation's settings without touching 'updated'."""
    if not store.session(sid):
        raise HTTPException(404)
    d = await request.json()
    try:
        seq = max(0, int(d.get("seq") or 0))
    except (TypeError, ValueError):
        raise HTTPException(400, "seq must be a number")
    with store.lock:
        r = store.meta.execute("SELECT settings FROM sessions WHERE id=?", (sid,)).fetchone()
        st = json.loads(r[0] or "{}") if r else {}
        seen = {"seq": max(seq, int((st.get("seen") or {}).get("seq") or 0)), "at": time.time()}
        st["seen"] = seen
        store.meta.execute("UPDATE sessions SET settings=? WHERE id=?", (json.dumps(st), sid))
        store.meta.commit()
    return seen


@app.post("/api/sessions/{sid}/side")
async def side_send(sid: str, request: Request):
    """Tarek's private note to one agent: outside the conversation, never shown to the other agents."""
    s = store.session(sid)
    if not s:
        raise HTTPException(404)
    d = await request.json()
    agent, text = d.get("agent"), " ".join(str(d.get("text") or "").split("\r")).strip()[:4000]
    if agent not in config.AGENT_LABEL or agent in ("you", "router") or not text:
        raise HTTPException(400, "an agent and a note are required")
    if (s.get("settings") or {}).get("arena"):
        raise HTTPException(409, "an arena comparison has no side chat")
    return sidechat.send(mgr.runner(sid), adapter, agent, text, lambda t: PEER_BLOCK_RX.sub("", t).strip())


def _add_project(name):
    st = clean_settings({"projects": (load_settings().get("projects") or []) + [{"name": name}]})
    SETTINGS_FILE.write_text(json.dumps(st, indent=1), encoding="utf-8")


@app.get("/api/organize")
def organize_state():
    return dict(autoname.state, enabled=load_settings().get("auto_organize") is not False)


@app.post("/api/organize/backfill")
def organize_backfill():
    """Name and file the older conversations too, one at a time in the background (Tarek's own screen only)."""
    autoname.state["backfill"] = True
    return dict(autoname.state)


@app.patch("/api/sessions/{sid}")
async def edit_session(sid: str, request: Request):
    if not store.session(sid):
        raise HTTPException(404)
    d = await request.json()
    title = d.get("title")
    if title is not None:
        title = " ".join(str(title).split())[:120]
        if not title:
            raise HTTPException(400, "the name cannot be empty")
    pinned = d.get("pinned")
    project = d.get("project")
    if project is not None:
        project = " ".join(str(project).split())[:60]
        if project and ((store.session(sid) or {}).get("settings") or {}).get("arena"):
            raise HTTPException(409, "an arena comparison stays outside projects; run the chosen team in a project instead")
    store.set_session_meta(sid, title=title, pinned=None if pinned is None else bool(pinned), project=project)
    autoname.mark_manual(store, sid, title=title is not None, project=project is not None)   # his own choice is kept
    s = store.session(sid)
    return {"id": sid, "title": s["title"], "pinned": bool(s.get("pinned")), "project": s.get("project") or ""}


@app.post("/api/sessions/delete")
async def delete_sessions(request: Request):
    """Delete several conversations. Running ones are skipped (stop them first); files already saved are kept."""
    ids = [i for i in ((await request.json()).get("ids") or []) if isinstance(i, str)][:500]
    deleted, skipped = [], []
    for sid in ids:
        r = mgr.runners.get(sid)
        if not store.session(sid):
            continue
        if r and r.busy:
            skipped.append(sid)
            continue
        store.delete_session(sid)
        mgr.runners.pop(sid, None)
        deleted.append(sid)
    return {"deleted": deleted, "skipped_running": skipped}


@app.delete("/api/history")
def clear_history(content_only: int = 1):
    busy = [sid for sid, r in mgr.runners.items() if r.busy]
    if busy:
        raise HTTPException(409, "sessions are running")
    if content_only:
        store.clear_content()
        return {"cleared": "conversation content (metadata kept)"}
    for s in store.sessions(limit=10000):
        store.delete_session(s["id"])
    return {"cleared": "all sessions (deliverables kept on disk)"}


@app.get("/api/history/handoffs")
def handoffs(limit: int = 100):
    recs = []
    for p in sorted(config.TEAM_LOGS.glob("*.jsonl"))[-2:]:
        for line in open(p, encoding="utf-8", errors="ignore"):
            try:
                recs.append(json.loads(line))
            except ValueError:
                pass
    return {"note": "metadata only: ask_peer logs never keep message content", "records": recs[-limit:][::-1]}


# ---------------------------------------------------------------- team proposals
def _file_sha(a):
    """Current sha256 of a registered deliverable's bytes; None when it is not a readable deliverable."""
    import hashlib
    if not a.get("path"):
        return None
    p = Path(a["path"]).resolve()
    if not str(p).lower().startswith(str((config.DATA / "deliverables").resolve()).lower()) or not p.is_file():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _proposal_call(fn, *a):
    try:
        return fn(*a)
    except ProposalError as e:
        return JSONResponse({"error": e.code, "detail": str(e)}, status_code=e.http)


@app.post("/api/sessions/{sid}/proposals")
async def create_proposal(sid: str, request: Request):
    """Pins a message as a team proposal (optionally tied to one exact file version). Author = the message sender."""
    d = await request.json()
    r = store.meta.execute("SELECT sender FROM events WHERE id=? AND session_id=?", (d.get("source_event_id"), sid)).fetchone()
    author = r[0] if r else None
    return _proposal_call(store.add_proposal, sid, d.get("source_event_id"), d.get("title"), author, d.get("artifact_id"))


# Who clicked: the token is in the page HTML, so any local program (an agent CLI included) can read it and call the
# API. A decision therefore also needs (1) the browser-only headers Origin + Sec-Fetch-Site: same-origin, and (2) the
# program that owns the client end of the TCP connection to be a real browser that was NOT started by this service's
# own agent tree. This proves "Tarek's browser, not an agent", not cryptographic identity.
BROWSERS = {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "msedgewebview2.exe", "opera.exe", "vivaldi.exe"}


def _peer_process(request):
    """psutil.Process owning the client socket of this request, or None. Loopback only, so the peer is local."""
    import psutil
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        return None
    for k in psutil.net_connections(kind="tcp"):
        if k.pid and k.laddr and k.raddr and k.laddr.port == request.client.port and k.raddr.port == config.PORT:
            try:
                return psutil.Process(k.pid)
            except psutil.Error:
                return None
    return None


SHELLS = {"explorer.exe"}   # Tarek's own desktop shell: where a browser he opened ultimately hangs from
AUTOMATION_FLAGS = ("--remote-debugging-port", "--remote-debugging-pipe", "--headless", "--enable-automation",
                    "--load-extension", "--marionette", "--remote-allow-origins", "-marionette", "--test-type")


def _automation_flag(proc):
    """The first automation switch on this process's command line, or None. A browser an agent can steer carries one."""
    try:
        cmd = " ".join(proc.cmdline()).lower()
    except AttributeError:   # unit-test stand-ins without a command line
        return None
    return next((f for f in AUTOMATION_FLAGS if f in cmd), None)


DESKTOP_APPS = {"agent studio.exe"}   # the Electron shell that starts this service and shows its UI


def check_decider(proc, studio_pid, shell_pid=None):
    """(ok, via, reason). Pure over objects with name()/parent()/pid[/cmdline()], so the rules are unit-testable.

    Accepted only for (a) a browser whose ancestry is browsers all the way up to Tarek's desktop shell (explorer.exe,
    itself not started under this service) or to this service (the service opening his browser), or (b) the Agent
    Studio desktop app that started this service (shell_pid), reached through its own processes only. Everything else
    fails closed: a non-browser hop (an agent, node, cmd), an orphaned browser whose launcher exited (cmd /c start, a
    detached spawn), a browser launched via WMI or the task scheduler (no desktop shell above it), another copy of the
    desktop app, and any hop started with an automation switch such as --remote-debugging-port or --headless."""
    if proc is None:
        return False, None, "could not identify the program that sent the decision"
    try:
        name = proc.name().lower()
        app = name in DESKTOP_APPS and shell_pid is not None
        if name not in BROWSERS and not app:
            return False, name, f"decisions are accepted from a browser or the Agent Studio app only, not from {name}"
        hops = {name} if app else BROWSERS
        p = proc
        for _ in range(64):
            flag = _automation_flag(p)
            if flag:
                return False, name, f"this window was started with {flag}, so a program can steer it; open Agent Studio normally"
            if app and p.pid == shell_pid:
                return True, name, ""
            parent = p.parent()
            if parent is None:
                return False, name, "this window's launcher has exited (a detached start), so its origin cannot be verified; open Agent Studio normally"
            if parent.pid == studio_pid:
                if app:
                    return False, name, "this Agent Studio window was started by the service's own agents, not by Tarek"
                return True, name, ""
            pname = parent.name().lower()
            if not app and pname in SHELLS:
                q = parent.parent()
                for _ in range(64):
                    if q is None:
                        return True, name, ""
                    if q.pid == studio_pid:
                        return False, name, "this browser was opened through a desktop shell started by the service's own agents"
                    q = q.parent()
                return False, name, "the browser's process chain is too deep to verify"
            if pname not in hops:
                return False, name, f"this window was started by {pname}, not by you; open Agent Studio normally"
            p = parent
        return False, name, "the process chain is too deep to verify"
    except Exception as e:   # process vanished or access denied: fail closed
        return False, None, f"could not verify the sending program ({type(e).__name__})"


def _desktop_shell_pid():
    """PID of the Agent Studio desktop app that started this service (the parent named in STUDIO_PARENT_PID), else None."""
    import psutil
    try:
        par = psutil.Process(os.getpid()).parent()
        if par and par.name().lower() in DESKTOP_APPS and os.environ.get("STUDIO_PARENT_PID", str(par.pid)) == str(par.pid):
            return par.pid
    except psutil.Error:
        pass
    return None


def decision_origin(request):
    o = request.headers.get("origin")
    if o not in {f"http://127.0.0.1:{config.PORT}", f"http://localhost:{config.PORT}"}             or request.headers.get("sec-fetch-site") != "same-origin":
        return False, None, "decisions must come from the Agent Studio page itself"
    return check_decider(_peer_process(request), os.getpid(), _desktop_shell_pid())


@app.post("/api/sessions/{sid}/proposals/{pid}")
async def resolve_proposal(sid: str, pid: str, request: Request):
    """Only Tarek's own click resolves a proposal: token + same-origin (guard) + a verified browser (decision_origin)."""
    ok, via, why = decision_origin(request)
    if not ok:
        store.diag("proposal.decider_refused", s=sid, p=pid, via=via or "-")
        return JSONResponse({"error": "not_from_tarek", "detail": why}, status_code=403)
    d = await request.json()
    out = _proposal_call(store.resolve_proposal, sid, pid, d.get("status"), "tarek", d.get("expected_sha256"), _file_sha, via)
    reason = str(d.get("reason") or "").strip()[:1000]
    if reason and isinstance(out, dict) and out.get("status") in ("approved", "rejected"):
        # 09-Nov: why Tarek rejected (or approved) it; the task state shows rejected alternatives with this reason
        store.add_event(sid, "decision.note", kind="user", sender="you", meta={"proposal_id": pid, "has_body": True},
                        body={"reason": reason})
    return out


# ---------------------------------------------------------------- waiting for you, usage, viewing files, memory
@app.get("/api/inbox")
def inbox():
    """Everything waiting on Tarek across all conversations: confirmations, pauses, interrupted runs, open proposals and
    failed calls of the last two days that were not run again."""
    titles = {}

    def title(sid):
        if sid not in titles:
            s = store.session(sid)
            titles[sid] = (s or {}).get("title") or sid
        return titles[sid]
    waiting = [{"session_id": s["id"], "title": s["title"], "status": s["status"]} for s in store.sessions(None, "all")
               if s["status"] in ("awaiting_confirmation", "paused", "interrupted")]
    props = [{**p, "session_title": title(p["session_id"])} for p in store.all_pending_proposals()]
    failed = [{**t, "session_title": title(t["session_id"])} for t in store.recent_failed_tasks(time.time() - 2 * 86400)
              if not inbox_cleared(t)]
    # 09-Nov: "Separate Decisions needed from Operational issues. Do not present every execution failure as something
    # requiring my decision. Replace generic titles such as 'agy failed' with the task name, an understandable cause and
    # the recommended next action."
    decisions, operational = [], []
    for w in waiting:
        if w["status"] == "awaiting_confirmation":
            decisions.append({"kind": "confirm", "session_id": w["session_id"], "title": w["title"],
                              "why": "the plan needs more agent calls than your confirmation threshold", "next": "start or cancel"})
        else:
            operational.append({"kind": w["status"], "session_id": w["session_id"], "title": w["title"], "needs": "you",
                                "why": "Agent Studio restarted while it ran" if w["status"] == "interrupted" else "you paused it",
                                "next": "resume the remaining work" if w["status"] == "interrupted" else "resume"})
    for p in props:
        decisions.append({"kind": "proposal", "session_id": p["session_id"], "title": p.get("title") or "proposal",
                          "session_title": p["session_title"], "proposal_id": p["id"], "why": "a proposal waits for your approval",
                          "next": "approve or reject"})
    since = time.time() - 2 * 86400
    for sid in {x["session_id"] for x in failed} | {x["id"] for x in store.sessions(None, "all") if x["updated"] >= since}:
        evs = store.events(sid)
        last_user = max([e["seq"] for e in evs if e["type"] == "user.message"] or [0])
        taken = {(x.get("meta") or {}).get("decision_id") for x in evs     # team decisions already answered
                 if x["type"] in ("team.decision.taken", "team.specialist.auto", "team.specialist.refused")}
        for e in evs:
            if e["type"] == "decision.needed" and e["seq"] > last_user and (e.get("meta") or {}).get("decision_id") not in taken:
                decisions.append({"kind": "agent_needs_decision", "session_id": sid, "title": title(sid),
                                  "agent": (e.get("meta") or {}).get("agent"), "why": (e.get("meta") or {}).get("text"),
                                  "next": "answer in the conversation", "seq": e["seq"]})
    meta_by_task = {}
    for f in failed:
        ev = next((e for e in reversed(store.events(f["session_id"])) if e.get("task_id") == f["task_id"]
                   and e["type"] == f"task.{f['status']}"), None)
        m = (ev or {}).get("meta") or {}
        t = store.task(f["task_id"]) or {}
        operational.append({"kind": "failed_call", "session_id": f["session_id"], "title": f["session_title"],
                            "task_id": f["task_id"], "agent": f["agent"], "role": t.get("role"), "status": f["status"],
                            "needs": m.get("needs") or "you", "why": m.get("why") or f["status"],
                            "next": m.get("next_action") or "retry it, or give it to another agent",
                            "error": ((t.get("outcome") or {}).get("error") or "")[:200]})
    need_you = sum(1 for o in operational if o.get("needs") == "you")
    return {"waiting": waiting, "proposals": props, "failed": failed, "decisions": decisions, "operational": operational,
            "count": len(decisions) + need_you, "decision_count": len(decisions), "operational_count": len(operational)}


def inbox_cleared(f):
    """10-Nov (Tarek: "عايزها تتشال"): a failed call no longer waits on Tarek once the conversation moved on after it
    (he wrote again there, or a later call there finished) or he removed it from the list himself."""
    end = f.get("ended") or 0
    for e in store.events(f["session_id"]):
        if e["type"] == "inbox.dismissed" and (e.get("meta") or {}).get("task_id") in (f["task_id"], "*"):
            return "removed by you"
        if e["type"] == "user.message" and (e.get("ts") or 0) > end:
            return "you wrote again in this conversation"
    if any(t["status"] in ("completed", "partial", "verified") and (t.get("ended") or 0) > end
           for t in store.tasks(f["session_id"])):
        return "a later call in this conversation finished"
    return ""


@app.post("/api/inbox/dismiss")
async def inbox_dismiss(request: Request):
    """Remove failed calls from "Waiting on you" (one task_id, or all=true for every one listed now). Only the list
    changes: the conversation keeps the call and its record."""
    d = await request.json()
    if d.get("all"):
        ids = [(f["session_id"], f["task_id"]) for f in inbox()["failed"]]
    else:
        t = store.task(str(d.get("task_id") or ""))
        if not t:
            raise HTTPException(404)
        ids = [(t["session_id"], t["id"])]
    for sid, tid in ids:
        store.add_event(sid, "inbox.dismissed", sender="you", meta={"task_id": tid, "has_body": False,
                        "note": "removed from Waiting on you; the conversation keeps the call"})
    return {"removed": len(ids)}


@app.get("/api/usage")
def usage():
    """Calls, busy time and reported tokens per agent: today and the last 7 days (all conversations)."""
    lt = time.localtime()
    t0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    return {"today": store.usage_since(t0), "week": store.usage_since(time.time() - 7 * 86400)}


VIEW_TICKETS = {}   # ticket -> (artifact id, expiry): a short-lived, single-file link so the page token never enters a frame
VIEWABLE = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".pdf": "application/pdf",
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


@app.post("/api/artifacts/{aid}/view-ticket")
def view_ticket(aid: str):
    a, p = artifact_or_404(aid)
    if p.suffix.lower() not in VIEWABLE:
        raise HTTPException(415, "no live preview for this file type")
    now = time.time()
    for k in [k for k, (_, exp) in VIEW_TICKETS.items() if exp < now]:
        VIEW_TICKETS.pop(k, None)
    t = secrets.token_urlsafe(18)
    VIEW_TICKETS[t] = (aid, now + 600)
    return {"url": f"/view/{t}/" + re.sub(r"[^\w.\-]", "_", a["name"])}


@app.get("/view/{ticket}/{name}")
def view_file(ticket: str, name: str):
    """Serves one agent file for the in-page preview. Its CSP (guard) sandboxes it: scripts run in an opaque origin with
    no network, so a page an agent wrote can never reach the studio API or the internet."""
    aid, exp = VIEW_TICKETS.get(ticket, (None, 0))
    if not aid or exp < time.time():
        raise HTTPException(404)
    a, p = artifact_or_404(aid)
    return FileResponse(p, media_type=VIEWABLE.get(p.suffix.lower(), "application/octet-stream"),
                        headers={"Cache-Control": "no-store", "Content-Disposition": "inline"})


@app.post("/api/sessions/{sid}/proposals/{pid}/remember")
async def remember_proposal(sid: str, pid: str, request: Request):
    """Tarek's approved decision goes to the shared memory (.ai-context DECISIONS.md) through its own safe writer, which
    refuses confidential content. Only his own click (same check as approving), only approved proposals, never for a
    sensitive conversation."""
    ok, via, why = decision_origin(request)
    if not ok:
        return JSONResponse({"error": "not_from_tarek", "detail": why}, status_code=403)
    s = store.session(sid)
    p = store.proposal(sid, pid)
    if not s or not p:
        raise HTTPException(404)
    if (s.get("settings") or {}).get("arena"):     # 09-Nov: an exploratory arena run never writes shared decisions
        return JSONResponse({"error": "arena_run", "detail": "an arena comparison cannot change approved decisions; "
                             "run the chosen team in a normal conversation first"}, status_code=409)
    if p["status"] != "approved":
        return JSONResponse({"error": "not_approved", "detail": "only an approved proposal can be remembered"}, status_code=409)
    if s.get("sensitive"):
        return JSONResponse({"error": "sensitive", "detail": "a sensitive conversation is never written to shared memory"}, status_code=409)
    writer = config.HOME / ".ai-context" / "scripts" / "ai_context_update.py"
    if not writer.is_file():
        return JSONResponse({"error": "no_memory", "detail": "the shared memory writer was not found"}, status_code=404)
    day = time.strftime("%d-%b-%Y", time.localtime(p.get("decided_at") or time.time()))
    entry = f"{(p.get('title') or '').strip()} (approved by Tarek in Agent Studio on {day}; conversation: {s.get('title') or sid})"
    r = subprocess.run([sys.executable, str(writer), "--file", "DECISIONS.md", "--section", "Agent Studio decisions", "--new-section",
                        "--entry", entry, "--status", "APPROVED", "--source", "claude"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        return JSONResponse({"error": "memory_refused", "detail": out.strip()[-300:] or "the memory writer refused it"}, status_code=409)
    store.add_event(sid, "proposal.remembered", sender="you", meta={"proposal_id": pid, "duplicate": "DUPLICATE" in out})
    return {"ok": True, "duplicate": "DUPLICATE" in out}


PEER_BLOCK_RX = re.compile(r"```peer-result.*?```", re.S)


@app.post("/api/sessions/{sid}/proposals/{pid}/reference")
async def reference_proposal(sid: str, pid: str, request: Request):
    """09-Nov: Tarek's approved decision becomes a reference of the conversation's project, so every later conversation
    in that project starts from it. Same guards as remembering: his own click, approved only, never an arena run or a
    sensitive conversation (a reference is stored permanently and shown to agents)."""
    ok, via, why = decision_origin(request)
    if not ok:
        return JSONResponse({"error": "not_from_tarek", "detail": why}, status_code=403)
    s = store.session(sid)
    p = store.proposal(sid, pid)
    if not s or not p:
        raise HTTPException(404)
    if (s.get("settings") or {}).get("arena"):
        return JSONResponse({"error": "arena_run", "detail": "an arena comparison cannot change approved decisions"},
                            status_code=409)
    if p["status"] != "approved":
        return JSONResponse({"error": "not_approved", "detail": "only an approved proposal can become a reference"},
                            status_code=409)
    if s.get("sensitive") or s.get("retention") == "ephemeral":     # 09-Nov (Codex review): memory-only too
        return JSONResponse({"error": "sensitive", "detail": "a sensitive or memory-only conversation is never stored as a "
                             "reference"}, status_code=409)
    project = (s.get("project") or "").strip()
    if not project:
        return JSONResponse({"error": "no_project", "detail": "put this conversation under a project first"}, status_code=409)
    evs = store.events(sid)
    prev = next((e for e in evs if e["type"] == "proposal.referenced" and (e.get("meta") or {}).get("proposal_id") == pid), None)
    if prev and references.get(prev["meta"].get("reference_id")):
        return {"ok": True, "duplicate": True, "reference_id": prev["meta"]["reference_id"], "project": project}
    src = next((e for e in evs if e["id"] == p.get("source_event_id")), None)
    body = (src or {}).get("body")
    text = body if isinstance(body, str) else ((body or {}).get("text") if isinstance(body, dict) else "") or ""
    path = version = ""
    if p.get("artifact_id"):
        a = store.artifact(p["artifact_id"]) or {}
        path, version = a.get("path") or "", str(p.get("version") or "")
    day = time.strftime("%d-%b-%Y", time.localtime(p.get("decided_at") or time.time()))
    try:
        r = references.create(project, kind="decision", title=p.get("title") or "Approved decision",
                              content=PEER_BLOCK_RX.sub("", text).strip(), path=path, version=version,
                              source=f"approved in Agent Studio: {s.get('title') or sid}", ref_date=day)
    except (ValueError, KeyError) as ex:
        raise HTTPException(400, str(ex))
    taskstate.forget()
    store.add_event(sid, "proposal.referenced", sender="you", meta={"proposal_id": pid, "reference_id": r["id"],
                                                                  "project": project})
    return {"ok": True, "duplicate": False, "reference_id": r["id"], "project": project}


# ---------------------------------------------------------------- artifacts
def artifact_or_404(aid):
    a = store.artifact(aid)
    if not a:
        raise HTTPException(404)
    p = Path(a["path"]).resolve()
    if not str(p).lower().startswith(str((config.DATA / "deliverables").resolve()).lower()) or not p.is_file():
        raise HTTPException(404)
    return a, p


@app.get("/api/artifacts/{aid}/download")
def download(aid: str):
    a, p = artifact_or_404(aid)
    return FileResponse(p, filename=f"v{a['version']}-{a['name']}", headers={"X-Content-Type-Options": "nosniff"})


@app.get("/api/artifacts/{aid}/preview")
def preview(aid: str):
    a, p = artifact_or_404(aid)
    if p.suffix.lower() in (".md", ".txt", ".csv", ".json", ".py", ".log") and p.stat().st_size < 400_000:
        return {"kind": "text", "text": p.read_text(encoding="utf-8", errors="replace"), "pii": bool(a["pii"])}
    return {"kind": "binary", "note": "no inline preview for this file type; download or open the folder", "pii": bool(a["pii"])}


# 12-Nov (Tarek: "تحويل الروابط الي روابط قابلة للضغط عليها"): a file named in a reply opens on click. Only document
# types open in their own program; everything else is shown selected in Explorer. Never a program, script or macro file.
OPENABLE = {".html", ".htm", ".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".txt", ".md", ".json", ".png", ".jpg", ".jpeg",
            ".gif", ".svg", ".webp", ".mp4", ".mp3", ".wav"}


def _open_roots():
    roots = [config.DATA / "native", config.DATA / "deliverables", Path(r"D:\Consultant Projects")]
    roots += [Path(r) for r in (load_settings().get("approved_roots") or []) if r]
    return [r.resolve() for r in roots if str(r).strip()]


def _inside(p, roots):
    s = str(p).lower()
    return any(s == str(r).lower() or s.startswith(str(r).lower().rstrip("\\/") + os.sep.lower()) for r in roots)


def _reveal(p):
    subprocess.Popen(["explorer.exe", "/select,", str(p)])   # shows the file selected; never runs it


@app.post("/api/artifacts/{aid}/open")
def open_artifact(aid: str):
    a, p = artifact_or_404(aid)
    if p.suffix.lower() in OPENABLE:
        os.startfile(str(p))
        return {"opened": p.name}
    _reveal(p)
    return {"revealed": p.name}


@app.post("/api/open-path")
async def open_path(request: Request):
    d = await request.json()
    raw = str(d.get("path") or "").strip().strip("`'\"")
    if not raw or len(raw) > 600 or "\x00" in raw:
        raise HTTPException(400, "no path")
    p = Path(raw)
    if not p.is_absolute():
        raise HTTPException(400, "not a full path")
    try:
        p = p.resolve()
    except OSError:
        raise HTTPException(404, "not found")
    if not _inside(p, _open_roots()):
        return JSONResponse({"error": "outside", "detail": "this file is outside the folders Agent Studio may open"}, status_code=403)
    if not p.exists():
        return JSONResponse({"error": "missing", "detail": "the file does not exist (any more)"}, status_code=404)
    if d.get("reveal") or p.is_dir() or p.suffix.lower() not in OPENABLE:
        _reveal(p)
        return {"revealed": p.name}
    os.startfile(str(p))
    return {"opened": p.name}


@app.post("/api/artifacts/{aid}/open-folder")
def open_folder(aid: str):
    a, p = artifact_or_404(aid)
    os.startfile(str(p.parent))  # opens Explorer on the deliverables folder only (never executes the file)
    return {"opened": str(p.parent)}


# ---------------------------------------------------------------- 09-Nov modules: teams, workflows, programs, arena,
# backups, targeted artifact edits, evaluation. Each module's routes run behind the same guard middleware.
from . import (artifact_diff_api, backup_api, catalog, evaluation_api, insights_api, schedules_api, teamrun_api,  # noqa: E402
               teams_api)

_teams_router = teams_api.make_router(store, mgr)
mgr.teams_registry = _teams_router.teams
_run_router = teamrun_api.make_router(store, mgr, mgr.teams_registry)
# 09-Nov: scheduled tasks (start disabled, call cap, global pause) and the cross-conversation insights
_sched_router = schedules_api.make_router(store, mgr, mgr.teams_registry,
                                          settings_fn=lambda: clean_settings({}, session=True))   # = a normal new conversation
for _r in (_run_router, _teams_router, backup_api.make_router(store, mgr), artifact_diff_api.make_router(store),
           evaluation_api.make_router(store, mgr), insights_api.make_router(store, mgr), _sched_router):
    app.include_router(_r)
if not getattr(adapter, "is_fixture", False):
    _run_router.programs.resume_all()
    _sched_router.scheduler.start()
    autoname.start(store, adapter, load_settings, _add_project, lambda: [b["id"] for b in busy_sessions()])
    catalog.start(store)      # 09-Nov: finished conversations -> ~/.ai-context/AGENT_STUDIO_SESSIONS (shared memory)
    __import__("studio.daily_backup", fromlist=["start"]).start(store)   # 12-Nov: one clean backup a day for the Drive backup
