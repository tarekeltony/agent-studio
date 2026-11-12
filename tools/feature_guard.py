"""Refuses an install that would drop a feature another session added (11-Nov-2026).

On 11-Nov two sessions (Claude and Codex) installed whole copies of web/v3.js built from different bases, and the later
install silently removed five features of the earlier one. Run this on the folder you are about to install FROM; it
exits 1 and names what is missing. When you add a feature, add one marker for it here in the same commit.

usage: python tools/feature_guard.py <service folder>   (the folder that holds studio/ and web/)"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

MARKERS = {
    "web/v3.js": {
        "text size": "function applyTextSize",
        "request card": "ask-card",
        "resizable side panels": "function panelGrip",
        "library": "function openLibrary",
        "private side chat": "function openSide",
        "while you were away": "function awayCompute",
        "side list by time or project": "function listBy",
        "side list footer": "footAgents",
        "companion": "function companionEvent",
        "companion restore": "function restoreCompanion",
        "portraits": "myth-portrait-",
        "two-line rows": "function titleDir",
        "home team and week": "function teamHtml",
        "cairo 12-hour": "const TZ = 'Africa/Cairo';",
        "clickable paths": "function linkify(div)",
        "file addresses as links": "function toPath(t)",
        "improve request": "async function improveRequest()",
        "slash menu": "function updateSlashPop()",
        "slash native send": "native: nativeFor(text)",
    },
    "web/v3.css": {
        "side list footer": ".agentsline .sa {",
        "side list switch": ".listby {",
        "away card": ".away",
        "companion": ".companion",
        "slash menu": ".slash-pop {",
    },
    "web/v3.html": {"library button": 'id="goLib"', "text size button": 'id="goText"', "companion rail": 'id="companion"'},
    "studio/server.py": {
        "library": "/api/library",
        "side chat": "/side",
        "seen": "/seen",
        "auto organize": "organize/backfill",
        "list view setting": "ui_list_by",
        "companion setting": "ui_companions",
        "spoken acknowledgement": "/api/voice/ack",
        "open a named file": "/api/open-path",
        "improve route": "/api/improve",
        "slash menu api": "/api/capabilities",
        "slash native message": "def _post_native(",
    },
    "studio/orchestrator.py": {"visible steps": "events_full=", "companion update line": "studio_takeaway",
                               "partial files kept": 'kind="partial file"', "reply-to quote": "_replyto.block(",
                               "slash native call": "def post_native("},
    "studio/voice.py": {"fast listening": "def listen_smart", "quick acknowledgement": "def quick_ack"},
    "studio/adapters.py": {"visible steps": "--events-full", "slash native flag": '"--native"'},
    "studio/store.py": {"full event history": "def events(self, sid, after=0, limit=None):"},
}
FILES = ["studio/capabilities.py", "studio/replyto.py", "studio/improve.py", "studio/daily_backup.py", "tools/restore_backup.py", "studio/autoname.py", "studio/sidechat.py", "studio/references.py", "web/companion-motion.js"]

REPO_ONLY = ["RESTORE.md", "requirements.txt"]   # repo files the installed app does not carry


def missing(root):
    root, out = Path(root), []
    for rel, marks in MARKERS.items():
        p = root / rel
        text = p.read_text(encoding="utf-8") if p.is_file() else ""
        out += [f"{rel}: {name}" for name, mark in marks.items() if mark not in text]
    out += [f"{rel}: file" for rel in FILES if not (root / rel).is_file()]
    if (root / ".git").exists():
        out += [f"{rel}: file" for rel in REPO_ONLY if not (root / rel).is_file()]
    return out


if __name__ == "__main__":
    gone = missing(sys.argv[1])
    print("\n".join(["MISSING"] + gone) if gone else "all features present")
    sys.exit(1 if gone else 0)
