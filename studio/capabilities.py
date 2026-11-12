"""The "/" menu (12-Nov-2026, Tarek: typing "/" lists the REAL skills, commands, plugins and MCP servers of every agent
and runs the chosen one through that agent's own mechanism).

Discovery is read-only and cheap: it reads SKILL.md front matter, command files and the agents' own config files. It
never reads or returns environment values, tokens or command arguments of an MCP server: names, one short description
and the source path only. No model is called. `agy plugin list --json` (read-only, no model) is the one CLI used, with
a timeout; a failure degrades to the plugin folders with an honest reason.

Each item: {id, agent, kind: skill|command|plugin|mcp, name, title, description, category, source, plugin,
            status: ready|unverified|needs_setup|not_supported, reason, reason_code, token, invocable}
token is the exact text the agent's CLI receives before Tarek's own words (ask_peer --native sends it as written):
  claude / agy / deepseek  /name      (claude plugin skills /plugin:name)
  codex                    $name
  hermes                   /name      (ask_peer turns it into: hermes chat -s name)
  kimi                     /skill:name   (verified 12-Nov in full mode for AgentStudio/kimi-home/skills, the Kimi home
                                         ask_peer sets; ~/.agents/skills and ~/.kimi-code/skills are unverified there)
MCP items have no token: the request is Tarek's text, and the server is switched on for that call where the agent
allows it (claude, codex: CallSpec.allow_mcp). agy, Hermes and Kimi take MCP servers from their own config only.

A background thread compares a signature (mtime and size of every discovered file, root folder and config file) every
60 s and rebuilds on change, so an added, edited or removed skill shows up without a restart; refresh() forces it.
Roots come from USERPROFILE / LOCALAPPDATA, or STUDIO_CAP_HOME (tests: a temp folder with the same layout).
"""
import glob
import json
import os
import re
import subprocess
import threading
import time
import tomllib
from pathlib import Path

from . import config

NOWIN = 0x08000000
KINDS = ("skill", "command", "plugin", "mcp")
STATUSES = ("ready", "unverified", "needs_setup", "not_supported")
RUNNABLE = ("ready", "unverified")
CATEGORIES = ("documents", "design", "code", "data", "research", "media", "browser", "business", "agents",
              "productivity", "mcp", "commands", "other")
TOOL = {"claude": "Claude Code", "codex": "Codex CLI", "agy": "agy", "hermes": "Hermes", "kimi": "Kimi Code",
        "deepseek": "DeepSeek Harness"}
REASONS = {   # reason_code -> English reason (the screen shows its own Arabic text for each code)
    "agent_missing": "{tool} is not installed on this computer",
    "agent_off": "{tool} is not ready: {why}",
    "plugin_off": "this plugin is turned off in {tool}",
    "codex_plugins_locked": "Agent Studio turns Codex plugins and apps off in every call (ask_peer tool lockdown)",
    "mcp_off": "this MCP server is turned off in {tool}'s config",
    "claude_mcp": "Claude runs with full access, so all its MCP servers are on; Agent Studio also names this one for the call",
    "codex_mcp": "Agent Studio switches on this one MCP server for this call only",
    "agy_mcp_all": "agy cannot choose one MCP server per call: Studio runs agy in full access, where all its configured "
                   "MCP servers are on",
    "config_mcp": "{tool} takes its MCP servers from its own config; there is no per-call switch",
    "kimi_no_mcp": "Agent Studio runs Kimi without MCP servers (Moonshot rejects their tool schemas)",
    "kimi_outside_home": "Agent Studio runs Kimi with its own home (AgentStudio/kimi-home), whose skills folder is verified; "
                         "whether Kimi also sees this folder in a Studio call is not verified",
    "agy_plugin_unverified": "running an agy plugin skill by its name was not verified",
    "plugin_list_failed": "agy plugin list failed ({why}); shown from the plugin folders, enabled state unknown",
    "plugin_container": "a plugin: pick one of its skills or commands",
}
NOTES = {   # what each agent supports (shown in the menu's details line)
    "claude": "Skills and commands run as /name (plugins /plugin:name) in Claude Code itself. MCP: all servers are on in "
              "full access; the chosen one is also named for the call.",
    "codex": "Skills run as $name in Codex CLI. MCP: the chosen configured server is switched on for this call only. "
             "Codex plugins and apps are locked off by Agent Studio.",
    "agy": "Skills (also plugin skills) run as /name in agy. MCP: all configured servers are on in every Studio call; one cannot be chosen alone.",
    "hermes": "Skills are preloaded with hermes chat -s name. MCP comes from Hermes' own config.",
    "kimi": "Skills run as /skill:name in Kimi Code (verified for AgentStudio/kimi-home/skills and ~/.agents/skills; "
            "~/.kimi-code/skills is unverified). Agent Studio runs Kimi without MCP servers.",
    "deepseek": "Skills run as /name in DeepSeek Harness (optional agent). MCP servers were not discovered for it.",
}

