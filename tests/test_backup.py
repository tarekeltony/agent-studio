import sys
"""Backups, restoration and storage controls (09-Nov-2026). Temp folders only; never the real data folder.
Run: cd tests && python -m pytest -q test_backup.py"""
import hashlib
import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_studio import DATA, H, c, create, server, wait  # noqa: F401  (same app, same temp data, same token)

from studio import backup, backup_api, config  # noqa: E402
sys.stdout.reconfigure(encoding='utf-8')

S = server.store
assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"


def upload(name, data):
    r = c.post("/api/uploads", files={"file": (name, data)}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def sids_rows(db, sid):
    """Rows naming this conversation in any table of a database file."""
    conn = sqlite3.connect(str(db))
    try:
        n = 0
        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
            col = "id" if t == "sessions" else ("session_id" if "session_id" in cols else None)
            if col:
                n += conn.execute(f'SELECT COUNT(*) FROM "{t}" WHERE "{col}"=?', (sid,)).fetchone()[0]
        return n
    finally:
        conn.close()


@pytest.fixture(scope="module")
def world():
    root = Path(tempfile.mkdtemp(prefix="studio-backups-test-"))
    up_a = upload("units.csv", b"Unit,Capacity\nU01,1000\n")
    up_s = upload("roster.csv", b"Name,Salary\nSENSITIVE-UPLOAD-MARKER,1\n")
    a = create(mode="direct", coordinator="claude", request="[fixture:artifact] produce a file", attachments=[up_a])
    b = create(mode="direct", coordinator="codex", request="Rewrite this sentence more formally: thanks.")
    s = create(mode="direct", coordinator="claude", sensitive=True, request="Summarise the roster SENSITIVE-MARKER",
               attachments=[up_s])
    r = c.post("/api/sessions", json={"request": "Check PERSISTED-SENSITIVE-MARKER", "mode": "direct", "coordinator": "claude",
                                      "sensitive": True, "retention": "persist", "persistence_approved": True,
                                      "settings": {"confirm_calls": 99}}, headers=H)
    p = r.json()["id"]
    for x in (a, b, s, p):
        wait(x)
    # an upload named by a sensitive AND a kept conversation is the kept one's file too: it stays
    up_shared = upload("shared.csv", b"x,y\n1,2\n")
    S.put_brief(b, 2, {**{k: v for k, v in S.brief(b).items() if k != "version"}, "attachments": [up_shared]})
    S.mem[s]["brief"][2] = {**S.mem[s]["brief"][1], "attachments": [up_shared]}
    # a table added by another module later (like reviews): copied and scrubbed by its session_id column, no code change
    S.meta.execute("CREATE TABLE IF NOT EXISTS zz_backup_probe(id TEXT PRIMARY KEY, session_id TEXT, note TEXT)")
    S.meta.executemany("INSERT INTO zz_backup_probe VALUES(?,?,?)", [("pa", a, "kept"), ("ps", p, "SENSITIVE-PROBE-MARKER")])
    S.meta.commit()
    (DATA / "deliverables" / p).mkdir(parents=True, exist_ok=True)
    (DATA / "deliverables" / p / "secret.md").write_text("PERSISTED-SENSITIVE-MARKER file", encoding="utf-8")
    c.patch(f"/api/sessions/{a}", json={"project": "Alpha"}, headers=H)
    c.patch(f"/api/sessions/{b}", json={"project": "Beta"}, headers=H)
    assert S.session(p)["retention"] == "persist" and S.session(p)["sensitive"]
    assert S.content.execute("SELECT COUNT(*) FROM event_body WHERE session_id=?", (p,)).fetchone()[0] > 0
    m = backup.create_backup(S, root, label="t")
    yield {"root": root, "a": a, "b": b, "s": s, "p": p, "up_a": up_a, "up_s": up_s, "m": m, "path": Path(m["path"])}
    shutil.rmtree(root, ignore_errors=True)


def test_backup_has_manifest_and_hashes(world):
    m, path = world["m"], world["path"]
    assert path.parent == world["root"] and path.name.startswith(m["name"][:15]) and path.name.endswith("-t")
    assert not backup._inside(path, config.DATA)
    disk = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    assert disk["name"] == m["name"] and disk["data_path"] == str(config.DATA)
    names = {f["path"] for f in disk["files"]}
    assert {"meta.sqlite", "content.sqlite", "settings.json"} <= names
    assert any(n.startswith(f"deliverables/{world['a']}/") for n in names)
    for f in disk["files"]:
        p = path / f["path"]
        assert p.stat().st_size == f["bytes"] and hashlib.sha256(p.read_bytes()).hexdigest() == f["sha256"], f["path"]
    assert disk["tables"]["meta.sqlite"]["sessions"] == disk["sessions"] > 0
    assert disk["sensitive_sessions_excluded"] >= 2
    whats = " ".join(e["what"] for e in disk["excluded"])
    assert "tmp/" in whats and "logs/" in whats and "native/" in whats
    assert not any(n.startswith(("tmp/", "logs/", "native/")) for n in names)


def test_sensitive_rows_and_files_never_in_backup(world):
    path = world["path"]
    for sid in (world["s"], world["p"]):
        assert sids_rows(path / "meta.sqlite", sid) == 0
        assert sids_rows(path / "content.sqlite", sid) == 0
        assert not (path / "deliverables" / sid).exists()
    assert sids_rows(path / "meta.sqlite", world["a"]) > 0 and sids_rows(path / "content.sqlite", world["a"]) > 0
    for db in ("meta.sqlite", "content.sqlite"):       # rebuilt file: no freed page still holds the text
        raw = (path / db).read_bytes()
        assert b"PERSISTED-SENSITIVE-MARKER" not in raw and b"SENSITIVE-MARKER" not in raw
        assert not (path / (db + "-wal")).exists()
    names = {f["path"] for f in world["m"]["files"]}
    assert any(n.endswith("/units.csv") for n in names)
    assert not any(n.endswith("/roster.csv") for n in names), "an upload of a sensitive conversation was copied"
    assert any(n.endswith("/shared.csv") for n in names), "an upload a kept conversation names was left out"
    ex = world["m"]["sensitive_files_excluded"]
    assert ex["deliverables_folders"] >= 1 and ex["deliverables_files"] >= 1 and ex["uploads"] == 1
    assert ex["uploads_kept_shared_with_kept_conversation"] == 1
    assert world["m"]["native_excluded"] is True and "excluded by default" in world["m"]["native_note"]
    raw = (path / "manifest.json").read_text(encoding="utf-8")       # counts only: no sensitive id, title or file name
    assert world["s"] not in raw and world["p"] not in raw and "roster" not in raw and "secret.md" not in raw
    for f in path.rglob("*"):
        if f.is_file() and f.suffix != ".sqlite":
            assert b"SENSITIVE" not in f.read_bytes(), f


def test_new_tables_and_columns_are_copied_generically(world):
    bm = sqlite3.connect(str(world["path"] / "meta.sqlite"))
    try:
        assert bm.execute("SELECT id, note FROM zz_backup_probe").fetchall() == [("pa", "kept")]
        for t in ("sessions", "tasks"):
            live = [r[1] for r in S.meta.execute(f"PRAGMA table_info({t})")]
            assert [r[1] for r in bm.execute(f"PRAGMA table_info({t})")] == live, t
    finally:
        bm.close()


def test_unnamed_upload_on_a_sensitive_day_is_left_out(world):
    mem = S.mem.pop(world["s"])        # as after a restart: the sensitive conversation's attachments are unknown
    root = Path(tempfile.mkdtemp(prefix="studio-backups-test-"))
    try:
        m = backup.create_backup(S, root)
        names = {f["path"] for f in m["files"]}
        assert not any(n.endswith("/roster.csv") for n in names)
        assert any(n.endswith("/units.csv") for n in names)
        assert any("sensitive conversation whose attachments" in e["why"] for e in m["excluded"])
    finally:
        S.mem[world["s"]] = mem
        shutil.rmtree(root, ignore_errors=True)


def test_settings_secrets_are_dropped():
    f = config.DATA / "settings.json"
    orig = f.read_text(encoding="utf-8")
    root = Path(tempfile.mkdtemp(prefix="studio-backups-test-"))
    try:
        f.write_text(json.dumps({**json.loads(orig), "gemini_api_key": "SECRET-VALUE", "nested": {"Password": "x", "ok": 1}}),
                     encoding="utf-8")
        m = backup.create_backup(S, root)
        out = (Path(m["path"]) / "settings.json").read_text(encoding="utf-8")
        assert "SECRET-VALUE" not in out and "Password" not in out and json.loads(out)["nested"] == {"ok": 1}
        assert set(m["settings_keys_dropped"]) == {"settings.json: gemini_api_key", "settings.json: nested.Password"}
        assert "SECRET-VALUE" not in json.dumps(m)
    finally:
        f.write_text(orig, encoding="utf-8")
        shutil.rmtree(root, ignore_errors=True)


def test_verify_passes(world):
    r = backup.verify_backup(world["path"])
    assert r["ok"], r
    txt = " ".join(r["checks"])
    assert "integrity_check ok" in txt and "loaded conversation" in txt and "row counts match" in txt


def test_verify_detects_a_damaged_file(world):
    tmp = Path(tempfile.mkdtemp(prefix="studio-backups-test-"))
    try:
        copy = tmp / world["path"].name
        shutil.copytree(world["path"], copy)
        victim = next(f["path"] for f in world["m"]["files"] if f["path"].startswith("deliverables/"))
        p = copy / victim
        p.write_bytes(p.read_bytes() + b"x")
        r = backup.verify_backup(copy)
        assert not r["ok"] and any(victim in x for x in r["problems"]), r
        db = copy / "content.sqlite"                      # a damaged database is caught too
        shutil.copy2(world["path"] / victim, p)
        raw = bytearray(db.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        db.write_bytes(bytes(raw))
        assert not backup.verify_backup(copy)["ok"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_restore_session_brings_back_a_deleted_conversation(world):
    sid = world["a"]
    before = c.get(f"/api/sessions/{sid}/events", headers=H).json()
    arts = c.get(f"/api/sessions/{sid}", headers=H).json()["artifacts"]
    assert before and arts
    assert c.delete(f"/api/sessions/{sid}?keep_deliverables=0", headers=H).status_code == 200
    assert S.session(sid) is None and not (config.DATA / "deliverables" / sid).exists()
    r = backup.restore_session(world["path"], sid, S)
    assert r["rows"]["sessions"] == 1 and r["files_restored"]
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert s["project"] == "Alpha"
    after = c.get(f"/api/sessions/{sid}/events", headers=H).json()
    assert [(e["id"], e["seq"], e["body"]) for e in after] == [(e["id"], e["seq"], e["body"]) for e in before]
    for a in arts:
        d = c.get(f"/api/artifacts/{a['id']}/download", headers=H)
        assert d.status_code == 200 and hashlib.sha256(d.content).hexdigest() == a["sha256"]


def test_restore_session_refuses_an_existing_id(world):
    with pytest.raises(backup.BackupError) as e:
        backup.restore_session(world["path"], world["b"], S)
    assert e.value.http == 409
    with pytest.raises(backup.BackupError) as e:
        backup.restore_session(world["path"], world["s"], S)      # sensitive: never in the backup
    assert e.value.http in (404, 409)
    with pytest.raises(backup.BackupError) as e:
        backup.restore_session(world["path"], "..\\..\\x", S)
    assert e.value.http == 400


def test_restore_full_refuses_live_and_writes_a_new_folder(world):
    for bad in (config.DATA, config.DATA / "deliverables"):
        with pytest.raises(backup.BackupError) as e:
            backup.restore_full(world["path"], bad)
        assert e.value.http == 409
    tmp = Path(tempfile.mkdtemp(prefix="studio-restore-test-"))
    try:
        (tmp / "busy").mkdir()
        (tmp / "busy" / "x.txt").write_text("x")
        with pytest.raises(backup.BackupError) as e:
            backup.restore_full(world["path"], tmp / "busy")
        assert e.value.http == 409 and (tmp / "busy" / "x.txt").exists()
        r = backup.restore_full(world["path"], tmp / "new")
        assert (tmp / "new" / "meta.sqlite").is_file() and (tmp / "new" / "logs").is_dir()
        assert "Close Agent Studio" in r["instructions"] and str(tmp / "new") in r["instructions"]
        assert chr(0x2014) not in r["instructions"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_storage_usage_by_project(world):
    u = backup.storage_usage(S)
    proj = {p["project"]: p for p in u["projects"]}
    a = next(x for x in u["sessions"] if x["id"] == world["a"])
    assert a["project"] == "Alpha" and a["deliverables_bytes"] == backup._dir_bytes(config.DATA / "deliverables" / world["a"]) > 0
    assert a["uploads_files"] == 1 and a["uploads_bytes"] == world["up_a"]["bytes"] and a["content_bytes"] > 0
    assert proj["Alpha"]["deliverables_bytes"] == sum(x["deliverables_bytes"] for x in u["sessions"] if x["project"] == "Alpha")
    assert proj["Beta"]["sessions"] == 1 and "" in proj
    assert u["totals"]["data_folder_bytes"] > 0 and "uploads_not_named_by_any_conversation" in u["unattributed"]


def test_delete_session_files_keeps_the_conversation():
    up = upload("solo.csv", b"a,b\n1,2\n")
    sid = create(mode="direct", coordinator="claude", request="[fixture:artifact] produce a file", attachments=[up])
    wait(sid)
    n_events = len(S.events(sid))
    S.update_session(sid, status="running")
    with pytest.raises(backup.BackupError) as e:
        backup.delete_session_files(S, sid, uploads=True)
    assert e.value.http == 409 and (config.DATA / "deliverables" / sid).exists()
    S.update_session(sid, status="completed_unverified")
    r = backup.delete_session_files(S, sid, deliverables=True, uploads=True)
    assert r["deleted"]["deliverables"]["files"] > 0 and not (config.DATA / "deliverables" / sid).exists()
    assert [x["file"].endswith("solo.csv") for x in r["deleted"]["uploads"]] == [True] and not Path(up["path"]).exists()
    assert S.session(sid) and len(S.events(sid)) == n_events
    assert any("conversation itself" in x for x in r["remains"])


def test_api_routes(world):
    app = FastAPI()
    app.include_router(backup_api.make_router(S, server.mgr, backups_root=world["root"]))
    t = TestClient(app)
    lst = t.get("/api/backups").json()
    assert world["path"].name in [b["name"] for b in lst["backups"]]
    assert t.post(f"/api/backups/{world['path'].name}/verify").json()["ok"]
    for bad in ("..", "x..y", "20261109-000000-..", "nope"):
        assert t.post(f"/api/backups/{bad}/verify").status_code in (400, 404)
    assert t.post("/api/backups/%2E%2E%5Cetc/verify").status_code in (400, 404)
    r = t.post("/api/backups", json={"label": "via api"})
    assert r.status_code == 200 and r.json()["name"].endswith("via-api")
    assert t.post(f"/api/backups/{world['path'].name}/restore-session/{world['b']}").status_code == 409
    assert t.get("/api/storage").status_code == 200
    r = t.post(f"/api/sessions/{world['b']}/delete-files", json={"deliverables": True, "uploads": False})
    assert r.status_code == 200 and S.session(world["b"])
    assert t.post("/api/sessions/unknown-id/delete-files", json={}).status_code == 404


def test_prune_keeps_newest_and_touches_nothing_else():
    root = Path(tempfile.mkdtemp(prefix="studio-backups-test-"))
    try:
        (root / "my-notes").mkdir()
        (root / "20200101-000000").mkdir()             # backup-like name but not ours (no manifest): never deleted
        made = [backup.create_backup(S, root, label=f"k{i}", keep=2)["name"] for i in range(3)]
        left = sorted(p.name for p in root.iterdir())
        assert "my-notes" in left and "20200101-000000" in left
        assert [b["name"] for b in backup.list_backups(root)] == sorted(made[1:], reverse=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)
