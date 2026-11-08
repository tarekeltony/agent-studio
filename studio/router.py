"""Automatic routing: pattern + coordinator + participants, each with a stated reason.

Rule-based on purpose: the choice is made by the service, shown to the user, and never claimed to be an agent's
judgement. Capability preferences follow PEER_ROUTING.md (provisional roles from the 01-Nov benchmark):
Codex = calculations, code, data; Claude = executive writing, M365/Lovable, judgement; agy = images, third voice.

v2 (01-Nov-2026, after the three-agent review of the user's experiment):
- an explicit plan in the request (per-agent round-1 tasks, a round count) is honoured: see plan.py;
- an agent's NAME is never a capability ("Codex" used to match code\\w* and made Codex coordinator);
- Arabic writing and creative cues count for Claude;
- planned_calls for a discussion is participants x rounds + 2 (final answer and its check).
"""
import re

from . import config
from . import plan as planmod

SIMPLE = re.compile(r"\b(rewrite|rephrase|reword|shorten|proofread|polish|fix (the )?(grammar|typos?)|translate|"
                    r"make (this|it) (shorter|clearer|more formal)|summari[sz]e (this|the following|the text))\b", re.I)
ANALYSIS = re.compile(r"\b(analy[sz]e|analysis|assess|evaluate|audit|review|recommend|compare|reconcile|verify|validate|"
                      r"investigate|diagnose|propos(e|al)|structure|benchmark|calculate|forecast)\b", re.I)
CONSEQUENTIAL = re.compile(r"\b(decision|decide|policy|board|ceo|coo|cfo|budget|legal|contract|salar|restructur|"
                           r"org(ani[sz]ation)? design|headcount|layoff|pricing|investment)\w*", re.I)
DEBATE = re.compile(r"\b(debate|argue|pros and cons|which (option|approach) is better|challenge (this|my)|devil'?s advocate)\b", re.I)
BUILD = re.compile(r"\b(build|implement|create|develop|produce|prepare|draft)\b", re.I)
CAP = {
    "agy": re.compile(r"\b(image|illustration|picture|photo|visual concept|key frame|logo|render)\w*|(صورة|رسم|شعار)", re.I),
    "codex": re.compile(r"\b(calculat|comput|count|sum|total|dedup|duplicate|csv|excel|xlsx|spreadsheet|python|code|"
                        r"script|bug|unit test|regex|sql|dataset|capacity)\w*|(احسب|حساب|جدول بيانات)", re.I),
    "claude": re.compile(r"\b(email|outlook|calendar|teams|sharepoint|lovable|executive|memo|narrative|letter|speech|"
                         r"arabic|deck|slides|policy|wording|tone|story|idea|video)\w*|"
                         r"(فكرة|قصة|سيناريو|صياغة|رسالة|بريد|فيديو|سياسة)", re.I),
}
AGENT_NAMES = re.compile(r"\b(claude|codex|agy|antigravity)\b|كلود|كلاود|كودكس|كوديكس", re.I)


# @mentions: Latin or Arabic spelling, any case. Order of first appearance is kept.
MENTION = re.compile(r"@(claude|codex|agy|antigravity|كلود|كلاود|كودكس|كوديكس)", re.I)
MENTION_AGENT = {"claude": "claude", "codex": "codex", "agy": "agy", "antigravity": "agy",
                 "كلود": "claude", "كلاود": "claude", "كودكس": "codex", "كوديكس": "codex"}


def mentions(text):
    out = []
    for m in MENTION.finditer(text or ""):
        a = MENTION_AGENT[m.group(1).lower()]
        if a not in out:
            out.append(a)
    return out


