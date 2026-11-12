"""Improve a request before it starts (12-Nov-2026).

Tarek: "هل تقترح ان نضيف خطوة ان ما اكتبه يتعمله rewrite as a prompt engineering ... ابدا بالاتنين". Not automatic: an
"Improve request" button on the new-task box. The fastest Claude model rewrites the request into a clear structure in the
same language; Tarek sees it, edits or rejects it, and his exact words are always sent with it. Nothing is invented: a
missing detail becomes an open question, never a guess.
"""
import re
import uuid

from .adapters import CallSpec

PEER_BLOCK = re.compile(r"```peer-result.*?```", re.S)
MAX_IN = 8000

PROMPT = """<role>
You rewrite a manager's task request into a clear brief for a team of AI agents (Claude, Codex, agy, Hermes, Kimi).
The manager wrote it quickly, often in Egyptian Arabic, sometimes in English.
</role>

<rules>
1. Write in the SAME language and dialect as the request. Egyptian Arabic stays Egyptian Arabic; English stays English.
2. Keep EVERY detail: names, numbers, dates, file paths, links, agents named with @, and every requirement. Copy paths
   and numbers exactly.
3. NEVER invent facts, files, numbers, deadlines or requirements. When something needed is missing or ambiguous, put it
   under the open-questions heading instead of guessing.
4. Do not answer or do the task. Do not use tools. Only rewrite the request.
5. Plain words, short lines. No em dash. No preamble, no closing remark.
</rules>

<output_format>
Use these headings in the request's language, and leave out a heading that would be empty:
Arabic: **الهدف** / **المدخلات والملفات** / **المطلوب تسليمه** / **يعتبر خلص لما** / **القيود** / **أسئلة محتاجة رد**
English: **Goal** / **Inputs and files** / **Deliverable** / **Done when** / **Constraints** / **Open questions**
Under each heading, 1 to 5 short bullet points. Output ONLY the rewritten request.
</output_format>

<example>
Request: "@Claude عايز ملخص لسياسة السفر الجديدة في صفحة واحدة للمديرين قبل اجتماع الخميس، الملف في D:\\Policies\\Travel_v1.1.docx"
Rewrite:
**الهدف**
- ملخص لسياسة السفر الجديدة للمديرين
**المدخلات والملفات**
- D:\\Policies\\Travel_v1.1.docx
**المطلوب تسليمه**
- صفحة واحدة، @Claude يكتبها
**يعتبر خلص لما**
- الملخص جاهز قبل اجتماع الخميس
**أسئلة محتاجة رد**
- الملخص بالعربي ولا بالإنجليزي؟
</example>

<request>
{request}
</request>"""


CODEX_WAIT_S = 15    # Codex busy in a conversation for longer than this: Claude Haiku rewrites instead


def _call(adapter, agent, text, timeout_s):
    kw = {"effort": "low"} if agent == "codex" else {"model": "haiku"}
    spec = CallSpec(agent=agent, brief={"objective": PROMPT.replace("{request}", text)},
                    task_id=f"improve-{uuid.uuid4().hex[:8]}", caller="studio-improve", timeout_s=timeout_s,
                    no_native_history=True, title="Agent Studio · improve request", **kw)
    env = adapter.start(spec, lambda e: None).wait()
    out = PEER_BLOCK.sub("", str(env.get("result_text") or "")).replace("\u2014", "-").strip()
    return out if env.get("transport") == "ok" and len(out) >= 10 else ""


def rewrite(adapter, text, timeout_s=120, codex_lock=None):
    """-> (rewritten request, agent that did it). Codex first (Tarek's choice, 12-Nov), under the service-wide Codex
    lock; Claude Haiku when Codex stays busy or fails. Raises ValueError for bad input, RuntimeError when both fail."""
    text = (text or "").strip()
    if len(text) < 10:
        raise ValueError("the request is too short to improve")
    if len(text) > MAX_IN:
        raise ValueError("the request is too long to improve")
    if codex_lock is None or codex_lock.acquire(timeout=CODEX_WAIT_S):
        try:
            out = _call(adapter, "codex", text, timeout_s)
        finally:
            if codex_lock is not None:
                codex_lock.release()
        if out:
            return out, "codex"
    out = _call(adapter, "claude", text, timeout_s)
    if not out:
        raise RuntimeError("the rewrite did not come back; try again")
    return out, "claude"
