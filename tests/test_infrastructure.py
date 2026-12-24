from __future__ import annotations

import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from wanger_academy_engine.infrastructure import (
    AccountLockedError,
    AuthenticationError,
    DatabaseBackup,
    FileStore,
    IdentityStore,
    InfrastructureError,
    JobQueue,
    JobWorker,
    PermissionDeniedError,
    QueueConflictError,
    ResourceGovernor,
    ResourceLimits,
    UnsafePathError,
    configure_logging,
)


def test_identity_passwords_sessions_and_roles(tmp_path: Path):
    store = IdentityStore(tmp_path / "identity.sqlite")
    owner = store.create_account("OWNER@example.test", "correct horse battery staple")
    assert owner["role"] == "owner"
    assert store.account_count() == 1
    account = store.authenticate("owner@example.test", "correct horse battery staple")
    token, _ = store.create_session(account["user_id"], ttl_seconds=3600)
    assert store.resolve_session(token)["user_id"] == account["user_id"]
    store.authorize(account, "manage_users")
    with pytest.raises(PermissionDeniedError):
        store.authorize({"role": "viewer"}, "write")
    store.revoke_session(token)
    assert store.resolve_session(token) is None


def test_identity_rejects_weak_password_and_duplicate_email(tmp_path: Path):
    store = IdentityStore(tmp_path / "identity.sqlite")
    with pytest.raises(ValueError):
        store.create_account("owner@example.test", "short")
    store.create_account("owner@example.test", "correct horse battery staple")
    with pytest.raises(ValueError, match="bootstrap"):
        store.create_account("other@example.test", "another secure password")
    with pytest.raises(ValueError, match="already exists"):
        store.create_account(
            "OWNER@example.test", "another secure password", role="editor"
        )


def test_failed_logins_apply_temporary_lockout(tmp_path: Path):
    store = IdentityStore(tmp_path / "identity.sqlite")
    store.create_account("owner@example.test", "correct horse battery staple")
    for _ in range(4):
        with pytest.raises(AuthenticationError):
            store.authenticate("owner@example.test", "incorrect password")
    with pytest.raises(AccountLockedError):
        store.authenticate("owner@example.test", "incorrect password")
    with pytest.raises(AccountLockedError):
        store.authenticate("owner@example.test", "correct horse battery staple")


def test_file_store_confines_paths_and_hashes_content(tmp_path: Path):
    store = FileStore(tmp_path / "private", max_file_bytes=32)
    result = store.put("projects/demo/source.bin", b"evidence")
    assert result["sha256"]
    assert store.read("projects/demo/source.bin") == b"evidence"
    with pytest.raises(UnsafePathError):
        store.put("../outside.txt", b"no")
    with pytest.raises(ValueError, match="size limit"):
        store.put("too-large.bin", b"x" * 33)


def test_file_store_rejects_symlink_escape(tmp_path: Path):
    store = FileStore(tmp_path / "private")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = store.root / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not supported in this environment")
    with pytest.raises(UnsafePathError):
        store.put("escape/secret.txt", b"no")


def test_database_backup_and_restore_are_integrity_checked(tmp_path: Path):
    source = tmp_path / "source.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE sample(value TEXT)")
        db.execute("INSERT INTO sample VALUES ('preserved')")
        db.execute("PRAGMA user_version=19")
        db.commit()
    backup = tmp_path / "backups" / "snapshot.sqlite"
    metadata = DatabaseBackup.backup(source, backup)
    assert metadata["sha256"]
    restored = tmp_path / "restored.sqlite"
    result = DatabaseBackup.restore(backup, restored)
    assert result["schema_version"] == 19
    with sqlite3.connect(restored) as db:
        assert db.execute("SELECT value FROM sample").fetchone() == ("preserved",)
    with pytest.raises(FileExistsError):
        DatabaseBackup.backup(source, backup)


