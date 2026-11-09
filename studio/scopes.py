"""Project execution scopes (09-Nov-2026).

Tarek: "Review actual permissions. Written instructions alone should not be treated as enforcement. Support project-level
execution scopes covering allowed working directories, available tools, authorized external actions, and actions requiring
a decision ... Agents should work autonomously within the approved scope ... Do not silently remove an explicitly selected
full-access mode or impose read-only access on every agent."

A project may carry a scope. Every call in a conversation filed under that project gets it. Each part says honestly how it
is applied:

  part                  how it is applied                                                       enforced?
  tools (MCP servers)   passed to ask_peer as the allow-list; other MCP servers are not started  yes, by ask_peer / the CLI
  web search            passed to ask_peer (--web on or off)                                     yes, by ask_peer / the CLI
  external actions      the written authorization passed to ask_peer (--external-ok)             ask_peer's own rules
  working folders       in the brief, and every tool call is audited for paths outside them      NO (full access can reach
                        (scope.outside events, observed after the fact, never blocked)            any folder; audit only)
  needs a decision      in the brief; an agent that reaches it reports "needs_decision" in its   NO (instruction); the
                        result block and Agent Studio lists it under "Decisions needed"            report is tracked

Full access stays full access: a scope narrows what Studio passes to the tools it controls; it never switches an agent to
read-only behind Tarek's back.
"""
import re

AGENTS = ("claude", "codex", "agy")
PATH_RX = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\s\"'<>|*?]+")


def clean(sc):
    """A stored scope from what the settings page sends (bounded, typed)."""
    if not isinstance(sc, dict):
        return None
    folders = [str(f).strip().rstrip("\\/") for f in (sc.get("folders") or []) if str(f).strip()][:20]
    mcp = {}
    if isinstance(sc.get("mcp"), dict):
        for a in AGENTS:
            v = sc["mcp"].get(a)
            if isinstance(v, list):
                mcp[a] = [str(x).strip()[:80] for x in v if str(x).strip()][:20]
    web = sc.get("web")
    out = {"folders": folders, "mcp": mcp, "web": None if web is None else bool(web),
           "external": str(sc.get("external") or "").strip()[:600],
           "decide": str(sc.get("decide") or "").strip()[:800]}
    return out if any([folders, mcp, web is not None, out["external"], out["decide"]]) else None


def for_project(app_settings, project):
    if not project:
        return None
    for p in app_settings.get("projects") or []:
        if p.get("name") == project:
            return p.get("scope") or None
    return None


def enforcement(sc):
    """[(part, value, how)] for the screen: what each part of the scope does and whether anything enforces it."""
    if not sc:
        return []
    rows = []
    if sc.get("mcp"):
        rows.append(("tools", ", ".join(f"{a}: {', '.join(v) or 'none'}" for a, v in sc["mcp"].items()),
                     "enforced: only these MCP servers are started for that agent"))
    if sc.get("web") is not None:
        rows.append(("web search", "on" if sc["web"] else "off", "enforced: passed to the agent's tool as on or off"))
    if sc.get("external"):
        rows.append(("external actions", sc["external"], "passed to ask_peer as your written authorization"))
    if sc.get("folders"):
        rows.append(("working folders", "; ".join(sc["folders"]),
                     "NOT enforced: with full access an agent can reach any folder; every tool call is checked "
                     "afterwards and a path outside these folders is reported"))
    if sc.get("decide"):
        rows.append(("needs your decision", sc["decide"],
                     "NOT enforced: agents are told to stop and report it; reports appear under Decisions needed"))
    return rows


def brief_block(sc, project):
    if not sc:
        return ""
    L = [f"## Execution scope for project \"{project}\" (approved by Tarek)",
         "Work autonomously inside this scope; do not ask for permission for things it allows."]
    if sc.get("folders"):
        L.append("Work only in these folders: " + "; ".join(sc["folders"]) + ". Tool calls outside them are reported to Tarek.")
    if sc.get("web") is not None:
        L.append("Web search: " + ("allowed." if sc["web"] else "not allowed in this project."))
    if sc.get("external"):
        L.append("External actions Tarek authorized: " + sc["external"])
    else:
        L.append("No external actions are authorized (sending, posting, publishing, deleting outside your folder).")
    L.append("Anything beyond this scope" + (f", and in particular: {sc['decide']}" if sc.get("decide") else "")
             + ": do not do it. Add to your peer-result block \"needs_decision\": \"what you need Tarek to decide and why\".")
    return "\n".join(L)


def outside_paths(sc, text):
    """Absolute paths in a tool call that fall outside the project's folders (observed, for the audit)."""
    if not sc or not sc.get("folders") or not text:
        return []
    roots = [f.lower().replace("/", "\\").rstrip("\\") + "\\" for f in sc["folders"]]
    out = []
    for m in PATH_RX.finditer(text):
        p = m.group(0).lower().replace("/", "\\")
        if not any(p.startswith(r) or p + "\\" == r for r in roots):
            out.append(m.group(0)[:200])
    return list(dict.fromkeys(out))[:5]