_lock = threading.RLock()
_build_lock = threading.Lock()
_state = {"items": [], "sig": None, "generated": 0.0, "agents": {}, "hidden": 0, "errors": [], "plugin_cache": None}
_thread = None


# ---------------------------------------------------------------- roots (overridable for tests)
def roots():
    cap = os.environ.get("STUDIO_CAP_HOME")
    home = Path(cap) if cap else Path(os.environ.get("USERPROFILE") or Path.home())
    local = (home / "AppData" / "Local") if cap else Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    return {
        "home": home, "local": local,
        "claude_skills": home / ".claude" / "skills", "claude_commands": home / ".claude" / "commands",
        "claude_plugins": home / ".claude" / "plugins" / "installed_plugins.json",
        "claude_settings": home / ".claude" / "settings.json", "claude_json": home / ".claude.json",
        "agents_skills": home / ".agents" / "skills", "codex_skills": home / ".codex" / "skills",
        "codex_config": home / ".codex" / "config.toml",
        "agy_skills": home / ".gemini" / "config" / "skills",
        "agy_builtin": home / ".gemini" / "antigravity-cli" / "builtin" / "skills",
        "agy_plugins": home / ".gemini" / "config" / "plugins", "agy_mcp": home / ".gemini" / "config" / "mcp_config.json",
        "hermes_skills": local / "hermes" / "skills", "hermes_config": local / "hermes" / "config.yaml",
        "kimi_skills": home / ".kimi-code" / "skills", "kimi_studio_skills": local / "AgentStudio" / "kimi-home" / "skills",
        "kimi_mcp": home / ".kimi-code" / "mcp.json",
        "dsh_skills": local / "AgentStudio" / "dsh-home" / "skills",
    }


# ---------------------------------------------------------------- agent availability (tests replace this)
def agent_status(agent):
    """("ready", "", "") or ("needs_setup", code, why): is the agent itself usable from Agent Studio now?"""
    try:
        if agent in ("claude", "codex", "agy"):
            from . import health
            return ("ready", "", "") if health.exe(agent) else ("needs_setup", "agent_missing", "")
        if agent == "hermes":
            return ("ready", "", "") if config.hermes_status()["installed"] else ("needs_setup", "agent_missing", "")
        if agent == "kimi":
            st = config.kimi_status()
            return (("ready", "", "") if st["ready"] else ("needs_setup", "agent_missing", "") if not st["installed"]
                    else ("needs_setup", "agent_off", "no saved Kimi API key"))
        if agent == "deepseek":
            why = config.deepseek_refusal()
            return ("ready", "", "") if not why else (
                ("needs_setup", "agent_missing", "") if why == "deepseek_missing" else
                ("needs_setup", "agent_off", config.OPTIONAL_NOTE.get(why, why)))
    except Exception as ex:      # never let a status check break the menu
        return ("needs_setup", "agent_off", f"{type(ex).__name__}")
    return ("needs_setup", "agent_missing", "")


def agy_plugin_list():
    """agy plugin list --json (read-only, no model) -> [{name, enabled, version, source, path, skills}] or raises."""
    from . import health
    exe = health.exe("agy")
    if not exe:
        raise FileNotFoundError("agy CLI not found")
    out = subprocess.run([exe, "plugin", "list", "--json"], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=25, creationflags=NOWIN, cwd=str(roots()["home"]))
    data = json.loads(out.stdout[out.stdout.find("["):] if "[" in out.stdout else out.stdout)
    if not isinstance(data, list):
        raise ValueError("unexpected output")
    return data


