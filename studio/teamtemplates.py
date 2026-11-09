"""Ready-made teams for Tarek's recurring work (09-Nov-2026).

A template becomes an ordinary saved team (version 1) built from the seed profiles (Researcher, Data Analyst, Writer,
Designer, Quality Reviewer). Team-specific instructions are member OVERRIDES, so the shared profiles stay untouched
and the screen shows them as team-specific. Every template has a real workflow; nothing runs until Tarek runs it.
Each instruction restates one of his standing rules (policy voice, new grade codes, title standards, brand, SAP checks).
"""
import copy

from . import teams as T

POLICY_VOICE = ("Write policy as rules, not procedure: who may do what, under which conditions, with which limits. "
                "State each clause's substance in full; never pose clauses or figures as questions. Dates and methods "
                "go in Schedule clauses that close Section 5. One document only. No invented categories or type labels.")
GRADES = ("Use the new grade codes only (F1 to F4, P1 to P4, M1 to M4, L1 to L3, X1 to X2). Flag every legacy code you "
          "meet (GS/B, SU, BE, BI/C, SP/A, SC and similar) and do not convert it: Tarek decides.")
TITLES = ("Job titles: no bracketed or dash specialisms, no slash titles, seniority abbreviated and leading (Sr., Jr., "
          "Asst.); Technology keeps its own word order and spelling.")

TEMPLATES = {
    "policy": {
        "name": "فريق صياغة سياسة",
        "description": "Drafts or revises a Floward policy: evidence first, then the draft, an independent review that "
                       "can send it back, and your approval before the final document.",
        "acceptance": "A complete policy draft in rule voice, consistent with Floward's signed policies and the "
                      "evidence, with open questions listed for Tarek.",
        "members": [
            ("writer", "Writer", "policy writer", None, POLICY_VOICE + " Floward policy standard: numbered sections, "
             "definitions first, a clear scope clause, approval and review clauses at the end."),
            ("research", "Researcher", "benchmark researcher", "writer",
             "Find how comparable GCC and regional employers handle this topic and what the labour law of the Floward "
             "countries concerned requires. Cite every source; separate law from practice."),
            ("review", "Quality Reviewer", "policy reviewer", "writer",
             "Check the draft against the evidence and the policy voice. " + POLICY_VOICE + " Fail it when a clause reads "
             "as procedure, contradicts law, or leaves a decision undefined. Quote the clause."),
        ],
        "leader": "writer",
        "steps": [
            {"id": "evidence", "name": "Evidence and benchmarks", "kind": "task", "assignee": "research"},
            {"id": "draft", "name": "Draft the policy", "kind": "task", "assignee": "writer", "inputs": ["evidence"]},
            {"id": "review", "name": "Independent review", "kind": "review", "assignee": "review", "inputs": ["draft"],
             "on": {"fail": "draft"}, "max_iterations": 3},
            {"id": "approve", "name": "Approve the draft?", "kind": "decision", "after": ["review"],
             "on": {"approve": "deliver", "rework": "draft"}},
            {"id": "deliver", "name": "Final policy document", "kind": "deliver", "assignee": "writer",
             "inputs": ["draft", "review"]},
        ],
    },
    "structure": {
        "name": "فريق مراجعة هيكل تنظيمي",
        "description": "Reviews a department structure file: numbers and grades checked by one agent, titles and grade "
                       "pairing by another, then one findings memo.",
        "acceptance": "Every headcount, grade and title finding cites its sheet and row; legacy codes and title issues "
                      "are flagged, not silently fixed.",
        "members": [
            ("lead", "Writer", "org design lead", None,
             "Write the findings memo for Tarek: what is wrong, where (sheet and row), why it matters and the proposed "
             "fix. " + GRADES + " " + TITLES),
            ("numbers", "Data Analyst", "structure analyst", "lead",
             "Recount headcount per unit and grade from the file, check every seat has one unit and one manager, spans "
             "of control, vacant seats and duplicate employees. Show the counts and how you got them. " + GRADES),
            ("titles", "Quality Reviewer", "titles and grades reviewer", "lead",
             "Check every proposed title and its grade. " + TITLES + " " + GRADES),
        ],
        "leader": "lead",
        "steps": [
            {"id": "numbers", "name": "Headcount, grades and spans", "kind": "task", "assignee": "numbers"},
            {"id": "titles", "name": "Titles and grade pairing", "kind": "task", "assignee": "titles"},
            {"id": "memo", "name": "Findings memo", "kind": "deliver", "assignee": "lead", "inputs": ["numbers", "titles"]},
        ],
    },
    "deck": {
        "name": "فريق إنتاج عرض",
        "description": "Builds an executive deck: evidence, storyline, slides in the Floward brand, and an independent "
                       "review that can send the slides back.",
        "acceptance": "A brand-compliant deck whose storyline answers the request, every number sourced, no em-dashes.",
        "members": [
            ("story", "Writer", "storyline lead", None,
             "Write the storyline as slide titles that each state the point, with the evidence for each slide. Direct "
             "and value-led for executives; no filler."),
            ("research", "Researcher", "evidence researcher", "story",
             "Collect the facts and numbers the storyline needs, each with its source."),
            ("design", "Designer", "slide designer", "story",
             "Build the slides from the storyline in the current Floward brand (single source Developer/floward-brand; "
             "the old palette and fonts are retired). Editable shapes and text, no pictures of text."),
            ("review", "Quality Reviewer", "deck reviewer", "story",
             "Check every number against its source, the brand, and that each title states its point. Fail with the "
             "slide number and the fix."),
        ],
        "leader": "story",
        "steps": [
            {"id": "evidence", "name": "Evidence", "kind": "task", "assignee": "research"},
            {"id": "story", "name": "Storyline", "kind": "task", "assignee": "story", "inputs": ["evidence"]},
            {"id": "slides", "name": "Slides", "kind": "task", "assignee": "design", "inputs": ["story"]},
            {"id": "check", "name": "Deck review", "kind": "review", "assignee": "review", "inputs": ["slides", "evidence"],
             "on": {"fail": "slides"}, "max_iterations": 3},
            {"id": "deliver", "name": "Final deck", "kind": "deliver", "assignee": "story", "inputs": ["slides", "check"]},
        ],
    },
    "sap": {
        "name": "فريق تدقيق بيانات SAP",
        "description": "Audits a SuccessFactors extract: the standing structural checks, an independent recount, and "
                       "a short list of what to fix in SAP.",
        "acceptance": "Counts reproduced independently; every issue lists the employee id and field; nothing corrected "
                      "silently.",
        "members": [
            ("lead", "Writer", "audit summary lead", None,
             "Summarise the issues for HR operations: what to fix in SAP, with employee ids. " + GRADES),
            ("audit", "Data Analyst", "SAP data auditor", "lead",
             "Run the structural checks on the extract: active employees only (exclude terminated and skeleton rows), one "
             "unit and one manager per employee, managers who are active, grade strings that are country-composite, "
             "legacy grade codes, duplicate ids, missing positions. Show the counts and the code you used. " + GRADES),
            ("recount", "Quality Reviewer", "independent recount", "lead",
             "Recount the headline numbers independently from the raw file, without reusing the auditor's code, and "
             "fail the audit when a number differs."),
        ],
        "leader": "lead",
        "steps": [
            {"id": "audit", "name": "Structural checks", "kind": "task", "assignee": "audit"},
            {"id": "recount", "name": "Independent recount", "kind": "review", "assignee": "recount", "inputs": ["audit"],
             "on": {"fail": "audit"}, "max_iterations": 2},
            {"id": "summary", "name": "Fix list for SAP", "kind": "deliver", "assignee": "lead",
             "inputs": ["audit", "recount"]},
        ],
    },
}


