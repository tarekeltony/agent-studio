"""Backups, restoration proof and storage controls (09-Nov-2026).

A backup is a folder OUTSIDE the data folder (default: <data folder's parent>/backups/<YYYYMMDD-HHMMSS>[-label]):
  meta.sqlite, content.sqlite   consistent copies made with sqlite's online backup API while the app runs, with every
                                row of a sensitive conversation removed and the file rebuilt (VACUUM INTO), so
                                sensitive content never lands in an ordinary backup
  settings.json                 app settings, with any key named like a key, secret or password dropped
  agent_limits.json             agents' quota notes
  deliverables/ uploads/ voices/   files (sensitive conversations' files left out)
  native/                       only with include_native=True (agents' working folders; may be large)
  manifest.json                 what was copied (size + sha256 per file), row counts, what was left out and why

Nothing here writes to the live data folder except restore_session (one conversation that does not exist live) and
delete_session_files (one conversation's own files). restore_full never writes into the live folder.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from . import config

FORMAT = 1
APP = "agent-studio"
DB_FILES = ("meta.sqlite", "content.sqlite")
JSON_FILES = ("settings.json", "agent_limits.json")
FILE_DIRS = ("deliverables", "uploads", "voices")
NAME_RE = re.compile(r"^\d{8}-\d{6}(?:-[A-Za-z0-9_-]{1,48})?$")
SID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
SECRET_WORDS = ("key", "secret", "password")
EXCLUDED_ALWAYS = [
    {"what": "tmp/", "why": "per-call temporary files, deleted after each call"},
    {"what": "logs/", "why": "redacted runtime diagnostics, not needed to restore conversations"},
    {"what": "environment variables", "why": "secrets (API keys, tokens) live in the environment and are never copied"},
]
_op_lock = threading.Lock()      # one backup / restore at a time


class BackupError(Exception):
    """A request this module refuses; http is the status the service should answer with."""
    def __init__(self, http, code, message):
        super().__init__(message)
        self.http, self.code = http, code


# ---------------------------------------------------------------- small helpers
def data_dir(store=None):
    return Path(store._paths["meta"]).parent if store is not None else Path(config.DATA)


def default_root(store=None):
    return data_dir(store).parent / "backups"


def _norm(p):
    return os.path.normcase(os.path.realpath(str(p)))


def _inside(child, parent):
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(p.rstrip(os.sep) + os.sep)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _copy_hash(src, dst):
    """Copy src to dst and return (bytes, sha256) of exactly what was written."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    h, n = hashlib.sha256(), 0
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        for b in iter(lambda: fi.read(1 << 20), b""):
            h.update(b)
            fo.write(b)
            n += len(b)
    shutil.copystat(src, dst)
    return n, h.hexdigest()


def _dir_bytes(d):
    total = 0
    if not d.is_dir():
        return 0
    for root, _, files in os.walk(d):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _close_store(st):
    for which in ("meta", "content"):
        c = getattr(st._local, which, None)
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
            setattr(st._local, which, None)


def _ro(path):
    """Read-only, immutable connection: reading a backup never creates -wal/-shm files beside it or changes it."""
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)


def _tables(conn):
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _cols(conn, table):
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]


def _sid_column(conn, table):
    """The column that names the conversation a row belongs to, or None (sessions are keyed by their own id)."""
    cols = _cols(conn, table)
    if table == "sessions":
        return "id"
    return "session_id" if "session_id" in cols else None


def _row_counts(conn):
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in _tables(conn)}


def _scrub_settings(obj, dropped, prefix=""):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if any(w in str(k).lower() for w in SECRET_WORDS):
                dropped.append(prefix + str(k))
                continue
            out[k] = _scrub_settings(v, dropped, prefix + str(k) + ".")
        return out
    if isinstance(obj, list):
        return [_scrub_settings(v, dropped, prefix) for v in obj]
    return obj


def _upload_refs(obj, uploads_root, out):
    """Collect every string inside a JSON value that is a path inside the uploads folder."""
    if isinstance(obj, dict):
        for v in obj.values():
            _upload_refs(v, uploads_root, out)
    elif isinstance(obj, list):
        for v in obj:
            _upload_refs(v, uploads_root, out)
    elif isinstance(obj, str) and "uploads" in obj.lower() and len(obj) < 1024:
        try:
            p = _norm(obj)
        except (ValueError, OSError):
            return
        if p.startswith(uploads_root + os.sep):
            out.add(p)


def _session_rows(meta_conn):
    cols = _cols(meta_conn, "sessions")
    sel = ["id", "title", "created", "status", "retention", "sensitive"] + (["project"] if "project" in cols else [])
    out = {}
    for r in meta_conn.execute(f"SELECT {', '.join(sel)} FROM sessions"):
        d = dict(zip(sel, r))
        d.setdefault("project", "")
        d["project"] = d["project"] or ""
        d["sensitive"] = bool(d["sensitive"])
        out[d["id"]] = d
    return out