# ---------------------------------------------------------------- parsing helpers
def _read(p, limit=24000):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def frontmatter(text):
    """A small YAML subset: top-level `key: value`, quoted values, and `key: >` / `key: |` folded blocks."""
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out, multi = {}, None
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m and not line[:1].isspace():
            key, val = m.group(1).lower(), m.group(2).strip()
            if val in ("|", ">", "|-", ">-", "|+", ">+"):
                out[key], multi = "", key
                continue
            multi = None
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            out[key] = val
        elif multi and line.strip():
            out[multi] = (out[multi] + " " + line.strip()).strip()
    return out


def _first_line(text):
    body = text
    if body.lstrip("﻿").startswith("---"):
        end = body.find("\n---", 3)
        body = body[end + 4:] if end >= 0 else body
    for line in body.splitlines():
        s = line.strip().lstrip("#").strip()
        if s:
            return s
    return ""


def _short(s, n=200):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _false(v):
    return str(v or "").strip().lower() in ("false", "no", "0", "off")


NAME_OK = re.compile(r"^[\w.:-]{1,80}$")


def _skill_files(root, depth=1):
    """SKILL.md files under root: <root>/<name>/SKILL.md (depth 1) or any depth (hermes keeps categories)."""
    if not root.is_dir():
        return []
    if depth == 1:
        pats = [str(root / "*" / "SKILL.md")]
    elif depth == 2:
        pats = [str(root / "*" / "SKILL.md"), str(root / "*" / "*" / "SKILL.md")]
    else:
        pats = [str(root / "**" / "SKILL.md")]
    seen, out = set(), []
    for pat in pats:
        for f in glob.glob(pat, recursive=depth not in (1, 2)):
            if f not in seen:
                seen.add(f)
                out.append(Path(f))
    return sorted(out)


# ---------------------------------------------------------------- categories
NAMESPACE_CAT = {
    "engineering": "code", "superpowers": "code", "understand-anything": "code", "ecc": "code", "typesafe": "code",
    "design": "design", "frontend-design": "design", "brand-voice": "business", "data": "data",
    "finance": "business", "sales": "business", "marketing": "business", "human-resources": "business",
    "operations": "business", "customer-support": "business", "small-business": "business", "apollo": "business",
    "common-room": "business", "product-management": "business", "career-desk": "business",
    "pc-weekly-performance-intelligence": "business", "verisk-underwriting-intelligence": "business",
    "bio-research": "research", "enterprise-search": "research", "productivity": "productivity",
    "slack-by-salesforce": "productivity", "atlassian": "productivity", "pdf-viewer": "documents",
    "adobe-for-creativity": "media", "watch": "media", "chrome-devtools-plugin": "browser",
}
CAT_WORDS = {
    "documents": "docx word pptx powerpoint xlsx excel spreadsheet pdf document documents doc docs slides slide deck "
                 "presentation presentations report memo policy contract letter template",
    "design": "design ui ux frontend css brand theme color colour font fonts typography layout figma canvas art "
              "animate animation polish style icon icons illustration interface tailwind",
    "code": "code coding engineering debug test tests testing refactor build git github review api python rust golang "
            "kotlin java swift react vue django laravel deploy docker kubernetes security typescript javascript "
            "backend compile bug lint commit pr repo",
    "data": "data analysis analytics analyze chart charts dashboard sql statistics statistical viz visualization "
            "metrics csv query queries dataset excel pivot forecast",
    "research": "research search lookup literature market competitive news papers scholar web investigate sources "
                "pubmed knowledge",
    "media": "video videos image images audio music voice film photo photos motion remotion hyperframes gif "
             "slideshow podcast caption captions render avatar",
    "browser": "browser playwright chrome scrape scraping automation automate puppeteer selenium website devtools "
               "click crawl",
    "business": "hr people hiring recruit recruiting payroll sales finance marketing operations okr customer legal "
                "crm floward sap org organization employee employees compensation policy vendor procurement campaign",
    "agents": "agent agents ai llm prompt prompts claude codex gemini mcp skill skills model models harness eval "
              "evals subagent orchestration",
    "productivity": "task tasks memory plan planning notes email calendar meeting meetings schedule productivity "
                    "todo organize standup brief summary inbox",
}
_CAT_SETS = {k: set(v.split()) for k, v in CAT_WORDS.items()}


def words(text):
    return [w for w in re.split(r"[^a-z0-9]+", str(text or "").lower()) if w]