def listing():
    return [{"key": k, "name": t["name"], "description": t["description"],
             "members": [{"id": m[0], "profile": m[1], "role": m[2]} for m in t["members"]],
             "steps": [{"id": s["id"], "name": s["name"], "kind": s["kind"]} for s in t["steps"]]}
            for k, t in TEMPLATES.items()]


def _profile_id(reg, name):
    hit = next((p for p in reg.list_profiles(False) if p.get("name") == name), None)
    if hit:
        return hit["id"]
    seed = next((s for s in T.SEED_PROFILES if s["name"] == name), None)
    if not seed:
        raise T.TeamError(400, "unknown_profile", f"no profile named {name}")
    return reg.create_profile(copy.deepcopy(seed))["id"]      # restored from the seed when Tarek archived or renamed it


def create_from_template(reg, key):
    t = TEMPLATES.get(key)
    if not t:
        raise T.TeamError(404, "unknown_template", f"no ready-made team {key}")
    members = [{"id": mid, "profile_id": _profile_id(reg, prof), "role": role, "reports_to": boss,
                "overrides": {"instructions": text}}
               for mid, prof, role, boss, text in t["members"]]
    data = {"name": reg._free_team_name(t["name"]), "description": t["description"], "acceptance": t["acceptance"],
            "members": members, "leader": t["leader"], "communication": {"mode": "open", "allow": []},
            "specialists": {"policy": "ask", "max_count": 1, "max_depth": 1, "max_minutes": 30, "max_calls": 3},
            "workflow": {"version": 1, "steps": copy.deepcopy(t["steps"]), "complete_when": "all_deliver"}}
    return reg.create_team(data, note=f"created from the ready-made team {key}")
