"""TEST FIXTURE ONLY. Deterministic fake agents for failure and ordering tests.

Never used by a live session: the service loads this module only when STUDIO_TEST_FIXTURES=1, and every session it
creates is flagged 'fixture' and shown with a banner. Outputs say FIXTURE so they can never pass for real agent work.

Behaviour is driven by markers in the brief objective:
  [fixture:timeout]      sleep until cancelled or 30 s     [fixture:fail]        non-zero exit, no envelope
  [fixture:malformed]    text without a peer-result block  [fixture:blocked]     refused like a boundary block
  [fixture:artifact]     writes a file and reports it      [fixture:object]      critique says object
  [fixture:slow-<agent>] that agent answers 3 s late
Each answer echoes a unique token per agent so blind-review leak tests can search later briefs for it.
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path

FAKE_TRANSCRIPTS = {}   # native id -> {"agent", "bytes", "mtime"}: stands in for the agents' own history files


def fake_locate(agent, native_id):
    t = FAKE_TRANSCRIPTS.get(native_id)
    return {"path": f"FIXTURE://{agent}/{native_id}", "bytes": t["bytes"], "mtime": t["mtime"]} if t and t["agent"] == agent else None


def _install_locator():
    from studio import native
    native.FIXTURE_LOCATOR = fake_locate


class FakeHandle:
    def __init__(self, spec, on_event):
        self.spec, self.on_event = spec, on_event
        self.cancelled = threading.Event()
        self.pid = 0
        self.result = None
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        s = self.spec
        obj = s.brief.get("objective", "")
        self.on_event({"type": "runtime.started", "pid": 0, "streaming": True, "granularity": "fixture"})
        nid = None if s.no_native_history else (s.resume_session or s.new_session_id or str(uuid.uuid4()))
        self.native_id = nid
        if nid:
            t = FAKE_TRANSCRIPTS.setdefault(nid, {"agent": s.agent, "bytes": 0, "mtime": 0.0, "turns": 0})
            t["bytes"] += 100
            t["mtime"] = round(time.time(), 3)
            t["turns"] += 1
        self.on_event({"type": "runtime.session", "session_id": nid, "model": f"fixture-{s.agent}",
                       "model_source": "TEST FIXTURE"})
        if f"[fixture:slow-{s.agent}]" in obj:   # this one agent answers 3 s late (ordering tests)
            if self.cancelled.wait(3):
                return
        if "[fixture:work-timeout]" in obj and "-cont" not in s.task_id:   # 10-Nov: used a tool, then hit the limit
            self.on_event({"type": "tool.started", "tool": "Bash", "tool_id": "fx1", "summary": ""})
            self.result = {"transport": "timeout", "task_status": "timeout_partial", "result_text": "", "duration_s": 1}
            return
        if "[fixture:timeout]" in obj:
            if not self.cancelled.wait(30):
                self.result = {"transport": "timeout", "task_status": "timeout_partial", "result_text": "", "duration_s": 30}
            elif "[fixture:slowstop]" in obj:      # a process that takes a while to die after it was told to stop
                time.sleep(1.5)
            return
        if f"[fixture:hold-{s.agent}]" in obj and "WORK turn" in obj and "STEER from Tarek" not in obj:
            if self.cancelled.wait(30):           # a long work turn: only a Steer (or Stop) ends it early
                return
        if f"[fixture:quota-{s.agent}]" in obj:     # the provider refuses: plan quota used up (agy, 03-Nov)
            self.result = {"transport": "exit_3", "task_status": "unreported", "result_text": "",
                           "stderr_tail": 'AGY_ERROR: {"short_error":"RESOURCE_EXHAUSTED (code 429): Individual quota '
                                          'reached. Please upgrade your subscription to increase your limits. Resets in '
                                          '120h39m44s.","code":429}'}
            return
        if f"[fixture:transient-{s.agent}]" in obj and "auto1" not in s.task_id:   # a provider hiccup, gone on retry
            self.result = {"transport": "exit_1", "task_status": "unreported", "result_text": "",
                           "stderr_tail": "FIXTURE: 503 Service Unavailable (upstream overloaded)"}
            return
        if "[fixture:fail]" in obj or f"[fixture:fail-{s.agent}]" in obj:
            self.result = {"transport": "exit_1", "task_status": "unreported", "result_text": "", "stderr_tail": "FIXTURE failure"}
            return
        if "[fixture:sensitive]" in obj and not s.sensitive_ok:   # like ask_peer's sensitive-data check
            self.result = {"transport": "refused", "task_status": "blocked", "sensitive_signals": ["FIXTURE office file"],
                           "error": "FIXTURE: possible sensitive content: needs --sensitive-ok"}
            return
        if "[fixture:blocked]" in obj:
            self.result = {"transport": "refused", "task_status": "blocked_boundary",
                           "error": "FIXTURE: sensitive input authorized for transfer, but this mode has no enforced write boundary"}
            return
        if getattr(s, "native", False):     # 12-Nov: like ask_peer --native: the agent answers in its own words, no contract
            text = f"FIXTURE-NATIVE-{s.agent.upper()}: ran [{obj[:200]}] (FIXTURE output, not a real agent)."
            for i in range(0, len(text), 20):
                self.on_event({"type": "output.chunk", "text": text[i:i + 20]})
            self.result = {"transport": "ok", "task_status": "unreported", "result_text": text, "peer_result": None,
                           "artifacts": [], "duration_s": 0, "usage": {"tokens": 10}, "native_session": self.native_id,
                           "enforcement": "TEST FIXTURE (no real enforcement)", "tripwire": "ok (originals unchanged)"}
            return
        token = f"FIXTURE-ANSWER-{s.agent.upper()}-{s.task_id[-4:]}"
        if "[fixture:companion-hold]" in obj:
            self.on_event({"type": "tool.started", "tool": "Bash", "tool_id": "read1", "summary": "Get-Content inputs.txt"})
            self.on_event({"type": "tool.completed", "tool": "Bash", "tool_id": "read1", "status": "ok", "exit_code": 0})
            if self.cancelled.wait(1.5):
                return
            self.on_event({"type": "output.chunk", "text": "تحديث مف"})
            self.on_event({"type": "output.chunk", "text": "يد: لقيت ٣ صفوف من غير حالة، فاستبعدتهم من الحصر لحد ما تتراجع.\n"})
            self.cancelled.wait(20)
            self.result = {"transport": "timeout", "task_status": "timeout_partial", "result_text": "", "duration_s": 20}
            return
        if "[fixture:steps]" in obj:      # 09-Nov: progress updates separated by tool calls, then keeps running until stopped
            for i, step in enumerate(("Checked the inputs.", "Built the draft.", "Now reviewing the screenshots.")):
                if i:
                    self.on_event({"type": "tool.started", "tool": "Bash", "tool_id": f"s{i}", "summary": "step"})
                    self.on_event({"type": "tool.completed", "tool": "Bash", "tool_id": f"s{i}", "status": "ok", "summary": "ok"})
                self.on_event({"type": "output.chunk", "text": step})
            if not self.cancelled.wait(30):
                self.result = {"transport": "timeout", "task_status": "timeout_partial", "result_text": "", "duration_s": 30}
            return
        self.on_event({"type": "tool.started", "tool": "fixture_tool", "tool_id": "t1", "summary": "fixture computation"})
        time.sleep(0.15)
        if self.cancelled.is_set():
            return
        self.on_event({"type": "tool.completed", "tool": "fixture_tool", "tool_id": "t1", "status": "ok", "summary": "ok"})
        text = f"{token}: 6 unique active units, capacity 6500 (FIXTURE output, not a real agent)."
        for to in ("claude", "codex", "agy", "hermes", "kimi"):   # [fixture:ask-<from>-<to>]: this agent asks another by name
            if f"[fixture:ask-{s.agent}-{to}]" in obj:
                text += f" {dict(claude='Claude', codex='Codex', agy='agy', hermes='Hermes', kimi='Kimi')[to]}, please merge this into the draft."
                self._next = to
        for i in range(0, len(text), 20):
            self.on_event({"type": "output.chunk", "text": text[i:i + 20]})
        pr = {"status": "done", "summary": "fixture answer", "artifacts": [], "evidence": "fixture", "checks": [],
              "unresolved": []}
        if "[fixture:companion-result]" in obj:
            pr["studio_takeaway"] = "الحصر فيه ٦ وحدات نشطة بإجمالي ٦٥٠٠، بعد استبعاد الصفوف الناقصة."
            pr["studio_tip"] = "راجع الصفوف اللي من غير حالة الأول عشان تعرف لو فيه وحدات هترجع للحصر."
        if "[fixture:companion-decision]" in obj:
            pr["needs_decision"] = "نستبعد الصفوف الناقصة من الحصر، ولا نضمها مؤقتًا لحد ما تتراجع؟"
        # team workflow steps (09-Nov): a review verdict, a message to another member, a specialist request
        if "This is a REVIEW step" in obj:
            pr["outcome"] = "fail" if ("[fixture:review-fail-once]" in obj and ", round 1" in obj) else "pass"
        if f"[fixture:assign-{s.agent}]" in obj and "Workflow step:" in obj:
            pr["messages"] = [{"to": "role:writer", "type": "assign", "text": "write the summary for me"},
                              {"to": "tarek", "type": "question", "text": "is the 2026 baseline right?"}]
        if f"[fixture:want-specialist-{s.agent}]" in obj and "specialist_request" in obj:
            m = re.search(r"^- (p_[0-9a-f]+): ", obj, re.M)
            if m:
                pr["specialist_request"] = {"profile_id": m.group(1), "assignment": "check the totals",
                                            "reason": "needs a finance check"}
        if getattr(self, "_next", None):
            pr["next"] = self._next
        if "[fixture:partial]" in obj:             # standing mandate: chat turns leave the work open, a WORK turn
            work = "WORK turn" in obj              # finishes it unless [fixture:keep-<agent>] keeps that agent going
            pr["status"] = "partial" if (not work or f"[fixture:keep-{s.agent}]" in obj) else "done"
        if "taken_from" in obj:                    # a merger of anonymous drafts reports what it used from each
            pr["taken_from"] = {"A": ["point from draft A"], "B": ["point from draft B"], "C": ["point from draft C"],
                                 "D": ["point from draft D"], "E": ["point from draft E"]}
        if "verdict" in obj:
            pr["verdict"] = "FAIL" if "[fixture:verify-fail]" in obj else "PASS"
            pr["criteria"] = [{"criterion": "fixture criterion", "met": pr["verdict"] == "PASS", "evidence": "fixture"}]
            if "[fixture:unchecked]" in obj:
                pr["criteria"].append({"criterion": "fixture criterion that cannot be checked", "met": None, "evidence": "no data"})
        if "position" in obj:
            pr["position"] = "object" if "[fixture:object]" in obj else "agree"
            pr["objections"] = ["fixture objection"] if pr["position"] == "object" else []
        if "[fixture:consult]" in obj:
            pr["consult"] = {"agent": "claude" if s.agent != "claude" else "codex", "question": "fixture question"}
        if "workstreams" in obj:
            pr["workstreams"] = [{"id": "w1", "owner": "codex", "objective": "compute totals", "acceptance": "numbers"},
                                 {"id": "w2", "owner": "agy", "objective": "write note", "acceptance": "short"}]
            if "[fixture:deps]" in obj:            # the note needs the totals first
                pr["workstreams"][1]["depends_on"] = ["w1"]
        if "[fixture:artifact]" in obj:
            ws = Path(s.brief.get("_fixture_ws") or (Path(__file__).parent / "_out"))
            ws.mkdir(parents=True, exist_ok=True)
            f = ws / f"{s.task_id}-result.md"
            f.write_text("# fixture artifact\n6 units, 6500\n", encoding="utf-8")
            pr["artifacts"] = [str(f)]
            arts = [{"path": str(f), "exists": True, "inside_workspace": True, "bytes": f.stat().st_size, "sha256": "x"}]
            if "[fixture:artifact-outside]" in obj:  # an agent naming a file outside its own workspace
                outside = Path(__file__).resolve().parents[1] / "test_studio.py"
                arts = [{"path": str(outside), "exists": True, "inside_workspace": False, "bytes": 1, "sha256": "x"}]
                ws = ws / "sub"
        else:
            arts, ws = [], None
        if "[fixture:malformed]" in obj:
            self.result = {"transport": "ok", "task_status": "unreported", "result_text": text, "peer_result": None,
                           "duration_s": 0, "usage": {"tokens": 10}, "tripwire": "ok (originals unchanged)"}
            return
        if arts and arts[0].get("inside_workspace"):    # the agent names its file with a relative link, as real agents do
            text += f" Saved [the result](./{Path(arts[0]['path']).name})."
        self.on_event({"type": "usage", "usage": {"tokens": 1234}, "cost_source": "TEST FIXTURE (not a real measurement)"})
        self.result = {"transport": "ok", "task_status": "done", "result_text": text + "\n```peer-result\n" + json.dumps(pr) + "\n```",
                       "peer_result": pr, "artifacts": arts, "duration_s": 0, "usage": {"tokens": 1234},
                       "workspace": str(ws) if ws else "", "native_session": self.native_id,
                       "enforcement": "TEST FIXTURE (no real enforcement)", "tripwire": "ok (originals unchanged)"}
        if "[fixture:sensitive]" in obj:
            self.result["sensitive_signals"] = ["FIXTURE office file"]

    def wait(self):
        self.t.join()
        if self.cancelled.is_set():
            return {"transport": "cancelled", "task_status": "cancelled", "error": "cancelled by the user"}
        return self.result

    def cancel(self):
        self.cancelled.set()

    def exited(self):
        return not self.t.is_alive()


class FakeAdapter:
    name = "TEST FIXTURE"
    is_fixture = True

    def __init__(self):
        self.calls = []   # (agent, task_id, brief) for inspection by tests
        self.specs = []   # full call specs (native thread flags) for inspection by tests
        _install_locator()

    def start(self, spec, on_event):
        spec.validate()
        self.calls.append((spec.agent, spec.task_id, json.loads(json.dumps(spec.brief))))
        self.specs.append({"agent": spec.agent, "task_id": spec.task_id, "resume": spec.resume_session,
                           "new_id": spec.new_session_id, "title": spec.title, "workspace": spec.workspace,
                           "no_native": spec.no_native_history, "model": spec.model, "effort": spec.effort,
                           "perm": spec.perm_mode, "web": spec.web, "sensitive_ok": spec.sensitive_ok, "boundary_ok": spec.boundary_ok,
                           "native": getattr(spec, "native", False), "allow_mcp": list(spec.allow_mcp or []),
                           "objective": spec.brief.get("objective", "")})
        return FakeHandle(spec, on_event)