def list_items(text):
    return len(re.findall(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S", text))


def capability(text):
    text = AGENT_NAMES.sub(" ", text or "")     # an agent's name is not a capability
    hits = {a: len(rx.findall(text)) for a, rx in CAP.items()}
    best = max(hits, key=hits.get)
    return (best if hits[best] else None), hits


def members(route, sensitive=False, native_auth=""):
    """Agents in the conversation (reachable with 'Everyone' and the To chips), not only the ones the first request
    used. Older sessions have no stored list: with auto_join they get all three. agy cannot run without keeping its own
    history, so a sensitive conversation without written authorization for that leaves agy out."""
    m = list(route.get("members") or config.AGENTS)
    if sensitive and not native_auth:
        m = [a for a in m if a != "agy"]
    elif "agy" not in m and any("agy is left out" in r for r in route.get("reasons") or []):
        m.append("agy")      # left out only for history; now authorized (Tarek's standing choice, 02-Nov): back in
    return m


def decide(request, attachments=(), mode="auto", coordinator="auto", constraints="", acceptance="", auto_join=True):
    text = " ".join([request or "", constraints or "", acceptance or ""])
    words = len((request or "").split())
    cap, hits = capability(text)
    reasons = []
    pattern = mode
    pl = planmod.parse(request)
    named = list(pl["assignments"])
    if mode == "auto":
        if pl["explicit"] and (len(named) >= 2 or (pl["rounds"] or 0) >= 2):
            pattern = "discussion"
            reasons.append("your request sets out a collaboration plan ("
                           + (f"{len(named)} agents with their own first-round tasks" if named else "a discussion")
                           + (f", {pl['rounds']} rounds" if pl["rounds"] else "") + ")")
        elif DEBATE.search(text):
            pattern = "discussion"
            reasons.append("the request asks for an argued exchange (debate / pros and cons)")
        elif SIMPLE.search(request or "") and words < 400 and not attachments:
            pattern = "direct"
            reasons.append("a simple rewrite or summary of supplied text: one agent is enough; more agents add cost, not quality")
        elif list_items(request or "") >= 3 and BUILD.search(text):
            pattern = "team"
            reasons.append(f"{list_items(request)} separate deliverables were listed: bounded workstreams with one owner each")
        elif ANALYSIS.search(text) or attachments or words > 150:
            pattern = "review"
            why = []
            if ANALYSIS.search(text):
                why.append("substantive analysis")
            if attachments:
                why.append(f"{len(attachments)} source file(s)")
            if words > 150:
                why.append("a long brief")
            reasons.append("independent review: " + ", ".join(why) + "; a second agent checks the result blind before comparison")
        elif cap and cap != "claude":
            pattern = "handoff"
            reasons.append(f"a bounded task that matches {config.AGENT_LABEL[cap]}'s verified strength; the coordinator checks the result")
        elif auto_join:
            pattern = "group"
            reasons.append("a short conversational message: all three agents are in the conversation and each answers for itself")
        else:
            pattern = "direct"
            reasons.append("a short, low-risk request: direct execution by one agent")
    else:
        reasons.append(f"mode chosen by you: {pattern}")

    # coordinator
    if coordinator in config.AGENTS:
        coord = coordinator
        reasons.append(f"coordinator chosen by you: {config.AGENT_LABEL[coord]}")
    else:
        if pattern in ("direct",) and cap:
            coord = cap
        elif pattern == "handoff":
            coord = "claude" if cap != "claude" else "codex"
        elif pattern == "discussion":
            coord = cap if cap in ("claude", "codex") else "claude"
        else:
            coord = cap or "claude"
        reasons.append(f"coordinator {config.AGENT_LABEL[coord]}: " + (
            f"best capability match ({', '.join(f'{config.AGENT_LABEL[a]} {n}' for a, n in hits.items() if n)})" if cap
            else "default for judgement, writing and integration"))

    named_by_at = mentions(request)
    if named_by_at and mode == "auto" and pattern in ("group", "direct", "handoff") and coordinator not in config.AGENTS:
        # "@Codex ..." in the first message: only the mentioned agent(s) answer; the others stay in the conversation
        coord = named_by_at[0]
        pattern = "group" if len(named_by_at) > 1 else "direct"
        reasons.append("you mentioned " + ", ".join("@" + config.AGENT_LABEL[a] for a in named_by_at)
                       + ": only " + ("they answer" if len(named_by_at) > 1 else "that agent answers"))
    others = [a for a in config.AGENTS if a != coord]
    consequential = bool(CONSEQUENTIAL.search(text))
    if pattern == "group":
        participants = [a for a in config.AGENTS if a in named_by_at] if len(named_by_at) > 1 and mode == "auto" \
            else list(config.AGENTS)
        roles = {a: "group member (answers for itself)" for a in participants}
    elif pattern == "direct":
        participants, roles = [coord], {coord: "executor"}
    elif pattern == "handoff":
        executor = cap if cap and cap != coord else others[0]
        participants, roles = [coord, executor], {executor: "executor", coord: "coordinator and checker"}
    elif pattern == "review":
        if mode == "review" or consequential:
            participants = [coord] + others
            if consequential and mode == "auto":
                reasons.append("consequential subject (decision, policy, budget or organisation): all three assess independently")
        else:
            reviewer = "codex" if coord != "codex" else "claude"
            if cap == "codex" and coord != "codex":
                reviewer = "codex"
            participants = [coord, reviewer]
            reasons.append(f"two agents are enough: {config.AGENT_LABEL[coord]} produces, {config.AGENT_LABEL[reviewer]} assesses blind")
        roles = {a: ("coordinator and independent assessor" if a == coord else "independent assessor") for a in participants}
    elif pattern == "discussion":
        participants = [a for a in config.AGENTS if a in named] if len(named) >= 2 else [coord] + others[:2]
        if coord not in participants:
            participants = [coord] + participants
        roles = {a: "contributor" + ("; writes the final answer" if a == coord else "") for a in participants}
    else:  # team
        participants = [coord] + others
        roles = {coord: "coordinator (plans, integrates)", **{a: "workstream owner (assigned by plan)" for a in others}}
    verifier = None
    if pattern not in ("direct", "group"):
        verifier = next((a for a in participants if a != coord), others[0])
        roles[verifier] = roles.get(verifier, "") + "; final verifier" if verifier in roles else "final verifier"
    rounds = pl["rounds"] or (2 if pattern == "discussion" else None)
    if pattern == "discussion":
        reasons.append(f"{len(participants)} agents work independently first, then discuss ({rounds} round"
                       f"{'s' if rounds > 1 else ''} in all); {config.AGENT_LABEL[coord]} writes the final answer and "
                       f"{config.AGENT_LABEL[verifier]} checks it")
    if auto_join:
        reasons.append("Claude, Codex and agy are all in this conversation: a message to Everyone reaches each of them")
    return {"pattern": pattern, "coordinator": coord, "participants": participants, "roles": roles,
            "members": list(config.AGENTS) if auto_join else list(participants),
            "verifier": verifier, "reasons": reasons, "capability_hits": hits, "consequential": consequential,
            "plan": pl, "rounds": rounds}


def planned_calls(route, settings):
    n = len(route["participants"])
    p = route["pattern"]
    rounds = int(settings.get("max_rounds", 3)) or 10 ** 6   # 0 = no ceiling
    if p == "direct":
        return 1
    if p == "group":
        return n            # each member answers once
    if p == "handoff":
        return 3            # executor, coordinator check, verifier note (verifier = coordinator role here)
    if p == "review":
        return n + n + 2    # blind round, comparison round, synthesis, verification
    if p == "discussion":
        r = min(int(route.get("rounds") or 2), rounds)
        return n * r + 2    # every participant each round, then the final answer and its check
    return 1 + n + 2        # team: plan, workstreams (estimate), integration, verification
