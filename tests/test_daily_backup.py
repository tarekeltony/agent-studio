"""One clean backup a day for the Drive backup (12-Nov-2026). Run: python -m pytest -q test_daily_backup.py"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", str(Path(tempfile.mkdtemp(prefix="as_daily_")) / "data"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import daily_backup, server  # noqa: E402

store = server.store


def test_one_backup_a_day_kept_outside_the_data_folder_without_sensitive_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(daily_backup, "root", lambda st: tmp_path / "daily")   # its own folder each run
    open_sid = store.create_session("plain work", "direct", "claude", "persist", False, {})
    secret_sid = store.create_session("salary review", "direct", "claude", "persist", True, {})
    open_sid = open_sid if isinstance(open_sid, str) else open_sid["id"]
    secret_sid = secret_sid if isinstance(secret_sid, str) else secret_sid["id"]
    m = daily_backup.run_if_due(store)
    assert m and Path(m["path"]).parent == daily_backup.root(store)
    real = daily_backup.backup.default_root(store) / "daily"   # the real location is outside the data folder
    assert not str(real.resolve()).lower().startswith(str(daily_backup.backup.data_dir(store).resolve()).lower() + os.sep)
    assert daily_backup.run_if_due(store) is None                        # not again the same day
    assert daily_backup.run_if_due(store, now=time.time() + 25 * 3600)   # the next day it runs again
    import sqlite3
    c = sqlite3.connect(Path(m["path"]) / "meta.sqlite")
    ids = {r[0] for r in c.execute("SELECT id FROM sessions")}
    c.close()
    assert open_sid in ids and secret_sid not in ids
    assert json.loads((Path(m["path"]) / "manifest.json").read_text(encoding="utf-8"))


def test_the_restore_tool_rebuilds_a_data_folder_and_refuses_one_with_data(tmp_path, monkeypatch):
    monkeypatch.setattr(daily_backup, "root", lambda st: tmp_path / "daily")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import restore_backup
    m = daily_backup.run_if_due(store)
    target = tmp_path / "newpc" / "data"
    assert restore_backup.main([m["path"], str(target)]) == 0
    assert (target / "meta.sqlite").is_file() and (target / "content.sqlite").is_file()
    assert restore_backup.main([m["path"], str(target)]) == 1          # a folder with data is never overwritten
    assert restore_backup.main([str(tmp_path), str(tmp_path / "x")]) == 1   # not a backup folder
