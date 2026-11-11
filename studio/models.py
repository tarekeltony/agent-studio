"""Which models and reasoning efforts each agent offers, read from the agent's own sources (never guessed).

Sources (02-Nov-2026):
- Claude: `claude --help` documents --model aliases ('fable', 'opus', 'sonnet', 'haiku' or a full model name) and
  --effort low|medium|high|xhigh|max. Each alias is labelled with the newest version of its family found in the installed
  Claude Code's own model table (11-Nov; verified against real calls that day: opus/sonnet/haiku 5.5, fable 5.2).
- Codex: ~/.codex/models_cache.json (the CLI's own model list, entries with visibility "list") and each model's
  supported reasoning levels. "ultra" ("automatic task delegation", i.e. sub-agents) is never offered.
- agy: `agy models` (id and label per line); `agy --help` documents --effort low|medium|high|xhigh|max.
The agent's own current default is shown so "Default" is never a mystery.
"""
import json
import mmap
import os
import re
import shutil
import subprocess
import threading
import time

from . import config

EFFORTS = ["low", "medium", "high", "xhigh", "max"]
MODEL_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,63}$")
NOWIN = 0x08000000
_agy = {"models": None, "at": 0.0, "error": "", "loading": False}
_ds = {"models": None, "at": 0.0, "error": "", "loading": False}
_km = {"models": None, "at": 0.0, "error": "", "loading": False}   # Kimi (10-Nov): Moonshot's list for Tarek's key
_lock = threading.Lock()


def validate(model, effort):
    if model and not MODEL_RX.match(model):
        raise ValueError("invalid model")
    if effort and effort not in EFFORTS:
        raise ValueError("invalid effort: use " + "|".join(EFFORTS))


CLAUDE_FAMILIES = ("opus", "fable", "sonnet", "haiku")
_FAM_RX = re.compile(rb"claude-(opus|fable|sonnet|haiku)-(\d{1,2})-(\d{1,2})(?![\d-])")
_cv = {"key": None, "fam": {}}


