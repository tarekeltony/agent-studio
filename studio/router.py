"""Automatic routing: pattern + coordinator + participants, each with a stated reason.

Rule-based on purpose: the choice is made by the service, shown to the user, and never claimed to be an agent's
judgement. Capability preferences follow PEER_ROUTING.md (provisional roles from the 01-Nov benchmark):
Codex = calculations, code, data; Claude = executive writing, M365/Lovable, judgement; agy = images, third voice.
"""
import re

from . import config

SIMPLE = re.compile(r"\b(rewrite|rephrase|reword|shorten|proofread|polish|fix (the )?(grammar|typos?)|translate|"
                    r"make (this|it) (shorter|clearer|more formal)|summari[sz]e (this|the following|the text))\b", re.I)
ANALYSIS = re.compile(r"\b(analy[sz]e|analysis|assess|evaluate|audit|review|recommend|compare|reconcile|verify|validate|"
                      r"investigate|diagnose|propos(e|al)|structure|benchmark|calculate|forecast)\b", re.I)
CONSEQUENTIAL = re.compile(r"\b(decision|decide|policy|board|ceo|coo|cfo|budget|legal|contract|salar|restructur|"
                           r"org(ani[sz]ation)? design|headcount|layoff|pricing|investment)\w*", re.I)
DEBATE = re.compile(r"\b(debate|argue|pros and cons|which (option|approach) is better|challenge (this|my)|devil'?s advocate)\b", re.I)
BUILD = re.compile(r"\b(build|implement|create|develop|produce|prepare|draft)\b", re.I)
CAP = {
    "agy": re.compile(r"\b(image|illustration|picture|photo|visual concept|key frame|logo|render)\w*", re.I),
    "codex": re.compile(r"\b(calculat|comput|count|sum|total|dedup|duplicate|csv|excel|xlsx|spreadsheet|python|code|"
                        r"script|bug|unit test|regex|sql|dataset|capacity)\w*", re.I),
    "claude": re.compile(r"\b(email|outlook|calendar|teams|sharepoint|lovable|executive|memo|narrative|letter|speech|"
                         r"arabic|deck|slides|policy|wording|tone)\w*", re.I),
}


def list_items(text):
    return len(re.findall(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S", text))


def capability(text):
    hits = {a: len(rx.findall(text)) for a, rx in CAP.items()}
    best = max(hits, key=hits.get)
    return (best if hits[best] else None), hits


def decide(request, attachments=(), mode="auto", coordinator="auto", constraints="", acceptance=""):
    text = " ".join([request or "", constraints or "", acceptance or ""])
    words = len((request or "").split())
    cap, hits = capability(text)
    reasons = []
    pattern = mode
    if mode == "auto":
        if DEBATE.search(text):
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
        else:
            coord = cap or "claude"
        reasons.append(f"coordinator {config.AGENT_LABEL[coord]}: " + (
            f"best capability match ({', '.join(f'{config.AGENT_LABEL[a]} {n}' for a, n in hits.items() if n)})" if cap
            else "default for judgement, writing and integration"))

    others = [a for a in config.AGENTS if a != coord]
    consequential = bool(CONSEQUENTIAL.search(text))
    if pattern == "direct":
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
        participants = [coord] + others[:2]
        roles = {coord: "proposer and decision owner", **{a: "respondent (critique)" for a in others[:2]}}
    else:  # team
        participants = [coord] + others
        roles = {coord: "coordinator (plans, integrates)", **{a: "workstream owner (assigned by plan)" for a in others}}
    verifier = None
    if pattern != "direct":
        verifier = next((a for a in participants if a != coord), others[0])
        roles[verifier] = roles.get(verifier, "") + "; final verifier" if verifier in roles else "final verifier"
    return {"pattern": pattern, "coordinator": coord, "participants": participants, "roles": roles,
            "verifier": verifier, "reasons": reasons, "capability_hits": hits, "consequential": consequential}


def planned_calls(route, settings):
    n = len(route["participants"])
    p = route["pattern"]
    rounds = int(settings.get("max_rounds", 3))
    if p == "direct":
        return 1
    if p == "handoff":
        return 3            # executor, coordinator check, verifier note (verifier = coordinator role here)
    if p == "review":
        return n + n + 2    # blind round, comparison round, synthesis, verification
    if p == "discussion":
        return 1 + rounds * n + 2
    return 1 + n + 2        # team: plan, workstreams (estimate), integration, verification
