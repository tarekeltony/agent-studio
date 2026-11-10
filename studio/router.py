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
    # 10-Nov: Hermes, Tarek's personal assistant: long-term memory of his work, past conversations, follow-ups and
    # reminders on a schedule, Telegram, its own skills library
    # 10-Nov: Kimi: very long material read whole, deep research
    "kimi": re.compile(r"\b(long (document|report|file|pdf)|whole (book|document|report)|entire (document|file)|"
                       r"deep research|research|literature|sources|cite|200 pages|hundreds of pages)\w*|"
                       r"(ملف طويل|تقرير طويل|كتاب كامل|الملف كله|بحث معمق|ابحث|مصادر)", re.I),
    "hermes": re.compile(r"\b(remember|recall|last time|previous(ly)?|history of|follow[- ]?up|remind|reminder|"
                         r"schedul|every (day|morning|week)|daily|weekly|cron|telegram|notify|skill|routine)\w*|"
                         r"(فاكر|افتكر|إفتكر|ذكرني|فكرني|تابع|متابعة|كل يوم|كل صباح|كل أسبوع|تليجرام|تلجرام|"
                         r"نبهني|ابعتلي|مهارة)", re.I),
}
# 09-Nov: files that are material to analyse (a document, a sheet, data). A picture pasted to illustrate a question is
# context, not material: it no longer turns a short question into a two-agent review on its own.
MATERIAL_EXT = (".xlsx", ".xls", ".xlsm", ".csv", ".docx", ".doc", ".pptx", ".pdf", ".txt", ".md", ".json", ".py", ".js",
                ".ts", ".sql", ".html", ".xml", ".zip")
# a short message asking the TEAM for views, or addressed to all of them, is a group conversation; any other short
# request is done by one agent (Tarek, 09-Nov: "Simple requests should not automatically invoke the whole team")
OPINION = re.compile(r"\b(what do you (all )?think|thoughts|opinions?|ideas|brainstorm|views?|discuss|any suggestions)\b|"
                     r"رأيكم|رايكم|أفكاركم|افكاركم|اقتراحاتكم|ايه رأيكم|إيه رأيكم|تفتكروا|اتناقشوا|ناقشوا|نقاش|حوار|"
                     r"اتكلموا مع بعض", re.I)
# a greeting with no task in it is said to everyone in the room
GREETING = re.compile(r"^\W*(hello|hi|hey|good (morning|evening|afternoon)|صباح الخير|صباح النور|مساء الخير|السلام عليكم|"
                      r"ازيكم|إزيكم|أهلا|اهلا|هاي)\b", re.I)
TEAM_ADDRESS = re.compile(r"\b(everyone|all of you|team|guys|keep going|carry on|keep working|don'?t stop)\b|يا جماعة|ياجماعة|"
                          r"يا شباب|يا رجالة|يا جدعان|يا اخوانا|كلكم|التلاتة|الثلاثة|يا فريق|مع بعض|سوا|\btogether\b|"
                          r"all three|all four|الأربعة|الاربعة|كملوا|كمّلوا|نفذوا|نفّذوا|اشتغلوا|استمروا|متوقفوش|"
                          r"ماتتوقفوش|لا تتوقفوا", re.I)   # a standing-mandate word speaks to the team
# roles are separate from providers: which agent fills a role is a setting (Settings > the agents), not an assumption
ROLE_OF_CAP = {"claude": "writer", "codex": "analyst", "agy": "designer", "hermes": "assistant", "kimi": "researcher"}
DEFAULT_ROLES = {"writer": "claude", "analyst": "codex", "designer": "agy", "reviewer": "codex", "assistant": "hermes",
                 "researcher": "kimi"}
ROLE_LABEL = {"writer": "writer", "analyst": "analyst", "designer": "designer", "reviewer": "reviewer",
              "assistant": "personal assistant (memory, follow-ups, Telegram)",
              "researcher": "researcher (very long material, deep research)"}
AGENT_NAMES = re.compile(r"\b(claude|codex|agy|antigravity|deepseek|hermes|kimi)\b|كلود|كلاود|كودكس|كوديكس|ديب ?سيك|هيرمس|هرمس|كيمي", re.I)


# @mentions: Latin or Arabic spelling, any case. Order of first appearance is kept. DeepSeek (10-Nov) is optional: a
# mention reaches it only when it may take part (the server and SessionRunner.call check, config.deepseek_refusal).
MENTION = re.compile(r"@(claude|codex|agy|antigravity|deepseek|hermes|kimi|كلود|كلاود|كودكس|كوديكس|ديب ?سيك|هيرمس|هرمس|كيمي)", re.I)
MENTION_AGENT = {"claude": "claude", "codex": "codex", "agy": "agy", "antigravity": "agy", "deepseek": "deepseek",
                 "كلود": "claude", "كلاود": "claude", "كودكس": "codex", "كوديكس": "codex", "ديب سيك": "deepseek",
                 "ديبسيك": "deepseek", "hermes": "hermes", "هيرمس": "hermes", "هرمس": "hermes", "kimi": "kimi", "كيمي": "kimi"}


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


