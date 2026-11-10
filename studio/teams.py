"""Custom AI teams: reusable agent profiles, versioned team configurations and portable team packages (09-Nov-2026).

Concepts are kept apart on purpose:
  provider      the integration that runs a call: "claude", "codex", "agy", "hermes" or "kimi" (through ask_peer)
  model/effort  what that provider offers (studio/models.py reads it from the provider's own sources; never guessed)
  profile       a reusable specialist (instructions, criteria, tools, references) on one provider
  member        one instance of a profile inside a team, with its own stable id, role and optional overrides
  role          the member's responsibility in the team; plain text. A role name never picks a model, a provider or a
                session: only the profile and the member's overrides do
  team          name plus a linear history of immutable versions; a run is pinned to one version
  session       recorded by the runtime, never here; packages never carry session ids

Everything lives in the META database (tables created idempotently, additive only). Profiles and team versions are
stored as JSON bodies so the shape can grow without schema changes.

Permissions are honest: every agent call in Agent Studio runs with full access (Tarek, 08-Nov-2026), so the only
permission mode a profile can carry is "full". The field exists so the screen shows it, not to pretend a narrower mode.
"""
import base64
import copy
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

from . import config, models

PROVIDERS = tuple(config.AGENTS)
PACKAGE_FORMAT = "agent-studio.team-package"
PACKAGE_VERSION = 1
MSG_TYPES = ("question", "evidence", "assign", "review_request", "scope_change")
COMM_MODES = ("open", "via_leader", "subteam", "independent_then_share", "explicit")
SPEC_POLICIES = ("ask", "leader_within_limits")
NAME_RX = re.compile(r"^[\w\-]{1,120}$")
ID_RX = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")
STEP_ID_RX = re.compile(r"[\w\-]{1,60}")
ROUTE_RX = re.compile(r"[\w \-]{1,60}")
SECRET_KEY_RX = re.compile(r"key|secret|token|password|passwd|credential|cookie|auth|session", re.I)
SECRET_VALUE_RX = re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{16,}|sk-ant-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}"
                             r"|github_pat_[A-Za-z0-9_]{20,}|xox[abpr]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{30,}"
                             r"|Bearer\s+[A-Za-z0-9._\-]{16,})")
REF_MAX_BYTES = 5 * 1024 * 1024        # one reference file embedded in a package
REF_TOTAL_BYTES = 20 * 1024 * 1024     # all reference files embedded in one package

PROFILE_FIELDS = ("name", "description", "provider", "model", "effort", "specialization", "responsibilities",
                  "instructions", "output_format", "completion_criteria", "tools", "references", "permissions")
# a member may override any profile field except its identity (name stays the profile's; the member has a role)
OVERRIDABLE = tuple(f for f in PROFILE_FIELDS if f != "name")

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_profiles(id TEXT PRIMARY KEY, name TEXT, provider TEXT, archived INTEGER DEFAULT 0,
  version INTEGER, created REAL, updated REAL, body TEXT);