def categorize(kind, name, description, plugin="", custom_command=False):
    if kind == "mcp":
        return "mcp"
    if custom_command:
        return "commands"
    ns = (plugin or (name.split(":", 1)[0] if ":" in name else "")).lower()
    if ns in NAMESPACE_CAT:
        return NAMESPACE_CAT[ns]
    nw, dw = words(name), words(description)
    best, score = "other", 0
    for cat in CATEGORIES:
        s = _CAT_SETS.get(cat)
        if not s:
            continue
        sc = 3 * sum(1 for w in nw if w in s) + sum(1 for w in dw if w in s)
        if sc > score:
            best, score = cat, sc
    return best


# ---------------------------------------------------------------- item builder
def _item(agent, kind, name, description, source, token, plugin="", status="ready", code="", why="",
          custom_command=False, invocable=True):
    pid = f"{plugin}:" if plugin else ""
    return {"id": f"{agent}:{kind}:{pid}{name}", "agent": agent, "kind": kind, "name": name,
            "title": f"{plugin}:{name}" if plugin and kind != "plugin" else name,
            "description": _short(description), "category": categorize(kind, name, description, plugin, custom_command),
            "source": str(source), "plugin": plugin, "status": status, "reason_code": code,
            "reason": REASONS.get(code, "").format(tool=TOOL.get(agent, agent), why=why) if code else "",
            "token": token, "invocable": invocable}


def _skills_from(agent, files, token_fn, seen, out, hidden, plugin="", status="ready", code=""):
    for f in files:
        fm = frontmatter(_read(f))
        name = (fm.get("name") or f.parent.name).strip()
        if not NAME_OK.match(name):
            continue
        if _false(fm.get("user-invocable")):
            hidden[0] += 1
            continue
        key = (plugin, name)
        if key in seen:
            continue
        seen.add(key)
        out.append(_item(agent, "skill", name, fm.get("description") or _first_line(_read(f)), f, token_fn(name),
                         plugin=plugin, status=status, code=code))


def _commands_from(agent, folder, token_fn, out, hidden, plugin=""):
    if not folder.is_dir():
        return
    for f in sorted(folder.glob("*.md")):
        text = _read(f)
        fm = frontmatter(text)
        name = f.stem
        if not NAME_OK.match(name):
            continue
        if _false(fm.get("user-invocable")):
            hidden[0] += 1
            continue
        out.append(_item(agent, "command", name, fm.get("description") or _first_line(text), f, token_fn(name),
                         plugin=plugin, custom_command=not plugin))


def _json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _mcp_names_json(p):
    d = _json(p) or {}
    servers = d.get("mcpServers") if isinstance(d, dict) else None
    if not isinstance(servers, dict):
        return []
    return [(n, not (isinstance(v, dict) and (v.get("disabled") is True or v.get("enabled") is False)))
            for n, v in servers.items() if isinstance(n, str)]


def _hermes_mcp(p):
    """Names (and enabled) of mcp_servers in Hermes' config.yaml, read line by line (no values are kept)."""
    out, inside, cur = [], False, None
    for line in _read(p, 400000).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[:1].isspace():
            inside = line.startswith("mcp_servers:")
            cur = None
            continue
        if not inside:
            continue
        m = re.match(r"^  ([A-Za-z0-9_.-]+):\s*$", line)
        if m:
            cur = [m.group(1), True]
            out.append(cur)
            continue
        m = re.match(r"^    enabled:\s*(\S+)", line)
        if m and cur is not None:
            cur[1] = not _false(m.group(1))
    return [(n, en) for n, en in out]


def _mcp_items(agent, names, source, code_on, code_off="mcp_off", status_on="ready"):
    out = []
    for name, enabled in names:
        if not NAME_OK.match(name):
            continue
        st, code = (status_on, code_on) if enabled else ("needs_setup", code_off)
        out.append(_item(agent, "mcp", name, f"MCP server '{name}' configured in {TOOL[agent]}", source, "",
                         status=st, code=code))
    return out