def test_database_backup_bundle_includes_economy_sidecar(tmp_path: Path):
    source = tmp_path / "academy.sqlite3"
    sidecar = tmp_path / "academy.sqlite3.economy.sqlite3"
    for path, table in ((source, "projects"), (sidecar, "economy_events")):
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"CREATE TABLE {table}(value TEXT)")
            db.execute(f"INSERT INTO {table} VALUES ('preserved')")
            db.commit()

    bundle = tmp_path / "academy-backup.zip"
    metadata = DatabaseBackup.backup_bundle(source, bundle)
    assert source.name in metadata["databases"]
    assert sidecar.name in metadata["databases"]

    restored = tmp_path / "restored.sqlite3"
    DatabaseBackup.restore_bundle(bundle, restored)
    restored_sidecar = tmp_path / (restored.name + ".economy.sqlite3")
    for path, table in (
        (restored, "projects"),
        (restored_sidecar, "economy_events"),
    ):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute(f"SELECT value FROM {table}").fetchone() == (
                "preserved",
            )


def test_database_backup_bundle_rejects_path_traversal(tmp_path: Path):
    bundle = tmp_path / "unsafe.zip"
    manifest = {
        "format": "wanger-sqlite-bundle-v1",
        "databases": [
            {"name": "../outside.sqlite", "sha256": "0" * 64, "size": 1}
        ],
    }
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("../outside.sqlite", b"x")
    with pytest.raises(InfrastructureError, match="unsafe filename"):
        DatabaseBackup.restore_bundle(bundle, tmp_path / "restored.sqlite")


def test_restore_rejects_corrupt_backup(tmp_path: Path):
    corrupt = tmp_path / "broken.sqlite"
    corrupt.write_bytes(b"not a database")
    with pytest.raises(sqlite3.DatabaseError):
        DatabaseBackup.restore(corrupt, tmp_path / "restored.sqlite")


def test_job_queue_idempotency_leases_retries_and_completion(tmp_path: Path):
    queue = JobQueue(tmp_path / "jobs.sqlite")
    first = queue.enqueue("render", {"project_id": "p1"}, idempotency_key="render-p1")
    assert (
        queue.enqueue("render", {"project_id": "p1"}, idempotency_key="render-p1")
        == first
    )
    job = queue.claim("worker-1", queue_name="render", lease_seconds=60)
    assert job["job_id"] == first
    with pytest.raises(QueueConflictError):
        queue.complete(first, "worker-2")
    queue.fail(first, "worker-1", "temporary provider error", retry_delay_seconds=0)
    retried = queue.claim("worker-2", queue_name="render", lease_seconds=60)
    assert retried["attempt"] == 2
    queue.complete(first, "worker-2")
    assert queue.counts()["done"] == 1


def test_job_queue_enforces_retry_limit(tmp_path: Path):
    queue = JobQueue(tmp_path / "jobs.sqlite")
    job_id = queue.enqueue("default", {"task": "test"}, max_attempts=1)
    queue.claim("worker-1")
    queue.fail(job_id, "worker-1", "failed")
    assert queue.claim("worker-2") is None
    assert queue.counts()["failed"] == 1


def test_resource_governor_applies_concurrency_and_size_limits(tmp_path: Path):
    governor = ResourceGovernor(ResourceLimits(max_parallel_jobs=1, max_input_bytes=4))
    assert governor.acquire()
    assert not governor.acquire()
    governor.release()
    source = tmp_path / "input.bin"
    source.write_bytes(b"12345")
    with pytest.raises(ValueError, match="resource limit"):
        governor.validate_input(source)


def test_logging_redacts_secret_values(tmp_path: Path):
    path = tmp_path / "logs" / "app.log"
    logger = configure_logging(path)
    logger.error("request failed api_key=secret-value")
    for handler in tuple(logger.handlers):
        handler.flush()
        handler.close()
        logger.removeHandler(handler)
    log_contents = path.read_text(encoding="utf-8")
    assert "[REDACTED]" in log_contents
    assert "secret-value" not in log_contents


def test_encrypted_file_store_round_trip(tmp_path: Path):
    cryptography = pytest.importorskip("cryptography.fernet")
    from wanger_academy_engine.infrastructure import EncryptedFileStore

    store = EncryptedFileStore(
        tmp_path / "encrypted", cryptography.Fernet.generate_key()
    )
    metadata = store.put("media/private.bin", b"confidential material")
    assert metadata["encrypted"] is True
    assert store.read("media/private.bin") == b"confidential material"
    stored = (store.root / "media" / "private.bin").read_bytes()
    assert stored != b"confidential material"