def members(route, sensitive=False, native_auth="", ephemeral=False):
    """Agents in the conversation (reachable with 'Everyone' and the To chips), not only the ones the first request
    used. Older sessions have no stored list: with auto_join they get all of config.AGENTS. agy and Hermes cannot run
    without keeping their own history, so a sensitive conversation without written authorization leaves them out.
    Hermes (Tarek, 10-Nov) is a core member: a conversation that had all three earlier core agents gets it too.
    DeepSeek (Tarek, 10-Nov): while it is turned on, it is a member of every conversation that has all the core agents,
    sensitive and memory-only ones included (same permissions as the others)."""
    m = list(route.get("members") or config.AGENTS)
    if all(a in m for a in ("claude", "codex", "agy")):   # 10-Nov: Hermes joined the core after these were stored
        m += [a for a in config.AGENTS if a not in m]
    if not config.deepseek_status()["ready"]:
        m = [a for a in m if a not in config.OPTIONAL_AGENTS]
    elif all(a in m for a in config.AGENTS):
        m += [a for a in config.OPTIONAL_AGENTS if a not in m]
    if sensitive and not native_auth:   # agy, Hermes and Kimi (10-Nov) cannot run without keeping their own history
        m = [a for a in m if a not in ("agy", "hermes", "kimi", "deepseek")]
    elif "agy" not in m and any("agy is left out" in r for r in route.get("reasons") or []):
        m.append("agy")      # left out only for history; now authorized (Tarek's standing choice, 02-Nov): back in
    return m


def material(attachments):
    def nm(a):    # attachments arrive as dicts from the app and as plain names from the evaluation runner
        return str(a if isinstance(a, str) else (a or {}).get("name") or (a or {}).get("path") or "")
    return [a for a in attachments or [] if nm(a).lower().endswith(MATERIAL_EXT)]


def pick(role, roles, unavailable, avoid=()):
    """The agent that fills `role` (from Settings), or the next available one when it is out of quota or excluded."""
    first = (roles or DEFAULT_ROLES).get(role) or DEFAULT_ROLES[role]
    order = [first] + [a for a in config.AGENTS if a != first]
    for a in order:
        if a not in (unavailable or ()) and a not in avoid:
            return a
    return first


