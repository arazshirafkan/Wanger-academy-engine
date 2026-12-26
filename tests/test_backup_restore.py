"""Backups must bring a project and its media back on a clean installation."""

import json
import os
import shutil
import sqlite3
import time
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from test_web_studio_flow import (
    ORIGIN,
    PASSWORD,
    PNG,
    bootstrap,
    call,
    new_project,
)

from wanger_academy_engine import backup
from wanger_academy_engine.backup import (
    BackupError,
    create_backup,
    finish_restore,
    managed_tail,
    prepare_restore,
    relocate_media,
    verify_backup,
)
from wanger_academy_engine.cli import main
from wanger_academy_engine.infrastructure import close_logs
from wanger_academy_engine.secret_vault import SecretVault
from wanger_academy_engine.web import create_app

SECRET = "correct backup phrase"


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("WANGER_SECRETS_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("WANGER_DEFAULT_PLAN", "studio")


@pytest.fixture
def studio(tmp_path, keys):
    """An installation with an image, a document, a timeline, and a saved key."""
    database = tmp_path / "old place" / "w.db"
    with TestClient(create_app(database), headers=ORIGIN) as client:
        bootstrap(client)
        project = new_project(client, "پل‌ها")
        base = f"/api/projects/{project}"
        image = client.post(
            base + "/media",
            params={"filename": "پل.png", "own_work": True},
            content=PNG,
        ).json()["id"]
        document = client.post(
            base + "/documents/files",
            params={"filename": "notes.txt"},
            content="بار پل".encode(),
            headers={"content-type": "text/plain"},
        ).json()["id"]
        timeline = call(client, "POST", base + "/timelines", {"title": "T"})["id"]
        client.app.state.vault.set("key:gemini", "saved-provider-key")
    close_logs(database.with_name("w.db.logs"))  # The program has ended.
    ids = dict(project=project, image=image, document=document, timeline=timeline)
    return database, ids


def check_studio(database, ids):
    """Sign in with the old password and use everything that was stored."""
    with TestClient(create_app(database), headers=ORIGIN) as client:
        account = {"email": "owner@example.com", "password": PASSWORD}
        call(client, "POST", "/api/auth/login", account)
        base = f"/api/projects/{ids['project']}"
        assert call(client, "GET", base)["title"] == "پل‌ها"
        media = client.get(f"{base}/media/{ids['image']}/content")
        assert media.status_code == 200 and media.content == PNG
        document = client.get(f"/api/documents/files/{ids['document']}/preview")
        assert document.content.decode() == "بار پل"
        assert call(client, "GET", f"{base}/timelines/{ids['timeline']}")["version"]
        # New work must be possible too, not only reading.
        added = client.post(base + "/media", params={"filename": "b.png"}, content=PNG)
        assert added.status_code == 201
    close_logs(database.with_name(database.name + ".logs"))


@pytest.mark.parametrize("passphrase", [None, SECRET], ids=["plain", "encrypted"])
def test_restore_into_a_clean_installation(studio, tmp_path, passphrase):
    database, ids = studio
    file = tmp_path / "copy.bak"
    made = create_backup(database, file, passphrase=passphrase)
    assert made["media_files"] == 2 and made["missing_media"] == []
    assert made["encrypted"] is bool(passphrase)
    assert verify_backup(file, passphrase=passphrase)["databases"] == made["databases"]
    if passphrase:
        assert not zipfile.is_zipfile(file)
        for wrong in (None, "another long phrase"):
            with pytest.raises(BackupError):
                verify_backup(file, passphrase=wrong)
    # The old installation is gone entirely, as after a disk failure.
    shutil.rmtree(database.parent)
    target = tmp_path / "جای تازه" / "w.db"
    prepare_restore(file, target, passphrase=passphrase)
    assert not target.exists()
    assert finish_restore(target)["saved_keys_usable"]
    assert finish_restore(target) is None
    assert not list(target.parent.glob("*.restoring"))
    check_studio(target, ids)


def test_plain_backup_never_contains_the_master_key_or_secrets(studio, tmp_path):
    database, _ids = studio
    file = tmp_path / "b.zip"
    create_backup(database, file, master_key=os.environ["WANGER_SECRETS_KEY"])
    with zipfile.ZipFile(file) as archive:
        content = b"".join(archive.read(name) for name in archive.namelist())
    assert b"saved-provider-key" not in content
    assert os.environ["WANGER_SECRETS_KEY"].encode() not in content


def test_encrypted_backup_carries_the_keyring_key(studio, tmp_path, monkeypatch):
    keyring = pytest.importorskip("keyring")
    database, _ids = studio
    master = os.environ["WANGER_SECRETS_KEY"]
    file = tmp_path / "b.wbk"
    create_backup(database, file, passphrase=SECRET, master_key=master)
    monkeypatch.delenv("WANGER_SECRETS_KEY")
    ring = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, a: ring.get((s, a)))
    monkeypatch.setattr(
        keyring, "set_password", lambda s, a, v: ring.update({(s, a): v})
    )
    target = tmp_path / "new" / "w.db"
    prepare_restore(file, target, passphrase=SECRET)
    assert finish_restore(target)["saved_keys_usable"]
    vault = SecretVault(target.with_name("w.db.secrets.sqlite3"))
    assert vault.get("key:gemini") == "saved-provider-key"
    # Without its key the vault is set aside, so new keys can be saved.
    plain = tmp_path / "plain.zip"
    monkeypatch.setenv("WANGER_SECRETS_KEY", master)
    create_backup(database, plain)
    monkeypatch.delenv("WANGER_SECRETS_KEY")
    other = tmp_path / "other" / "w.db"
    prepare_restore(plain, other)
    result = finish_restore(other)
    assert not result["saved_keys_usable"]
    assert (Path(result["previous_data"]) / "unreadable-secrets.sqlite3").is_file()
    fresh = SecretVault(other.with_name("w.db.secrets.sqlite3"))
    fresh.set("key:gemini", "new")
    assert fresh.get("key:gemini") == "new"


