"""The message Tarek is replying to, quoted in the brief (12-Nov-2026).

Tarek wrote "@Claude انا متفق مع رأي هيرميس" and Claude answered a different point: Hermes' reply never reached it
(see store.events, the 5000-event cap). Besides that fix, the brief now quotes the reply Tarek is reacting to, word for
word, so an agent never has to guess what "I agree with Hermes" refers to:
  - when Tarek names other agents (any common spelling, with or without @), their latest reply before his message;
  - otherwise the latest reply by another agent before his message, when it came after this agent last spoke
    (Tarek is usually reacting to what is on his screen).
No model call and no delay: it reads the conversation's own record.
"""
import re
import time

CONTRACT_BLOCK = re.compile(r"```peer-result.*?```", re.S)   # same as orchestrator's (no import cycle)

NAMES = {
    "claude": r"claude|كلود|كلاود",
    "codex": r"codex|كودكس|كوديكس|كودكس",
    "agy": r"\bagy\b|antigravity|آجي|ايه جي",
    "hermes": r"hermes|هيرمس|هيرميس|هرمس|هرميس",
    "kimi": r"kimi|كيمي|كيمى",
    "deepseek": r"deepseek|ديب ?سيك",
}
NAME_RX = {a: re.compile(p, re.I) for a, p in NAMES.items()}
LABEL = {"claude": "Claude", "codex": "Codex", "agy": "agy", "hermes": "Hermes", "kimi": "Kimi", "deepseek": "DeepSeek"}
MAX_CHARS = 2400


def named(text):
    """Agents named in Tarek's text, in order of first appearance."""
    hits = []
    for a, rx in NAME_RX.items():
        m = rx.search(text or "")
        if m:
            hits.append((m.start(), a))
    return [a for _, a in sorted(hits)]


def _text(e):
    b = e.get("body") or {}
    return b.get("text") if isinstance(b, dict) else ""


def targets(events, agent, user_seq, text):
    """-> list of agent.message events Tarek's message (at user_seq) is replying to."""
    replies = [e for e in events if e["type"] == "agent.message" and e["seq"] < user_seq and _text(e)
               and (e.get("msg_type") or "response") in ("response", "decision")]
    others = [a for a in named(text) if a != agent]
    out = []
    for a in others:
        last = next((e for e in reversed(replies) if e["sender"] == a), None)
        if last:
            out.append(last)
    if out or named(text) and not others:
        return out[:2]
    mine = next((e["seq"] for e in reversed(replies) if e["sender"] == agent), 0)
    last_other = next((e for e in reversed(replies) if e["sender"] != agent), None)
    return [last_other] if last_other and last_other["seq"] > mine else []


def block(events, agent, user_seq, text):
    """Brief lines quoting what Tarek replies to, or [] when there is nothing to quote."""
    found = targets(events, agent, user_seq, text)
    if not found:
        return []
    lines = ["", "## The message Tarek is replying to (read it before you answer)"]
    for e in found:
        body = CONTRACT_BLOCK.sub("", _text(e)).strip()
        if len(body) > MAX_CHARS:
            body = body[:MAX_CHARS] + " [...]"
        when = time.strftime("%I:%M %p", time.localtime(e.get("ts") or 0)).lstrip("0")
        lines += [f"**{LABEL.get(e['sender'], e['sender'])}** ({when}):", body, ""]
    lines.append("Tarek's new message above refers to this. Answer what he says about it; do not switch to an older point.")
    return lines