def test_infrastructure_cli_backup_bundle_and_restore(tmp_path: Path):
    from wanger_academy_engine.cli import main

    source = tmp_path / "domain.sqlite3"
    sidecar = tmp_path / "domain.sqlite3.economy.sqlite3"
    for path, table in ((source, "projects"), (sidecar, "economy")):
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"CREATE TABLE {table}(value TEXT)")
            db.execute(f"INSERT INTO {table} VALUES ('original')")
            db.commit()

    bundle = tmp_path / "backup.zip"
    assert (
        main(
            [
                "--database",
                str(source),
                "infra",
                "backup-bundle",
                str(bundle),
            ]
        )
        == 0
    )
    for path, table in ((source, "projects"), (sidecar, "economy")):
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"UPDATE {table} SET value='changed'")
            db.commit()

    safety = tmp_path / "safety.zip"
    assert (
        main(
            [
                "--database",
                str(source),
                "infra",
                "restore-bundle",
                str(bundle),
                "--safety-backup",
                str(safety),
            ]
        )
        == 0
    )
    for path, table in ((source, "projects"), (sidecar, "economy")):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute(f"SELECT value FROM {table}").fetchone() == (
                "original",
            )


def test_job_worker_executes_registered_handler(tmp_path: Path):
    from wanger_academy_engine.infrastructure import JobWorker

    queue = JobQueue(tmp_path / "worker.sqlite")
    seen = []
    completed = []
    queue.enqueue("index", {"document_id": "doc-1"})
    worker = JobWorker(
        queue,
        {"index": lambda payload: seen.append(payload["document_id"])},
        on_success=lambda payload: completed.append(payload["document_id"]),
    )
    assert worker.run_once(queue_name="index") is True
    assert seen == ["doc-1"]
    assert completed == ["doc-1"]
    assert queue.counts()["done"] == 1


def test_job_worker_terminal_failure_callback(tmp_path: Path):
    queue = JobQueue(tmp_path / "terminal-worker.sqlite")
    queue.enqueue("render", {"reservation_id": "reservation"}, max_attempts=1)
    released = []

    def fail_render(payload):
        raise RuntimeError("render failed")

    worker = JobWorker(
        queue,
        {"render": fail_render},
        on_terminal_failure=lambda payload: released.append(
            payload["reservation_id"]
        ),
    )
    assert worker.run_once(queue_name="render") is True
    assert released == ["reservation"]
    assert queue.counts()["failed"] == 1


def test_infrastructure_cli_backup_restore_and_render_enqueue(tmp_path: Path):
    from wanger_academy_engine.cli import main

    source = tmp_path / "domain.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE payload(value TEXT)")
        db.execute("INSERT INTO payload VALUES ('before')")
        db.execute("PRAGMA user_version=19")
        db.commit()
    backup = tmp_path / "backup.sqlite"
    assert main(["--database", str(source), "infra", "backup", str(backup)]) == 0
    with closing(sqlite3.connect(source)) as db:
        db.execute("UPDATE payload SET value='changed'")
        db.commit()
    safety = tmp_path / "safety.sqlite"
    assert (
        main(
            [
                "--database",
                str(source),
                "infra",
                "restore",
                str(backup),
                "--safety-backup",
                str(safety),
            ]
        )
        == 0
    )
    with closing(sqlite3.connect(source)) as db:
        assert db.execute("SELECT value FROM payload").fetchone() == ("before",)
    with sqlite3.connect(safety) as db:
        assert db.execute("SELECT value FROM payload").fetchone() == ("changed",)

    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    assert (
        main(
            [
                "--database",
                str(source),
                "infra",
                "render-enqueue",
                str(manifest),
                "--idempotency-key",
                "test-render",
            ]
        )
        == 0
    )
    queue = JobQueue(source.with_name(source.name + ".runtime.sqlite3"))
    job = queue.claim("test-worker", queue_name="render")
    assert job["payload"]["manifest_path"] == str(manifest.resolve())


def test_api_key_store_uses_keyring_without_echoing_secret(monkeypatch):
    import sys
    import types

    from wanger_academy_engine.infrastructure import APIKeyStore

    values = {}
    fake = types.ModuleType("keyring")

    def fake_set_password(service, account, secret):
        values[(service, account)] = secret

    fake.set_password = fake_set_password
    fake.get_password = lambda service, account: values.get((service, account))
    fake.delete_password = lambda service, account: values.pop((service, account), None)
    fake.errors = types.SimpleNamespace(
        PasswordDeleteError=type("PasswordDeleteError", (Exception,), {})
    )
    monkeypatch.setitem(sys.modules, "keyring", fake)

    store = APIKeyStore()
    store.set("openai", "secret-value")
    assert store.get("openai") == "secret-value"
    store.delete("openai")
    assert store.get("openai") is None