def claude_versions():
    """11-Nov (Tarek: "اسماء موديلات كلود لا تظهر بشكل واضح"): the newest version of each family in the installed
    Claude Code's own model table, so a nickname shows its real version. Cached per program file; {} if unreadable."""
    exe = shutil.which("claude") or str(config.HOME / ".local" / "bin" / "claude.exe")
    try:
        st = os.stat(exe)
    except OSError:
        return {}
    key = (exe, st.st_mtime, st.st_size)
    with _lock:
        if _cv["key"] == key:
            return _cv["fam"]
    best = {}
    try:
        with open(exe, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            for m in _FAM_RX.finditer(mm):
                fam, v = m.group(1).decode(), (int(m.group(2)), int(m.group(3)))
                if v > best.get(fam, (0, 0)):
                    best[fam] = v
    except Exception:
        best = {}
    with _lock:
        _cv.update(key=key, fam=best)
    return best


def claude_label(fam, vers):
    v = vers.get(fam)
    return f"{fam.capitalize()} {v[0]}.{v[1]}" if v else f"{fam.capitalize()} (latest)"


def _claude():
    cur = eff = None
    try:
        d = json.loads((config.HOME / ".claude" / "settings.json").read_text(encoding="utf-8"))
        cur, eff = d.get("model"), d.get("effortLevel")
    except Exception:
        pass
    eff = eff if eff in EFFORTS else None
    vers = claude_versions()
    labels = {f: claude_label(f, vers) for f in CLAUDE_FAMILIES}
    labels.update({f"claude-{f}-{v[0]}-{v[1]}": claude_label(f, vers) for f, v in vers.items()})
    return {"own_model": cur, "own_effort": eff, "labels": labels,
            "models": [{"id": f, "label": labels[f]} for f in CLAUDE_FAMILIES],
            "efforts": EFFORTS, "default_model": cur or "Claude Code's own default", "default_effort": eff or "Claude Code's own default",
            "source": "claude --help"}


def _codex():
    models, cur_m, cur_e = [], None, None
    try:
        d = json.loads((config.HOME / ".codex" / "models_cache.json").read_text(encoding="utf-8"))
        for m in d.get("models") or []:
            if isinstance(m, dict) and m.get("visibility") == "list" and MODEL_RX.match(m.get("slug") or ""):
                lv = [x.get("effort") for x in m.get("supported_reasoning_levels") or [] if x.get("effort") in EFFORTS]
                models.append({"id": m["slug"], "label": m.get("display_name") or m["slug"], "efforts": lv})
    except Exception:
        pass
    try:
        import tomllib
        with open(config.HOME / ".codex" / "config.toml", "rb") as f:
            t = tomllib.load(f)
        cur_m, cur_e = t.get("model"), t.get("model_reasoning_effort")
    except Exception:
        pass
    return {"own_model": cur_m, "own_effort": cur_e if cur_e in EFFORTS else None,
            "models": models, "efforts": EFFORTS, "default_model": cur_m or "Codex's own default",
            "default_effort": (cur_e if cur_e in EFFORTS else None) or "Codex's own default",
            "source": "~/.codex/models_cache.json and config.toml; 'ultra' (sub-agent delegation) is never offered"}


def _load_agy():
    exe = config.HOME / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    try:
        out = subprocess.run([str(exe), "models"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=90, stdin=subprocess.DEVNULL, creationflags=NOWIN).stdout
        ms = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) == 2 and MODEL_RX.match(parts[0].strip()):
                ms.append({"id": parts[0].strip(), "label": parts[1].strip()})
        with _lock:
            _agy.update(models=ms, at=time.time(), error="" if ms else "agy models returned nothing", loading=False)
    except Exception as ex:
        with _lock:
            _agy.update(error=f"{type(ex).__name__}: {ex}", loading=False, at=time.time())


def _agy_entry():
    with _lock:
        stale = _agy["models"] is None or time.time() - _agy["at"] > 3600
        fixtures = os.environ.get("STUDIO_TEST_FIXTURES") == "1"     # tests never launch the real agy
        if stale and not _agy["loading"] and not fixtures:
            _agy["loading"] = True
            threading.Thread(target=_load_agy, daemon=True).start()
        models, loading, err = _agy["models"] or [], _agy["loading"], _agy["error"]
    cur = None
    try:
        cur = json.loads((config.HOME / ".gemini" / "antigravity-cli" / "settings.json").read_text(encoding="utf-8")).get("model")
    except Exception:
        pass
    m = re.search(r"\((low|medium|high|xhigh|max)\)\s*$", cur or "", re.I)   # agy names carry it: "Gemini 4 Argon (High)"
    eff = m.group(1).lower() if m else None
    return {"own_model": cur, "own_effort": eff, "models": models, "loading": loading and not models, "error": err,
            "efforts": EFFORTS, "default_model": cur or "agy's own default", "default_effort": eff or "agy's own default",
            "source": "agy models"}


def _hermes_entry():
    """Hermes runs the model in its own config (hermes/config.yaml under LOCALAPPDATA: model.default, model.provider,
    agent.reasoning_effort) unless a call passes -m / --reasoning (10-Nov: Settings and per-conversation choices do).
    The list is Hermes' own cached catalog for its CONFIGURED provider (provider_models_cache.json), so every choice
    runs on the same account Hermes already uses; switching provider stays in Hermes itself."""
    home = config.HERMES_BIN.parent.parent
    cur = eff = prov = None
    models = []
    try:
        txt = (home / "config.yaml").read_text(encoding="utf-8")
        block = re.search(r"^model:\s*\n((?:[ \t]+.*\n?)*)", txt, re.M)
        body = block.group(1) if block else ""
        m = re.search(r"^[ \t]+default:\s*([^\s#]+)", body, re.M)
        p = re.search(r"^[ \t]+provider:\s*([^\s#]+)", body, re.M)
        cur, prov = (m.group(1) if m else None), (p.group(1) if p else None)
        e = re.search(r"^agent:\s*\n(?:[ \t]+.*\n)*?[ \t]+reasoning_effort:\s*(\w+)", txt, re.M)
        eff = e.group(1).lower() if e and e.group(1).lower() in EFFORTS else None
    except Exception:
        pass
    try:
        cache = json.loads((home / "provider_models_cache.json").read_text(encoding="utf-8"))
        for mid in (cache.get(prov) or {}).get("models") or []:
            if isinstance(mid, str) and MODEL_RX.match(mid):
                models.append({"id": mid, "label": mid})
    except Exception:
        pass
    return {"own_model": cur, "own_effort": eff, "models": models, "efforts": EFFORTS,
            "default_model": cur or "Hermes' own default", "default_effort": eff or "Hermes' own default",
            "provider": prov,
            "source": f"Hermes' model catalog for its provider ({prov or 'unknown'}); effort is passed as --reasoning"}


def _load_deepseek():
    """10-Nov: DeepSeek's own model list for Tarek's key (GET api.deepseek.com/models), through ask_peer so the key stays
    in that one process."""
    import sys
    try:
        r = subprocess.run([sys.executable, "-I", str(config.ASK_PEER), "--deepseek-models"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=40, creationflags=NOWIN)
        d = json.loads(r.stdout or "{}")
        ms = [m for m in d.get("models") or [] if isinstance(m, dict) and MODEL_RX.match(str(m.get("id") or ""))]
        with _lock:
            _ds.update(models=ms, at=time.time(), error=d.get("error") or ("" if ms else "DeepSeek listed no models"),
                       loading=False)
    except Exception as ex:
        with _lock:
            _ds.update(error=f"{type(ex).__name__}", loading=False, at=time.time())


def _deepseek_entry():
    with _lock:
        stale = _ds["models"] is None or time.time() - _ds["at"] > 3600
        if stale and not _ds["loading"] and os.environ.get("STUDIO_TEST_FIXTURES") != "1" and config.DEEPSEEK_KEY_FILE.is_file():
            _ds["loading"] = True
            threading.Thread(target=_load_deepseek, daemon=True).start()
        models, loading, err = _ds["models"] or [], _ds["loading"], _ds["error"]
    efforts = sorted({e for m in models for e in m.get("efforts") or []}, key=EFFORTS.index) or ["low", "high", "max"]
    return {"own_model": "deepseek-flash", "own_effort": "high", "models": models, "loading": loading and not models,
            "error": err, "efforts": efforts, "default_model": "deepseek-flash", "default_effort": "high",
            "source": "api.deepseek.com/models (your key)"}


def _load_kimi():
    """Moonshot's model list for Tarek's key (GET /v1/models), through ask_peer so the key stays in that one process."""
    import sys
    try:
        r = subprocess.run([sys.executable, "-I", str(config.ASK_PEER), "--kimi-models"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=40, creationflags=NOWIN)
        d = json.loads(r.stdout or "{}")
        ms = [m for m in d.get("models") or [] if isinstance(m, dict) and MODEL_RX.match(str(m.get("id") or ""))]
        with _lock:
            _km.update(models=ms, at=time.time(), error=d.get("error") or ("" if ms else "Moonshot listed no models"),
                       loading=False, default=d.get("default"))
    except Exception as ex:
        with _lock:
            _km.update(error=f"{type(ex).__name__}", loading=False, at=time.time())


def _kimi_entry():
    with _lock:
        stale = _km["models"] is None or time.time() - _km["at"] > 3600
        if stale and not _km["loading"] and os.environ.get("STUDIO_TEST_FIXTURES") != "1" and config.KIMI_KEY_FILE.is_file():
            _km["loading"] = True
            threading.Thread(target=_load_kimi, daemon=True).start()
        models, loading, err, dflt = _km["models"] or [], _km["loading"], _km["error"], _km.get("default")
    return {"own_model": dflt, "own_effort": None, "models": models, "loading": loading and not models,
            "error": err if config.KIMI_KEY_FILE.is_file() else "Kimi API key not saved yet", "efforts": [],
            "default_model": dflt or "kimi-k3.1-pro", "default_effort": "Kimi always thinks",
            "source": "api.moonshot.ai/v1/models (your key); Kimi Code has no effort setting"}


def catalog():
    return {"claude": _claude(), "codex": _codex(), "agy": _agy_entry(), "hermes": _hermes_entry(), "kimi": _kimi_entry(),
            "deepseek": _deepseek_entry()}


def warm():
    """Start the slow agy (and DeepSeek, 10-Nov) listings early (at service start) so Settings does not wait for them."""
    _agy_entry()
    _deepseek_entry()