CREATE TABLE IF NOT EXISTS teams(id TEXT PRIMARY KEY, name TEXT, archived INTEGER DEFAULT 0, current_version INTEGER,
  created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS team_versions(team_id TEXT, version INTEGER, data TEXT, note TEXT, created REAL,
  PRIMARY KEY(team_id, version));
"""


class TeamError(Exception):
    """A request the team layer refuses. http is the status the API answers with; errors carries structure problems."""

    def __init__(self, http, code, message, errors=None, report=None):
        super().__init__(message)
        self.http, self.code, self.message = http, code, message
        self.errors = errors or []
        self.report = report

    def detail(self):
        d = {"code": self.code, "message": self.message}
        if self.errors:
            d["errors"] = self.errors
        if self.report is not None:
            d["report"] = self.report
        return d


# ------------------------------------------------------------------------------------------------ providers
_CONCURRENCY = {
    "codex": "One Codex call at a time across the whole service (one service-wide slot); parallel Codex members queue "
             "behind each other.",
    "claude": "Calls run on your one Claude subscription. Parallel calls share the same quota; they are not "
              "independent capacity.",
    "agy": "Calls run on your one agy (Antigravity) subscription. Parallel calls share the same quota; they are not "
           "independent capacity.",
    "hermes": "Calls run on your one Hermes gateway and its ChatGPT plan (shared with Codex). Parallel calls share "
              "the same quota; they are not independent capacity.",
    "kimi": "Calls run on your one Moonshot API key (pay per use). Parallel calls share the same rate limits; they are "
            "not independent capacity.",
}


def providers():
    """What each provider really offers in this app. Models and efforts come from studio/models.py (the providers' own
    sources); "supports" says what Agent Studio's adapter can pass to ask_peer for a call."""
    cat = models.catalog()
    out = {}
    for p in PROVIDERS:
        e = cat.get(p) or {}
        out[p] = {
            "id": p, "label": config.AGENT_LABEL[p],
            "models": [dict(m) for m in e.get("models") or []],
            "models_source": e.get("source", ""),
            "models_loading": bool(e.get("loading")), "models_error": e.get("error") or "",
            "accepts_full_model_names": p == "claude",
            "default_model": e.get("default_model"), "default_effort": e.get("default_effort"),
            "efforts": list(e.get("efforts") or models.EFFORTS),
            "supports": {"model": True, "effort": True, "mcp_allowlist": True, "web": True, "skills": False,
                         "budget_usd": p == "claude"},
            "notes": {
                "model": "passed to ask_peer as --model; empty means the provider's own default",
                "effort": "passed to ask_peer as --effort; empty means the provider's own default",
                "mcp_allowlist": "passed to ask_peer as --allow-mcp per server; servers not listed are not started",
                "web": "passed to ask_peer as --web on or off",
                "skills": "not supported: the adapter has no way to load or restrict skills for a call. Skills listed "
                          "on a profile are kept as a note in the brief only",
                "budget_usd": "only Claude supports a spending cap (--max-budget-usd)",
            },
            "permissions": {"modes": ["full"],
                            "note": "every call runs with full access (Tarek, 08-Nov-2026); there is no read-only or "
                                    "own-folder mode"},
            "concurrency": _CONCURRENCY[p],
        }
    return out


def model_status(provider, model, effort="", catalog=None):
    """("ok"|"unavailable"|"unverified"|"invalid", message). Never substitutes another model."""
    if provider not in PROVIDERS:
        return "invalid", f"unknown provider {provider!r}: use one of {', '.join(PROVIDERS)}"
    if effort and effort not in models.EFFORTS:
        return "invalid", f"effort {effort!r} is not offered: use one of {', '.join(models.EFFORTS)}"
    if not model:
        return "ok", ""
    if not models.MODEL_RX.match(model):
        return "invalid", f"model {model!r} is not a valid model name"
    cat = (catalog or models.catalog()).get(provider) or {}
    listed = {m["id"]: m for m in cat.get("models") or [] if m.get("id")}
    if model in listed:
        lv = listed[model].get("efforts") or []
        if effort and lv and effort not in lv:
            return "invalid", f"effort {effort!r} is not offered for model {model!r} by provider {provider}"
        return "ok", ""
    if provider == "claude" and re.fullmatch(r"claude-[a-z0-9][a-z0-9.\-]*", model):
        return "ok", ""        # `claude --help`: --model takes an alias or a full model name
    if not listed:
        return "unverified", f"the model list for provider {provider} is not available right now; {model!r} could not be verified"
    return "unavailable", f"model {model!r} is not offered by provider {provider}"


def _check_model(provider, model, effort):
    st, msg = model_status(provider, model, effort)
    if st in ("invalid", "unavailable"):
        raise TeamError(400, "model_unavailable" if st == "unavailable" else "invalid_model", msg)
    return msg     # "unverified" is accepted with a warning: agy's list loads in the background


# ------------------------------------------------------------------------------------------------ normalizers
def _s(v, field, n, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise TeamError(400, "invalid_field", f"{field} must be text")
    v = v.strip()
    if required and not v:
        raise TeamError(400, "invalid_field", f"{field} is required")
    if len(v) > n:
        raise TeamError(400, "invalid_field", f"{field} is longer than {n} characters")
    return v


def _str_list(v, field, n_items, n_each):
    if v is None:
        return []
    if not isinstance(v, list):
        raise TeamError(400, "invalid_field", f"{field} must be a list")
    out = [_s(x, field, n_each) for x in v]
    out = [x for x in out if x]
    if len(out) > n_items:
        raise TeamError(400, "invalid_field", f"{field} has more than {n_items} items")
    return out


def _norm_tools(v):
    v = v if v is not None else {}
    if not isinstance(v, dict):
        raise TeamError(400, "invalid_field", "tools must be an object {mcp, web, skills}")
    mcp = _str_list(v.get("mcp"), "tools.mcp", 30, 120)
    bad = [m for m in mcp if not NAME_RX.match(m)]
    if bad:
        raise TeamError(400, "invalid_field", f"tools.mcp must be plain server names: {', '.join(bad)}")
    web = v.get("web")
    if web is not None and not isinstance(web, bool):
        raise TeamError(400, "invalid_field", "tools.web must be true, false or null (app default)")
    return {"mcp": list(dict.fromkeys(mcp)), "web": web, "skills": list(dict.fromkeys(_str_list(v.get("skills"), "tools.skills", 30, 120)))}


def _norm_refs(v):
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > 50:
        raise TeamError(400, "invalid_field", "references must be a list of at most 50 {name, path, note}")
    out = []
    for r in v:
        if not isinstance(r, dict):
            raise TeamError(400, "invalid_field", "each reference must be an object {name, path, note}")
        path = _s(r.get("path"), "references.path", 1000)
        name = _s(r.get("name"), "references.name", 200) or (Path(path).name if path else "")
        if not name and not path:
            continue
        out.append({"name": name, "path": path, "note": _s(r.get("note"), "references.note", 1000)})
    return out


def _norm_perms(v):
    v = v if v is not None else {}
    if not isinstance(v, dict):
        raise TeamError(400, "invalid_field", "permissions must be an object {mode}")
    mode = v.get("mode") or "full"
    if mode != "full":
        raise TeamError(400, "invalid_field", "permissions.mode: only \"full\" exists today; every call runs with full access")
    return {"mode": "full"}


_NORM = {
    "name": lambda v: _s(v, "name", 120, required=True),
    "description": lambda v: _s(v, "description", 2000),
    "provider": lambda v: _s(v, "provider", 20),
    "model": lambda v: _s(v, "model", 64),
    "effort": lambda v: _s(v, "effort", 10),
    "specialization": lambda v: _s(v, "specialization", 300),
    "responsibilities": lambda v: _str_list(v, "responsibilities", 30, 500),
    "instructions": lambda v: _s(v, "instructions", 20000),
    "output_format": lambda v: _s(v, "output_format", 4000),
    "completion_criteria": lambda v: _s(v, "completion_criteria", 4000),
    "tools": _norm_tools,
    "references": _norm_refs,
    "permissions": _norm_perms,
}


def normalize_profile_fields(d, partial=False):
    """Known profile fields only, cleaned. partial=True keeps only the fields present (updates and overrides)."""
    if not isinstance(d, dict):
        raise TeamError(400, "invalid_body", "a profile must be an object")
    out = {}
    for f in PROFILE_FIELDS:
        if partial and f not in d:
            continue
        out[f] = _NORM[f](d.get(f))
    if "provider" in out and out["provider"] not in PROVIDERS:
        raise TeamError(400, "invalid_provider", f"provider must be one of {', '.join(PROVIDERS)}")
    return out


def _now():
    return time.time()


def _new_id(prefix):
    return prefix + uuid.uuid4().hex[:10]


# ------------------------------------------------------------------------------------------------ effective members
def effective_member(member):
    """The member's profile snapshot with its overrides applied. "overridden_fields" and "profile_values" let the screen
    show a team-specific override distinctly from the reusable profile."""
    base = copy.deepcopy(member.get("profile") or {})
    ov = member.get("overrides") or {}
    eff = dict(base)
    changed = []
    for k, v in ov.items():
        if k in OVERRIDABLE and base.get(k) != v:
            changed.append(k)
        eff[k] = copy.deepcopy(v)
    eff["member_id"] = member.get("id")
    eff["profile_id"] = member.get("profile_id")
    eff["role"] = member.get("role", "")
    eff["overridden_fields"] = sorted(changed)
    eff["profile_values"] = {k: copy.deepcopy(base.get(k)) for k in changed}
    return eff


# ------------------------------------------------------------------------------------------------ team data
def _norm_member(m, i):
    if not isinstance(m, dict):
        raise TeamError(400, "invalid_member", f"member {i + 1} must be an object")
    mid = m.get("id") or ""
    if not isinstance(mid, str) or (mid and not ID_RX.match(mid)):
        raise TeamError(400, "invalid_member", f"member {i + 1}: id must be letters, digits, - or _ (at most 40)")
    ov = m.get("overrides") or {}
    if not isinstance(ov, dict):
        raise TeamError(400, "invalid_member", f"member {mid or i + 1}: overrides must be an object")
    unknown = [k for k in ov if k not in OVERRIDABLE]
    if unknown:
        raise TeamError(400, "invalid_override", f"member {mid or i + 1}: these fields cannot be overridden: {', '.join(unknown)}")
    ov = normalize_profile_fields(ov, partial=True)
    reviews = m.get("reviews") or []
    if not isinstance(reviews, list) or not all(isinstance(x, str) for x in reviews):
        raise TeamError(400, "invalid_member", f"member {mid or i + 1}: reviews must be a list of member ids")
    for k in ("reports_to", "subteam", "profile_id"):
        if m.get(k) is not None and not isinstance(m.get(k), str):
            raise TeamError(400, "invalid_member", f"member {mid or i + 1}: {k} must be text or null")
    prof = m.get("profile")
    return {"id": mid, "profile_id": m.get("profile_id") or "", "profile": copy.deepcopy(prof) if isinstance(prof, dict) else {},
            "overrides": ov, "role": _s(m.get("role"), "role", 200),
            "reports_to": m.get("reports_to") or None, "subteam": m.get("subteam") or None,
            "reviews": list(dict.fromkeys(reviews)), "temporary": bool(m.get("temporary", False))}


def normalize_team_data(d):
    """Typed, bounded team version data. Relations between members are checked by validate_structure."""
    if not isinstance(d, dict):
        raise TeamError(400, "invalid_body", "team data must be an object")
    raw = d.get("members") or []
    if not isinstance(raw, list) or len(raw) > 40:
        raise TeamError(400, "invalid_members", "members must be a list of at most 40")
    members = [_norm_member(m, i) for i, m in enumerate(raw)]
    taken = {m["id"] for m in members if m["id"]}
    n = 1
    for m in members:           # a member without an id gets the next free m<n>; given ids are never changed
        if not m["id"]:
            while f"m{n}" in taken:
                n += 1
            m["id"] = f"m{n}"
            taken.add(m["id"])
    subs = []
    for s in d.get("subteams") or []:
        if not isinstance(s, dict):
            raise TeamError(400, "invalid_subteam", "each subteam must be an object {id, name, lead, deliverables}")
        sid = s.get("id") or ""
        if not isinstance(sid, str) or not ID_RX.match(sid):
            raise TeamError(400, "invalid_subteam", "each subteam needs an id (letters, digits, - or _)")
        subs.append({"id": sid, "name": _s(s.get("name"), "subteam name", 200), "lead": s.get("lead") or None,
                     "deliverables": _str_list(s.get("deliverables"), "subteam deliverables", 30, 500)})
    comm = d.get("communication") or {}
    if not isinstance(comm, dict):
        raise TeamError(400, "invalid_communication", "communication must be an object {mode, allow}")
    mode = comm.get("mode") or "open"
    if mode not in COMM_MODES:
        raise TeamError(400, "invalid_communication", f"communication.mode must be one of {', '.join(COMM_MODES)}")
    allow = []
    for a in comm.get("allow") or []:
        if not isinstance(a, dict) or not isinstance(a.get("from"), str) or not isinstance(a.get("to"), str):
            raise TeamError(400, "invalid_communication", "each communication rule needs from and to (member ids or *)")
        types = a.get("types") or list(MSG_TYPES)
        bad = [t for t in types if t not in MSG_TYPES]
        if bad:
            raise TeamError(400, "invalid_communication", f"unknown message types: {', '.join(map(str, bad))}")
        allow.append({"from": a["from"], "to": a["to"], "types": list(dict.fromkeys(types))})
    sp = d.get("specialists") or {}
    if not isinstance(sp, dict):
        raise TeamError(400, "invalid_specialists", "specialists must be an object")
    pol = sp.get("policy") or "ask"
    if pol not in SPEC_POLICIES:
        raise TeamError(400, "invalid_specialists", f"specialists.policy must be one of {', '.join(SPEC_POLICIES)}")

    def _int(k, default, hi):
        v = sp.get(k, default)
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= hi:
            raise TeamError(400, "invalid_specialists", f"specialists.{k} must be a whole number from 0 to {hi}")
        return v
    wf = d.get("workflow") or {}
    if not isinstance(wf, dict):
        raise TeamError(400, "invalid_workflow", "workflow must be an object")
    for st in wf.get("steps") or []:      # 09-Nov security review: ids and route names reach the screen and the engine
        if not isinstance(st, dict):
            continue
        if st.get("id") is not None and not STEP_ID_RX.fullmatch(str(st["id"])):
            raise TeamError(400, "invalid_workflow", "step ids must be letters, digits, - or _ (at most 60)")
        on = st.get("on") or {}
        if not isinstance(on, dict) or any(not ROUTE_RX.fullmatch(str(k)) or not isinstance(v, str) for k, v in on.items()):
            raise TeamError(400, "invalid_workflow", "route names must be letters, digits, spaces, - or _ (at most 60)")
    leader = d.get("leader") or None
    if leader is not None and not isinstance(leader, str):
        raise TeamError(400, "invalid_leader", "leader must be a member id or null")
    return {"name": _s(d.get("name"), "name", 120, required=True), "description": _s(d.get("description"), "description", 4000),
            "members": members, "leader": leader, "subteams": subs,
            "decisions_to_tarek": _str_list(d.get("decisions_to_tarek"), "decisions_to_tarek", 30, 500),
            "communication": {"mode": mode, "allow": allow}, "workflow": copy.deepcopy(wf),
            "specialists": {"policy": pol, "max_count": _int("max_count", 2, 20), "max_depth": _int("max_depth", 1, 3),
                            "max_minutes": _int("max_minutes", 30, 600), "max_calls": _int("max_calls", 10, 200)},
            "acceptance": _s(d.get("acceptance"), "acceptance", 4000)}


def validate_structure(data, known_profiles=None, archived_profiles=None):
    """{ok, errors: [{code, member|subteam, message}], warnings}. known_profiles: profile ids that exist (None skips the
    check). Works on normalized data."""
    errors, warnings = [], []

    def err(code, message, **where):
        errors.append({"code": code, **where, "message": message})

    def warn(code, message, **where):
        warnings.append({"code": code, **where, "message": message})
    members = data.get("members") or []
    ids = [m.get("id") for m in members]
    seen = set()
    for mid in ids:
        if not mid:
            err("missing_member_id", "a member has no id")
        elif mid in seen:
            err("duplicate_member_id", f"two members have the id {mid}", member=mid)
        seen.add(mid)
    idset = set(ids)
    subs = data.get("subteams") or []
    sub_ids = [s["id"] for s in subs]
    if len(set(sub_ids)) != len(sub_ids):
        for d_ in {x for x in sub_ids if sub_ids.count(x) > 1}:
            err("duplicate_subteam_id", f"two subteams have the id {d_}", subteam=d_)
    for m in members:
        mid = m.get("id")
        if not m.get("profile_id"):
            err("missing_profile", f"member {mid} has no profile", member=mid)
        elif known_profiles is not None and m["profile_id"] not in known_profiles:
            err("unknown_profile", f"member {mid} uses profile {m['profile_id']}, which does not exist", member=mid)
        elif archived_profiles and m["profile_id"] in archived_profiles:
            warn("archived_profile", f"member {mid} uses an archived profile", member=mid)
        rt = m.get("reports_to")
        if rt == mid:
            err("self_reports_to", f"member {mid} cannot report to itself", member=mid)
        elif rt and rt not in idset:
            err("unknown_reports_to", f"member {mid} reports to {rt}, who is not a member", member=mid)
        if m.get("subteam") and m["subteam"] not in sub_ids:
            err("unknown_subteam", f"member {mid} is in subteam {m['subteam']}, which does not exist", member=mid)
        for r in m.get("reviews") or []:
            if r == mid:
                err("self_review", f"member {mid} cannot review its own work", member=mid)
            elif r not in idset:
                err("unknown_review_target", f"member {mid} reviews {r}, who is not a member", member=mid)
        if m.get("profile"):
            e = effective_member(m)
            st, msg = model_status(e.get("provider", ""), e.get("model", ""), e.get("effort", ""))
            if st in ("invalid", "unavailable"):
                err("model_unavailable" if st == "unavailable" else "invalid_model", f"member {mid}: {msg}", member=mid)
            elif st == "unverified":
                warn("model_unverified", f"member {mid}: {msg}", member=mid)
    # circular reporting: follow each chain; a chain that comes back to a member on it is a cycle (reported once)
    parent = {m.get("id"): m.get("reports_to") for m in members if m.get("id")}
    reported = set()
    for start in parent:
        path, cur = [], start
        while cur and cur in parent and cur not in path:
            path.append(cur)
            cur = parent[cur]
        if cur and cur in path:
            cyc = path[path.index(cur):]
            key = frozenset(cyc)
            if len(cyc) > 1 and key not in reported:
                reported.add(key)
                err("circular_reporting", "circular reporting: " + " -> ".join(cyc + [cyc[0]]), member=cyc[0])
    leader = data.get("leader")
    hierarchical = any(m.get("reports_to") for m in members) or bool(subs)
    if leader and leader not in idset:
        err("unknown_leader", f"the leader {leader} is not a member")
    if hierarchical and not leader:
        err("leader_required", "a team with reporting lines or subteams needs a leader")
    comm = data.get("communication") or {}
    if comm.get("mode") == "via_leader" and not leader:
        err("leader_required", "communication through the leader needs a leader")
    if comm.get("mode") == "subteam" and not subs:
        warn("no_subteams", "communication by subteam is set but the team has no subteams")
    if comm.get("mode") == "explicit" and not comm.get("allow"):
        warn("no_rules", "explicit communication is set with no rules: members cannot message each other")
    for rule in comm.get("allow") or []:
        for side in ("from", "to"):
            v = rule.get(side)
            if v != "*" and v not in idset:
                err("unknown_comm_member", f"a communication rule names {v}, who is not a member", member=v)
    for s in subs:
        lead = s.get("lead")
        if not lead:
            err("subteam_lead_missing", f"subteam {s['id']} has no lead", subteam=s["id"])
        elif lead not in idset:
            err("subteam_lead_unknown", f"the lead of subteam {s['id']} ({lead}) is not a member", subteam=s["id"])
        else:
            lm = next(m for m in members if m.get("id") == lead)
            if lm.get("subteam") != s["id"]:
                err("subteam_lead_not_in_subteam", f"{lead} leads subteam {s['id']} but is not in it", subteam=s["id"])
    if not hierarchical and not leader and len(members) > 3:
        warn("flat_team_large", f"a flat team of {len(members)} members with no leader: consider naming a leader")
    if not members:
        warn("no_members", "the team has no members")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


# ------------------------------------------------------------------------------------------------ comparison
def _diff_dict(a, b, keys):
    return {k: {"from": a.get(k), "to": b.get(k)} for k in keys if a.get(k) != b.get(k)}


def _steps(wf):
    st = wf.get("steps") if isinstance(wf, dict) else None
    out = {}
    for i, s in enumerate(st if isinstance(st, list) else []):
        if isinstance(s, dict):
            out[str(s.get("id") or s.get("key") or s.get("name") or i)] = s
    return out


def compare_data(a, b):
    """Structured difference between two team version data dicts."""
    am = {m["id"]: m for m in a.get("members") or []}
    bm = {m["id"]: m for m in b.get("members") or []}
    changed, roles, hier = [], [], []
    for mid in [x for x in am if x in bm]:
        x, y = am[mid], bm[mid]
        f = _diff_dict(x, y, ("profile_id", "role", "reports_to", "subteam", "reviews", "temporary", "overrides"))
        pv_a, pv_b = (x.get("profile") or {}).get("version"), (y.get("profile") or {}).get("version")
        if x.get("profile_id") == y.get("profile_id") and pv_a != pv_b:
            f["profile_version"] = {"from": pv_a, "to": pv_b}
        if f:
            changed.append({"id": mid, "fields": f})
        if "role" in f:
            roles.append({"member": mid, **f["role"]})
        for k in ("reports_to", "subteam"):
            if k in f:
                hier.append({"member": mid, "field": k, **f[k]})
    asub = {s["id"]: s for s in a.get("subteams") or []}
    bsub = {s["id"]: s for s in b.get("subteams") or []}
    sw_a, sw_b = _steps(a.get("workflow") or {}), _steps(b.get("workflow") or {})
    wf_other = ({k: v for k, v in (a.get("workflow") or {}).items() if k != "steps"}
                != {k: v for k, v in (b.get("workflow") or {}).items() if k != "steps"})
    dec_a, dec_b = a.get("decisions_to_tarek") or [], b.get("decisions_to_tarek") or []
    out = {
        "name": _diff_dict(a, b, ("name", "description")),
        "members": {"added": [m for m in bm if m not in am], "removed": [m for m in am if m not in bm], "changed": changed},
        "roles": roles,
        "leader": None if a.get("leader") == b.get("leader") else {"from": a.get("leader"), "to": b.get("leader")},
        "hierarchy": hier,
        "subteams": {"added": [s for s in bsub if s not in asub], "removed": [s for s in asub if s not in bsub],
                     "changed": [{"id": s, "fields": _diff_dict(asub[s], bsub[s], ("name", "lead", "deliverables"))}
                                 for s in asub if s in bsub and asub[s] != bsub[s]]},
        "communication": None if a.get("communication") == b.get("communication") else
        {"from": a.get("communication"), "to": b.get("communication")},
        "workflow": {"steps_added": [s for s in sw_b if s not in sw_a], "steps_removed": [s for s in sw_a if s not in sw_b],
                     "steps_changed": [{"id": s, "fields": _diff_dict(sw_a[s], sw_b[s], sorted(set(sw_a[s]) | set(sw_b[s])))}
                                       for s in sw_a if s in sw_b and sw_a[s] != sw_b[s]],
                     "other_changed": wf_other},
        "policies": {"specialists": _diff_dict(a.get("specialists") or {}, b.get("specialists") or {},
                                               ("policy", "max_count", "max_depth", "max_minutes", "max_calls")),
                     "decisions_to_tarek": {"added": [x for x in dec_b if x not in dec_a],
                                            "removed": [x for x in dec_a if x not in dec_b]},
                     "acceptance": None if a.get("acceptance") == b.get("acceptance") else
                     {"from": a.get("acceptance"), "to": b.get("acceptance")}},
    }
    w, p = out["workflow"], out["policies"]
    out["changed"] = bool(out["name"] or out["members"]["added"] or out["members"]["removed"] or changed or out["leader"]
                          or any(out["subteams"].values()) or out["communication"] or w["steps_added"]
                          or w["steps_removed"] or w["steps_changed"] or w["other_changed"] or p["specialists"]
                          or p["decisions_to_tarek"]["added"] or p["decisions_to_tarek"]["removed"] or p["acceptance"])
    return out


# ------------------------------------------------------------------------------------------------ package helpers
def _portable_path(p):
    """A path as a reference: the user's home folder becomes ~ so the package does not carry the account name."""
    if not p:
        return p
    home = str(config.HOME)
    norm = p.replace("/", "\\")
    if norm.lower().startswith(home.lower() + "\\") or norm.lower() == home.lower():
        return "~" + p[len(home):].replace("\\", "/")
    return p


def _local_path(p):
    return Path(os.path.expanduser(p)) if p else None


SECRET_FILE_RX = re.compile(r"^id_[a-z0-9]+|\.(pem|key|pfx|p12|ppk|kdbx|keychain)$|^\.env|credential|secret|password|token|cookie",
                            re.I)


def ref_allowed(p):
    """(ok, why): may this reference file be read into a package, or kept from one? Only files inside the folders Tarek
    allowed for attachments (Settings > Access), the app's uploads and its own team_refs folder; never a hidden
    settings folder under the home folder (.ssh, .aws, .claude, ...) and never a key or credential file
    (09-Nov security review: an imported package could otherwise point a member, or a later export, at a secret)."""
    try:
        rp = Path(os.path.expanduser(str(p))).resolve()
    except (OSError, ValueError):
        return False, "not a usable path"
    if any(part.startswith(".") for part in rp.parts):      # hidden folder or dotfile anywhere (.ssh, .netrc, .git)
        return False, "inside a hidden settings folder or a hidden file"
    if SECRET_FILE_RX.search(rp.name):
        return False, "looks like a key or credential file"
    home = config.HOME.resolve()
    roots = [config.DATA / "team_refs", config.DATA / "uploads"] + [Path(r) for r in
                                                                     (config.app_settings().get("approved_roots") or [])]
    for root in roots:
        try:
            rr = Path(root).resolve()
            if rr == home or rr in home.parents:              # the whole home folder (or a drive) is never a root
                continue
            rp.relative_to(rr)
            return True, ""
        except (OSError, ValueError):
            continue
    return False, "outside the folders allowed for attachments (Settings > Access)"


def scrub(obj, path="", found=None):
    """A deep copy with every secret-looking key removed and secret-looking values masked. Returns (clean, found)."""
    found = [] if found is None else found
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            here = f"{path}.{k}" if path else str(k)
            if SECRET_KEY_RX.search(str(k)):
                found.append(here)
                continue
            out[k] = scrub(v, here, found)[0]
        return out, found
    if isinstance(obj, list):
        return [scrub(v, f"{path}[{i}]", found)[0] for i, v in enumerate(obj)], found
    if isinstance(obj, str) and SECRET_VALUE_RX.search(obj):
        found.append(path + " (value)")
        return SECRET_VALUE_RX.sub("[removed]", obj), found
    return obj, found


def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def configured_mcp():
    """MCP server names configured anywhere this app can see (names only; no configuration values are read out).
    None if no source could be read."""
    names, any_source = set(), False
    st = config.app_settings()
    if st:
        any_source = True
        for lst in (st.get("allow_mcp") or {}).values():
            names.update(x for x in lst or [] if isinstance(x, str))
        for p in st.get("projects") or []:
            for lst in ((p.get("scope") or {}).get("mcp") or {}).values():
                names.update(x for x in lst or [] if isinstance(x, str))
    try:
        d = json.loads((config.HOME / ".claude.json").read_text(encoding="utf-8"))
        names.update((d.get("mcpServers") or {}).keys())
        any_source = True
    except Exception:
        pass
    try:
        import tomllib
        with open(config.HOME / ".codex" / "config.toml", "rb") as f:
            names.update((tomllib.load(f).get("mcp_servers") or {}).keys())
        any_source = True
    except Exception:
        pass
    return names if any_source else None


# ------------------------------------------------------------------------------------------------ seed profiles
SEED_PROFILES = [
    {"name": "Researcher", "provider": "claude", "specialization": "Desk research and evidence gathering",
     "description": "Finds, reads and summarises sources, and says how strong each one is.",
     "responsibilities": ["Find primary and reputable sources", "Summarise findings with citations",
                          "Flag conflicting or weak evidence"],
     "instructions": "Answer the research question with sources. Cite every claim (link or file and page). Separate "
                     "what a source states from your own inference. Say plainly when evidence is thin or conflicting.",
     "output_format": "Short answer first, then findings as bullets with a citation each, then open questions.",
     "completion_criteria": "Every claim has a source; conflicts and gaps are listed; the question is answered or the "
                            "reason it cannot be is stated.",
     "tools": {"mcp": [], "web": True, "skills": []}},
    {"name": "Data Analyst", "provider": "codex", "specialization": "Data checks, analysis and reproducible numbers",
     "description": "Works from the actual files, computes figures with code and shows how each number was produced.",
     "responsibilities": ["Profile and validate input data", "Compute figures with reproducible code",
                          "Report anomalies and assumptions"],
     "instructions": "Read the data files, check row counts, duplicates and missing values before analysing. Compute every "
                     "figure with code you keep. State each assumption. Never estimate a number you can compute.",
     "output_format": "Key figures table, method notes, data-quality issues, and the script or query used.",
     "completion_criteria": "Figures reconcile to the source totals; the code reruns to the same result; issues are listed.",
     "tools": {"mcp": [], "web": False, "skills": []}},
    {"name": "Writer", "provider": "claude", "specialization": "Clear business writing",
     "description": "Turns findings into a clear, executive-ready document in the requested voice.",
     "responsibilities": ["Structure the message", "Write concise, direct prose", "Keep facts exactly as given"],
     "instructions": "Lead with the answer. Use short sentences and plain words. Do not add facts that are not in the "
                     "inputs. No em-dashes. Keep the requested length and audience in mind.",
     "output_format": "The finished text, ready to paste, followed by a one-line note of anything left open.",
     "completion_criteria": "Message first, every fact traceable to the inputs, requested length and tone met.",
     "tools": {"mcp": [], "web": None, "skills": []}},
    {"name": "Developer", "provider": "codex", "specialization": "Implementation and testing",
     "description": "Makes the smallest correct code change and proves it with tests.",
     "responsibilities": ["Find the root cause before editing", "Implement in the codebase's own patterns",
                          "Add or update tests and run them"],
     "instructions": "Trace the real flow first. Make the smallest correct change. Run the tests and report the actual "
                     "output, including failures. Never push, publish or delete without explicit authorization.",
     "output_format": "Root cause, files changed, test command and its result, remaining risks.",
     "completion_criteria": "Tests pass (or failures are reported verbatim); the change is limited to the task.",
     "tools": {"mcp": [], "web": False, "skills": []}},
    {"name": "Designer", "provider": "agy", "specialization": "Visual and interface design",
     "description": "Designs layouts, visuals and interface flows to the brand standard.",
     "responsibilities": ["Propose a clear visual direction", "Design layouts and components",
                          "Check contrast, hierarchy and responsiveness"],
     "instructions": "Follow the brand guidelines given in the references. Prefer clarity over decoration. Check text "
                     "contrast and phone-width layout. Explain each design choice in one line.",
     "output_format": "The design files or HTML, plus a short rationale and a list of open design decisions.",
     "completion_criteria": "Brand rules met, readable at phone width, contrast checked, decisions listed.",
     "tools": {"mcp": [], "web": None, "skills": []}},
    {"name": "Quality Reviewer", "provider": "codex", "specialization": "Independent review",
     "description": "Checks another member's work against the acceptance criteria and the sources, without rewriting it.",
     "responsibilities": ["Check the work against the acceptance criteria", "Verify facts and figures against sources",
                          "List defects by severity"],
     "instructions": "Review the work you are given; do not redo it. Check each acceptance criterion and each figure "
                     "against its source. Report defects with location and severity. Say clearly whether it passes.",
     "output_format": "Verdict (pass or fail), then defects as a table: location, problem, severity, fix.",
     "completion_criteria": "Every acceptance criterion has a verdict; every defect has a location and a severity.",
     "tools": {"mcp": [], "web": None, "skills": []}},
]


# ------------------------------------------------------------------------------------------------ the store
class Teams:
    """Profiles, teams and versions in the META database. Writes take store.lock; reads use the thread's connection."""

    def __init__(self, store):
        self.store = store
        self.ensure()

    @property
    def db(self):
        return self.store.meta

    def ensure(self):
        with self.store.lock:
            self.db.executescript(SCHEMA)
            self.db.commit()
            if self.db.execute("SELECT COUNT(*) FROM agent_profiles").fetchone()[0] == 0:
                for p in SEED_PROFILES:
                    self._insert_profile({**p, "references": [], "permissions": {"mode": "full"}, "model": "", "effort": ""},
                                         seeded=True)

    # ---------------------------------------------------------------- profiles
    def _row_profile(self, r):
        if not r:
            return None
        body = json.loads(r[0] or "{}")
        body.update(id=r[1], archived=bool(r[2]), version=r[3], created=r[4], updated=r[5])
        return body

    def _insert_profile(self, fields, seeded=False):
        p = normalize_profile_fields(fields)
        warn = _check_model(p["provider"], p["model"], p["effort"])
        pid, now = _new_id("p_"), _now()
        if seeded:
            p["seeded"] = True
        with self.store.lock:
            self.db.execute("INSERT INTO agent_profiles(id, name, provider, archived, version, created, updated, body) "
                            "VALUES(?,?,?,?,?,?,?,?)", (pid, p["name"], p["provider"], 0, 1, now, now, json.dumps(p)))
            self.db.commit()
        out = self.get_profile(pid)
        if warn:
            out["warning"] = warn
        return out

    def create_profile(self, fields):
        return self._insert_profile(fields)

    def get_profile(self, pid):
        return self._row_profile(self.db.execute(
            "SELECT body, id, archived, version, created, updated FROM agent_profiles WHERE id=?", (pid,)).fetchone())

    def _need_profile(self, pid):
        p = self.get_profile(pid)
        if not p:
            raise TeamError(404, "unknown_profile", f"no profile {pid}")
        return p

    def list_profiles(self, include_archived=False):
        q = "SELECT body, id, archived, version, created, updated FROM agent_profiles"
        if not include_archived:
            q += " WHERE archived=0"
        return [self._row_profile(r) for r in self.db.execute(q + " ORDER BY created, id").fetchall()]

    def update_profile(self, pid, fields):
        cur = self._need_profile(pid)
        upd = normalize_profile_fields(fields, partial=True)
        body = {k: cur.get(k) for k in PROFILE_FIELDS}
        body.update(upd)
        body = normalize_profile_fields(body)
        warn = _check_model(body["provider"], body["model"], body["effort"])
        if cur.get("seeded"):
            body["seeded"] = True
        with self.store.lock:
            self.db.execute("UPDATE agent_profiles SET name=?, provider=?, version=version+1, updated=?, body=? WHERE id=?",
                            (body["name"], body["provider"], _now(), json.dumps(body), pid))
            self.db.commit()
        out = self.get_profile(pid)
        if warn:
            out["warning"] = warn
        return out

    def duplicate_profile(self, pid, name=None):
        cur = self._need_profile(pid)
        f = {k: cur.get(k) for k in PROFILE_FIELDS}
        f["name"] = (name or "").strip() or self._free_profile_name(cur["name"] + " (copy)")
        return self._insert_profile(f)

    def set_profile_archived(self, pid, archived=True):
        self._need_profile(pid)
        with self.store.lock:
            self.db.execute("UPDATE agent_profiles SET archived=?, updated=? WHERE id=?", (int(bool(archived)), _now(), pid))
            self.db.commit()
        return self.get_profile(pid)

    def _free_profile_name(self, name):
        taken = {r[0].lower() for r in self.db.execute("SELECT name FROM agent_profiles").fetchall()}
        if name.lower() not in taken:
            return name
        n = 2
        while f"{name} ({n})".lower() in taken:
            n += 1
        return f"{name} ({n})"

    def _profile_sets(self):
        rows = self.db.execute("SELECT id, archived FROM agent_profiles").fetchall()
        return {r[0] for r in rows}, {r[0] for r in rows if r[1]}

    # ---------------------------------------------------------------- teams
    def _snapshot(self, data):
        """Fill each member's profile snapshot from the profile as it is now (the version keeps it for good)."""
        for m in data["members"]:
            p = self.get_profile(m["profile_id"]) if m["profile_id"] else None
            if p:
                m["profile"] = p
        return data

    def _prepare(self, data, snapshot=True):
        d = normalize_team_data(data)
        if snapshot:
            self._snapshot(d)
        known, archived = self._profile_sets()
        v = validate_structure(d, known, archived)
        if not v["ok"]:
            raise TeamError(400, "invalid_structure", "the team structure has problems: "
                            + "; ".join(e["message"] for e in v["errors"]), errors=v["errors"])
        return d, v

    def _write_version(self, team_id, version, data, note):
        self.db.execute("INSERT INTO team_versions(team_id, version, data, note, created) VALUES(?,?,?,?,?)",
                        (team_id, version, json.dumps(data), note, _now()))
        self.db.execute("UPDATE teams SET current_version=?, name=?, updated=? WHERE id=?",
                        (version, data["name"], _now(), team_id))

    def create_team(self, data, note="created", snapshot=True):
        d, v = self._prepare(data, snapshot)
        tid, now = _new_id("t_"), _now()
        with self.store.lock:
            self.db.execute("INSERT INTO teams(id, name, archived, current_version, created, updated) VALUES(?,?,0,1,?,?)",
                            (tid, d["name"], now, now))
            self._write_version(tid, 1, d, note)
            self.db.commit()
        out = self.get_team(tid)
        out["warnings"] = v["warnings"]
        return out

    def _team_row(self, tid):
        r = self.db.execute("SELECT id, name, archived, current_version, created, updated FROM teams WHERE id=?", (tid,)).fetchone()
        if not r:
            raise TeamError(404, "unknown_team", f"no team {tid}")
        return dict(zip(("id", "name", "archived", "current_version", "created", "updated"), r))

    def get_version(self, tid, version):
        self._team_row(tid)
        r = self.db.execute("SELECT data, note, created FROM team_versions WHERE team_id=? AND version=?",
                            (tid, int(version))).fetchone()
        if not r:
            raise TeamError(404, "unknown_version", f"team {tid} has no version {version}")
        data = json.loads(r[0])
        return {"team_id": tid, "version": int(version), "note": r[1], "created": r[2], "data": data,
                "effective_members": [effective_member(m) for m in data["members"]]}

    def get_team(self, tid):
        t = self._team_row(tid)
        t["archived"] = bool(t["archived"])
        cur = self.get_version(tid, t["current_version"])
        t["version"] = t["current_version"]
        t["data"] = cur["data"]
        t["effective_members"] = cur["effective_members"]
        t["versions"] = [{"version": r[0], "note": r[1], "created": r[2]} for r in self.db.execute(
            "SELECT version, note, created FROM team_versions WHERE team_id=? ORDER BY version", (tid,)).fetchall()]
        return t

    def list_teams(self, include_archived=False):
        q = "SELECT id, name, archived, current_version, created, updated FROM teams"
        if not include_archived:
            q += " WHERE archived=0"
        out = []
        for r in self.db.execute(q + " ORDER BY updated DESC").fetchall():
            t = dict(zip(("id", "name", "archived", "current_version", "created", "updated"), r))
            t["archived"] = bool(t["archived"])
            d = json.loads(self.db.execute("SELECT data FROM team_versions WHERE team_id=? AND version=?",
                                           (t["id"], t["current_version"])).fetchone()[0])
            t["members"] = len(d["members"])
            t["leader"] = d.get("leader")
            t["description"] = d.get("description", "")
            out.append(t)
        return out

    def save_version(self, tid, data, note="", snapshot=True):
        self._team_row(tid)
        d, v = self._prepare(data, snapshot)
        with self.store.lock:      # allocate the version number inside the lock so two saves never collide
            n = self.db.execute("SELECT COALESCE(MAX(version), 0) FROM team_versions WHERE team_id=?", (tid,)).fetchone()[0] + 1
            self._write_version(tid, n, d, _s(note, "note", 500))
            self.db.commit()
        out = self.get_team(tid)
        out["warnings"] = v["warnings"]
        return out

    def duplicate_team(self, tid, name=None):
        t = self.get_team(tid)
        d = copy.deepcopy(t["data"])
        d["name"] = (name or "").strip() or self._free_team_name(d["name"] + " (copy)")
        return self.create_team(d, note=f"duplicated from {t['name']} v{t['version']}", snapshot=False)

    def set_team_archived(self, tid, archived=True):
        self._team_row(tid)
        with self.store.lock:
            self.db.execute("UPDATE teams SET archived=?, updated=? WHERE id=?", (int(bool(archived)), _now(), tid))
            self.db.commit()
        return self.get_team(tid)

    def restore(self, tid, version):
        """A NEW version that copies an old one exactly (profile snapshots included); history stays linear."""
        old = self.get_version(tid, version)
        return self.save_version(tid, old["data"], note=f"restored from v{int(version)}", snapshot=False)

    def compare(self, tid, a, b):
        va, vb = self.get_version(tid, a), self.get_version(tid, b)
        return {"team_id": tid, "a": int(a), "b": int(b), **compare_data(va["data"], vb["data"])}

    def validate(self, tid=None, data=None):
        if data is None:
            data = self.get_team(tid)["data"]
        d = normalize_team_data(data)
        self._snapshot(d)
        known, archived = self._profile_sets()
        return validate_structure(d, known, archived)

    def _free_team_name(self, name):
        taken = {r[0].lower() for r in self.db.execute("SELECT name FROM teams").fetchall()}
        if name.lower() not in taken:
            return name
        n = 2
        while f"{name} ({n})".lower() in taken:
            n += 1
        return f"{name} ({n})"

    # ---------------------------------------------------------------- packages
    def export_package(self, tid, version=None, include_reference_content=False):
        t = self.get_team(tid)
        v = self.get_version(tid, version if version is not None else t["current_version"])
        data = copy.deepcopy(v["data"])
        profiles, seen = [], set()
        for m in data["members"]:
            p = m.get("profile") or {}
            for r in p.get("references") or []:
                r["path"] = _portable_path(r.get("path", ""))
            for r in (m.get("overrides") or {}).get("references") or []:
                r["path"] = _portable_path(r.get("path", ""))
            if m.get("profile_id") and m["profile_id"] not in seen:
                seen.add(m["profile_id"])
                profiles.append(copy.deepcopy(p))
        effs = [effective_member(m) for m in data["members"]]
        refs, contents, total = {}, {}, 0
        for e in effs:
            for r in e.get("references") or []:
                path = r.get("path") or ""
                if not path or path in refs:
                    continue
                lp = _local_path(path)
                entry = {"name": r.get("name", ""), "path": path, "included": False, "sha256": None, "found": False}
                ok, why = ref_allowed(path)
                if not ok:              # never read: not hashed, not embedded
                    entry["note"] = "not included: " + why
                    refs[path] = entry
                    continue
                try:
                    if lp and lp.is_file():
                        entry["found"] = True
                        entry["sha256"] = _sha256(lp)
                        size = lp.stat().st_size
                        if include_reference_content and size <= REF_MAX_BYTES and total + size <= REF_TOTAL_BYTES:
                            contents[path] = base64.b64encode(lp.read_bytes()).decode("ascii")
                            entry["included"] = True
                            total += size
                        elif include_reference_content:
                            entry["note"] = "not included: larger than the package limit"
                except OSError as ex:
                    entry["note"] = f"could not be read ({type(ex).__name__})"
                refs[path] = entry
        reqs = {"providers": sorted({e.get("provider") for e in effs if e.get("provider")}),
                "models": sorted([{"provider": p, "model": m} for p, m in
                                  {(e.get("provider"), e.get("model")) for e in effs if e.get("model")}],
                                 key=lambda x: (x["provider"], x["model"])),
                "mcp": sorted({x for e in effs for x in (e.get("tools") or {}).get("mcp") or []}),
                "skills": sorted({x for e in effs for x in (e.get("tools") or {}).get("skills") or []}),
                "reference_files": list(refs.values())}
        team_part, found = scrub({"name": t["name"], "description": data.get("description", ""), "version": v["version"],
                                  "data": data})
        profiles, found = scrub(profiles, "profiles", found)
        pkg = {"format": PACKAGE_FORMAT, "format_version": PACKAGE_VERSION,
               "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "app": "Agent Studio",
               "team": team_part, "profiles": profiles, "requirements": reqs, "scrubbed": found}
        if include_reference_content:
            pkg["references"] = contents
        return pkg

    def import_package(self, pkg, dry_run=True, model_map=None):
        """Check a package against this machine; with dry_run False create its profiles and a new team (version 1).
        Nothing is executed. A model this machine does not offer is refused unless model_map maps it explicitly."""
        if not isinstance(pkg, dict):
            raise TeamError(400, "invalid_package", "the package must be an object")
        model_map = model_map or {}
        if not isinstance(model_map, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in model_map.items()):
            raise TeamError(400, "invalid_model_map", "model_map must map old model names to new model names")
        fmt_ok = pkg.get("format") == PACKAGE_FORMAT and pkg.get("format_version") == PACKAGE_VERSION
        report = {"ok": False, "format_version_supported": fmt_ok, "format_version": pkg.get("format_version"),
                  "missing_providers": [], "unavailable_models": [], "unverified_models": [], "missing_tools": [],
                  "skills_not_supported": [], "missing_reference_files": [], "profiles_to_create": [], "conflicts": [],
                  "model_map_applied": {}, "team_name": None}
        if not fmt_ok:
            report["error"] = f"this app reads {PACKAGE_FORMAT} format version {PACKAGE_VERSION}"
            if not dry_run:
                raise TeamError(409, "unsupported_package", report["error"], report=report)
            return report
        team = pkg.get("team") or {}
        data_in = team.get("data") if isinstance(team.get("data"), dict) else None
        profiles_in = pkg.get("profiles") if isinstance(pkg.get("profiles"), list) else None
        if data_in is None or profiles_in is None:
            raise TeamError(400, "invalid_package", "the package has no team data or no profiles")
        cat = models.catalog()
        existing_names = {p["name"].lower(): p["id"] for p in self.list_profiles(include_archived=True)}
        planned_names, prof_by_old = set(), {}
        missing_prov, unavail, unverified = set(), {}, {}

        def check_model(provider, model, effort, who):
            if provider not in PROVIDERS:
                missing_prov.add(provider or "(none)")
                return model
            if not model:
                return model
            st, _ = model_status(provider, model, "", cat)
            if st == "ok":
                return model
            mapped = model_map.get(model)
            key = (provider, model)
            if mapped is not None:
                mst, _ = model_status(provider, mapped, "", cat)
                if mst == "ok":
                    report["model_map_applied"][model] = mapped
                    return mapped
                ent = unavail.setdefault(key, {"provider": provider, "model": model, "used_by": [], "mapped_to": mapped,
                                               "note": f"the mapped model {mapped!r} is not offered by {provider} either"})
                ent["used_by"].append(who)
                return model
            if st == "unverified":
                unverified.setdefault(key, {"provider": provider, "model": model, "used_by": []})["used_by"].append(who)
                return model
            unavail.setdefault(key, {"provider": provider, "model": model, "used_by": [], "mapped_to": None})["used_by"].append(who)
            return model

        new_profiles = []
        for p in profiles_in:
            if not isinstance(p, dict):
                raise TeamError(400, "invalid_package", "each profile must be an object")
            old_id = p.get("id") or ""
            fields = {k: copy.deepcopy(p.get(k)) for k in PROFILE_FIELDS}
            fields["provider"] = fields.get("provider") or ""
            fields["model"] = check_model(fields["provider"], fields.get("model") or "", fields.get("effort") or "",
                                          f"profile {fields.get('name') or old_id}")
            name = (fields.get("name") or "Imported profile").strip()[:120]
            final = name
            if name.lower() in existing_names or name.lower() in planned_names:
                base, n = f"{name} (imported)", 2
                final = base
                while final.lower() in existing_names or final.lower() in planned_names:
                    final = f"{base[:-1]} {n})"
                    n += 1
                report["conflicts"].append({"kind": "profile", "name": name, "existing_id": existing_names.get(name.lower()),
                                            "will_be_named": final})
            planned_names.add(final.lower())
            fields["name"] = final
            new_profiles.append((old_id, fields))
            prof_by_old[old_id] = fields
            report["profiles_to_create"].append({"source_id": old_id, "name": final, "provider": fields["provider"],
                                                 "model": fields["model"]})
        data = copy.deepcopy(data_in)
        for m in data.get("members") or []:
            if not isinstance(m, dict):
                continue
            ov = m.get("overrides") or {}
            src = prof_by_old.get(m.get("profile_id")) or m.get("profile") or {}
            if isinstance(ov, dict) and ov.get("model"):
                ov["model"] = check_model(ov.get("provider") or src.get("provider") or "", ov["model"], "",
                                          f"member {m.get('id')}")
        # tools, skills and reference files
        known_mcp = configured_mcp()
        all_fields = [f for _, f in new_profiles] + [m.get("overrides") or {} for m in data.get("members") or [] if isinstance(m, dict)]
        mcp = sorted({x for f in all_fields for x in ((f.get("tools") or {}).get("mcp") or []) if isinstance(x, str)})
        for name in mcp:
            if known_mcp is None:
                report["missing_tools"].append({"name": name, "status": "unknown, verify"})
            elif name not in known_mcp:
                report["missing_tools"].append({"name": name, "status": "not configured on this machine"})
        report["skills_not_supported"] = sorted({x for f in all_fields for x in ((f.get("tools") or {}).get("skills") or [])
                                                 if isinstance(x, str)})
        included = pkg.get("references") if isinstance(pkg.get("references"), dict) else {}
        ref_paths = []
        for f in all_fields:
            for r in f.get("references") or []:
                if isinstance(r, dict) and r.get("path") and r["path"] not in ref_paths:
                    ref_paths.append(r["path"])
        for rp in (pkg.get("requirements") or {}).get("reference_files") or []:
            if isinstance(rp, dict) and rp.get("path") and rp["path"] not in ref_paths:
                ref_paths.append(rp["path"])
        restore_refs, dropped = {}, set()
        report["reference_paths_removed"] = []
        for path in ref_paths:
            lp = _local_path(path)
            ok, why = ref_allowed(path)
            exists = bool(ok and lp and lp.is_file())
            if path in included and not exists:
                restore_refs[path] = included[path]     # written into this app's own team_refs folder only
            elif not exists:
                dropped.add(path)                       # a member is never pointed at a file outside the allowed folders
                report["missing_reference_files"].append(path)
                if not ok:
                    report["reference_paths_removed"].append({"path": path, "why": why})
        report["missing_providers"] = sorted(missing_prov)
        report["unavailable_models"] = list(unavail.values())
        report["unverified_models"] = list(unverified.values())
        tname = (team.get("name") or data.get("name") or "Imported team").strip()[:120]
        final_t = self._free_team_name(tname)
        if final_t != tname:
            report["conflicts"].append({"kind": "team", "name": tname, "will_be_named": final_t})
        report["team_name"] = final_t
        # check everything that will be written BEFORE writing anything, so a refused import leaves nothing behind
        report["invalid_profiles"], report["structure"] = [], None
        planned = {}
        for old_id, fields in new_profiles:
            try:
                f = normalize_profile_fields(fields)
                st, msg = model_status(f["provider"], f["model"], f["effort"], cat)
                if st == "invalid":
                    raise TeamError(400, "invalid_model", msg)
                planned[old_id] = {**f, "id": old_id, "version": 1}
            except TeamError as ex:
                if ex.code != "invalid_provider":      # an unknown provider is already under missing_providers
                    report["invalid_profiles"].append({"source_id": old_id, "name": fields.get("name"), "message": ex.message})
        try:
            probe = normalize_team_data({**data, "name": final_t})
            for m in probe["members"]:
                if m["profile_id"] in planned:
                    m["profile"] = planned[m["profile_id"]]
            report["structure"] = validate_structure(probe, known_profiles=set(prof_by_old))
            if any(e["code"] not in ("model_unavailable", "invalid_model") for e in report["structure"]["errors"]):
                report["structure_ok"] = False
            else:
                report["structure_ok"] = True
        except TeamError as ex:
            report["structure"] = {"ok": False, "errors": [{"code": ex.code, "message": ex.message}], "warnings": []}
            report["structure_ok"] = False
        report["ok"] = (not report["missing_providers"] and not report["unavailable_models"]
                        and not report["invalid_profiles"] and report["structure_ok"])
        if dry_run:
            return report
        if not report["ok"]:
            raise TeamError(409, "import_blocked", "the package cannot be imported as it is: "
                            + "; ".join([f"provider {p} is not available" for p in report["missing_providers"]]
                                        + [f"model {u['model']} is not offered by {u['provider']} (map it to an offered model)"
                                           for u in report["unavailable_models"]]
                                        + [f"profile {x['name']}: {x['message']}" for x in report["invalid_profiles"]]
                                        + [e["message"] for e in (report["structure"] or {}).get("errors") or []
                                           if e["code"] not in ("model_unavailable", "invalid_model")]), report=report)
        # create: reference files carried in the package go to the app's own folder, never over an existing file
        ref_dir = config.DATA / "team_refs" / uuid.uuid4().hex[:10]
        relocated = {}
        for path, b64 in restore_refs.items():
            try:
                raw = base64.b64decode(b64, validate=True)
            except Exception:
                raise TeamError(400, "invalid_package", f"the embedded content of {path} is not valid base64") from None
            ref_dir.mkdir(parents=True, exist_ok=True)
            safe = re.sub(r"[^\w.\-]", "_", Path(path.replace("\\", "/")).name)[:120] or "reference"
            dest = ref_dir / safe
            n = 2
            while dest.exists():
                dest = ref_dir / f"{n}_{safe}"
                n += 1
            dest.write_bytes(raw)
            relocated[path] = str(dest)
        report["reference_files_written"] = relocated

        def relocate(refs):
            for r in refs or []:
                if isinstance(r, dict) and r.get("path") in relocated:
                    r["path"] = relocated[r["path"]]
                elif isinstance(r, dict) and r.get("path") in dropped:
                    r["path"] = ""
        id_map = {}
        for old_id, fields in new_profiles:      # models were already mapped by check_model
            relocate(fields.get("references"))
            created = self._insert_profile(fields)
            id_map[old_id] = created["id"]
        for m in data.get("members") or []:
            if isinstance(m, dict):
                m["profile_id"] = id_map.get(m.get("profile_id"), m.get("profile_id"))
                relocate((m.get("overrides") or {}).get("references"))
        data["name"] = final_t
        t = self.create_team(data, note="imported from a team package")
        report["created"] = {"team_id": t["id"], "version": t["version"], "profiles": id_map}
        return report