# ---------------------------------------------------------------- per agent
def discover_claude(R, hidden):
    out, seen = [], set()
    _skills_from("claude", _skill_files(R["claude_skills"]), lambda n: f"/{n}", seen, out, hidden)
    _commands_from("claude", R["claude_commands"], lambda n: f"/{n}", out, hidden)
    installed = (_json(R["claude_plugins"]) or {}).get("plugins") or {}
    enabled = (_json(R["claude_settings"]) or {}).get("enabledPlugins") or {}
    for pid, entries in sorted(installed.items()):
        if not isinstance(entries, list) or not entries:
            continue
        pname = pid.split("@", 1)[0]
        if not NAME_OK.match(pname):
            continue
        ent = next((e for e in entries if isinstance(e, dict) and e.get("scope") == "user"), entries[0])
        path = Path(str((ent or {}).get("installPath") or ""))
        on = enabled.get(pid) is True
        st, code = ("ready", "") if on else ("needs_setup", "plugin_off")
        man = _json(path / ".claude-plugin" / "plugin.json") or {}
        out.append(_item("claude", "plugin", pname, man.get("description") or f"Claude Code plugin {pid}", path, "",
                         plugin=pname, status=st, code=code or "plugin_container", invocable=False))
        sub = []
        _skills_from("claude", _skill_files(path / "skills"), lambda n, p=pname: f"/{p}:{n}", set(), sub, hidden,
                     plugin=pname, status=st, code=code)
        _commands_from("claude", path / "commands", lambda n, p=pname: f"/{p}:{n}", sub, hidden, plugin=pname)
        for it in sub:
            if not on:
                it.update(status="needs_setup", reason_code="plugin_off",
                          reason=REASONS["plugin_off"].format(tool=TOOL["claude"], why=""))
        out += sub
    d = _json(R["claude_json"]) or {}
    names = [(n, True) for n in (d.get("mcpServers") or {}) if isinstance(n, str)] if isinstance(d, dict) else []
    out += _mcp_items("claude", names, R["claude_json"], "claude_mcp")
    return out


def discover_codex(R, hidden):
    out, seen = [], set()
    files = (_skill_files(R["codex_skills"]) + _skill_files(R["codex_skills"] / ".system")
             + _skill_files(R["agents_skills"]))
    _skills_from("codex", files, lambda n: f"${n}", seen, out, hidden)
    try:
        with open(R["codex_config"], "rb") as f:
            cfg = tomllib.load(f)
    except (OSError, ValueError):
        cfg = {}
    servers = cfg.get("mcp_servers") or {}
    names = [(n, not (isinstance(v, dict) and v.get("enabled") is False)) for n, v in servers.items()]
    out += _mcp_items("codex", names, R["codex_config"], "codex_mcp")
    for pid in sorted((cfg.get("plugins") or {}).keys()):
        pname = str(pid).split("@", 1)[0]
        if NAME_OK.match(pname):
            out.append(_item("codex", "plugin", pname, f"Codex plugin {pid}", R["codex_config"], "", plugin=pname,
                             status="not_supported", code="codex_plugins_locked", invocable=False))
    return out


def discover_agy(R, hidden):
    out, seen = [], set()
    _skills_from("agy", _skill_files(R["agy_skills"], 2) + _skill_files(R["agy_builtin"], 2), lambda n: f"/{n}",
                 seen, out, hidden)
    plugins, failed = _state.get("plugin_cache"), ""
    if plugins is None:
        try:
            plugins = agy_plugin_list()
        except Exception as ex:
            failed = f"{type(ex).__name__}"
            plugins = [{"name": p.name, "enabled": None, "path": str(p), "skills": []}
                       for p in sorted(R["agy_plugins"].glob("*")) if p.is_dir()] if R["agy_plugins"].is_dir() else []
        _state["plugin_cache"] = plugins if not failed else None
    for p in plugins or []:
        pname = str(p.get("name") or "")
        if not NAME_OK.match(pname):
            continue
        path = Path(str(p.get("path") or R["agy_plugins"] / pname))
        on = p.get("enabled")
        st, code = (("ready", "plugin_container") if on else ("needs_setup", "plugin_off") if on is False
                    else ("unverified", "plugin_list_failed"))
        out.append(_item("agy", "plugin", pname, f"agy plugin {pname} {p.get('version') or ''}".strip(), path, "",
                         plugin=pname, status=st, code=code, why=failed, invocable=False))
        files = _skill_files(path / "skills", 2)
        names = {f.parent.name for f in files}
        listed = [s for s in (p.get("skills") or []) if isinstance(s, str) and s not in names]
        # 12-Nov: verified live with a temporary agy plugin (installed, "/name" ran it, uninstalled)
        sst, scode = (("ready", "") if on else ("needs_setup", "plugin_off") if on is False
                      else ("unverified", "plugin_list_failed"))
        _skills_from("agy", files, lambda n: f"/{n}", seen, out, hidden, plugin=pname, status=sst, code=scode)
        for s in listed:
            if NAME_OK.match(s) and (pname, s) not in seen:
                seen.add((pname, s))
                out.append(_item("agy", "skill", s, f"skill of the agy plugin {pname}", path, f"/{s}", plugin=pname,
                                 status=sst, code=scode, why=failed))
    out += _mcp_items("agy", _mcp_names_json(R["agy_mcp"]), R["agy_mcp"], "agy_mcp_all")
    return out


