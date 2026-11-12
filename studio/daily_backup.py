"""One clean backup a day, kept 7 days (12-Nov-2026).

Tarek: "لو لا قدر الله الجهاز حصل فيه مشكلة - اقدر ارجع بسهولة المشروع بدل ما ابنيه من الصفر". The code goes to a
private GitHub repo; the conversations never do. Instead, once a day (shortly after start, then every 6 hours it checks)
the app makes an ordinary backup with backup.create_backup into <data parent>/backups/daily: consistent database copies,
settings without keys, deliverables and uploads, with sensitive conversations left out as every ordinary backup does.
The nightly encrypted Google Drive backup (ClaudeCodeNightlyBackup) picks that folder up. Manual backups in
<data parent>/backups are never pruned by this; only the daily folder keeps its newest 7.
"""
import threading
import time

from . import backup

KEEP = 7
EVERY_S = 24 * 3600


def root(store):
    return backup.default_root(store) / "daily"


def last_age(store, now=None):
    """Seconds since the newest finished daily backup, or None when there is none."""
    r = root(store)
    names = sorted(p.name for p in r.iterdir() if p.is_dir() and backup.NAME_RE.match(p.name)) if r.is_dir() else []
    if not names:
        return None
    t = time.mktime(time.strptime(names[-1][:15], "%Y%m%d-%H%M%S"))
    return (now or time.time()) - t


def run_if_due(store, now=None):
    age = last_age(store, now)
    if age is not None and age < EVERY_S:
        return None
    return backup.create_backup(store, dest_root=root(store), label="daily", keep=KEEP)


def start(store, first_s=300, check_s=6 * 3600):
    def loop():
        time.sleep(first_s)
        while True:
            try:
                run_if_due(store)
            except Exception as ex:
                try:
                    store.diag("daily backup failed", error=f"{type(ex).__name__}: {ex}")
                except Exception:
                    pass
            time.sleep(check_s)
    th = threading.Thread(target=loop, name="studio-daily-backup", daemon=True)
    th.start()
    return th