def upload_references(store):
    """{normalized upload file path: set(session ids)} from every place a conversation names its files: the briefs and
    each call's brief on disk, and the in-memory content of ephemeral conversations."""
    d = data_dir(store)
    root = _norm(str(d / "uploads"))
    refs = {}

    def add(sid, value):
        found = set()
        _upload_refs(value, root, found)
        for p in found:
            refs.setdefault(p, set()).add(sid)

    conn = sqlite3.connect(str(d / "content.sqlite"), timeout=15)
    try:
        for sid, body in conn.execute("SELECT session_id, body FROM briefs"):
            try:
                add(sid, json.loads(body or "null"))
            except ValueError:
                pass
        for sid, brief in conn.execute("SELECT session_id, brief FROM task_io WHERE brief LIKE '%uploads%'"):
            try:
                add(sid, json.loads(brief or "null"))
            except ValueError:
                pass
        for sid, body in conn.execute("SELECT session_id, body FROM event_body WHERE body LIKE '%uploads%'"):
            try:
                add(sid, json.loads(body or "null"))
            except ValueError:
                pass
    finally:
        conn.close()
    for sid, m in list(getattr(store, "mem", {}).items()):
        try:
            add(sid, {k: list((m.get(k) or {}).values()) for k in ("brief", "task", "event")})
        except Exception:
            pass
    return refs


def _upload_files(d):
    out = []
    up = d / "uploads"
    if up.is_dir():
        for root, _, files in os.walk(up):
            for f in files:
                out.append(Path(root) / f)
    return out


# ---------------------------------------------------------------- 1. create
def _stage_db(src, stage):
    """Consistent copy of a live database (sqlite online backup API, safe while the app writes)."""
    s = sqlite3.connect(str(src), timeout=30)
    t = sqlite3.connect(str(stage))
    try:
        s.backup(t)
    finally:
        s.close()
    return t


def _finish_db(t, stage, dst, keep_ids, sensitive_ids):
    """Remove every row of a sensitive conversation, and rows of conversations not in the meta snapshot (deleted ones,
    or started after the snapshot), then rebuild into dst with VACUUM INTO so freed pages holding removed content are
    not carried over. Returns (row counts per table of dst, sensitive rows removed, other rows removed)."""
    rm_sens = rm_other = 0
    try:
        t.execute("CREATE TEMP TABLE keep_ids(id TEXT PRIMARY KEY)")
        t.execute("CREATE TEMP TABLE sens_ids(id TEXT PRIMARY KEY)")
        t.executemany("INSERT INTO keep_ids VALUES(?)", [(i,) for i in keep_ids])
        t.executemany("INSERT INTO sens_ids VALUES(?)", [(i,) for i in sensitive_ids])
        for table in _tables(t):
            col = _sid_column(t, table)
            if col:
                rm_sens += t.execute(f'DELETE FROM "{table}" WHERE "{col}" IN (SELECT id FROM sens_ids)').rowcount
                rm_other += t.execute(f'DELETE FROM "{table}" WHERE "{col}" NOT IN (SELECT id FROM keep_ids)').rowcount
        t.commit()
        t.execute("VACUUM INTO ?", (str(dst),))
    finally:
        t.close()
        try:
            stage.unlink()
        except OSError:
            pass
    c = sqlite3.connect(str(dst))
    try:
        c.execute("PRAGMA journal_mode=DELETE")      # one self-contained file, no -wal beside it
        counts = _row_counts(c)
    finally:
        c.close()
    return counts, rm_sens, rm_other


def create_backup(store, dest_root=None, label="", include_native=False, keep=10):
    """Make a backup folder and return its manifest (plus 'path' and 'pruned')."""
    with _op_lock:
        return _create_backup(store, dest_root, label, include_native, keep)


