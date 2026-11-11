"""Private side chat with one agent (11-Nov-2026).

Tarek: "عايز اضيف خاصية اني ارد على كل موديل بشكل برايفيت بدون ما اغير سياق المحادثة بحيث يفهم حاجة معينة هو مش فاهمها
ويكمل شغله مثلا او اني اشكره على شغله وهكذا زي side chat".

A side note goes to ONE agent and is stored as its own event type ("side.message"), so:
  - the conversation itself does not change: no new chapter, nothing in the shared task state, nothing in the transcript,
    and no other agent ever receives it;
  - the agent answers in a separate read-only call that is not written into its own long-running conversation
    (no native history), with the recent conversation and this side thread as context;
  - the agent carries it forward: its later calls in this conversation get the last side notes exchanged with Tarek
    (block(), added to that agent's brief only), so an explanation given privately still shapes its work.
If that agent is in the middle of a call, the note is not answered now; it reaches the agent with its next call.
"""
import threading
import time
import uuid

from . import config
from .adapters import CallSpec

TYPE = "side.message"
_running = set()          # (sid, agent) with a side reply in flight
_lock = threading.Lock()


def _text(b):
    return b if isinstance(b, str) else ((b.get("text") or "") if isinstance(b, dict) else "")


def thread(store, sid, agent):
    """[(who, text, ts, queued)] for this agent: who is 'you' or the agent."""
    out = []
    for e in store.events(sid):
        if e["type"] == TYPE and (e.get("meta") or {}).get("agent") == agent and _text(e.get("body")):
            out.append(("you" if e.get("sender") == "you" else agent, _text(e.get("body")), e.get("ts"),
                        bool((e.get("meta") or {}).get("queued"))))
    return out


def block(store, sid, agent, n=6, per=700):
    """For this agent's own briefs only: the last private notes between Tarek and it."""
    th = thread(store, sid, agent)[-n:]
    if not th:
        return ""
    me = config.AGENT_LABEL.get(agent, agent)
    rows = "\n".join(f"- {'Tarek' if who == 'you' else me}: {txt[:per]}" for who, txt, _ts, _q in th)
    return ("\n\n## Private notes between Tarek and you (the other agents have not seen these; take them into account, "
            "do not quote them to the others)\n" + rows)


def agent_busy(store, sid, agent):
    return any(t["agent"] == agent and t["status"] == "running" for t in store.tasks(sid))


def prompt(runner, agent, text, history):
    me = config.AGENT_LABEL.get(agent, agent)
    past = "\n".join(f"- {'Tarek' if who == 'you' else me}: {txt[:900]}" for who, txt, _ts, _q in history[-8:])
    return (f"You are {me}. This is a PRIVATE side note from Tarek to you alone, beside the conversation you are part of. "
            "The other agents do not see it and it is not a new task: do not start work, do not use tools unless he "
            "explicitly asks you to look something up, and do not change any file. Answer him directly and briefly, in "
            "his language: if he explains or corrects something, confirm in one or two sentences what you now understand "
            "and how it changes what you will do next; if he thanks you, reply in a sentence; if he asks a question, "
            "answer it.\n\n"
            f"## The conversation so far\n{runner.transcript(limit=10, per=700)}\n\n"
            + (f"## Earlier private notes between you and Tarek\n{past}\n\n" if past else "")
            + f"## His private note now\n{text}\n")


def _reply(runner, adapter, agent, text, history, clean):
    sid, store = runner.sid, runner.store
    try:
        am = runner.agent_model(agent, chat=True)
        spec = CallSpec(agent=agent, brief={"objective": prompt(runner, agent, text, history)},
                        task_id=f"side-{agent}-{uuid.uuid4().hex[:8]}", caller="studio-side", perm_mode="read",
                        timeout_s=300, sensitive_ok=runner.sensitive_ok(), no_native_history=True,
                        workspace=str(config.DATA / "native" / sid / f"{agent}-side"),
                        title="Agent Studio · private note", model=am.get("model") or "", effort=am.get("effort") or "")
        env = adapter.start(spec, lambda e: None).wait()
        out = clean(env.get("result_text") or "") if env.get("transport") == "ok" else ""
        if out:
            store.add_event(sid, TYPE, kind="side", sender=agent, recipient="you", meta={"agent": agent, "private": True},
                            body={"text": out})
        else:
            store.add_event(sid, "side.failed", kind="side", sender=agent, recipient="you",
                            meta={"agent": agent, "private": True,
                                  "error": str(env.get("error") or env.get("task_status") or env.get("transport") or "no reply")[:200]})
    except Exception as ex:
        store.add_event(sid, "side.failed", kind="side", sender=agent, recipient="you",
                        meta={"agent": agent, "private": True, "error": f"{type(ex).__name__}: {ex}"[:200]})
    finally:
        with _lock:
            _running.discard((sid, agent))


def send(runner, adapter, agent, text, clean, wait=False):
    """Store Tarek's private note and, when the agent is free, get its private reply in the background."""
    sid, store = runner.sid, runner.store
    history = thread(store, sid, agent)
    with _lock:
        busy = agent_busy(store, sid, agent) or (sid, agent) in _running
        if not busy:
            _running.add((sid, agent))
    store.add_event(sid, TYPE, kind="side", sender="you", recipient=agent,
                    meta={"agent": agent, "private": True, "queued": busy}, body={"text": text})
    if busy:
        return {"ok": True, "queued": True}
    th = threading.Thread(target=_reply, args=(runner, adapter, agent, text, history, clean),
                          name=f"studio-side-{agent}", daemon=True)
    th.start()
    if wait:
        th.join()
    return {"ok": True, "queued": False, "at": time.time()}
