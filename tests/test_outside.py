import sys
"""Conversations held outside Agent Studio (08-Nov-2026, "تاريخ محادثات اتعملت برّه البرنامج وامكانية استكمالها داخل
البرنامج"): listed from each agent's own history (a FIXTURE home here, never the real one), shown, and continued in a
new conversation: Claude and agy resume the same conversation, Codex gets its text as context. Ids always come from
the agent's own history; an unknown id is refused."""
import json
import sqlite3
import tempfile
import time
import uuid
from pathlib import Path

import pytest

from test_studio import H, c, server, wait  # noqa: F401  (same app, same fixtures)
from studio import config, outside
sys.stdout.reconfigure(encoding='utf-8')

U = {k: str(uuid.uuid4()) for k in ("claude", "claude_auto", "claude_studio", "codex", "agy")}


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


@pytest.fixture(scope="module", autouse=True)
def fake_home():
    home = Path(tempfile.mkdtemp(prefix="outside-home-"))
    proj = home / ".claude" / "projects" / "C--work-review"
    _jsonl(proj / f"{U['claude']}.jsonl", [
        {"type": "custom-title", "customTitle": "Q4 review plan", "sessionId": U["claude"]},
        {"type": "user", "cwd": "C:\\work\\review", "entrypoint": "cli", "timestamp": "2026-11-08T09:00:00Z",
         "message": {"role": "user", "content": "Plan the Q4 review with me"}},
        {"type": "user", "isMeta": True, "message": {"role": "user", "content": "<command-name>/clear</command-name>"}},
        {"type": "assistant", "timestamp": "2026-11-08T09:00:05Z",
         "message": {"role": "assistant", "content": [{"type": "text", "text": "Here is a first plan."}]}},
    ])
    _jsonl(proj / f"{U['claude_auto']}.jsonl", [
        {"type": "user", "cwd": "C:\\work\\review", "entrypoint": "sdk-cli",
         "message": {"role": "user", "content": "automated headless run"}}])
    _jsonl(home / ".claude" / "projects" / "studio" / f"{U['claude_studio']}.jsonl", [
        {"type": "user", "cwd": str(config.DATA / "native" / "x" / "claude"), "entrypoint": "sdk-cli",
         "message": {"role": "user", "content": "a Studio call"}}])
    _jsonl(home / ".codex" / "sessions" / "2026" / "11" / "08" / f"rollout-2026-11-08T10-00-00-{U['codex']}.jsonl", [
        {"type": "session_meta", "payload": {"id": U["codex"], "cwd": "C:\\work\\report", "originator": "codex_cli_rs",
                                             "timestamp": "2026-11-08T10:00:00Z"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user",
                                              "content": [{"type": "input_text", "text": "# AGENTS.md instructions\n..."}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "user",
                                              "content": [{"type": "input_text", "text": "Fix the monthly report totals"}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                              "content": [{"type": "output_text", "text": "Totals fixed in sheet 2."}]}},
    ])
    agy = home / ".gemini" / "antigravity-cli"
    (agy / "conversations").mkdir(parents=True)
    (agy / "conversations" / f"{U['agy']}.db").write_bytes(b"")
    con = sqlite3.connect(agy / "conversation_summaries.db")
    con.execute("CREATE TABLE conversation_summaries (conversation_id text, title text, preview text, step_count integer, "
                "last_modified_time datetime, workspace_uris text, parent_conversation_id text, nesting_depth integer)")
    con.execute("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?)",
                (U["agy"], "Launch ideas", "Ideas for the launch film", 4, "2026-11-07T18:00:00+00:00", "file:///C:/ideas", "", 0))
    con.commit()
    con.close()
    old = outside.HOME
    outside.HOME = str(home)
    outside._cache.clear()
    yield home
    outside.HOME = old
    outside._cache.clear()


def test_outside_list_holds_only_tareks_own_conversations():
    r = c.get("/api/outside", headers=H).json()
    ids = {i["id"]: i for i in r["items"]}
    assert set(ids) == {U["claude"], U["codex"], U["agy"]}          # not Studio's own, not the automated run
    assert r["automated_hidden"] == 1
    assert ids[U["claude"]]["title"] == "Q4 review plan" and ids[U["claude"]]["how"] == "resume"
    assert ids[U["codex"]]["first"] == "Fix the monthly report totals" and ids[U["codex"]]["how"] == "context"
    assert ids[U["agy"]]["title"] == "Launch ideas" and ids[U["agy"]]["folder"] == "C:/ideas"
    every = {i["id"] for i in c.get("/api/outside?automated=1", headers=H).json()["items"]}
    assert U["claude_auto"] in every and U["claude_studio"] not in every
    assert [i["id"] for i in c.get("/api/outside?q=q4", headers=H).json()["items"]] == [U["claude"]]
    assert [i["id"] for i in c.get("/api/outside?agent=codex", headers=H).json()["items"]] == [U["codex"]]
    assert c.get("/api/outside?agent=nobody", headers=H).status_code == 400
    assert c.get("/api/outside", headers={}).status_code in (401, 403)          # token required like every API


def test_outside_preview_reads_the_agents_own_turns():
    d = c.get(f"/api/outside/claude/{U['claude']}", headers=H).json()
    assert [(t["role"], t["text"]) for t in d["turns"]] == [("you", "Plan the Q4 review with me"), ("agent", "Here is a first plan.")]
    assert "path" not in d["item"]
    d = c.get(f"/api/outside/codex/{U['codex']}", headers=H).json()
    assert [t["role"] for t in d["turns"]] == ["you", "agent"] and "AGENTS.md" not in json.dumps(d["turns"])
    d = c.get(f"/api/outside/agy/{U['agy']}", headers=H).json()
    assert d["turns"] == [] and d["item"]["first"] == "Ideas for the launch film"
    assert c.get(f"/api/outside/claude/{uuid.uuid4()}", headers=H).status_code == 404
    assert c.get("/api/outside/claude/not-a-uuid", headers=H).status_code == 404


def test_continuing_a_claude_conversation_resumes_the_same_one():
    from fake_adapters import FAKE_TRANSCRIPTS   # the same module object the service loaded
    FAKE_TRANSCRIPTS[U["claude"]] = {"agent": "claude", "bytes": 500, "mtime": round(time.time(), 3), "turns": 1}
    r = c.post("/api/sessions", json={"request": "Now add the timeline", "mode": "group",
                                      "continue_native": {"agent": "claude", "native_id": U["claude"]}}, headers=H)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    wait(sid)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert s["title"].startswith("↩ Q4 review plan") and s["routing"]["pattern"] == "direct"
    assert s["settings"]["continue_native"]["id"] == U["claude"]
    first = [x for x in server.adapter.specs if x["task_id"].startswith(sid[-6:])][0]
    assert first["agent"] == "claude" and first["resume"] == U["claude"] and first["perm"] == "full"
    ev = [e for e in c.get(f"/api/sessions/{sid}/events", headers=H).json() if e["type"] == "outside.continued"]
    assert len(ev) == 1 and ev[0]["meta"]["how"] == "resume" and ev[0]["meta"]["agent"] == "claude"


def test_continuing_a_codex_conversation_passes_its_text():
    r = c.post("/api/sessions", json={"request": "Check the totals again",
                                      "continue_native": {"agent": "codex", "native_id": U["codex"]}}, headers=H)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    wait(sid)
    task = next(t for t in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"] if t["agent"] == "codex")
    spec = next(x for x in server.adapter.specs if x["task_id"] == task["id"])
    assert not spec["resume"]                                                  # Codex: a new session...
    brief = server.store.task_io(sid, task["id"])["brief"]["objective"]
    assert "outside Agent Studio" in brief and "Fix the monthly report totals" in brief and "Totals fixed in sheet 2." in brief


def test_an_id_that_is_not_in_the_agents_history_is_refused():
    r = c.post("/api/sessions", json={"request": "x", "continue_native": {"agent": "claude", "native_id": str(uuid.uuid4())}},
               headers=H)
    assert r.status_code == 404
    r = c.post("/api/sessions", json={"request": "x", "continue_native": {"agent": "claude", "native_id": "../../etc"}}, headers=H)
    assert r.status_code == 404