def _create_backup(store, dest_root, label, include_native, keep):
    src = data_dir(store)
    root = Path(dest_root) if dest_root else default_root(store)
    if _inside(root, src):
        raise BackupError(400, "inside_data", "backups must be kept outside the app's data folder")
    root.mkdir(parents=True, exist_ok=True)
    label = re.sub(r"[^A-Za-z0-9_-]+", "-", str(label or "")).strip("-")[:40]
    base = time.strftime("%Y%m%d-%H%M%S") + ("-" + label if label else "")
    name, n = base, 2
    while (root / name).exists() or (root / (name + ".partial")).exists():
        name = f"{base}-{n}" if label else f"{base}-n{n}"
        n += 1
    work = root / (name + ".partial")
    work.mkdir()
    try:
        manifest = _write_backup(store, src, work, name, label, include_native)
        (work / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
        final = root / name
        os.replace(work, final)
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise
    pruned = prune_backups(root, keep)
    return {**manifest, "path": str(final), "pruned": pruned}


def _write_backup(store, src, work, name, label, include_native):
    files, tables, excluded = [], {}, list(EXCLUDED_ALWAYS)
    staging = Path(tempfile.mkdtemp(prefix="studio-backup-stage-"))
    other_rows = 0
    tm = tc = None
    try:
        # meta first, then content: the conversations kept are the meta snapshot's non-sensitive ones, so content of a
        # conversation started after the meta snapshot is dropped, never kept unchecked
        tm = _stage_db(src / "meta.sqlite", staging / "meta.stage")
        tc = _stage_db(src / "content.sqlite", staging / "content.stage")
        sessions = _session_rows(tm)
        live = sqlite3.connect(str(src / "meta.sqlite"), timeout=15)
        try:     # marked sensitive after the snapshot: still left out
            now_sensitive = {r[0] for r in live.execute("SELECT id FROM sessions WHERE sensitive=1")}
        finally:
            live.close()
        sensitive = {sid for sid, s in sessions.items() if s["sensitive"]} | (now_sensitive & set(sessions))
        keep_ids = set(sessions) - sensitive
        for db, t, stage in (("meta.sqlite", tm, staging / "meta.stage"), ("content.sqlite", tc, staging / "content.stage")):
            dst = work / db
            tables[db], _, rm_other = _finish_db(t, stage, dst, keep_ids, sensitive)
            files.append({"path": db, "bytes": dst.stat().st_size, "sha256": _sha256(dst)})
            other_rows += rm_other
    finally:
        for x in (tm, tc):
            if x is not None:
                x.close()          # no-op when already closed; an open staging copy could not be removed on Windows
        shutil.rmtree(staging, ignore_errors=True)

    dropped_keys, unreadable = [], []
    for jf in JSON_FILES:
        p = src / jf
        if not p.is_file():
            continue
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable.append(jf)
            continue
        drop = []
        clean = _scrub_settings(obj, drop)
        dropped_keys += [f"{jf}: {k}" for k in drop]
        out = work / jf
        out.write_text(json.dumps(clean, indent=1, ensure_ascii=False), encoding="utf-8")
        files.append({"path": jf, "bytes": out.stat().st_size, "sha256": _sha256(out)})
    for jf in unreadable:
        excluded.append({"what": jf, "why": "not readable as JSON, so it could not be checked for keys; not copied"})

    # uploads: leave out files a sensitive conversation names, and unnamed files from the days a sensitive
    # conversation whose content is no longer known (ephemeral, app restarted) was created
    refs = upload_references(store)
    # an upload a kept conversation also names is that conversation's file too, so it stays (counted, never named)
    sens_files = {p for p, sids in refs.items() if sids and sids <= sensitive}
    shared_kept = sum(1 for p, sids in refs.items() if sids & sensitive and not sids <= sensitive and Path(p).is_file())
    unknown_days = set()
    for sid in sensitive:
        s = sessions[sid]
        if s["retention"] == "ephemeral" and sid not in getattr(store, "mem", {}):
            t0 = s["created"] or 0
            unknown_days |= {time.strftime("%Y%m%d", time.localtime(t0)), time.strftime("%Y%m%d", time.localtime(t0 - 86400))}
    skipped_uploads = {"sensitive": 0, "unnamed_sensitive_day": 0}
    skipped_dirs = {"deliverables": set(), "native": set()}
    skipped_files = {"deliverables": 0, "native": 0}

    def want(rel_parts, path):
        top = rel_parts[0]
        if top in ("deliverables", "native") and len(rel_parts) > 1 and rel_parts[1] in sensitive:
            skipped_dirs[top].add(rel_parts[1])
            skipped_files[top] += 1
            return False
        if top == "uploads":
            key = _norm(str(path))
            if key in sens_files:
                skipped_uploads["sensitive"] += 1
                return False
            if key not in refs and len(rel_parts) > 1 and rel_parts[1] in unknown_days:
                skipped_uploads["unnamed_sensitive_day"] += 1
                return False
        return True

    unreadable_files = 0
    for top in FILE_DIRS + (("native",) if include_native else ()):
        d = src / top
        if not d.is_dir():
            continue
        for rootdir, _, names in os.walk(d):
            for fn in names:
                p = Path(rootdir) / fn
                rel = p.relative_to(src)
                if not want(rel.parts, p):
                    continue
                try:
                    size, sha = _copy_hash(p, work / rel)
                except OSError:
                    unreadable_files += 1
                    continue
                files.append({"path": rel.as_posix(), "bytes": size, "sha256": sha})

    if not include_native:
        excluded.append({"what": "native/<conversation> folders",
                         "why": "excluded by default: agents' working folders (may be large); include them with include_native"})
    if sensitive:
        excluded.append({"what": f"{len(sensitive)} sensitive conversation(s)",
                         "why": "every row in both databases and their deliverables" + (" and working folders" if include_native else "")
                                + " are left out of ordinary backups"})
    if skipped_dirs["deliverables"]:
        excluded.append({"what": f"{len(skipped_dirs['deliverables'])} deliverables folder(s), {skipped_files['deliverables']} file(s)",
                         "why": "belong to sensitive conversations"})
    if skipped_uploads["sensitive"]:
        excluded.append({"what": f"{skipped_uploads['sensitive']} uploaded file(s)", "why": "named only by sensitive conversations"})
    if skipped_uploads["unnamed_sensitive_day"]:
        excluded.append({"what": f"{skipped_uploads['unnamed_sensitive_day']} uploaded file(s)",
                         "why": "not named by any kept conversation and uploaded on the day of a sensitive conversation "
                                "whose attachments are no longer known, so they may belong to it"})
    if other_rows:
        excluded.append({"what": f"{other_rows} database row(s) of conversations that no longer exist",
                         "why": "left behind when a conversation was deleted, or written by one started during the backup"})
    if unreadable_files:
        excluded.append({"what": f"{unreadable_files} file(s)", "why": "could not be read (in use or removed while copying)"})
    if dropped_keys:
        excluded.append({"what": "settings keys: " + ", ".join(dropped_keys), "why": "named like a key, secret or password"})
    return {
        "app": APP, "format": FORMAT, "name": name, "label": label,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "created_ts": time.time(),
        "data_path": str(src), "include_native": bool(include_native),
        "sessions": len(sessions) - len(sensitive), "sensitive_sessions_excluded": len(sensitive),
        "sensitive_files_excluded": {      # counts only, never names
            "deliverables_folders": len(skipped_dirs["deliverables"]), "deliverables_files": skipped_files["deliverables"],
            "uploads": skipped_uploads["sensitive"], "uploads_unnamed_on_sensitive_days": skipped_uploads["unnamed_sensitive_day"],
            "uploads_kept_shared_with_kept_conversation": shared_kept,
            "native_folders": len(skipped_dirs["native"]), "native_files": skipped_files["native"]},
        "native_excluded": not include_native,
        "native_note": "native/<conversation> folders (agents' working folders) are excluded by default"
                       if not include_native else "native/ folders included, except those of sensitive conversations",
        "settings_keys_dropped": dropped_keys, "tables": tables, "files": files,
        "totals": {"files": len(files), "bytes": sum(f["bytes"] for f in files)},
        "excluded": excluded,
    }


def _read_manifest(path):
    try:
        m = json.loads((Path(path) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) and m.get("app") == APP else None


def list_backups(root):
    root = Path(root)
    out = []
    if not root.is_dir():
        return out
    for p in root.iterdir():
        if not p.is_dir() or not NAME_RE.match(p.name):
            continue
        m = _read_manifest(p)
        if not m:
            continue
        out.append({"name": p.name, "created_ts": m.get("created_ts") or 0, "path": str(p), "created": m.get("created"), "label": m.get("label", ""),
                    "sessions": m.get("sessions"), "sensitive_sessions_excluded": m.get("sensitive_sessions_excluded"),
                    "include_native": m.get("include_native"), "files": (m.get("totals") or {}).get("files"),
                    "bytes": (m.get("totals") or {}).get("bytes"), "excluded": m.get("excluded", [])})
    out.sort(key=lambda b: (b["created_ts"], b["name"]), reverse=True)      # newest first
    return out


def prune_backups(root, keep=10):
    """Delete the oldest backups beyond `keep`. Only folders this module made (name pattern + its manifest) count;
    nothing else in the folder is ever touched."""
    keep = max(1, int(keep))
    removed = []
    for b in list_backups(root)[keep:]:
        for attempt in range(5):     # Windows can hold a just-closed database file for a moment (seen under test load)
            shutil.rmtree(b["path"], ignore_errors=True)
            if not Path(b["path"]).exists():
                break
            time.sleep(0.2 * (attempt + 1))
        if not Path(b["path"]).exists():
            removed.append(b["name"])
    return removed


def resolve_backup(root, name):
    """The folder of backup `name` under root, refusing anything that is not a plain backup name."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise BackupError(400, "bad_name", "not a backup name")
    p = Path(root) / name
    if not _inside(p, root) or _norm(p.parent) != _norm(root) or not p.is_dir() or not _read_manifest(p):
        raise BackupError(404, "no_backup", "no such backup")
    return p


# ---------------------------------------------------------------- 3. full restore
INSTRUCTIONS = """The backup was restored into a separate folder:
  {target}
Nothing in the live data folder was changed. To switch Agent Studio to the restored data:
1. Close Agent Studio completely (quit it from the tray, not only the window), so no agent call is running.
2. Rename the live data folder, for example
     {live}  ->  {live_name}-before-restore-{stamp}
3. Rename the restored folder to the live folder's name:
     {target}  ->  {live}
   (or start the app with the STUDIO_DATA environment variable pointing at the restored folder).
4. Start Agent Studio and open a few conversations to check them.
5. Keep the renamed old folder until you are satisfied; delete it yourself afterwards.
Left out of the backup: {excluded}"""


def restore_full(path, target_dir, live_dir=None):
    """Write a complete data folder at target_dir from backup `path`. target_dir must not exist or be empty and is never
    the live data folder. Every file is checked against the manifest hash."""
    with _op_lock:
        return _restore_full(path, target_dir, live_dir)


def _restore_full(path, target_dir, live_dir=None):
    path, target = Path(path), Path(target_dir)
    m = _read_manifest(path)
    if not m:
        raise BackupError(404, "no_backup", "not a backup folder (manifest.json missing or unreadable)")
    lives = [Path(config.DATA)] + ([Path(live_dir)] if live_dir else [])
    for live in lives:
        if _inside(target, live) or _inside(live, target):
            raise BackupError(409, "live_target", "refused: the target is the live data folder (or contains or is inside it)")
    if _inside(target, path):
        raise BackupError(400, "inside_backup", "the target cannot be inside the backup itself")
    created = not target.exists()
    if not created and (not target.is_dir() or any(target.iterdir())):
        raise BackupError(409, "target_not_empty", "the target folder must not exist or must be empty")
    target.mkdir(parents=True, exist_ok=True)
    try:
        for f in m.get("files", []):
            rel = Path(*f["path"].split("/"))
            src, dst = (path / rel).resolve(), (target / rel)
            if not _inside(src, path) or not _inside(dst, target):
                raise BackupError(422, "bad_manifest", f"manifest names a path outside the backup: {f['path']}")
            if not src.is_file():
                raise BackupError(422, "damaged", f"missing from the backup: {f['path']}")
            size, sha = _copy_hash(src, dst)
            if sha != f["sha256"] or size != f["bytes"]:
                raise BackupError(422, "damaged", f"does not match the manifest (changed or damaged): {f['path']}")
        for sub in ("logs", "deliverables", "tmp", "uploads"):
            (target / sub).mkdir(exist_ok=True)
    except Exception:
        if created:
            shutil.rmtree(target, ignore_errors=True)
        else:
            for p in list(target.iterdir()):
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        raise
    live = Path(live_dir) if live_dir else Path(m.get("data_path") or config.DATA)
    text = INSTRUCTIONS.format(target=target, live=live, live_name=live.name, stamp=time.strftime("%Y%m%d"),
                               excluded="; ".join(e["what"] for e in m.get("excluded", [])) or "nothing")
    return {"target": str(target), "files": len(m.get("files", [])), "instructions": text}


# ---------------------------------------------------------------- 2. verify
def verify_backup(path):
    """Prove the backup restores: copy it into a fresh temp folder, check both databases (integrity, row counts),
    every file hash, then load conversations through a Store pointed at that folder. The live folder is not used."""
    from .store import Store
    path = Path(path)
    checks, problems = [], []
    m = _read_manifest(path)
    if not m:
        return {"ok": False, "checks": [], "problems": ["manifest.json missing or unreadable"]}
    tmp = Path(tempfile.mkdtemp(prefix="studio-verify-"))
    target = tmp / "data"
    st = None
    try:
        try:
            with _op_lock:
                _restore_full(path, target)
            checks.append(f"restored {len(m.get('files', []))} files into a temporary folder; every sha256 matches the manifest")
        except BackupError as e:
            problems.append(str(e))
            return {"ok": False, "name": m.get("name"), "checks": checks, "problems": problems}
        for db in DB_FILES:
            c = sqlite3.connect(str(target / db))
            try:
                ic = c.execute("PRAGMA integrity_check").fetchone()[0]
                counts = _row_counts(c)
            finally:
                c.close()
            if ic != "ok":
                problems.append(f"{db}: integrity_check reported {ic}")
            else:
                checks.append(f"{db}: integrity_check ok")
            want = (m.get("tables") or {}).get(db) or {}
            diff = {t: (want.get(t), counts.get(t)) for t in set(want) | set(counts) if want.get(t) != counts.get(t)}
            if diff:
                problems.append(f"{db}: row counts differ from the manifest: {diff}")
            else:
                checks.append(f"{db}: row counts match ({sum(counts.values())} rows in {len(counts)} tables)")
        listed = {f["path"] for f in m.get("files", [])} | {"manifest.json"}
        extra = [p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file() and p.relative_to(path).as_posix() not in listed]
        if extra:
            checks.append(f"{len(extra)} file(s) in the backup folder are not in the manifest (ignored)")
        st = Store(target)
        sessions = st.sessions(limit=100000)
        checks.append(f"opened the restored data with the app's own store: {len(sessions)} conversation(s)")
        if len(sessions) != m.get("sessions", len(sessions)):
            problems.append(f"the manifest lists {m.get('sessions')} conversations, the restored store shows {len(sessions)}")
        loaded = None
        for s in sessions:
            if s["retention"] == "ephemeral":
                continue
            evs = st.events(s["id"])
            if any(e.get("body") is not None for e in evs):
                loaded = (s["id"], len(evs), sum(1 for e in evs if e.get("body") is not None), st.brief(s["id"]) is not None)
                break
        if loaded:
            checks.append(f"loaded conversation {loaded[0]} end to end: {loaded[1]} events, {loaded[2]} with text, "
                          f"brief {'present' if loaded[3] else 'absent'}")
        elif sessions:
            problems.append("no conversation in the backup could be loaded with its message text")
        else:
            checks.append("the backup holds no conversations (nothing to load)")
    except Exception as e:      # a verification must report, never raise
        problems.append(f"{type(e).__name__}: {e}")
    finally:
        if st is not None:
            _close_store(st)
        shutil.rmtree(tmp, ignore_errors=True)
    return {"ok": not problems, "name": m.get("name"), "checks": checks, "problems": problems}


# ---------------------------------------------------------------- 4. restore one conversation
def restore_session(backup_path, sid, store):
    """Copy one conversation (every row in both databases, its deliverables and the uploads it names) from the backup
    into the live store. Refused (409) when that conversation already exists live. Never overwrites a live file."""
    if not isinstance(sid, str) or not SID_RE.match(sid):
        raise BackupError(400, "bad_id", "not a conversation id")
    backup_path = Path(backup_path)
    m = _read_manifest(backup_path)
    if not m:
        raise BackupError(404, "no_backup", "no such backup")
    with _op_lock:
        hashes = {f["path"]: f for f in m.get("files", [])}
        for db in DB_FILES:
            f = hashes.get(db)
            if not f or not (backup_path / db).is_file() or _sha256(backup_path / db) != f["sha256"]:
                raise BackupError(422, "damaged", f"{db} in this backup does not match its manifest")
        bm, bc = _ro(backup_path / "meta.sqlite"), _ro(backup_path / "content.sqlite")
        try:
            if not bm.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone():
                raise BackupError(404, "not_in_backup", "that conversation is not in this backup")
            live = data_dir(store)
            old = str(m.get("data_path") or "")
            counts, leftovers = {}, {}
            with store.lock:
                if store.session(sid):
                    raise BackupError(409, "exists", "that conversation already exists; delete it first to restore it from the backup")
                try:
                    for src_conn, dst_conn in ((bm, store.meta), (bc, store.content)):
                        live_tables = set(_tables(dst_conn))
                        for table in _tables(src_conn):
                            col = _sid_column(src_conn, table)
                            if not col or table not in live_tables:
                                continue
                            cols = [x for x in _cols(src_conn, table) if x in set(_cols(dst_conn, table))]
                            ql = ", ".join(f'"{x}"' for x in cols)
                            rows = src_conn.execute(f'SELECT {ql} FROM "{table}" WHERE "{col}"=?', (sid,)).fetchall()
                            if old and _norm(old) != _norm(live) and table in ("artifacts", "native_threads"):
                                rows = [_rebase_row(cols, r, old, live) for r in rows]
                            # rows of this id left behind live when the conversation was deleted (delete_session does not
                            # remove every table, e.g. native_threads): keep them and add only what is missing
                            dst_col = "id" if table == "sessions" else "session_id"
                            left = dst_conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE "{dst_col}"=?', (sid,)).fetchone()[0]
                            verb = "INSERT OR IGNORE" if left else "INSERT"
                            if rows:
                                before = dst_conn.total_changes
                                dst_conn.executemany(f'{verb} INTO "{table}"({ql}) VALUES({", ".join("?" * len(cols))})', rows)
                                counts[table] = dst_conn.total_changes - before
                            else:
                                counts[table] = 0
                            if left:
                                leftovers[table] = left
                    store.content.commit()
                    store.meta.commit()
                except sqlite3.IntegrityError as e:
                    store.content.rollback()
                    store.meta.rollback()
                    raise BackupError(409, "conflict", f"a row of this conversation already exists live ({e})")
                except Exception:
                    store.content.rollback()
                    store.meta.rollback()
                    raise
        finally:
            bm.close()
            bc.close()
        restored, kept = [], []
        prefixes = (f"deliverables/{sid}/",)
        named = {p for p, sids in upload_references(store).items() if sid in sids}
        for path, f in hashes.items():
            if path.startswith(prefixes):
                pass
            elif path.startswith("uploads/") and _norm(str(live / Path(*path.split("/")))) in named:
                pass
            else:
                continue
            dst = live / Path(*path.split("/"))
            if not _inside(dst, live):
                continue
            if dst.exists():
                kept.append(path)          # never overwrite a live file
                continue
            size, sha = _copy_hash(backup_path / Path(*path.split("/")), dst)
            if sha != f["sha256"]:
                dst.unlink(missing_ok=True)
                raise BackupError(422, "damaged", f"does not match the manifest: {path}")
            restored.append(path)
    return {"session": sid, "rows": counts, "rows_already_present": leftovers, "files_restored": restored,
            "files_already_present": kept}


def _rebase_row(cols, row, old, live):
    """Artifact paths and native folders recorded under the backup's data folder now point at the live one."""
    out = list(row)
    for i, c in enumerate(cols):
        if c in ("path", "folder") and isinstance(out[i], str) and out[i]:
            if os.path.normcase(out[i]).startswith(os.path.normcase(old.rstrip("\\/")) + os.sep) or \
                    os.path.normcase(out[i]).startswith(os.path.normcase(old.rstrip("\\/")) + "/"):
                out[i] = str(live) + out[i][len(old.rstrip("\\/")):]
    return tuple(out)


# ---------------------------------------------------------------- 5. storage
def storage_usage(store):
    """Disk use per project and per conversation, plus totals and what no existing conversation accounts for."""
    d = data_dir(store)
    conn = sqlite3.connect(str(d / "meta.sqlite"), timeout=15)
    try:
        sessions = _session_rows(conn)
    finally:
        conn.close()
    content = {}
    conn = sqlite3.connect(str(d / "content.sqlite"), timeout=15)
    try:
        for q in ("SELECT session_id, SUM(LENGTH(CAST(body AS BLOB))) FROM event_body GROUP BY session_id",
                  "SELECT session_id, SUM(LENGTH(CAST(body AS BLOB))) FROM briefs GROUP BY session_id",
                  "SELECT session_id, SUM(COALESCE(LENGTH(CAST(brief AS BLOB)),0) + COALESCE(LENGTH(CAST(result AS BLOB)),0)) FROM task_io GROUP BY session_id",
                  "SELECT session_id, SUM(LENGTH(CAST(body AS BLOB))) FROM proposal_body GROUP BY session_id"):
            for sid, n in conn.execute(q):
                content[sid] = content.get(sid, 0) + int(n or 0)
    finally:
        conn.close()
    for sid, mm in list(getattr(store, "mem", {}).items()):     # ephemeral conversations: content held in memory
        try:
            content[sid] = content.get(sid, 0) + len(json.dumps(mm, ensure_ascii=False, default=str).encode("utf-8"))
        except Exception:
            pass

    refs = upload_references(store)
    upload_sizes = {}
    for p in _upload_files(d):
        try:
            upload_sizes[_norm(str(p))] = p.stat().st_size
        except OSError:
            pass
    per = {}
    for sid, s in sessions.items():
        ups = [p for p, sids in refs.items() if sid in sids and p in upload_sizes]
        row = {"id": sid, "title": s["title"], "project": s["project"], "status": s["status"], "sensitive": s["sensitive"],
               "deliverables_bytes": _dir_bytes(d / "deliverables" / sid), "native_bytes": _dir_bytes(d / "native" / sid),
               "uploads_bytes": sum(upload_sizes[p] for p in ups), "uploads_files": len(ups),
               "uploads_shared": sum(1 for p in ups if len(refs[p]) > 1), "content_bytes": content.get(sid, 0)}
        row["files_bytes"] = row["deliverables_bytes"] + row["native_bytes"] + row["uploads_bytes"]
        per[sid] = row
    projects = {}
    for r in per.values():
        p = projects.setdefault(r["project"], {"project": r["project"], "sessions": 0, "deliverables_bytes": 0,
                                                "native_bytes": 0, "uploads_bytes": 0, "content_bytes": 0, "files_bytes": 0})
        p["sessions"] += 1
        for k in ("deliverables_bytes", "native_bytes", "uploads_bytes", "content_bytes", "files_bytes"):
            p[k] += r[k]

    def orphan_dirs(top):
        base = d / top
        return sum(_dir_bytes(x) for x in base.iterdir() if x.is_dir() and x.name not in sessions) if base.is_dir() else 0

    attributed_uploads = {p for p, sids in refs.items() if sids & set(sessions)}
    unattributed = {
        "deliverables_of_deleted_conversations": orphan_dirs("deliverables"),
        "native_of_deleted_conversations": orphan_dirs("native"),
        "uploads_not_named_by_any_conversation": sum(n for p, n in upload_sizes.items() if p not in attributed_uploads),
        "tmp": _dir_bytes(d / "tmp"), "logs": _dir_bytes(d / "logs"), "voices": _dir_bytes(d / "voices"),
    }
    db_bytes = sum((d / (db + ext)).stat().st_size for db in DB_FILES for ext in ("", "-wal", "-shm") if (d / (db + ext)).exists())
    files_attributed = (sum(r["deliverables_bytes"] + r["native_bytes"] for r in per.values())
                        + sum(n for p, n in upload_sizes.items() if p in attributed_uploads))
    return {
        "data_path": str(d),
        "projects": sorted(projects.values(), key=lambda x: -(x["files_bytes"] + x["content_bytes"])),
        "sessions": sorted(per.values(), key=lambda x: -(x["files_bytes"] + x["content_bytes"])),
        "totals": {"data_folder_bytes": _dir_bytes(d), "databases_bytes": db_bytes,
                   "content_bytes": sum(content.get(s, 0) for s in sessions),
                   "files_attributed_bytes": files_attributed, "unattributed_bytes": sum(unattributed.values())},
        "unattributed": unattributed,
        "notes": ["content bytes are the stored text of messages, briefs and results, approximate, and live inside the "
                  "databases", "an upload named by two conversations counts in both, once in the totals"],
    }


# ---------------------------------------------------------------- 6. delete one conversation's files
def delete_session_files(store, sid, deliverables=True, uploads=False, mgr=None):
    """Delete only this conversation's files (its deliverables folder, and uploads no other conversation names). The
    conversation itself stays. Refused while it is running."""
    if not isinstance(sid, str) or not SID_RE.match(sid):
        raise BackupError(400, "bad_id", "not a conversation id")
    d = data_dir(store)
    s = store.session(sid)
    deliv = d / "deliverables" / sid
    if not s and not deliv.exists():
        raise BackupError(404, "no_session", "unknown conversation")
    r = (getattr(mgr, "runners", None) or {}).get(sid) if mgr is not None else None
    if (s and s.get("status") == "running") or (r is not None and (getattr(r, "busy", False) or getattr(r, "active", False))):
        raise BackupError(409, "running", "the conversation is running; stop it before deleting its files")
    out = {"session": sid, "deleted": {"deliverables": None, "uploads": []}, "kept": {"shared_uploads": []}, "remains": []}
    if deliverables and deliv.is_dir() and _inside(deliv, d / "deliverables"):
        n, b = 0, 0
        for root, _, files in os.walk(deliv):
            for f in files:
                n += 1
                try:
                    b += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        shutil.rmtree(deliv)
        out["deleted"]["deliverables"] = {"folder": f"deliverables/{sid}", "files": n, "bytes": b}
    if uploads:
        up_root = d / "uploads"
        for p, sids in upload_references(store).items():
            if sid not in sids:
                continue
            path = Path(p)
            if not path.is_file() or not _inside(path, up_root):
                continue
            rel = os.path.relpath(p, _norm(str(d))).replace("\\", "/")
            if len(sids) > 1:
                out["kept"]["shared_uploads"].append({"file": rel, "also_named_by": sorted(sids - {sid})})
                continue
            size = path.stat().st_size
            path.unlink()
            out["deleted"]["uploads"].append({"file": rel, "bytes": size})
            parent = path.parent
            if _inside(parent, up_root) and _norm(parent) != _norm(up_root) and not any(parent.iterdir()):
                parent.rmdir()        # the upload's own one-file folder
    if s:
        out["remains"].append("the conversation itself (messages, briefs and history) stays; delete the conversation to remove it")
        if deliverables and store.artifacts(sid):
            out["remains"].append("its file list still names the deleted files; opening them reports them missing")
    nd = d / "native" / sid
    if nd.is_dir():
        out["remains"].append(f"agents' working folder native/{sid} ({_dir_bytes(nd)} bytes) is kept")
    try:
        from . import native
        where = native.WHERE
    except Exception:
        where = {}
    for n in (store.natives(sid) if s else []):
        out["remains"].append(f"{config.AGENT_LABEL.get(n['agent'], n['agent'])} keeps its own history of this conversation "
                              f"(id {n['native_id']}); the app cannot delete it. " + where.get(n["agent"], ""))
    return out
