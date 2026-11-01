"""One-time copy of existing Agent Studio data into the desktop app's data folder. The source is never modified.

  python -m studio.migrate --src <old data dir> --dst <new data dir>

Exit codes (JSON summary on stdout): 0 copied, 2 skipped (destination already has data or nothing to copy), 1 failed.
Steps: snapshot both SQLite databases with the online backup API (consistent even if another service is writing),
copy deliverables/uploads/settings into a staging folder, validate (integrity_check + row counts), then rename the
staging folder into place and write MIGRATED.json. A failure leaves the destination untouched (staging is removed).
Folder paths stored in native_threads and artifacts are rewritten from the old data dir to the new one in the COPY only.
"""
import argparse
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path


def snapshot(src_db, dst_db):
    s = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=30)
    d = sqlite3.connect(dst_db)
    with d:
        s.backup(d)
    s.close()
    d.close()


def check(db):
    c = sqlite3.connect(db)
    ok = c.execute("PRAGMA integrity_check").fetchone()[0]
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    n = {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    c.close()
    return ok, n


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    a = ap.parse_args()
    src, dst = Path(a.src).resolve(), Path(a.dst).resolve()
    out = {"src": str(src), "dst": str(dst)}
    if (dst / "meta.sqlite").exists() or (dst / "MIGRATED.json").exists():
        print(json.dumps({**out, "result": "skipped", "reason": "destination already has data"}))
        return 2
    if not (src / "meta.sqlite").exists():
        print(json.dumps({**out, "result": "skipped", "reason": "no existing data to copy"}))
        return 2
    stage = dst.parent / (dst.name + ".staging")
    if stage.exists():
        shutil.rmtree(stage)
    try:
        stage.mkdir(parents=True)
        report = {}
        for name in ("meta.sqlite", "content.sqlite"):
            if (src / name).exists():
                snapshot(src / name, stage / name)
                ok, n = check(stage / name)
                if ok != "ok":
                    raise RuntimeError(f"{name}: integrity_check returned {ok}")
                report[name] = n
        for sub in ("deliverables", "uploads", "native"):
            if (src / sub).is_dir():
                shutil.copytree(src / sub, stage / sub)
        if (src / "settings.json").exists():
            shutil.copy2(src / "settings.json", stage / "settings.json")
        c = sqlite3.connect(stage / "meta.sqlite")
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='native_threads'").fetchone():
            c.execute("UPDATE native_threads SET folder=REPLACE(folder, ?, ?)", (str(src), str(dst)))
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='artifacts'").fetchone():
            c.execute("UPDATE artifacts SET path=REPLACE(path, ?, ?)", (str(src), str(dst)))
        c.commit()
        c.close()
        for sub in ("logs", "tmp", "native", "deliverables", "uploads"):
            (stage / sub).mkdir(exist_ok=True)
        (stage / "MIGRATED.json").write_text(json.dumps({"from": str(src), "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                                         "rows": report}, indent=1), encoding="utf-8")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst.rmdir()            # only an EMPTY destination folder may be replaced (rmdir fails otherwise)
        stage.rename(dst)
        print(json.dumps({**out, "result": "copied", "rows": report}))
        return 0
    except Exception as ex:
        shutil.rmtree(stage, ignore_errors=True)
        print(json.dumps({**out, "result": "failed", "error": f"{type(ex).__name__}: {ex}"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