def test_restore_replaces_live_data_but_keeps_it(studio, tmp_path):
    database, ids = studio
    file = tmp_path / "b.zip"
    create_backup(database, file)
    with TestClient(create_app(database), headers=ORIGIN) as client:
        account = {"email": "owner@example.com", "password": PASSWORD}
        call(client, "POST", "/api/auth/login", account)
        later = new_project(client, "Later")
        client.post(
            f"/api/projects/{later}/media", params={"filename": "c.png"}, content=PNG
        )
    close_logs(database.with_name("w.db.logs"))
    prepare_restore(file, database)
    with pytest.raises(BackupError, match="waiting"):
        prepare_restore(file, database)
    previous = Path(finish_restore(database)["previous_data"])
    root = database.with_name("w.db.files")
    assert not (root / "projects" / later).exists()
    assert (previous / "files" / "projects" / later).is_dir()
    with closing(sqlite3.connect(previous / "w.db")) as db:
        assert db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 2
    with closing(sqlite3.connect(database.with_name("w.db.identity.sqlite3"))) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    check_studio(database, ids)


@pytest.mark.parametrize("stop_at", range(1, 14))
def test_interrupted_swap_is_completed_at_the_next_start(
    studio, tmp_path, monkeypatch, stop_at
):
    database, ids = studio
    file = tmp_path / "b.zip"
    create_backup(database, file)
    prepare_restore(file, database)
    steps = [0]

    class PowerLoss(BaseException):
        pass

    def failing(original):
        def step(*args, **kwargs):
            steps[0] += 1
            if steps[0] == stop_at:
                raise PowerLoss
            return original(*args, **kwargs)

        return step

    with monkeypatch.context() as patch:
        patch.setattr(backup.os, "replace", failing(os.replace))
        patch.setattr(backup.shutil, "move", failing(shutil.move))
        with pytest.raises(PowerLoss):
            finish_restore(database)
    assert finish_restore(database)["saved_keys_usable"]
    check_studio(database, ids)


def test_interrupted_unpacking_leaves_live_data_alone(studio, tmp_path):
    database, ids = studio
    staging = database.with_name("w.db.restoring")
    (staging / "new").mkdir(parents=True)
    assert finish_restore(database) is None
    assert not staging.exists()
    check_studio(database, ids)


def _rewrite(source, target, change):
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
        files = {name: old.read(name) for name in old.namelist()}
        change(files)
        for name, content in files.items():
            new.writestr(name, content)


def _edit_manifest(**changes):
    def change(files):
        manifest = json.loads(files["manifest.json"])
        files["manifest.json"] = json.dumps(manifest | changes).encode()

    return change


def _damage_media(files):
    name = next(n for n in files if n.startswith("files/"))
    files[name] = files[name][:-1] + b"?"


def _escape(files):
    manifest = json.loads(files["manifest.json"])
    manifest["entries"][-1]["path"] = "files/../../evil"
    files["manifest.json"] = json.dumps(manifest).encode()


@pytest.mark.parametrize(
    "change",
    [
        _damage_media,
        _escape,
        _edit_manifest(schema_version=999),
        _edit_manifest(format="other"),
        lambda files: files.update({"files/extra": b"x"}),
        lambda files: files.pop("databases/database.sqlite3"),
        lambda files: files.pop("manifest.json"),
    ],
)
def test_damaged_or_hostile_backups_change_nothing(studio, tmp_path, change):
    database, ids = studio
    file, bad = tmp_path / "b.zip", tmp_path / "bad.zip"
    create_backup(database, file)
    _rewrite(file, bad, change)
    for action in (verify_backup, lambda f: prepare_restore(f, database)):
        with pytest.raises(BackupError):
            action(bad)
    assert not database.with_name("w.db.restoring").exists()
    check_studio(database, ids)