def decide(request, attachments=(), mode="auto", coordinator="auto", constraints="", acceptance="", auto_join=True,
           unavailable=(), roles=None, private=False):
    text = " ".join([request or "", constraints or "", acceptance or ""])
    words = len((request or "").split())
    cap, hits = capability(text)
    # the agents this conversation can use: the three core ones, plus DeepSeek when it is turned on and the conversation
    # is not private (sensitive or memory-only). Tarek, 10-Nov: it works with the others and gives its own view.
    pool = list(config.AGENTS) + ([] if not config.deepseek_status()["ready"] else list(config.OPTIONAL_AGENTS))
    roles = {**DEFAULT_ROLES, **{k: v for k, v in (roles or {}).items() if k in DEFAULT_ROLES and v in pool}}
    unavailable = [a for a in (unavailable or ()) if a in pool]
    mats = material(attachments)
    pictures = len(attachments or []) - len(mats)
    reasons = []
    if unavailable:
        reasons.append("out of quota now, so not chosen unless you pick it: " + ", ".join(config.AGENT_LABEL[a] for a in unavailable))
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
        elif SIMPLE.search(request or "") and words < 400 and not mats:
            pattern = "direct"
            reasons.append("a simple rewrite or summary of supplied text: one agent is enough; more agents add cost, not quality")
        elif list_items(request or "") >= 3 and BUILD.search(text):
            pattern = "team"
            reasons.append(f"{list_items(request)} separate deliverables were listed: bounded workstreams with one owner each")
        elif ANALYSIS.search(text) or mats or words > 150:
            pattern = "review"
            why = []
            if ANALYSIS.search(text):
                why.append("substantive analysis")
            if mats:
                why.append(f"{len(mats)} source file(s) to work from")
            if words > 150:
                why.append("a long brief")
            reasons.append("independent review: " + ", ".join(why) + "; a second agent checks the result blind before comparison")
        elif cap and cap != "claude":
            pattern = "handoff"
            reasons.append(f"a bounded task that matches {config.AGENT_LABEL[cap]}'s verified strength; the coordinator checks the result")
        elif auto_join and (OPINION.search(text) or TEAM_ADDRESS.search(text) or (GREETING.search(request or "")
                                                                                     and words <= 8)):
            pattern = "group"
            reasons.append("you asked the team for views (or addressed all of them): each agent answers for itself")
        else:
            pattern = "direct"
            reasons.append("a short, simple request: one agent is enough; more agents add time and usage, not quality. "
                           "The others stay in the conversation: write to Everyone or @name one to bring them in"
                           + (f" (the {pictures} picture(s) you attached are context, not material to review)" if pictures else ""))
    else:
        reasons.append(f"mode chosen by you: {pattern}")

    # coordinator
    if coordinator in config.ALL_AGENTS:
        coord = coordinator
        reasons.append(f"coordinator chosen by you: {config.AGENT_LABEL[coord]}")
    else:
        role = ROLE_OF_CAP.get(cap) if cap else "writer"
        best = pick(role, roles, unavailable)
        if pattern in ("direct",) and cap:
            coord = best
        elif pattern == "handoff":
            coord = pick("writer", roles, unavailable, avoid=(best,))
        elif pattern == "discussion":
            coord = best if best in ("claude", "codex") else pick("writer", roles, unavailable)
        else:
            coord = best
        reasons.append(f"coordinator {config.AGENT_LABEL[coord]}: " + (
            f"the {ROLE_LABEL.get(role, role)} role fits best ({', '.join(f'{config.AGENT_LABEL[a]} {n}' for a, n in hits.items() if n)})"
            if cap else "the writer role: judgement, writing and integration"))

    named_by_at = mentions(request)
    if named_by_at and mode == "auto" and pattern in ("group", "direct", "handoff") and coordinator not in config.ALL_AGENTS:
        # "@Codex ..." in the first message: only the mentioned agent(s) answer; the others stay in the conversation
        coord = named_by_at[0]
        pattern = "group" if len(named_by_at) > 1 else "direct"
        reasons.append("you mentioned " + ", ".join("@" + config.AGENT_LABEL[a] for a in named_by_at)
                       + ": only " + ("they answer" if len(named_by_at) > 1 else "that agent answers"))
    others = [a for a in pool if a != coord]
    consequential = bool(CONSEQUENTIAL.search(text))
    if pattern == "group":
        participants = [a for a in config.ALL_AGENTS if a in named_by_at] if len(named_by_at) > 1 and mode == "auto" \
            else list(pool)
        roles = {a: "group member (answers for itself)" for a in participants}
    elif pattern == "direct":
        participants, roles = [coord], {coord: "executor"}
    elif pattern == "handoff":
        executor = (pick(ROLE_OF_CAP[cap], roles, unavailable, avoid=(coord,)) if cap else
                    next((a for a in others if a not in unavailable), others[0]))
        participants, roles = [coord, executor], {executor: "executor", coord: "coordinator and checker"}
    elif pattern == "review":
        if mode == "review" or consequential:
            participants = [coord] + others
            if consequential and mode == "auto":
                reasons.append("consequential subject (decision, policy, budget or organisation): all of them assess independently")
        else:
            reviewer = pick("reviewer", roles, unavailable, avoid=(coord,))
            participants = [coord, reviewer]
            reasons.append(f"two agents are enough: {config.AGENT_LABEL[coord]} produces, {config.AGENT_LABEL[reviewer]} assesses blind")
        roles = {a: ("coordinator and independent assessor" if a == coord else "independent assessor") for a in participants}
    elif pattern == "discussion":
        participants = [a for a in pool if a in named] if len(named) >= 2 else [coord] + others
        if coord not in participants:
            participants = [coord] + participants
        roles = {a: "contributor" + ("; writes the final answer" if a == coord else "") for a in participants}
    else:  # team
        participants = [coord] + others
        roles = {coord: "coordinator (plans, integrates)", **{a: "workstream owner (assigned by plan)" for a in others}}
    verifier = None
    if pattern not in ("direct", "group"):
        rv = pick("reviewer", roles, unavailable, avoid=(coord,))
        verifier = rv if rv in participants else next((a for a in participants if a != coord), others[0])
        roles[verifier] = roles.get(verifier, "") + "; final verifier" if verifier in roles else "final verifier"
    rounds = pl["rounds"] or (2 if pattern == "discussion" else None)
    if pattern == "discussion":
        reasons.append(f"{len(participants)} agents work independently first, then discuss ({rounds} round"
                       f"{'s' if rounds > 1 else ''} in all); {config.AGENT_LABEL[coord]} writes the final answer and "
                       f"{config.AGENT_LABEL[verifier]} checks it")
    if auto_join:
        reasons.append(", ".join(config.AGENT_LABEL[a] for a in pool) + " are all in this conversation: a message to "
                       "Everyone reaches each of them")
    return {"pattern": pattern, "coordinator": coord, "participants": participants, "roles": roles,
            "members": (list(pool) + [a for a in participants if a not in pool]) if auto_join else list(participants),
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
