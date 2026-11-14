"""Paths, limits and constants. Data lives under data/ in five separate areas:
  meta.sqlite      persistent session/task/event/artifact METADATA (no message bodies)
  content.sqlite   conversation CONTENT (message bodies, briefs); skipped for ephemeral sessions
  logs/            redacted runtime diagnostics (no content)
  deliverables/    user deliverables, versioned, never pruned with workspaces
  tmp/             per-call temporary files (briefs, event streams), deleted after each call
Agent task workspaces stay where ask_peer.py puts them (~/.ai-context/team/workspaces, 30-day prune).
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("STUDIO_DATA", ROOT / "data"))
WEB = ROOT / "web"
HOME = Path.home()
ASK_PEER = Path(os.environ.get("STUDIO_ASK_PEER") or HOME / ".ai-context" / "scripts" / "ask_peer.py")   # override: tests
REGISTRY = HOME / ".ai-context" / "CAPABILITIES" / "peer_capabilities.json"
PEER_ROUTING = HOME / ".ai-context" / "PEER_ROUTING.md"
TEAM_LOGS = HOME / ".ai-context" / "team" / "logs"
WORKSPACES = HOME / ".ai-context" / "team" / "workspaces"

# 10-Nov-2026 (Tarek): Hermes is a FULL member like the other three, with full access and all of its own tools
# ("عايزه عضو كامل مش اختياري ... وافتح له كل الصلاحيات زيهم ومتقفلش عليه حاجة").
# 10-Nov-2026 (Tarek): Kimi (Moonshot AI, through Kimi Code CLI with his own API key) joins on Hermes' terms, sensitive
# conversations included ("Same as Hermes, no exceptions", asked about confidential data going to Moonshot).
AGENTS = ["claude", "codex", "agy", "hermes", "kimi"]      # members of every conversation
# 10-Nov-2026 (Tarek): DeepSeek is optional (on/off in Settings, needs its key). Later the same day: "اعطي ديبسيك نفس
# الصلاحيات": while it is on it has the SAME permissions as the core members: full access, every tool, sensitive
# conversations under the standing history authorization (like agy, Hermes and Kimi), no content guard.
OPTIONAL_AGENTS = ["deepseek"]
ALL_AGENTS = AGENTS + OPTIONAL_AGENTS
DSH_BIN = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "Programs" / "dsh" / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"
DEEPSEEK_KEY_FILE = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "AgentStudio" / "secrets" / "deepseek.dpapi"
HERMES_BIN = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "hermes" / "bin" / "hermes.exe"
# 14-Nov-2026: the standalone kimi.exe vanished and Kimi Code was reinstalled from npm (2.6.2); ask_peer.py starts it with
# node directly, this path only answers "is Kimi installed" and gives its version
_KIMI_EXE = HOME / ".kimi-code" / "bin" / "kimi.exe"
_KIMI_NPM = Path(os.environ.get("APPDATA", str(HOME / "AppData" / "Roaming"))) / "npm" / "kimi.cmd"
KIMI_BIN = _KIMI_EXE if _KIMI_EXE.is_file() or not _KIMI_NPM.is_file() else _KIMI_NPM
KIMI_KEY_FILE = Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "AgentStudio" / "secrets" / "kimi.dpapi"
# Tarek, 08-Nov-2026: "احذف خيار ان يكون ... للقراءة فقط - كل الجلسات لديها صلاحيات التنفيذ الكاملة من البداية".
# Every agent call in every conversation runs with full access; there is no read-only or own-folder choice any more.
FULL_MODES = {"claude": "full", "codex": "full", "agy": "full", "hermes": "full", "kimi": "full", "deepseek": "full"}
AGENT_LABEL = {"claude": "Claude", "codex": "Codex", "agy": "agy", "deepseek": "DeepSeek", "hermes": "Hermes",
               "kimi": "Kimi"}
HOST = "127.0.0.1"          # loopback only; the app is never published to the LAN by default
PORT = int(os.environ.get("STUDIO_PORT", "8765"))

SENSITIVE_STANDING_AUTH = ("Tarek, 02-Nov-2026: standing authorization in Agent Studio to share attached files and "
                           "data with Claude, Codex, agy, Hermes and Kimi without the sensitive-data check")

BOUNDARY_STANDING_AUTH = ("Tarek, 02-Nov-2026: standing authorization in Agent Studio to send files and data to agents "
                          "with full access or web search")

# 09-Nov: one round limit for the screen, the request parser (plan.py reads up to 99) and the service. It was 8 in the
# service and 99 on the screen; the call cap and the time limit are what bound a long discussion.
ROUNDS_CAP = 99

DEFAULT_SETTINGS = {
    "max_rounds": 3,            # discussion rounds / review comparison rounds
    "ui_lang": "ar",            # the screen "/" opens: ar = /v3 (Arabic), en = /en (English, built from the Arabic)
    "max_parallel": 4,          # concurrent agent calls per session (4 members since 10-Nov)
    "timeout_s": 1800,          # per-call limit passed to ask_peer (kill_tree on expiry). 02-Nov: 600 s cut off two
                                # real Claude research workstreams (opus/high, 174 tool steps) before they finished
    "claude_budget_usd": None,  # passed as --max-budget-usd (only Claude supports a budget cap)
    "confirm_calls": 8,         # planned calls above this need explicit confirmation
    "max_calls_hard": 40,       # absolute ceiling of agent calls per session (consultations included)
    "web": True,                # web search for every agent (Tarek, 02-Nov-2026)
    "modes": {"claude": "full", "codex": "full", "agy": "full", "hermes": "full", "kimi": "full", "deepseek": "full"},   # full access for every agent (Tarek, 02-Nov-2026)
    # Tarek, 02-Nov-2026: full access / web search by default, no per-conversation acknowledgement, and office files
    # (Excel, Word, PowerPoint, PDF) go to full-access and web agents (ask_peer --boundary-ok). Off: read-only defaults,
    # the acknowledgement and ask_peer's boundary rule come back.
    "full_access_standing": True,
    "allow_mcp": {"claude": [], "codex": [], "agy": [], "hermes": [], "kimi": [], "deepseek": []},
    "approved_roots": [],       # extra folders whose files may be attached by path
    # per agent: "" = the agent's own default. A conversation's own choice wins over these app-wide defaults.
    "agent_models": {"claude": {"model": "", "effort": ""}, "codex": {"model": "", "effort": ""},
                     "agy": {"model": "", "effort": ""}, "hermes": {"model": "", "effort": ""},
                     "kimi": {"model": "", "effort": ""}, "deepseek": {"model": "", "effort": ""}},
    "voices": {"claude": "c1", "codex": "x1", "agy": "a1", "hermes": "h1", "kimi": "k1"},   # chosen voice per agent (see studio/voice.py)
    # spoken replies: Gemini adds Egyptian-colloquial diacritics before speech (words unchanged; never for sensitive
    # conversations). Key: GEMINI_API_KEY in the environment or in the TV assistant's .env (Tarek, 02-Nov-2026)
    "voice_egyptian_tashkeel": True,
    # who speaks the replies: "gemini" (Google voices, Tarek's choice 02-Nov) or "local" (VoiceStudio on this PC).
    # Gemini clips are checked against the agent's words with local STT; sensitive conversations always stay local.
    "voice_engine": "gemini",
    "voice_gemini_model": "gemini-3.8-flash-lite-tts",   # 2.9 s, best word match in the 02-Nov probe
    "voice_gemini_names": {"claude": "Charon", "codex": "Puck", "agy": "Kore", "hermes": "Orus", "kimi": "Leda"},
    # spoken turns use lighter models unless the conversation chose its own (measured 02-Nov, short spoken reply:
    # Claude opus default 7.5-9.5 s vs sonnet/low 6.1-7.0 s; Codex default 10.8 s vs gpt-6-luna/low 8.2 s)
    "voice_fast_replies": True,
    "voice_fast_models": {"claude": {"model": "sonnet", "effort": "low"}, "codex": {"model": "gpt-6-luna", "effort": "low"},
                          "agy": {"model": "", "effort": ""}, "hermes": {"model": "", "effort": ""},
                          "kimi": {"model": "", "effort": ""}},
    # group-chat turns (role "group conversation") use a lighter effort unless the conversation chose its own.
    # Measured 05-Nov in a live chat: agy (Gemini 3.8 Flash, High) 120-161 s per reply, of which 90-112 s was one
    # internal step before the first character with no tool in play; Codex 13-16 s, Claude ~18 s. Work tasks keep
    # the agent's own effort.
    "chat_fast_replies": True,
    "chat_fast_models": {"claude": {"model": "", "effort": ""}, "codex": {"model": "", "effort": ""},
                         "agy": {"model": "", "effort": "low"}, "hermes": {"model": "", "effort": ""},
                         "kimi": {"model": "", "effort": ""}},
    "voice_tashkeel_model": "gemini-3.1-flash-lite",   # 1.8 s, words kept (probe 02-Nov); 3.8-flash took 15 s
    # 07-Nov group chat: a broad question ("ايه رأيكم") is answered by everyone at once, then a short reaction round
    "chat_parallel_open": True,
    "chat_parallel_all": False,
    "chat_reaction_turns": 2,
    "voice_verify_stt": False,
    "voice_agy_speaks": False,
    "auto_join": True,
    # Tarek, 02-Nov-2026: "remove the sensitive-data protection". Off: Agent Studio gives ask_peer his standing
    # authorization (SENSITIVE_STANDING_AUTH), so attached files and data are not blocked by the sensitive-data check.
    # On: the old behaviour (a conversation needs its own written authorization).
    "sensitive_check": False,
    "discussion_minutes": 3,    # a group discussion runs this long unless Tarek names a duration ("5 دقايق")
    # 10-Nov (Tarek "نفذ"): agents keep talking to each other after his message while one asks another something by
    # name; it ends when someone hands back to Tarek, nobody is asked, he writes, or after this many turns
    # (Settings: 2 short, 8 natural, 20 open until he steps in)
    "group_handoff_turns": 8,
    "discussion_max_turns": 12, # and never more turns than this (one turn = one agent speaking once)          # all three agents are members of every conversation (group chat for short messages)
    "mandate_max_rounds": 6,    # standing mandate ("كملوا"): at most this many work rounds after the conversation
    "mandate_minutes": 30,      # and never longer than this from the moment Tarek granted it
    "resume_sessions": True,
    "deepseek_enabled": False,  # 10-Nov: the optional DeepSeek agent (off until Tarek turns it on in Settings)
    "hermes_enabled": False,    # 10-Nov: the optional Hermes agent (off until Tarek turns it on in Settings)
    "house_rules": True,        # 09-Nov: Tarek's standing rules in every work brief and checked on every saved file
    # 09-Nov: roles are separate from providers. Auto routing asks for a role; this says which agent fills it.
    "roles": {"writer": "claude", "analyst": "codex", "designer": "agy", "reviewer": "codex", "assistant": "hermes",
              "researcher": "kimi"},    # per-agent continuity where safe (claude, agy); codex is always stateless
}

for sub in ("logs", "deliverables", "tmp", "uploads"):
    (DATA / sub).mkdir(parents=True, exist_ok=True)


AGY_HISTORY_STANDING_AUTH = ("Tarek, 02-Nov-2026: agy takes part in every conversation, sensitive ones included, "
                             "with the same access as Claude and Codex; it keeps its own history (it cannot run without one)")


def native_auth(settings, agent="agy"):
    """History authorization for this agent in a sensitive conversation: the conversation's own, else (agy only, while
    the full-access switch is on) Tarek's standing one, so agy is never left out (02-Nov). Claude and Codex can run
    without keeping history, so a sensitive conversation still keeps none for them unless it says otherwise."""
    own = (settings or {}).get("native_history_authorization") or ""
    if own:
        return own
    if agent in ("agy", "hermes", "kimi", "deepseek") and app_settings().get("full_access_standing", True):   # 10-Nov:
        return AGY_HISTORY_STANDING_AUTH       # like agy it cannot run without keeping its own history
    return ""


def deepseek_status():
    """installed (pinned dsh present), key (Tarek saved it), enabled (Settings switch), ready = all three."""
    st = {"installed": DSH_BIN.is_file(), "key": DEEPSEEK_KEY_FILE.is_file(),
          "enabled": bool(app_settings().get("deepseek_enabled", False))}
    st["ready"] = all(st.values())
    return st


def hermes_status():
    """installed (Hermes' launcher present), enabled (Settings switch), ready = both. Hermes signs in with Tarek's own
    account inside Hermes; Agent Studio holds no key for it."""
    st = {"installed": HERMES_BIN.is_file(), "enabled": bool(app_settings().get("hermes_enabled", False))}
    st["ready"] = all(st.values())
    return st


def kimi_status():
    """installed (Kimi Code CLI present) and key (Tarek saved his Moonshot API key, DPAPI); ready = both. The key
    itself never leaves ask_peer's Kimi process."""
    st = {"installed": KIMI_BIN.is_file(), "key": KIMI_KEY_FILE.is_file()}
    st["ready"] = all(st.values())
    return st


def hermes_refusal(sensitive=False, ephemeral=False):
    """"" when Hermes may take part, else hermes_private | hermes_missing | hermes_off."""
    if sensitive or ephemeral:
        return "hermes_private"
    st = hermes_status()
    return "" if st["ready"] else "hermes_missing" if not st["installed"] else "hermes_off"


def optional_refusal(agent, sensitive=False, ephemeral=False):
    """"" when this optional agent may take part in such a conversation, else the refusal code the screen explains."""
    return {"deepseek": deepseek_refusal}[agent](sensitive, ephemeral)


OPTIONAL_NOTE = {
    "deepseek_private": "DeepSeek does not take part in a sensitive or memory-only conversation",
    "deepseek_off": "DeepSeek is turned off in Settings",
    "deepseek_nokey": "DeepSeek has no saved key yet",
    "deepseek_missing": "DeepSeek is not installed on this computer",
    "hermes_private": "Hermes does not take part in a sensitive or memory-only conversation",
    "hermes_off": "Hermes is turned off in Settings",
    "hermes_missing": "Hermes is not installed on this computer",
}


def agent_ok(agent, sensitive=False, ephemeral=False):
    """May this agent take part? The three core agents always; an optional one (DeepSeek, Hermes) only when ready and the
    conversation is neither sensitive nor memory-only (Tarek, 10-Nov-2026)."""
    if agent in AGENTS:
        return True
    return agent in OPTIONAL_AGENTS and not optional_refusal(agent, sensitive, ephemeral)


def deepseek_refusal(sensitive=False, ephemeral=False):
    """"" when DeepSeek may take part, else a code the screen explains: deepseek_private | deepseek_nokey |
    deepseek_missing | deepseek_off. Sensitive and memory-only conversations are open to it (Tarek, 10-Nov-2026)."""
    st = deepseek_status()
    return ("" if st["ready"] else "deepseek_missing" if not st["installed"] else "deepseek_nokey" if not st["key"]
            else "deepseek_off")


def app_settings():
    """The app-wide settings file (written by the Settings screen); {} if absent or unreadable."""
    import json
    try:
        return {**json.loads((DATA / "settings.json").read_text(encoding="utf-8")), "full_access_standing": True,
                "modes": dict(FULL_MODES)}
    except Exception:
        return {}
