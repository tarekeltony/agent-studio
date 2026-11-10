"""Read an explicit collaboration plan from the user's own request text (Arabic or English).

Rules (from the 01-Nov three-agent review):
- normalise first: NFKC, strip bidi control marks, Arabic-Indic digits to ASCII;
- read only the user's own text: quoted blocks (> ...) and fenced code are ignored;
- an assignment is a line that STARTS with an agent name (Latin or Arabic spelling) followed by ':' or a dash;
  assignment lines that come after the text starts describing round 2 are not round-1 tasks;
- a round COUNT is a number written BEFORE the word "round(s)" / جولة (never "round 2", never "rounds of ...");
- conflicts are reported, never guessed silently. The result is shown to the user as "Plan as understood".
"""
import re
import unicodedata

ALIASES = {
    "claude": ["claude", "كلود", "كلاود"],
    "codex": ["codex", "كودكس", "كوديكس"],
    "agy": ["agy", "antigravity", "انتيجرافيتي", "أنتيجرافيتي", "انتيغرافيتي"],
    "deepseek": ["deepseek", "ديب سيك", "ديبسيك"],
    "hermes": ["hermes", "هيرمس", "هرمس"],
    "kimi": ["kimi", "كيمي"],
}
_NAME = "|".join(sorted((re.escape(n) for v in ALIASES.values() for n in v), key=len, reverse=True))
ASSIGN = re.compile(rf"^\s*(?:[-*•·▪]|\d+[.)])?\s*(?P<name>{_NAME})\s*(?:[:：]|\s[-–—]\s|\s?[-–—]\s?)\s*(?P<task>\S.*)$",
                    re.I | re.M)
LATER = re.compile(r"(round\s*(2|two)|second round|الجولة\s+الثانية|الجولة\s+2|المرحلة\s+الثانية)", re.I)
WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
EN_COUNT = re.compile(r"\b(?P<n>[1-9]\d?|one|two|three|four|five|six|seven|eight|nine|ten)\s+rounds?\b(?!\s+of\b)", re.I)
AR_COUNT = [
    (re.compile(r"جولتين|جولتان"), 2),
    (re.compile(r"جولة\s+واحدة"), 1),
    (re.compile(r"(?:ثلاث|3)\s+جولات"), 3),
    (re.compile(r"(?:أربع|اربع|4)\s+جولات"), 4),
    (re.compile(r"(?:خمس|5)\s+جولات"), 5),
    (re.compile(r"(?:ست|6)\s+جولات"), 6),
    (re.compile(r"(?:سبع|7)\s+جولات"), 7),
    (re.compile(r"(?:ثمان|تمان|8)\s+جولات"), 8),
    (re.compile(r"(?:تسع|9)\s+جولات"), 9),
    (re.compile(r"(?:عشر|10)\s+جولات"), 10),
]
AR_DIGITS_COUNT = re.compile(r"(?<!\d)(?P<n>1[1-9]|[2-9]\d)\s+(?:جولة|جولات)")   # 11-99 written as digits
BIDI = re.compile("[‎‏‪-‮⁦-⁩؜]")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize(text):
    t = unicodedata.normalize("NFKC", text or "")
    t = BIDI.sub("", t).translate(ARABIC_DIGITS)
    t = re.sub(r"```.*?```", "", t, flags=re.S)                  # pasted code is not the user's plan
    t = "\n".join(l for l in t.splitlines() if not l.lstrip().startswith(">"))   # quoted text neither
    return t


def agent_for(name):
    n = name.lower()
    return next(a for a, names in ALIASES.items() if n in [x.lower() for x in names])


def parse(request):
    t = normalize(request)
    out = {"rounds": None, "rounds_source": None, "assignments": {}, "sources": {}, "notes": [], "explicit": False}
    later = LATER.search(t)
    cut = later.start() if later else len(t)
    for m in ASSIGN.finditer(t):
        a = agent_for(m.group("name"))
        if m.start() >= cut:
            continue                                            # describes a later phase, not round 1
        task = m.group("task").strip()
        if a in out["assignments"]:
            out["notes"].append(f"{a} was given two round-1 tasks; the first one is used")
            continue
        out["assignments"][a] = task
        out["sources"][a] = m.group(0).strip()
    counts = []
    for m in EN_COUNT.finditer(t):
        n = m.group("n").lower()
        counts.append((int(n) if n.isdigit() else WORDNUM[n], m.group(0)))
    for rx, n in AR_COUNT:
        for m in rx.finditer(t):
            counts.append((n, m.group(0)))
    for m in AR_DIGITS_COUNT.finditer(t):
        counts.append((int(m.group("n")), m.group(0)))
    if counts:
        values = sorted({c[0] for c in counts})
        out["rounds"] = values[0]
        out["rounds_source"] = counts[0][1]
        if len(values) > 1:
            out["notes"].append(f"different round counts were written ({', '.join(map(str, values))}); the smallest, "
                                f"{values[0]}, is used")
    out["explicit"] = bool(out["assignments"] or out["rounds"])
    return out