def test_truncated_encrypted_backup_is_detected(studio, tmp_path, monkeypatch):
    database, _ids = studio
    monkeypatch.setattr(backup, "_CHUNK", 4096)
    file = tmp_path / "b.wbk"
    create_backup(database, file, passphrase=SECRET)
    content = file.read_bytes()
    file.write_bytes(content[: 33 + 3 * (4096 + 16)])
    with pytest.raises(BackupError):
        verify_backup(file, passphrase=SECRET)


def test_missing_media_is_reported(studio, tmp_path):
    database, ids = studio
    folder = database.with_name("w.db.files") / "projects" / ids["project"] / "media"
    next(folder.iterdir()).unlink()
    made = create_backup(database, tmp_path / "b.zip")
    assert len(made["missing_media"]) == 1


def test_moved_installation_finds_its_media(studio, tmp_path):
    database, ids = studio
    moved = tmp_path / "moved folder"
    os.rename(database.parent, moved)
    check_studio(moved / "w.db", ids)


def test_managed_tail_understands_other_systems():
    project = "projects/00000000-0000-4000-8000-000000000000/media/a.png"
    assert managed_tail(
        "C:\\Users\\سارا\\w.db.files\\" + project.replace("/", "\\")
    ) == (project)
    assert managed_tail("/home/x/w.db.files/" + project) == project
    assert managed_tail(project) == project
    assert managed_tail("/home/x/pictures/a.png") is None
    assert relocate_media(Path("missing.db"), Path(".")) == 0


def test_schedule_retention_and_web_restore(studio, tmp_path):
    database, ids = studio
    with TestClient(create_app(database), headers=ORIGIN) as client:
        account = {"email": "owner@example.com", "password": PASSWORD}
        call(client, "POST", "/api/auth/login", account)
        manager = client.app.state.backups
        assert not manager.due()
        url = "/api/admin/backups"
        settings = {"every_hours": 24, "keep": 2, "passphrase": "short"}
        call(client, "PUT", url + "/settings", settings, status=409)
        settings["passphrase"] = SECRET
        call(client, "PUT", url + "/settings", settings)
        assert manager.due()
        names = []
        for _ in range(3):
            names.append(call(client, "POST", url)["name"])
        state = call(client, "GET", url)
        assert [b["name"] for b in state["backups"]] == names[:0:-1]
        assert state["encrypted"] and state["last_error"] is None and not manager.due()
        assert SECRET not in json.dumps(state)
        call(client, "GET", f"{url}/{names[0]}", status=404)
        call(client, "GET", url + "/settings.json", status=404)
        content = client.get(f"{url}/{names[-1]}").content
        upload = client.post(
            "/api/admin/backup-upload", params={"encrypted": True}, content=content
        ).json()["name"]
        broken = client.post("/api/admin/backup-upload", content=b"not a backup")
        assert broken.status_code == 409
        restore = f"{url}/{upload}/restore"
        call(client, "POST", restore, {"passphrase": "not the phrase"}, status=409)
        assert call(client, "POST", restore, {"passphrase": SECRET})["restart_required"]
        assert call(client, "GET", url)["restore_waiting"]
    close_logs(database.with_name("w.db.logs"))
    assert finish_restore(database)["saved_keys_usable"]
    check_studio(database, ids)


def test_command_line_backup_verify_and_restore(studio, tmp_path, monkeypatch, capsys):
    database, ids = studio
    file, target = tmp_path / "c.wbk", tmp_path / "cli" / "w.db"
    monkeypatch.setenv("WANGER_BACKUP_PASSPHRASE", SECRET)
    for place, command in (
        (database, "backup-full"),
        (database, "backup-verify"),
        (target, "backup-restore"),
    ):
        arguments = ["--database", str(place), "infra", command, str(file)]
        assert main([*arguments, "--encrypted"]) == 0
    assert main([*arguments]) == 1
    assert "passphrase" in capsys.readouterr().err
    check_studio(target, ids)


def test_backup_runs_while_the_application_writes(studio, tmp_path):
    """Snapshots of all databases share one moment even under writes."""
    import threading

    database, _ids = studio
    pair = [database, database.with_name("w.db.runtime.sqlite3")]
    for path in pair:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE tick (n INTEGER)")
            db.execute("INSERT INTO tick VALUES (0)")
    stop = threading.Event()

    def write():
        n = 0
        while not stop.is_set():
            n += 1
            for path in pair:
                with closing(sqlite3.connect(path, timeout=30)) as db, db:
                    db.execute("UPDATE tick SET n=?", (n,))
            time.sleep(0.001)

    writer = threading.Thread(target=write)
    writer.start()
    try:
        for index in range(3):
            create_backup(database, tmp_path / f"{index}.zip")
    finally:
        stop.set()
        writer.join()
    with zipfile.ZipFile(tmp_path / "2.zip") as archive:
        values = []
        for name in ("database.sqlite3", "database.runtime.sqlite3"):
            archive.extract("databases/" + name, tmp_path)
            with closing(sqlite3.connect(tmp_path / "databases" / name)) as db:
                values.append(db.execute("SELECT n FROM tick").fetchone()[0])
    assert 0 <= values[0] - values[1] <= 1 and values[0] > 0
