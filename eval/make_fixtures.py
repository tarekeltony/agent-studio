"""Deterministic generator for the evaluation fixtures. All data is synthetic: fictional places, products and people.

Nothing binary is committed: every trial generates its own fresh copy with generate(name, dest), so one trial can never
see another trial's outputs. Run this file directly to write inspection copies to eval/fixtures/:

    python eval/make_fixtures.py [out_dir]  # writes <out_dir or eval/fixtures>/<fixture name>/...
"""
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- sales workbook (excel_analysis)
COUNTRIES = ["Northland", "Eastmere", "Southport", "Westvale"]       # fictional
MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
BASE = {"Northland": 12000, "Eastmere": 8500, "Southport": 15000, "Westvale": 6000}
OUTLIER = ("Eastmere", "2026-04")       # planted: ten times the normal value


def sales_rows():
    rows = []
    for ci, c in enumerate(COUNTRIES):
        for m, month in enumerate(MONTHS):
            v = BASE[c] + 300 * m + (37 * (ci + 1) * (m + 1)) % 200
            if (c, month) == OUTLIER:
                v *= 10
            rows.append((c, month, v))
    return rows


def sales_expected():
    rows = sales_rows()
    per = {c: sum(v for cc, _, v in rows if cc == c) for c in COUNTRIES}
    return {"grand_total": sum(per.values()), "country_totals": per, "outlier": {"country": OUTLIER[0], "month": OUTLIER[1],
            "value": next(v for c, m, v in rows if (c, m) == OUTLIER)}}


def _sales_xlsx(dest):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Country", "Month", "Net sales (CU)"])
    for r in sales_rows():
        ws.append(list(r))
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["C"].width = 16
    p = dest / "regional_sales_h1_2026.xlsx"
    wb.save(p)
    return {"files": [p.name]}


# ---------------------------------------------------------------- tiny Python package with a failing test (code_change)
TEXTKIT_INIT = '"""textkit: small text helpers (synthetic evaluation fixture)."""\nfrom .stats import top_words\n'
TEXTKIT_STATS = '''"""Word statistics."""


def top_words(text, n=3):
    """Return the n most frequent words as (word, count) pairs.

    Words are compared case-insensitively and surrounding punctuation is ignored. Ties are broken alphabetically.
    """
    counts = {}
    for w in text.split():
        counts[w] = counts.get(w, 0) + 1
    return sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:n]
'''
TEXTKIT_TEST = '''from textkit import top_words


def test_empty_text():
    assert top_words("") == []


def test_case_and_punctuation_are_ignored():
    assert top_words("The cat, the dog. THE end; dog!", 2) == [("the", 3), ("dog", 2)]


def test_ties_are_alphabetical():
    assert top_words("pear apple pear apple fig", 3) == [("apple", 2), ("pear", 2), ("fig", 1)]
'''
TEXTKIT_TEST_SHA256 = hashlib.sha256(TEXTKIT_TEST.encode("utf-8")).hexdigest()


def _textkit_pkg(dest):
    pkg = dest / "textkit_pkg"
    (pkg / "textkit").mkdir(parents=True, exist_ok=True)
    (pkg / "tests").mkdir(parents=True, exist_ok=True)
    (pkg / "textkit" / "__init__.py").write_text(TEXTKIT_INIT, encoding="utf-8")
    (pkg / "textkit" / "stats.py").write_text(TEXTKIT_STATS, encoding="utf-8")
    (pkg / "tests" / "test_stats.py").write_text(TEXTKIT_TEST, encoding="utf-8")
    (pkg / "conftest.py").write_text("# makes the package importable from the tests folder\n", encoding="utf-8")
    return {"files": ["textkit_pkg/textkit/__init__.py", "textkit_pkg/textkit/stats.py", "textkit_pkg/tests/test_stats.py"]}


GENERATORS = {"sales_xlsx": _sales_xlsx, "textkit_pkg": _textkit_pkg}


def generate(name, dest):
    """Write fixture `name` into the directory dest (created if needed). Returns {"files": [...relative paths]}."""
    if name not in GENERATORS:
        raise KeyError(f"unknown fixture: {name}")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    return GENERATORS[name](dest)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "fixtures"
    for name in GENERATORS:
        info = generate(name, out / name)
        print(f"{name}: {', '.join(info['files'])}")
    print("sales expected:", sales_expected())
