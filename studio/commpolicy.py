"""Communication policy for a team: who may message whom, and which step outputs a step may receive.

Pure module (no FastAPI, no store, no agents). The workflow engine routes every member message through allowed()
and builds every step's inputs through input_visibility(); the UI shows describe(team).

Team shape: {members: [{id, profile_id, role, reports_to, subteam, reviews, temporary}], leader,
subteams: [{id, name, lead}], communication: {mode, allow: [{from, to, types}]}}.

Message rules (allowed):
- Sender "tarek" may message anyone. Any known member may write to "tarek".
- Unknown sender or receiver: refused. A member never messages itself.
- "scope_change" never goes to a member: it always goes to Tarek (the engine raises scope_change.requested).
- "assign" is accepted only from a leader of the receiver: the team leader, the receiver's reports_to, or the lead
  of the receiver's subteam. This holds in every mode; a message never changes permissions.
- open: anyone to anyone.
- via_leader: the team leader talks to everyone; a member talks to the team leader, to its own manager
  (reports_to) and to its own direct reports. Member-to-member side channels are refused.
- subteam: members talk inside their subteam; each subteam lead talks with the team leader; the team leader also
  talks to members that belong to no subteam.
- independent_then_share: no member-to-member messages until the share point (the first share:true step has
  started); after it, anyone to anyone. Before it, evidence and results flow only through workflow steps.
- explicit: only pairs listed in communication.allow; "from"/"to" accept a member id, "role:<role>" or "*";
  "types" empty or missing means any type.

Input rules (input_visibility). A step only ever receives its declared `inputs` (never `after`); a member always
sees its own earlier outputs and Tarek's decisions. On top of that:
- open, via_leader, explicit: every declared input is visible (the wiring drawn in the workflow is the permission).
- independent_then_share: a step placed before the first share:true step (spec order) never receives another
  member's output, so drafts stay independent. The share step and every later step receive their declared inputs.
  Without any share step, no step receives another member's output.
- subteam: a step receives another member's output only when the producer is in the same subteam, the producer
  is the team leader or the consumer's own leader (reports_to or subteam lead), the consumer is the team leader,
  or the source step is marked "handoff": true (an explicit hand-over across subteams).
"""
from __future__ import annotations

TAREK = "tarek"
MODES = ("open", "via_leader", "subteam", "independent_then_share", "explicit")
LEADER_ONLY_TYPES = ("assign",)
TAREK_ONLY_TYPES = ("scope_change",)

MODE_LABELS = {
    "open": "Open: anyone may message anyone.",
    "via_leader": "Through the leader: members talk to the team leader and their own manager, not to each other.",
    "subteam": "Subteams: members talk inside their subteam; subteam leads talk with the team leader.",
    "independent_then_share": "Independent, then share: everyone works alone until the share step, then results are shared.",
    "explicit": "Explicit: only the listed sender and receiver pairs may talk.",
}


# ---------------------------------------------------------------- team helpers
def members(team):
    """{member id: member dict} for every member with an id."""
    return {m["id"]: m for m in (team or {}).get("members") or [] if isinstance(m, dict) and m.get("id")}


def mode(team):
    return ((team or {}).get("communication") or {}).get("mode") or "open"


def leader(team):
    return (team or {}).get("leader")


def subteam_of(team, member_id):
    return (members(team).get(member_id) or {}).get("subteam")


def subteam_lead(team, subteam_id):
    for s in (team or {}).get("subteams") or []:
        if s.get("id") == subteam_id:
            return s.get("lead")
    return None


def subteam_leads(team):
    return {s.get("lead") for s in (team or {}).get("subteams") or [] if s.get("lead")}


def leaders_of(team, member_id):
    """Members with authority over member_id: team leader, its reports_to, and the lead of its subteam."""
    m = members(team).get(member_id) or {}
    out = set()
    if leader(team) and leader(team) != member_id:
        out.add(leader(team))
    if m.get("reports_to") and m.get("reports_to") != member_id:
        out.add(m["reports_to"])
    lead = subteam_lead(team, m.get("subteam")) if m.get("subteam") else None
    if lead and lead != member_id:
        out.add(lead)
    return out


def is_leader_of(team, sender, receiver):
    return sender == TAREK or sender in leaders_of(team, receiver)


def _match(team, pattern, member_id):
    if pattern in (None, "*"):
        return True
    if isinstance(pattern, str) and pattern.startswith("role:"):
        role = pattern[5:].strip().casefold()
        return ((members(team).get(member_id) or {}).get("role") or "").casefold() == role
    return pattern == member_id


