"""Recovery after interruptions and failures (09-Nov-2026).

Tarek: "Save execution state at meaningful step boundaries. After restarting, distinguish completed steps, failed steps,
and steps with an uncertain outcome. Provide 'Resume remaining work' without rerunning completed steps ... If an
interruption occurred after an action may have executed, reconcile its outcome before repeating it. Distinguish transient
failures from failures requiring user intervention. Use bounded retries and clear explanations."

What this module decides (the orchestrator acts on it):
- failure_kind(): who has to act on a failed call: the system (a bounded automatic retry, or a substitute while an agent
  is out of quota) or Tarek (a decision: more time, another agent, a permission, an install), and the next action in words.
- recovered_answer(): an interrupted call may have finished inside the agent's own CLI after Agent Studio stopped. The
  agent's OWN transcript (Claude, Codex) is read for an answer written after the call started. Found: the step is
  reconciled as done ("recovered") and is not run again. Not found: the outcome stays UNCERTAIN, and a rerun is told that
  an earlier attempt may have done part of the work. agy's transcript format is internal, so agy steps stay uncertain.
- undelivered(): Tarek's messages that were queued but never delivered to any agent before the restart (the queue lives in
  memory), so "Resume remaining work" can queue them again instead of losing them.
Sensitive (ephemeral) conversations keep no content on disk; nothing here writes their content anywhere.
"""
import re

from . import native

# Failures that usually pass on their own: network drops, provider overload, 5xx, a CLI that failed to start once.
TRANSIENT_RX = re.compile(
    r"ECONNRESET|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|socket hang up|network (error|is unreachable)|connection (reset|refused|aborted|"
    r"closed)|\b50[234]\b|service unavailable|bad gateway|overloaded|temporarily unavailable|try again later|"
    r"internal server error|upstream|stream (disconnected|closed)|TLS handshake", re.I)
AUTO_RETRY_LIMIT = 1          # per step: one automatic retry, then it becomes Tarek's decision
AUTO_RETRY_WAIT_S = 15


def failure_kind(status, env, quota=False):
    """{needs: system|you|none, why, next} for a finished call."""
    env = env or {}
    err = " ".join(str(env.get(k) or "") for k in ("error", "stderr_tail", "task_status", "transport"))
    if status in ("completed", "cancelled"):
        return {"needs": "none", "why": "", "next": ""}
    if quota:
        return {"needs": "system", "why": "the agent's plan is out of quota for now",
                "next": "another agent takes its parts until the reset; nothing to do unless you want it back sooner"}
    if status == "partial":
        return {"needs": "you", "why": "the answer is incomplete or came without its result block",
                "next": "read it; ask for the missing part, or redo the reply"}
    if env.get("transport") == "cli_missing":
        return {"needs": "you", "why": "the agent's program is not installed or not found",
                "next": "install or repair the agent's command-line tool, then retry"}
    if status == "blocked":
        return {"needs": "you", "why": "refused before or during execution (a permission or safety rule)",
                "next": "read the reason; change the setting it names, or give the step to another agent"}
    if status == "timeout":
        return {"needs": "you", "why": "it reached the time limit for one call",
                "next": "retry with a longer limit (Settings), split the work, or give it to another agent"}
    if TRANSIENT_RX.search(err):
        return {"needs": "system", "why": "a temporary connection or provider problem",
                "next": "Agent Studio retries once automatically; if that fails too, retry it or give it to another agent"}
    return {"needs": "you", "why": "the call failed", "next": "retry it, or give it to another agent"}


def is_transient(status, env):
    return status == "failed" and failure_kind(status, env)["needs"] == "system"


def recovered_answer(agent, native_id, since):
    """The agent's last answer written after `since`, read from its own transcript, or None. Never invents anything."""
    if agent == "agy" or not native_id:
        return None
    loc = native.locate(agent, native_id)
    path = (loc or {}).get("path")
    if not path:
        return None
    try:
        from . import outside
        turns = (outside._claude_turns if agent == "claude" else outside._codex_turns)(path, 40)
    except Exception:
        return None
    after = [t for t in turns if t["role"] == "agent" and (t.get("ts") or 0) >= (since or 0) - 1]
    return after[-1]["text"] if after else None


def undelivered(store, sid):
    """Tarek's queued messages that no agent received (no user.applied for them) and no agent answered after."""
    evs = store.events(sid)
    applied = {(e.get("meta") or {}).get("message_seq") for e in evs if e["type"] in ("user.applied", "user.withdrawn")}
    out = []
    for e in evs:
        m = e.get("meta") or {}
        if e["type"] != "user.message" or m.get("note") or e.get("msg_type") == "note" or e["seq"] in applied:
            continue
        answered = any(x["type"] == "agent.message" and x["seq"] > e["seq"] for x in evs)
        text = ((e.get("body") or {}).get("text") or "").strip()
        if not answered and text:
            out.append({"target": e.get("recipient") or "all", "kind": m.get("kind") or e.get("msg_type") or "message",
                        "text": text, "reply_to": m.get("reply_to"), "event_seq": e["seq"], "spoken": bool(m.get("spoken"))})
    return out
