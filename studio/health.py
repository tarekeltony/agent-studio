"""Agent connection health: what is actually connected, and how we know. No assumed parity between environments.

Connected = the headless CLI the studio launches. Desktop apps and web sessions are NOT used by the studio and are
reported as such. A 'connection check' is a real minimal call (it can cost money for Claude) and runs only on request.
"""
import json
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import tomllib
from pathlib import Path

from . import config

NOWIN = 0x08000000
VERSION_TIMEOUT = 10
_cache = {"t": 0, "data": None}
_lock = threading.Lock()       # one snapshot at a time: repeated health polls must not stack CLI probes
EXES = {"claude": [str(config.HOME / ".local" / "bin" / "claude.exe")],
        "codex": [str(config.HOME / "AppData" / "Roaming" / "npm" / "codex.cmd")],
        "agy": [str(config.HOME / "AppData" / "Local" / "agy" / "bin" / "agy.exe")],
        "hermes": [str(config.HERMES_BIN)],
        "kimi": [str(config.KIMI_BIN)]}


def exe(agent):
    for c in [shutil.which(agent)] + EXES[agent]:
        if c and Path(c).is_file():
            return c
    return None


def version(path):
    # stdin closed and a short timeout: some CLIs (Hermes) check for updates on --version and can stall startup
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=VERSION_TIMEOUT,
                             stdin=subprocess.DEVNULL, creationflags=NOWIN)
        return (out.stdout or out.stderr).strip().splitlines()[0][:60]
    except Exception as ex:
        return f"unavailable ({type(ex).__name__})"


def configured_model(agent):
    try:
        if agent == "codex":
            d = tomllib.load(open(config.HOME / ".codex" / "config.toml", "rb"))
            return d.get("model"), "configured in ~/.codex/config.toml"
        if agent == "agy":
            txt = (config.HOME / ".gemini" / "config" / "config.json").read_text(encoding="utf-8")
            m = re.search(r'"model(?:Name|Id)?"\s*:\s*"([^"]+)"', txt)
            return (m.group(1) if m else None), ("configured in ~/.gemini/config/config.json" if m else "not configured locally; agy does not report it")
    except Exception:
        pass
    return None, "reported by the runtime at the start of each call"


def last_calls(agent, n=200):
    recs = []
    for p in sorted(config.TEAM_LOGS.glob("*.jsonl"))[-2:]:
        for line in open(p, encoding="utf-8", errors="ignore"):
            if f'"peer": "{agent}"' in line:
                try:
                    recs.append(json.loads(line))
                except ValueError:
                    pass
    recs = recs[-n:]
    ok = [r for r in recs if r.get("transport") == "ok"]
    return {"recent_calls": len(recs), "recent_ok_transport": len(ok),
            "last": {k: recs[-1].get(k) for k in ("ts", "transport", "task_status", "mode")} if recs else None}


def registry(agent):
    try:
        recs = [r for r in json.load(open(config.REGISTRY, encoding="utf-8"))["records"] if r["agent"] in (agent, "all")]
    except Exception:
        return {"available": False}
    c = {}
    for r in recs:
        c[r["availability"]] = c.get(r["availability"], 0) + 1
    return {"available": True, "counts": c,
            "verified": [r["capability"] for r in recs if r["availability"] == "verified"][:12],
            "unavailable": [r["capability"] for r in recs if r["availability"] == "unavailable"][:8]}


def snapshot(force=False):
    if _cache["data"] and not force and time.time() - _cache["t"] < 300:
        return _cache["data"]
    with _lock:
        if _cache["data"] and not force and time.time() - _cache["t"] < 300:
            return _cache["data"]          # another poll finished the snapshot while this one waited
        return _build()


def _build():
    out = {}
    paths = {a: exe(a) for a in config.AGENTS}
    with ThreadPoolExecutor(max_workers=len(paths) or 1) as pool:   # probe all CLIs at once, not one after another
        vers = dict(zip(paths, pool.map(lambda p: version(p) if p else "CLI not found", paths.values())))
    for a in config.AGENTS:
        p = paths[a]
        model, src = configured_model(a)
        out[a] = {"agent": a, "label": config.AGENT_LABEL[a], "cli_path": p, "cli_found": bool(p),
                  "version": vers[a], "model": model, "model_source": src,
                  "environments": {"headless CLI": "connected (used by the studio)" if p else "missing",
                                   "desktop app": "not connected (not used by the studio)",
                                   "web session": "not connected (not used by the studio)"},
                  "auth": "not checked (run 'Check connection': a real minimal call)",
                  "streaming": {"claude": "token deltas", "codex": "items: tool calls and messages", "agy": "steps",
                                "hermes": "text deltas and tool calls", "kimi": "messages and tool calls"}[a],
                  "continuity": {"claude": "--resume (read boundary kept)", "agy": "--conversation (read boundary kept)",
                                 "hermes": "a new Hermes session per call; its long-term memory carries over",
                                 "kimi": "kimi -S <session> in Agent Studio's own Kimi home (full access)",
                                 "codex": "read mode: 'codex exec resume -c sandbox_mode=\"read-only\"' (write denied, verified 01-Nov-2026); "
                                          "work/full mode: new linked conversation plus an explicit context packet"}[a],
                  "registry": registry(a), "history": last_calls(a)}
    out["_meta"] = {"ask_peer": str(config.ASK_PEER), "ask_peer_found": config.ASK_PEER.is_file(),
                    "protocol": str(config.PEER_ROUTING), "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _cache.update(t=time.time(), data=out)
    return out
