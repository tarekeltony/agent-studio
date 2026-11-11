"""Shared task state: what the team currently knows about a conversation's task (09-Nov-2026).

Tarek: "The team retains my instructions and corrections ... Do not rely solely on the last response. Do not resend the
entire conversation indiscriminately on every call. Explicit corrections must supersede earlier information while
retaining a traceable change history."

The state is DERIVED from the conversation's own authoritative records every time, never a second copy that can drift:
Tarek's messages (verbatim, in order), his explicit edits to the state ("state.edited" events), proposals he approved or
rejected (the existing proposal records, bound to file version and hash), the brief, the files, task outcomes and what
agents reported in their result blocks. It reads through the store, so an ephemeral (sensitive) conversation's state lives
in memory only, exactly like its messages, and after a restart the state says its content is gone instead of looking empty.

Rules (after Codex's design review, 09-Nov):
- Nothing is superseded by a guess. Wording such as "instead" only HINTS a possible correction in the inspector; an item's
  status changes only through Tarek's explicit mark. Agents are told that the later instruction wins where two conflict.
- Every snapshot has a revision (the seq of the newest user-authored event it includes). Each dispatch records the revision
  it was built from, so a result that predates a later correction is labelled as such, and reused checkpoints and retries
  get the current snapshot too.
- Instructions are never cut mid-sentence or silently dropped: the renderer drops lower-priority sections first, reports
  what it omitted, and grows the budget for Tarek's instructions when it has to.
- Blind calls (independent drafts and assessments, verifiers, anonymous merges) receive only Tarek's own inputs, approved
  decisions and reference files. No agent-authored content from the current work. This is prompt-level isolation; with
  full access an agent could still read files, which the independence audit observes and reports.
"""
import re
import threading

from . import config

# Explicit correction: kind "correction" or Tarek's "ask for an edit" on a reply (reply_to). Cue words only produce a
# hint for the inspector ("possible correction"), never a status change.
CORRECTION_HINT = re.compile(
    r"\b(instead|actually|correction|scratch that|ignore (?:that|what)|change (?:it|this|that) to|stop using|replace)\b"
    r"|بدل|بدلا|مش كده|مش كدا|غلط|صحح|صحّح|عدّل|متعملش|ماتعملش|ما تعملش|متستخدمش|ما تستخدمش|انسى|بلاش", re.I)

USER_AUTHORED = ("user.message", "state.edited", "proposal.resolved", "decision.note", "brief.updated")
EDIT_ACTIONS = ("supersede", "withdraw", "restore", "edit", "standing")
_cache = {}
_cache_lock = threading.Lock()