def test_last_active_owner_cannot_be_demoted_or_disabled(tmp_path: Path):
    store = IdentityStore(tmp_path / "identity.sqlite")
    owner = store.create_account("owner@example.test", "correct horse battery staple")
    with pytest.raises(ValueError, match="last active owner"):
        store.set_account_role(owner["user_id"], owner["user_id"], "admin")
    with pytest.raises(ValueError, match="last active owner"):
        store.set_account_active(owner["user_id"], False)
    account = store.authenticate("owner@example.test", "correct horse battery staple")
    assert account["role"] == "owner"


def test_usage_ledger_enforces_monthly_quotas_and_tracks_cost(tmp_path: Path):
    from wanger_academy_engine.infrastructure import BudgetExceededError, UsageLedger

    ledger = UsageLedger(tmp_path / "runtime.sqlite")
    ledger.set_limits(
        "provider-a",
        monthly_requests=1,
        monthly_input_tokens=100,
        monthly_output_tokens=100,
        monthly_cost_usd=0.01,
        input_price_per_million=1.0,
        output_price_per_million=2.0,
    )
    reservation = ledger.reserve(
        "provider-a", "model-a", estimated_input_tokens=10, max_output_tokens=20
    )
    ledger.settle(reservation, actual_input_tokens=8, actual_output_tokens=12)
    summary = ledger.summary("provider-a")
    assert summary["usage"]["requests"] == 1
    assert summary["usage"]["input_tokens"] == 8
    assert summary["usage"]["output_tokens"] == 12
    assert summary["usage"]["cost_usd"] == pytest.approx(0.000032)
    with pytest.raises(BudgetExceededError, match="request limit"):
        ledger.reserve(
            "provider-a", "model-a", estimated_input_tokens=1, max_output_tokens=1
        )


def test_budgeted_provider_releases_failed_reservations(tmp_path: Path):
    from wanger_academy_engine.infrastructure import BudgetedProvider, UsageLedger
    from wanger_academy_engine.script_providers import (
        ProviderRequestError,
        TextGenerationRequest,
        TextGenerationResult,
    )

    class FakeProvider:
        provider_id = "fake"
        model_id = "fake-model"
        endpoint_url = "https://provider.example/chat/completions"

        def generate(self, request):
            if request.user_prompt == "fail":
                raise ProviderRequestError("network_error", "temporary failure")
            return TextGenerationResult(
                "A short narration.", input_tokens=7, output_tokens=3
            )

    ledger = UsageLedger(tmp_path / "runtime.sqlite")
    provider = BudgetedProvider(FakeProvider(), ledger)
    request = TextGenerationRequest("system", "success", "fake-model")
    result = provider.generate(request)
    assert result.text == "A short narration."
    failed_request = TextGenerationRequest("system", "fail", "fake-model")
    with pytest.raises(ProviderRequestError):
        provider.generate(failed_request)
    summary = ledger.summary("fake")
    assert summary["usage"]["requests"] == 2
    assert summary["usage"]["failed_requests"] == 1
    assert summary["usage"]["input_tokens"] == 7
    assert summary["usage"]["output_tokens"] == 3


def test_usage_budget_cli_sets_and_displays_provider_limits(tmp_path: Path):
    from wanger_academy_engine.cli import main
    from wanger_academy_engine.infrastructure import UsageLedger

    database = tmp_path / "domain.sqlite"
    assert (
        main(
            [
                "--database",
                str(database),
                "infra",
                "budget",
                "set",
                "provider-a",
                "--monthly-requests",
                "12",
                "--monthly-input-tokens",
                "50000",
                "--monthly-output-tokens",
                "25000",
                "--monthly-cost-usd",
                "5",
                "--input-price-per-million",
                "1.5",
                "--output-price-per-million",
                "4.0",
            ]
        )
        == 0
    )
    runtime = database.with_name(database.name + ".runtime.sqlite3")
    summary = UsageLedger(runtime).summary("provider-a")
    assert summary["limits"]["monthly_requests"] == 12
    assert summary["limits"]["monthly_cost_usd"] == 5
    assert (
        main(["--database", str(database), "infra", "budget", "show", "provider-a"])
        == 0
    )
