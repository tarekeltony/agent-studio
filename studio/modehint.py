"""Mode suggestion from measured evaluation results (09-Nov-2026).

classify(text) maps a new request to one of the evaluation task types by plain keyword rules (Arabic and English), so
the suggestion is explainable and never a guess about quality. suggest(text) then asks evaluation.routing_hint for that
type: a mode is suggested ONLY when the measured trials show a clear difference (enough trials per mode, the rules in
evaluation._recommend). Otherwise it says why there is no suggestion. Tarek accepts or rejects it; nothing changes
by itself.
"""
import re

from . import evaluation

# order matters: the first type whose rule matches wins (code before excel: "fix the python script" is code)
RULES = [
    ("code_change", r"\b(code|python|script|function|bug|unit tests?|pytest|refactor|repo)\b|كود|سكريبت|برمجة"),
    ("excel_analysis", r"\b(excel|xlsx|spreadsheet|workbook|pivot|totals?)\b|اكسل|إكسل|شيت|إجمالي"),
    ("policy_review", r"\b(policy|policies|clause)\b|سياسة|سياسات|لائحة|بند"),
    ("okr_development", r"\b(okrs?|key results?)\b|نتائج رئيسية|أهداف الربع|أهداف السنة"),
    ("email_draft", r"\b(e-?mail|reply to)\b|إيميل|ايميل|بريد"),
]
LABELS = {"email_draft": "email", "policy_review": "policy review", "excel_analysis": "spreadsheet analysis",
          "okr_development": "OKRs", "code_change": "code change"}


def classify(text):
    t = str(text or "").lower()
    for tt, rx in RULES:
        if re.search(rx, t, re.I):
            return tt
    return None


def suggest(text, records=None):
    """{"task_type", "label", "mode" (or None), "basis", "n"}; None when the request matches no measured task type."""
    tt = classify(text)
    if not tt:
        return None
    h = evaluation.routing_hint(tt, records=records)
    if not h:
        s = evaluation.summary(records=records)["task_types"].get(tt)
        return {"task_type": tt, "label": LABELS[tt], "mode": None, "n": (s or {}).get("n", 0),
                "basis": (s or {}).get("basis") or "no measured trials of this kind yet"}
    return {"task_type": tt, "label": LABELS[tt], "mode": h["mode"], "basis": h["basis"], "n": h["n"],
            "n_by_mode": h.get("n_by_mode") or {}}