def discover_hermes(R, hidden):
    out = []
    _skills_from("hermes", _skill_files(R["hermes_skills"], 9), lambda n: f"/{n}", set(), out, hidden)
    out += _mcp_items("hermes", _hermes_mcp(R["hermes_config"]), R["hermes_config"], "config_mcp")
    return out


def discover_kimi(R, hidden):
    out, seen = [], set()
    # 12-Nov live tests through Agent Studio: AgentStudio/kimi-home/skills and ~/.agents/skills both run natively
    _skills_from("kimi", _skill_files(R["kimi_studio_skills"]) + _skill_files(R["agents_skills"]), lambda n: f"/skill:{n}",
                 seen, out, hidden)
    _skills_from("kimi", _skill_files(R["kimi_skills"]), lambda n: f"/skill:{n}",
                 seen, out, hidden, status="unverified", code="kimi_outside_home")
    out += _mcp_items("kimi", _mcp_names_json(R["kimi_mcp"]), R["kimi_mcp"], "kimi_no_mcp", code_off="kimi_no_mcp",
                      status_on="not_supported")
    for it in out:
        if it["kind"] == "mcp":
            it.update(status="not_supported", reason_code="kimi_no_mcp", reason=REASONS["kimi_no_mcp"])
    return out


def discover_deepseek(R, hidden):
    out = []
    _skills_from("deepseek", _skill_files(R["dsh_skills"]) + _skill_files(R["agents_skills"]), lambda n: f"/{n}",
                 set(), out, hidden)
    return out


DISCOVER = {"claude": discover_claude, "codex": discover_codex, "agy": discover_agy, "hermes": discover_hermes,
            "kimi": discover_kimi, "deepseek": discover_deepseek}


# ---------------------------------------------------------------- signature, build, background sync
def signature():
    """mtime_ns and size of every discovered file, root folder and config file: changes when anything is added,
    edited or removed. Cheap (stat only, no parsing)."""
    R = roots()
    paths = [R[k] for k in ("claude_skills", "claude_commands", "claude_plugins", "claude_settings", "claude_json",
                            "agents_skills", "codex_skills", "codex_config", "agy_skills", "agy_builtin", "agy_plugins",
                            "agy_mcp", "hermes_skills", "hermes_config", "kimi_skills", "kimi_studio_skills",
                            "kimi_mcp", "dsh_skills")]
    paths += _skill_files(R["claude_skills"]) + list(R["claude_commands"].glob("*.md") if R["claude_commands"].is_dir() else [])
    paths += _skill_files(R["agents_skills"]) + _skill_files(R["codex_skills"]) + _skill_files(R["codex_skills"] / ".system")
    paths += _skill_files(R["agy_skills"], 2) + _skill_files(R["agy_builtin"], 2) + _skill_files(R["hermes_skills"], 9)
    paths += _skill_files(R["kimi_skills"]) + _skill_files(R["kimi_studio_skills"]) + _skill_files(R["dsh_skills"])
    if R["agy_plugins"].is_dir():
        for p in R["agy_plugins"].glob("*"):
            paths += [p, p / "skills"] + _skill_files(p / "skills", 2)
    for entries in ((_json(R["claude_plugins"]) or {}).get("plugins") or {}).values():
        for e in entries if isinstance(entries, list) else []:
            if isinstance(e, dict) and e.get("installPath"):
                ip = Path(e["installPath"])
                paths += [ip, ip / "skills", ip / "commands"] + _skill_files(ip / "skills")
    sig = []
    for p in paths:
        try:
            st = os.stat(p)
            sig.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((str(p), 0, -1))
    return hash(tuple(sorted(sig)))