def _short(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if len(s) <= n:
        return s
    cut = s[:n]
    sp = max(cut.rfind(". "), cut.rfind("، "), cut.rfind(" "))
    return (cut[:sp] if sp > n * 0.6 else cut) + "…"


def _list(v):
    if isinstance(v, list):
        return [str(x) for x in v if str(x).strip()]
    if isinstance(v, str) and v.strip():
        return [v]
    return []


def build(store, sid, upto=None):
    """The task state of conversation `sid`, as of event `upto` (default: now). Cached per (sid, last seq, upto)."""
    last = store.last_seq(sid)
    key = (last, upto)
    with _cache_lock:
        hit = _cache.get(sid)
        if hit and hit[0] == key:
            return hit[1]
    st = _build(store, sid, upto)
    with _cache_lock:
        _cache[sid] = (key, st)
    return st


def forget(sid=None):
    """Drop the cached state (one conversation, or all when sid is None). Called when content is deleted or cleared, so
    no copy of a purged conversation stays in memory (security review, 09-Nov)."""
    with _cache_lock:
        if sid is None:
            _cache.clear()
        else:
            _cache.pop(sid, None)


def _build(store, sid, upto):
    s = store.session(sid) or {}
    events = [e for e in store.events(sid) if upto is None or e["seq"] <= upto]
    cut_ts = events[-1]["ts"] if (upto is not None and events) else None
    b1 = store.brief(sid, 1) or {}
    bl = store.brief(sid) or {}
    available = bool(s.get("content_available", True))
    project = (s.get("project") or "").strip()
    objective = {"request": b1.get("request") or "", "constraints": bl.get("constraints") or "",
                 "acceptance": bl.get("acceptance") or "", "brief_version": bl.get("version") or 1,
                 "project": project, "sensitive": bool(s.get("sensitive"))}
    references = [{"kind": "attachment", "name": a.get("name") or str(a.get("path", "")).replace("/", "\\").rsplit("\\", 1)[-1],
                   "path": a.get("path"), "source": "your request", "status": "current"}
                  for a in (bl.get("attachments") or b1.get("attachments") or [])]
    instructions, by_seq = [], {}
    assumptions, questions, remaining = [], [], []
    next_step, final = None, None
    disagreements, decision_notes = [], {}
    revision = 0
    for e in events:
        t, m, body = e["type"], e.get("meta") or {}, e.get("body") or {}
        if t in USER_AUTHORED:
            revision = e["seq"]
        if t == "user.message":
            text = (body.get("text") or "").strip()
            note = bool(m.get("note")) or e.get("msg_type") == "note"
            kind = m.get("kind") or e.get("msg_type") or "message"
            item = {"seq": e["seq"], "text": text, "kind": "note" if note else kind, "to": e.get("recipient") or "all",
                    "at": e["ts"], "reply_to": m.get("reply_to"),
                    "correction": (not note) and bool(kind == "correction" or m.get("reply_to")),
                    "hint": (not note) and bool(CORRECTION_HINT.search(text)) and not (kind == "correction" or m.get("reply_to")),
                    "status": "active", "standing": False, "history": [],
                    "content_retained": e.get("content_retained", True)}
            instructions.append(item)
            by_seq[e["seq"]] = item
        elif t == "state.edited":
            it = by_seq.get(m.get("target_seq"))
            act = m.get("action")
            if not it or act not in EDIT_ACTIONS:
                continue
            it["history"].append({"seq": e["seq"], "action": act, "at": e["ts"], "old": it["text"] if act == "edit" else None,
                                  "reason": body.get("reason") or ""})
            if act == "supersede":
                it["status"], it["superseded_by"] = "superseded", m.get("by_seq")
            elif act == "withdraw":
                it["status"] = "withdrawn"
            elif act == "restore":
                it["status"] = "active"
                it.pop("superseded_by", None)
            elif act == "edit" and body.get("text"):
                it["text"] = body["text"].strip()
            elif act == "standing":
                it["standing"] = bool(m.get("value", True))
        elif t == "decision.note":
            decision_notes[m.get("proposal_id")] = (body.get("reason") or "").strip()
        elif t == "agent.message":
            pr = body.get("peer_result") or {}
            agent = e.get("sender")
            role = (m.get("role") or "")
            if role.startswith("independent") or "drafter" in role:
                continue     # blind work is not team knowledge until a coordinator has compared it
            for a in _list(pr.get("assumptions")):
                assumptions.append({"agent": agent, "text": a, "seq": e["seq"]})
            for q in _list(pr.get("questions")) + _list(pr.get("open_questions")):
                questions.append({"agent": agent, "text": q, "seq": e["seq"]})
            if pr.get("remaining") is not None:
                remaining = [{"agent": agent, "text": r, "seq": e["seq"]} for r in _list(pr.get("remaining"))]
            if pr.get("next_step") or pr.get("next_action"):
                next_step = {"agent": agent, "text": str(pr.get("next_step") or pr.get("next_action")), "seq": e["seq"]}
            if pr.get("position") == "object":
                for o in _list(pr.get("objections")):
                    disagreements.append({"agent": agent, "text": o, "seq": e["seq"], "round": e.get("round")})
        elif t == "final.result":
            oc = body.get("outcome") or {}
            final = {"seq": e["seq"], "status": m.get("status"), "agent": oc.get("final_agent"),
                     "verdict": m.get("verdict"), "unresolved": oc.get("unresolved") or []}
    approved, rejected = [], []
    for p in store.proposals(sid):
        if cut_ts is not None and (p.get("decided_at") or p.get("created_at") or 0) > cut_ts:
            continue
        row = {"id": p["id"], "title": p.get("title") or "(title not retained)", "author": p.get("author"),
               "artifact_id": p.get("artifact_id"), "version": p.get("version"), "sha256": p.get("sha256"),
               "decided_at": p.get("decided_at")}
        if p["status"] == "approved":
            approved.append(row)
        elif p["status"] == "rejected":
            rejected.append(dict(row, reason=decision_notes.get(p["id"], "")))
    latest = {}
    for a in store.artifacts(sid):
        if cut_ts is not None and a["created"] > cut_ts:
            continue
        k = (a["name"], a["owner"])        # one line per file per owner: same names from two agents stay apart
        if k not in latest or a["version"] > latest[k]["version"]:
            latest[k] = a
    deliverables = [{"id": a["id"], "name": a["name"], "version": a["version"], "sha256": a["sha256"], "owner": a["owner"],
                     "verification": a["verification"], "path": a["path"], "kind": a["kind"]}
                    for a in sorted(latest.values(), key=lambda x: x["created"])]
    tasks = [t for t in store.tasks(sid) if cut_ts is None or t["created"] <= cut_ts]
    done = [t for t in tasks if t["status"] in ("completed", "partial")]
    open_fail = []
    for t in tasks:
        if t["status"] in ("failed", "blocked", "timeout", "interrupted", "cancelled"):
            redone = any(o["created"] > t["created"] and o["status"] in ("completed", "partial") and
                         (o["step_key"] == t["step_key"] or o["step_key"].startswith(t["step_key"] + "-")) for o in tasks)
            if not redone:
                open_fail.append({"task_id": t["id"], "agent": t["agent"], "role": t["role"], "status": t["status"],
                                  "error": (t["outcome"] or {}).get("error")})
    inherited = None
    if s.get("parent_id") and upto is None:
        # 09-Nov: a branch starts from its parent's state at the branch point (instructions, decisions, references, files)
        try:
            inherited = build(store, s["parent_id"], int(s.get("branch_seq") or 0) or None)
        except Exception:
            inherited = None
    if inherited:
        for i in reversed(inherited["instructions"]):
            if i["status"] == "active":
                instructions.insert(0, dict(i, inherited=True, seq=f"main#{i['seq']}"))
        approved = [dict(d, title=d["title"] + " (from the main path)") for d in inherited["decisions"]["approved"]] + approved
        rejected = inherited["decisions"]["rejected"] + rejected
        references = references + [{"kind": "file from the main path", "name": f"{d['name']} v{d['version']}",
                                     "path": d["path"], "status": "current"} for d in inherited["deliverables"]]
        if not objective["acceptance"]:
            objective["acceptance"] = inherited["objective"]["acceptance"]
        objective["branch_of"] = {"session": s["parent_id"], "at_seq": s.get("branch_seq"), "label": s.get("branch_label"),
                                  "main_request": inherited["objective"]["request"][:1500]}
    refs_extra = []
    if True:      # 11-Nov: general references and the SAP baseline apply without a project too
        try:
            from . import references as refmod    # the project's reference workspace (current entries only)
            refs_extra = refmod.for_project(project)
        except Exception:
            refs_extra = []
    return {
        "session": sid, "revision": revision, "as_of_seq": events[-1]["seq"] if events else 0,
        "content_available": available, "objective": objective, "instructions": instructions,
        "decisions": {"approved": approved, "rejected": rejected},
        "disagreements": disagreements[-12:], "assumptions": assumptions[-12:], "questions": questions[-12:],
        "references": references + refs_extra, "deliverables": deliverables,
        "progress": {"calls_done": len(done), "calls_total": len(tasks),
                     "completed": [{"agent": t["agent"], "role": t["role"], "status": t["status"], "task_id": t["id"]}
                                   for t in done][-12:],
                     "open_failures": open_fail, "remaining": remaining, "next_step": next_step, "final": final},
    }


def render(st, scope="full", budget=6000):
    """The block an agent receives. scope: blind | chat | full (see the module docstring). Sections are added in priority
    order; Tarek's instructions are mandatory (the budget grows for them), everything else is dropped whole when it does
    not fit, and the block says what was left out."""
    o = st["objective"]
    head = ["Maintained by Agent Studio from Tarek's own messages and decisions (revision "
            f"{st['revision']}; not any agent's memory). Where two of Tarek's instructions conflict, the LATER one applies. "
            "Items under 'No longer applies' were withdrawn or superseded by Tarek. Only Tarek approves decisions; "
            "agents' assumptions are not decisions."]
    if not st.get("content_available", True):
        head.append("This sensitive conversation's earlier content is no longer available (kept in memory only and lost "
                    "on restart). Work only from what this call gives you.")
    sections = []   # (priority name, lines, mandatory)
    if scope != "chat":
        obj = ["### Objective", _short(o["request"], 2500)]
        if o.get("branch_of"):
            bo = o["branch_of"]
            obj.append(f"This conversation explores an ALTERNATIVE ('{bo.get('label') or 'alternative'}') branched from "
                       f"another conversation at message #{bo.get('at_seq')}. The main path is not changed by this work. "
                       "Main path's request: " + _short(bo.get("main_request"), 800))
        if o["constraints"]:
            obj.append("Constraints: " + _short(o["constraints"], 1200))
        if o["acceptance"]:
            obj.append("Acceptance criteria: " + _short(o["acceptance"], 1500))
        sections.append(("objective", obj, True))
    live = [i for i in st["instructions"] if i["status"] == "active" and i["text"]]
    if scope == "chat":
        keep = {i["seq"] for i in live if i["correction"] or i["standing"]} | {i["seq"] for i in live[-4:]}
        live = [i for i in live if i["seq"] in keep]
    if live:
        lines = ["### Tarek's instructions and corrections (oldest first; the later one applies on conflict)"]
        for i in live:
            tag = "CORRECTION" if i["correction"] else ("STANDING" if i["standing"] else ("note" if i["kind"] == "note" else "instruction"))
            to = "" if i["to"] in ("all", "coordinator", None) else f" (to {i['to']})"
            lines.append(f"- #{i['seq']} [{tag}]{to} {_short(i['text'], 1500)}")
        sections.append(("instructions", lines, True))
    gone = [i for i in st["instructions"] if i["status"] != "active"]
    if gone:
        sections.append(("no_longer", ["### No longer applies (do not follow)"] + [
            f"- #{i['seq']} {i['status'].upper()}" + (f" by #{i.get('superseded_by')}" if i.get("superseded_by") else "")
            + ": " + _short(i["text"], 160) for i in gone[-10:]], True))
    ap = st["decisions"]["approved"]
    if ap:
        sections.append(("approved", ["### Decisions Tarek approved (binding)"] + [
            f"- {_short(d['title'], 300)}" + (f" (file version v{d['version']}, sha256 {str(d['sha256'])[:12]})" if d.get("sha256") else "")
            for d in ap[-12:]], True))
    if scope != "chat" and st["references"]:
        sections.append(("references", ["### Reference files and sources (current versions only)"] + [
            f"- {r.get('name') or r.get('title')} ({r.get('kind', 'reference')}"
            + (f", version {r['version']}" if r.get("version") else "") + ")"
            + (f": {r['path']}" if r.get("path") else (": " + _short(r["content"], 400) if r.get("content") else ""))
            for r in st["references"][:20]], False))
    if scope == "full":
        rj = st["decisions"]["rejected"]
        if rj:
            sections.append(("rejected", ["### Alternatives Tarek rejected (do not bring back without new reasons)"] + [
                f"- {_short(d['title'], 200)}" + (f" (reason: {_short(d['reason'], 200)})" if d.get("reason") else "")
                for d in rj[-8:]], False))
        if st["deliverables"]:
            sections.append(("deliverables", ["### Current files (latest version of each, by owner)"] + [
                f"- {d['name']} v{d['version']} by {config.AGENT_LABEL.get(d['owner'], d['owner'])}, "
                f"{d['verification'] or 'not verified'}, sha256 {str(d['sha256'])[:12]}: {d['path']}"
                for d in st["deliverables"][-12:]], False))
        if st["disagreements"]:
            sections.append(("disagreements", ["### Recorded disagreements (open unless a decision above settles them)"] + [
                f"- {config.AGENT_LABEL.get(d['agent'], d['agent'])} (#{d['seq']}): {_short(d['text'], 220)}"
                for d in st["disagreements"][-6:]], False))
        p = st["progress"]
        prog = ["### Progress", f"- {p['calls_done']} of {p['calls_total']} agent calls finished"]
        if p["final"]:
            prog.append(f"- latest final result: message #{p['final']['seq']} ({p['final']['status']})")
        prog += [f"- not done yet: {config.AGENT_LABEL.get(f['agent'], f['agent'])} {f['role']} ({f['status']})"
                 for f in p["open_failures"][-4:]]
        prog += [f"- remaining: {_short(r['text'], 200)}" for r in p["remaining"][:6]]
        if p["next_step"]:
            prog.append(f"- next step: {_short(p['next_step']['text'], 200)}")
        sections.append(("progress", prog, False))
        if st["assumptions"] or st["questions"]:
            sections.append(("assumptions", ["### Assumptions and open questions reported by agents (not confirmed by Tarek)"]
                             + [f"- assumption ({config.AGENT_LABEL.get(a['agent'], a['agent'])}): {_short(a['text'], 200)}"
                                for a in st["assumptions"][-5:]]
                             + [f"- question ({config.AGENT_LABEL.get(q['agent'], q['agent'])}): {_short(q['text'], 200)}"
                                for q in st["questions"][-5:]], False))
        sections.append(("footer", ["'#n' is message n of this conversation. If you learn something the team should keep, add to "
                                    "your peer-result block \"assumptions\", \"questions\", \"remaining\" (lists) and "
                                    "\"next_step\" (string)."], False))
    out = list(head)
    used = len("\n".join(out))
    omitted = []
    mandatory = sum(len("\n".join(ls)) + 2 for _, ls, must in sections if must)
    room = budget if mandatory + used <= budget else mandatory + used + 50   # Tarek's instructions are never cut to fit
    for name, lines, must in sections:
        block = "\n".join([""] + lines)
        if must or used + len(block) <= room:
            out.append(block)
            used += len(block)
        else:
            omitted.append(name)
    if omitted:
        out.append(f"\n(Left out to keep this short: {', '.join(omitted)}. Ask the coordinator if you need them.)")
    return "\n".join(out)


def scope_for(role, chat=False, blind=False, thread="main"):
    role = (role or "").lower()
    if blind or thread in ("verifier", "merge") or role.startswith("independent") or "drafter" in role:
        return "blind"
    if chat or role.startswith("group"):
        return "chat"
    return "full"


def summary(st):
    """Counts the 'What the team knows' view shows first."""
    ins = st["instructions"]
    return {"revision": st["revision"], "instructions": sum(1 for i in ins if i["status"] == "active"),
            "corrections": sum(1 for i in ins if i["status"] == "active" and i["correction"]),
            "possible_corrections": sum(1 for i in ins if i["status"] == "active" and i.get("hint")),
            "no_longer_apply": sum(1 for i in ins if i["status"] != "active"),
            "approved": len(st["decisions"]["approved"]), "rejected": len(st["decisions"]["rejected"]),
            "files": len(st["deliverables"]), "open_failures": len(st["progress"]["open_failures"]),
            "questions": len(st["questions"]), "disagreements": len(st["disagreements"])}