# ---------------------------------------------------------------- messages
def allowed(team, sender, receiver, msg_type="note", shared=False):
    """(bool, reason). shared=True once the share point of an independent_then_share workflow has started."""
    msg_type = msg_type or "note"
    if sender == TAREK:
        return True, "Tarek may message anyone"
    mem = members(team)
    if sender not in mem:
        return False, f"unknown sender {sender!r}"
    if msg_type in TAREK_ONLY_TYPES and receiver != TAREK:
        return False, "scope changes go to Tarek, not to a member"
    if receiver == TAREK:
        return True, "any member may write to Tarek"
    if receiver not in mem:
        return False, f"unknown receiver {receiver!r}"
    if sender == receiver:
        return False, "a member does not message itself"
    if msg_type in LEADER_ONLY_TYPES and not is_leader_of(team, sender, receiver):
        return False, f"{sender} is not a leader of {receiver}; only a leader can assign work"

    md = mode(team)
    lead = leader(team)
    if md == "open":
        return True, "open communication"
    if md == "via_leader":
        if sender == lead:
            return True, "the team leader may message everyone"
        if receiver == lead:
            return True, "members may message the team leader"
        if mem[sender].get("reports_to") == receiver:
            return True, "members may message their own manager"
        if mem[receiver].get("reports_to") == sender:
            return True, "managers may message their direct reports"
        return False, "via_leader: members talk through the team leader, not to each other"
    if md == "subteam":
        s_sub, r_sub = mem[sender].get("subteam"), mem[receiver].get("subteam")
        if s_sub and s_sub == r_sub:
            return True, "same subteam"
        leads = subteam_leads(team)
        if (sender == lead and receiver in leads) or (receiver == lead and sender in leads):
            return True, "subteam lead and team leader"
        if (sender == lead and not r_sub) or (receiver == lead and not s_sub):
            return True, "team leader and a member outside any subteam"
        return False, "subteam: messages stay inside the subteam; leads talk with the team leader"
    if md == "independent_then_share":
        if not shared:
            return False, "independent_then_share: no member-to-member messages before the share step"
        return True, "after the share step"
    if md == "explicit":
        for rule in ((team or {}).get("communication") or {}).get("allow") or []:
            types = rule.get("types") or []
            if _match(team, rule.get("from"), sender) and _match(team, rule.get("to"), receiver) and (
                    not types or msg_type in types):
                return True, "listed in the explicit rules"
        return False, f"explicit: {sender} to {receiver} ({msg_type}) is not listed"
    return False, f"unknown communication mode {md!r}"


# ---------------------------------------------------------------- step inputs
def _first_share_index(spec):
    for i, s in enumerate((spec or {}).get("steps") or []):
        if s.get("share"):
            return i
    return None


def _step_index(spec, step_id):
    for i, s in enumerate((spec or {}).get("steps") or []):
        if s.get("id") == step_id:
            return i
    return None


def input_visibility(team, spec, step, completed, member=None):
    """(visible, withheld). completed = {step id: {member, text, outputs?}} of finished steps.
    visible = [{step, member, text, outputs?}] in declared input order; withheld = [{step, member, reason}]."""
    if member is None:
        from .workflow import resolve_assignee  # local import: workflow imports this module
        member = resolve_assignee(step, team)
    by_id = {s.get("id"): s for s in (spec or {}).get("steps") or []}
    md = mode(team)
    mem = members(team)
    lead = leader(team)
    visible, withheld = [], []
    share_idx = _first_share_index(spec)
    my_idx = _step_index(spec, step.get("id"))
    for sid in step.get("inputs") or []:
        res = (completed or {}).get(sid)
        if not res:
            continue
        producer = res.get("member")
        item = {"step": sid, "member": producer, "text": res.get("text") or ""}
        if res.get("outputs"):
            item["outputs"] = res["outputs"]
        reason = None
        if producer in (member, TAREK):
            pass
        elif md == "independent_then_share":
            if share_idx is None or (my_idx is not None and my_idx < share_idx):
                reason = "drafts stay private until the share step"
        elif md == "subteam":
            me = mem.get(member) or {}
            prod = mem.get(producer) or {}
            ok = (member == lead or producer == lead or producer in leaders_of(team, member)
                  or (me.get("subteam") and me.get("subteam") == prod.get("subteam"))
                  or bool((by_id.get(sid) or {}).get("handoff")))
            if not ok:
                reason = "outside the subteam; mark the source step handoff to pass it across"
        if reason:
            withheld.append({"step": sid, "member": producer, "reason": reason})
        else:
            visible.append(item)
    return visible, withheld


def visible_inputs(team, spec, step, completed, member=None):
    """The completed step outputs this step may receive (see the module docstring for the rules)."""
    return input_visibility(team, spec, step, completed, member)[0]


# ---------------------------------------------------------------- UI summary
def describe(team):
    md = mode(team)
    parts = [MODE_LABELS.get(md, f"Unknown mode {md!r}: all member messages are refused.")]
    if leader(team):
        parts.append(f"Team leader: {leader(team)}.")
    subs = (team or {}).get("subteams") or []
    if md == "subteam" and subs:
        parts.append("Subteams: " + "; ".join(
            f"{s.get('name') or s.get('id')} (lead {s.get('lead') or 'none'})" for s in subs) + ".")
    if md == "explicit":
        rules = ((team or {}).get("communication") or {}).get("allow") or []
        if rules:
            parts.append("Allowed: " + "; ".join(
                f"{r.get('from')} to {r.get('to')}" + (f" ({', '.join(r['types'])})" if r.get("types") else "")
                for r in rules) + ".")
        else:
            parts.append("No pairs are listed, so members cannot message each other.")
    parts.append("Only a leader can assign work. Scope changes always go to Tarek. Tarek can message anyone.")
    return " ".join(parts)