def build(sig=None, plugins_again=False):
    """Discover everything now (thread-safe). plugins_again re-runs agy plugin list."""
    with _build_lock:
        R = roots()
        sig = signature() if sig is None else sig
        if plugins_again:
            _state["plugin_cache"] = None
        items, errors, hidden, agents = [], [], [0], {}
        for agent in config.ALL_AGENTS:
            st, code, why = agent_status(agent)
            agents[agent] = {"status": st, "reason_code": code,
                             "reason": REASONS.get(code, "").format(tool=TOOL[agent], why=why) if code else "",
                             "tool": TOOL[agent], "note": NOTES[agent]}
            try:
                found = DISCOVER[agent](R, hidden)
            except Exception as ex:      # one agent's broken config never hides the others
                errors.append(f"{agent}: {type(ex).__name__}: {ex}"[:200])
                found = []
            if st != "ready":
                for it in found:
                    if it["status"] in RUNNABLE:
                        it.update(status="needs_setup", reason_code=code, reason=agents[agent]["reason"])
            agents[agent]["count"] = len(found)
            items += found
        ids = set()
        uniq = []
        for it in items:
            if it["id"] not in ids:
                ids.add(it["id"])
                uniq.append(it)
        with _lock:
            _state.update(items=uniq, sig=sig, generated=time.time(), agents=agents, hidden=hidden[0], errors=errors)
        return uniq


def check():
    """Rebuild when the signature changed. Returns True when it rebuilt."""
    sig = signature()
    if sig != _state.get("sig"):
        build(sig, plugins_again=True)
        return True
    return False


def refresh():
    build(plugins_again=True)
    return snapshot()


def snapshot():
    with _lock:
        if _state["generated"]:
            return dict(_state)
    build()
    with _lock:
        return dict(_state)


def start(interval=60):
    """Background sync: warm the menu now, then re-check the signature every `interval` seconds."""
    global _thread
    if _thread and _thread.is_alive():
        return

    def loop():
        try:
            build()
        except Exception:
            pass
        while True:
            time.sleep(interval)
            try:
                check()
            except Exception:
                pass
    _thread = threading.Thread(target=loop, name="capabilities-sync", daemon=True)
    _thread.start()


def item(cid):
    return next((it for it in snapshot()["items"] if it["id"] == cid), None)


def runnable(it):
    """(ok, http-style reason) for executing this item."""
    if not it:
        return False, "that skill or tool is not available any more"
    if not it.get("invocable"):
        return False, "this is a plugin: pick one of its skills or commands"
    if it["status"] not in RUNNABLE:
        return False, f"{it['title']} cannot run: {it['reason'] or it['status']}"
    return True, ""


def prompt_for(it, args):
    """The exact text the agent's CLI receives (ask_peer --native), and the MCP servers to switch on for the call."""
    args = (args or "").strip()
    if it["kind"] == "mcp":
        allow = [it["name"]] if it["agent"] in ("claude", "codex") else None
        return args, allow
    return (it["token"] + (" " + args if args else "")), None


# ---------------------------------------------------------------- usage, favourites, suggestions
_ulock = threading.Lock()


def _usage_path():
    return config.DATA / "capabilities_usage.json"


def usage():
    try:
        d = json.loads(_usage_path().read_text(encoding="utf-8"))
        return {"counts": dict(d.get("counts") or {}), "last": dict(d.get("last") or {}),
                "favorites": [x for x in d.get("favorites") or [] if isinstance(x, str)]}
    except (OSError, ValueError):
        return {"counts": {}, "last": {}, "favorites": []}


def _save(d):
    p = _usage_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def record_use(cid):
    with _ulock:
        d = usage()
        d["counts"][cid] = int(d["counts"].get(cid, 0)) + 1
        d["last"][cid] = time.time()
        _save(d)


def set_favorite(cid, on):
    with _ulock:
        d = usage()
        fav = [x for x in d["favorites"] if x != cid]
        if on:
            fav.insert(0, cid)
        d["favorites"] = fav[:200]
        _save(d)
        return d["favorites"]


# Arabic words Tarek types -> the English words skill descriptions use (suggestions only)
AR_HINTS = {"عرض": "presentation slides deck pptx", "بريزنتيشن": "presentation slides pptx", "شرائح": "slides deck pptx",
            "اكسل": "excel xlsx spreadsheet", "إكسل": "excel xlsx spreadsheet", "جدول": "table spreadsheet xlsx",
            "وورد": "word docx document", "مستند": "document docx", "ملف": "file document", "pdf": "pdf",
            "تصميم": "design ui", "صفحة": "page web frontend", "واجهة": "ui interface frontend design",
            "فيديو": "video", "صورة": "image", "صور": "image images", "صوت": "audio voice", "بحث": "research search",
            "ابحث": "research search web", "كود": "code", "برمجة": "code", "اختبار": "test testing",
            "بيانات": "data analysis", "تحليل": "analysis analyze data", "رسم": "chart diagram", "تقرير": "report",
            "ايميل": "email", "إيميل": "email", "بريد": "email", "سياسة": "policy", "عقد": "contract legal",
            "اجتماع": "meeting", "مهام": "tasks", "خطة": "plan planning", "متصفح": "browser", "موقع": "website web browser",
            "مراجعة": "review", "ترجمة": "translate translation", "موظفين": "employees hr people",
            "رواتب": "payroll compensation", "تسويق": "marketing", "مبيعات": "sales", "مالية": "finance"}
STOP = set("the a an and or of to for in on with by from is are be this that it as at into your you use when "
           "any all can will not using used skill skills".split())


def _ctx_words(context):
    text = str(context or "").lower()
    extra = " ".join(v for k, v in AR_HINTS.items() if k in text)
    return {w for w in words(text + " " + extra) if len(w) >= 3 and w not in STOP}


def suggestions(items, context, use=None, limit=8):
    cw = _ctx_words(context)
    if not cw:
        return []
    use = use or usage()
    scored = []
    for it in items:
        if it["status"] not in RUNNABLE or not it.get("invocable"):
            continue
        nw = set(words(it["name"]) + words(it.get("plugin")))
        dw = set(words(it["description"])) - STOP
        sc = 3 * len(cw & nw) + len(cw & dw)
        if sc:
            scored.append((sc + min(3, int(use["counts"].get(it["id"], 0))) * 0.5, it["id"]))
    scored.sort(key=lambda x: -x[0])
    return [i for _, i in scored[:limit]]


def query(agent="", kind="", q="", context="", category="", ready_only=False, limit=60):
    """The menu's data: the best `limit` matches, facets over the agent/kind choice, and the favourites, most used and
    suggested items (full objects, so the menu can show them without a second request)."""
    snap = snapshot()
    items = snap["items"]
    use = usage()
    agents = [a for a in str(agent or "").split(",") if a in config.ALL_AGENTS]
    kinds = [k for k in str(kind or "").split(",") if k in KINDS]
    ql = str(q or "").strip().lower().lstrip("/$")
    if ql.startswith("skill:"):
        ql = ql[6:]
    scope = [it for it in items if (not agents or it["agent"] in agents) and (not kinds or it["kind"] in kinds)
             and (not ready_only or it["status"] == "ready")]
    out = [it for it in scope if (not category or it["category"] == category)
           and (not ql or ql in it["title"].lower() or ql in it["description"].lower())]

    def rank(it):
        t = it["title"].lower()
        hit = (0 if it["name"].lower().startswith(ql) or t.startswith(ql) else 1 if ql in t else 2) if ql else 0
        return (hit, 0 if it["status"] == "ready" else 1 if it["status"] == "unverified" else 2, t)
    out.sort(key=rank)
    facets = {"agents": {}, "kinds": {}, "categories": {}, "statuses": {}}
    for it in items:
        for f, v in (("agents", it["agent"]), ("kinds", it["kind"]), ("statuses", it["status"])):
            facets[f][v] = facets[f].get(v, 0) + 1
    for it in scope:
        facets["categories"][it["category"]] = facets["categories"].get(it["category"], 0) + 1
    by_id = {it["id"]: it for it in scope}
    most = [i for i, _ in sorted(use["counts"].items(), key=lambda x: (-x[1], -use["last"].get(x[0], 0))) if i in by_id][:6]
    limit = max(1, min(int(limit or 60), 5000))
    return {"items": out[:limit], "matched": len(out), "facets": facets, "agents": snap["agents"],
            "favorites": [by_id[f] for f in use["favorites"] if f in by_id][:12],
            "most_used": [by_id[i] for i in most],
            "suggested": [by_id[i] for i in suggestions(scope, context, use, limit=6)],
            "generated": snap["generated"], "hidden_not_invocable": snap["hidden"], "errors": snap["errors"],
            "total": len(items)}
