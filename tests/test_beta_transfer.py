"""Synthetic transfer checks. PostgreSQL tests require a dedicated opt-in DSN.

CRUCIBLE_BETA_TRANSFER_TEST_DATABASE_URL must point to a disposable local test
cluster with CREATEDB. Each test creates/drops ONLY a randomly named database.
Neither DATABASE_URL nor the operator transfer DSN is consulted by tests.
"""
from contextlib import closing
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
import sqlite3
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url

from scripts import beta_transfer as transfer


@pytest.fixture
def migration_root(request,tmp_path):
    """Historical end-to-end transfers use the last pre-identity schema explicitly.

    Current schemas retain their fail-closed allocator boundary; helper tests
    below exercise only the new bounty rules without overriding that boundary.
    """
    if not hasattr(request,"param"):
        return transfer.ROOT
    assert request.param == "0024"
    root=tmp_path/'supported-schema';versions=root/'migrations/versions';versions.mkdir(parents=True)
    _,chain=transfer.migration_chain()
    for revision in chain:
        shutil.copyfile(revision.path,versions/Path(revision.path).name)
        if revision.revision==request.param:break
    return root


@pytest.fixture
def source(tmp_path,migration_root):
    path = tmp_path / "synthetic.sqlite3"
    engine = sa.create_engine("sqlite:///" + str(path))
    head, revisions = transfer.migration_chain(migration_root)
    with engine.begin() as connection:
        transfer.migrate_fixture(connection, revisions, head)
        # No usable password, email, token, or real user data in these fixtures.
        connection.exec_driver_sql("INSERT INTO users VALUES ('author','synthetic-author','synthetic-hash', 1729000000.125)")
        connection.exec_driver_sql("INSERT INTO users VALUES ('reviewer','synthetic-reviewer','synthetic-hash-2', 1729000000.25)")
        connection.exec_driver_sql("INSERT INTO methods VALUES ('method','author','synthetic method','line 1\nα + β',1729000000.5)")
        connection.execute(sa.text("""INSERT INTO challenges VALUES
          ('challenge','author','synthetic','v1','profile',1,1729000000.75,1729000000,1729003600,
           :public,'{}',:digest,1)"""), {"public": '{"huge":' + str(2**2048) + ',"decimal":0.12345678901234567890123456789}', "digest": "a" * 64})
        connection.execute(sa.text("""INSERT INTO submissions VALUES
          ('submission','challenge','author','method','profile','v1',1,'submission-key',:digest,1,
           1729000010.875,10.125,:compute,'Synthetic model')"""), {"digest": "b" * 64, "compute": '{"cores":4,"notes":null}'})
        for suffix, metadata in (("sql", None), ("json", "null")):
            connection.execute(sa.text("""INSERT INTO notebook_notes VALUES
              (:id,'author',1729000000.5,1,:key,:hash,NULL,:metadata)"""),
              {"id": "note-" + suffix, "key": "note-key-" + suffix, "hash": "c" * 64, "metadata": metadata})
            connection.execute(sa.text("""INSERT INTO notebook_revisions
              (id,note_id,revision,created_at,content,content_sha256,idempotency_key,request_sha256,source_revision) VALUES
              (:id,:note,1,1729000001.25,:content,:hash,:key,:request,NULL)"""),
              {"id": "revision-" + suffix, "note": "note-" + suffix,
               "content": '{"title":"synthetic","body":"α\\nβ","n":9007199254740993}',
               "hash": "d" * 64, "key": "revision-key-" + suffix, "request": "e" * 64})
        connection.execute(sa.text("""INSERT INTO notebook_publications
          (id,revision_id,author_id,requested_at,idempotency_key,request_sha256,decision,reviewer_id,
           reviewed_at,reason,review_key,review_sha256,test_only_self_review) VALUES
          ('publication','revision-sql','author',1729000010.125,'publish-key',:hash,'approved','reviewer',
           1729000020.25,'Synthetic approval','review-key',:review,0)"""), {"hash": "f" * 64, "review": "1" * 64})
        if "decision_source" in {column["name"] for column in sa.inspect(connection).get_columns("notebook_publications")}:
            connection.exec_driver_sql("UPDATE notebook_publications SET decision_source='human'")
    engine.dispose()
    return path


@pytest.fixture
def postgres(request):
    dsn = os.environ.get("CRUCIBLE_BETA_TRANSFER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Explicit local PostgreSQL test DSN not supplied")
    # Auth/recovery suites import this fixture without the transfer-only schema
    # selector. They always need the current schema; historical transfer tests
    # explicitly include migration_root in their own fixture dependency graph.
    migration_root = (request.getfixturevalue("migration_root")
                      if "migration_root" in request.fixturenames else transfer.ROOT)
    url = make_url(dsn)
    assert url.host in ("127.0.0.1", "localhost", "::1"), "Tests require an explicitly local disposable cluster"
    admin = transfer.target_engine(dsn, allow_local_test=True)
    name = "crucible_transfer_test_" + uuid.uuid4().hex
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("CREATE DATABASE " + transfer.quoted(name))
    engine = transfer.target_engine(url.set(database=name).render_as_string(hide_password=False), allow_local_test=True)
    try:
        head, revisions = transfer.migration_chain(migration_root)
        with engine.begin() as connection:
            transfer.migrate_fixture(connection, revisions, head)
        yield engine
    finally:
        engine.dispose()
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("DROP DATABASE " + transfer.quoted(name))
        admin.dispose()


def count(engine, name):
    with engine.connect() as connection:
        return connection.exec_driver_sql("SELECT COUNT(*) FROM " + transfer.quoted(name)).scalar_one()


def test_expected_schema_and_dependency_order_without_importing_app():
    head, schema = transfer.expected_schema()
    assert head == transfer.migration_chain()[0]
    assert {"users", "notebook_notes", "submissions", "notebook_publications"} <= schema.keys()
    order = transfer.dependency_order(schema)
    assert order.index("users") < order.index("notebook_notes") < order.index("notebook_revisions")
    assert order.index("notebook_revisions") < order.index("notebook_publications")
    assert order.index("challenges") < order.index("submissions")


@pytest.mark.parametrize("relationships", [
    {"a": {"foreign_keys": [(('parent',), 'a', ('id',))]}},
    {"a": {"foreign_keys": [(('parent',), 'b', ('id',))]},
     "b": {"foreign_keys": [(('parent',), 'a', ('id',))]}},
])
def test_cycles_and_self_references_fail_closed(relationships):
    with pytest.raises(transfer.TransferError, match="cycles or self references"):
        transfer.dependency_order(relationships)


def test_source_snapshot_includes_wal_without_mutating_original(source):
    with closing(sqlite3.connect(source)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO users VALUES ('wal-user','wal-user','synthetic',2)")
        writer.commit()
        before = source.read_bytes()
        with transfer.sqlite_snapshot(source) as snapshot:
            assert snapshot.exec_driver_sql("SELECT COUNT(*) FROM users").scalar_one() == 3
            with pytest.raises(sa.exc.OperationalError):
                snapshot.exec_driver_sql("DELETE FROM users")
        assert source.read_bytes() == before


def test_source_integrity_rejects_invalid_foreign_key(source):
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("UPDATE methods SET user_id='missing'")
        connection.commit()
    with pytest.raises(transfer.TransferError, match="foreign-key"):
        with transfer.sqlite_snapshot(source):
            pass


def test_schema_column_drift_rejected(source):
    head, schema = transfer.expected_schema()
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("ALTER TABLE users ADD COLUMN unexpected TEXT")
        connection.commit()
    with transfer.sqlite_snapshot(source) as snapshot:
        with pytest.raises(transfer.TransferError, match="schema"):
            transfer.verify_schema(snapshot, head, schema, "Source")


def test_schema_head_drift_rejected(source):
    head, schema = transfer.expected_schema()
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("UPDATE alembic_version SET version_num='old'")
        connection.commit()
    with transfer.sqlite_snapshot(source) as snapshot:
        with pytest.raises(transfer.TransferError, match="migration head"):
            transfer.verify_schema(snapshot, head, schema, "Source")


def test_fingerprints_preserve_sql_json_null_numbers_and_float():
    assert transfer.normalized(None, ("json",)) != transfer.normalized("null", ("json",))
    assert transfer.normalized('{"n":9007199254740993}', ("json",)) != transfer.normalized('{"n":9007199254740992}', ("json",))
    assert transfer.normalized('{"n":1.00,"x":2}', ("json",)) == transfer.normalized('{"x":2,"n":1}', ("json",))
    assert transfer.normalized('{"n":12345678901234567890123456789.1}', ("json",)) != transfer.normalized('{"n":12345678901234567890123456789.2}', ("json",))
    assert transfer.normalized(1729000000.125, ("float",)) != transfer.normalized(1729000000.25, ("float",))
    with pytest.raises(transfer.TransferError):
        transfer.normalized('{"a":1,"a":2}', ("json",))
    with pytest.raises(transfer.TransferError):
        transfer.normalized('NaN', ("json",))
    with pytest.raises(transfer.TransferError, match="column range"):
        transfer.normalized(2**32, ("integer", 32))
    with pytest.raises(transfer.TransferError, match="does not fit"):
        transfer.normalized("too long", ("string", 3))


@pytest.mark.parametrize("dsn", [
    "sqlite:///ignored.db", "postgresql+psycopg://user@remote/db",
    "postgresql+psycopg://user@remote/db?sslmode=verify-full&hostaddr=127.0.0.1",
    "postgresql+psycopg://user@remote/db?sslmode=verify-full&options=-csearch_path%3Devil",
])
def test_invalid_or_unverified_targets_refused(dsn):
    with pytest.raises(transfer.TransferError):
        transfer.target_engine(dsn)


def test_never_uses_inherited_application_database_url(monkeypatch, capsys, source):
    monkeypatch.delenv(transfer.TARGET_ENV, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://real:PRIVATE_PASSWORD@remote/real")
    assert transfer.main(["--source", str(source)]) == 1
    output = capsys.readouterr().out
    assert "PRIVATE_PASSWORD" not in output
    assert transfer.TARGET_ENV in output


def test_cli_errors_never_render_payload_or_dsn(monkeypatch, capsys, source):
    monkeypatch.setenv(transfer.TARGET_ENV, "postgresql+psycopg://synthetic:SECRET@127.0.0.1/fixture")
    class FailureEngine:
        def dispose(self):
            pass
    monkeypatch.setattr(transfer, "target_engine", lambda *a, **kw: FailureEngine())
    def fail(*args, **kwargs):
        raise RuntimeError("SECRET private payload password_hash")
    monkeypatch.setattr(transfer, "transfer", fail)
    assert transfer.main(["--source", str(source), "--allow-local-test-db"]) == 1
    output = capsys.readouterr().out
    assert all(secret not in output for secret in ("SECRET", "private payload", "password_hash"))


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_transfer_preserves_hashes_history_nulls_large_json_and_timestamps(source, postgres,migration_root):
    checked = transfer.transfer(source, postgres,root=migration_root)
    assert checked["status"] == "checked_no_writes"
    assert count(postgres, "users") == 0
    applied = transfer.transfer(source, postgres, apply=True,root=migration_root)
    assert applied["destination_verified"]
    assert applied["tables"] == checked["tables"]
    with postgres.connect() as connection:
        assert connection.exec_driver_sql("SELECT password_hash, created_at FROM users WHERE id='author'").one() == ("synthetic-hash", 1729000000.125)
        assert connection.exec_driver_sql("SELECT public_data->>'huge' FROM challenges").scalar_one() == str(2**2048)
        assert connection.exec_driver_sql("SELECT source_metadata IS NULL FROM notebook_notes WHERE id='note-sql'").scalar_one()
        assert not connection.exec_driver_sql("SELECT source_metadata IS NULL FROM notebook_notes WHERE id='note-json'").scalar_one()
        assert connection.exec_driver_sql("SELECT decision, reviewer_id, test_only_self_review FROM notebook_publications").one() == ("approved", "reviewer", False)
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM beta_memberships").scalar_one() == 0
    with pytest.raises(transfer.TransferError, match="contains application data"):
        transfer.transfer(source, postgres, apply=True,root=migration_root)
    assert count(postgres, "users") == 2


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_partial_failure_rolls_back_every_table(source, postgres, monkeypatch,migration_root):
    original = transfer.insert_table
    def fail_after_users(src, dst, name, info, **kwargs):
        original(src, dst, name, info, **kwargs)
        if name == "users":
            raise RuntimeError("synthetic interruption")
    monkeypatch.setattr(transfer, "insert_table", fail_after_users)
    with pytest.raises(RuntimeError):
        transfer.transfer(source, postgres, apply=True,root=migration_root)
    with postgres.connect() as connection:
        for name in transfer.dependency_order(transfer.expected_schema(migration_root)[1]):
            assert connection.exec_driver_sql("SELECT COUNT(*) FROM " + transfer.quoted(name)).scalar_one() == (1 if name == "bounty_policies" else 0)


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_verification_mismatch_rolls_back(source, postgres, monkeypatch,migration_root):
    original = transfer.fingerprint
    def changed(connection, name, info):
        result = original(connection, name, info)
        if connection.dialect.name == "postgresql" and name == "users":
            result["sha256"] = "bad"
        return result
    monkeypatch.setattr(transfer, "fingerprint", changed)
    with pytest.raises(transfer.TransferError, match="verification failed"):
        transfer.transfer(source, postgres, apply=True,root=migration_root)
    assert count(postgres, "users") == 0


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_lock_conflict_does_not_copy(source, postgres,migration_root):
    with postgres.begin() as connection:
        connection.exec_driver_sql("LOCK TABLE users IN ROW EXCLUSIVE MODE")
        with pytest.raises(sa.exc.DBAPIError):
            transfer.transfer(source, postgres, apply=True,root=migration_root)
    assert count(postgres, "users") == 0


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_schema_drift_does_not_copy(source, postgres,migration_root):
    with postgres.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE users ADD COLUMN unexpected TEXT")
    with pytest.raises(transfer.TransferError, match="schema"):
        transfer.transfer(source, postgres, apply=True,root=migration_root)
    assert count(postgres, "users") == 0


@pytest.fixture
def all_table_source(tmp_path,migration_root):
    """One synthetic record in every application table, including history."""
    path = tmp_path / "every-table.sqlite3"
    head, revisions = transfer.migration_chain(migration_root)
    _, schema = transfer.expected_schema(migration_root)
    engine = sa.create_engine("sqlite:///" + str(path))
    records = {}
    # Realistic completed screening history, not arbitrary strings in fields
    # whose values carry lifecycle or accounting meaning. Keep this schema-only
    # fixture independent of application imports/native runtime availability.
    def document(value):
        encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        return encoded, hashlib.sha256(encoded.encode()).hexdigest()
    policy, policy_id = document(dict(policy_version='synthetic-v1', prompt_sha256='a' * 64,
        input_format_version='synthetic-v1', model='synthetic-model', max_input_tokens=1000,
        max_output_tokens=100, reserve_micro_usd=100, max_attempts=2, model_configuration={}))
    result, result_sha256 = document(dict(outcome='no_concern_found', concerns=[], limitations=[]))
    screening_rows = {
        'publication_screening_jobs': dict(content_sha256='b' * 64, policy_id=policy_id,
            policy=policy, status='published', attempt_count=1, available_at=1729000000.125,
            created_at=1729000000.125, last_started_at=1729000001.125,
            finished_at=1729000002.125, error_code=None),
        'publication_screening_budgets': dict(month='2024-10', spent_micro_usd=30, reserved_micro_usd=0),
        'publication_screening_attempts': dict(number=1, reserved_micro_usd=100,
            charged_micro_usd=30, usage_known=1, started_at=1729000001.125,
            lease_expires_at=1729000121.125, finished_at=1729000002.125,
            outcome='no_concern_found', error_code=None, model_id='synthetic-model',
            result=result, result_sha256=result_sha256),
        'notebook_automatic_publications': dict(content_sha256='b' * 64, policy_id=policy_id,
            model_id='synthetic-model', actor='system:publication-screening',
            result_sha256=result_sha256, created_at=1729000002.125),
    }
    with engine.begin() as connection:
        transfer.migrate_fixture(connection, revisions, head)
        for name in transfer.dependency_order(schema):
            info = schema[name]
            if name in {"bounty_policies", "publication_screening_control"}:
                # Preserve migration seeds. Screening remains disabled even
                # when a fixture contains historical completed work.
                records[name] = dict(connection.exec_driver_sql(
                    "SELECT * FROM " + transfer.quoted(name)).mappings().one())
                continue
            row = {}
            for column, kind, nullable in info["columns"]:
                family = kind[0]
                if family == "integer":
                    value = 1
                elif family == "float":
                    value = 1729000000.125
                elif family == "boolean":
                    value = 1
                elif family == "json":
                    value = json.dumps({"integer": 2**1024, "nested": [None, True, False]})
                elif family == "binary":
                    value = b"synthetic\x00binary"
                else:
                    value = ("fixture-" + column)[:kind[1]] if family == "string" else "synthetic text α\nβ"
                row[column] = value
            if name == "proposal_retractions":
                row["target_kind"] = "scheme_admission"
            for columns, parent, parent_columns in info["foreign_keys"]:
                for column, parent_column in zip(columns, parent_columns):
                    row[column] = None if parent == name else records[parent][parent_column]
            row.update(screening_rows.get(name, {}))
            if name == 'proposal_implementation_events':
                row.update(research_request_id=None, status='in_progress')
            if name == 'account_moderation_events':
                row.update(action='flag')
            if 'publication_screening_jobs' in schema:
                if name == 'notebook_revisions':
                    row['content_sha256'] = 'b' * 64
                elif name == 'notebook_publications':
                    row.update(decision='approved', decision_source='automated', reviewer_id=None,
                        reviewed_at=1729000002.125, review_key=None, review_sha256=None,
                        reason='Synthetic automatic publication', test_only_self_review=0)
            names = list(row)
            statement = sa.text("INSERT INTO " + transfer.quoted(name) + " (" +
                ", ".join(transfer.quoted(column) for column in names) + ") VALUES (" +
                ", ".join(":v" + str(index) for index in range(len(names))) + ")")
            connection.execute(statement, {"v" + str(index): row[column] for index, column in enumerate(names)})
            records[name] = row
    engine.dispose()
    return path


def test_current_all_table_fixture_preserves_screening_lifecycle(all_table_source):
    """Exercise current-schema fixtures even when PostgreSQL is unavailable."""
    with closing(sqlite3.connect(all_table_source)) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
        def row(table):
            rows = connection.execute('SELECT * FROM ' + transfer.quoted(table)).fetchall()
            assert len(rows) == 1
            return dict(rows[0])
        control = row('publication_screening_control')
        job = row('publication_screening_jobs')
        attempt = row('publication_screening_attempts')
        budget = row('publication_screening_budgets')
        receipt = row('notebook_automatic_publications')
        publication = row('notebook_publications')
        revision = row('notebook_revisions')
        assert control['mode'] == 'disabled' and control['active_job_id'] is None
        assert job['status'] == 'published' and job['attempt_count'] == 1
        assert job['publication_id'] == receipt['publication_id'] == publication['id']
        assert job['revision_id'] == receipt['revision_id'] == revision['id']
        assert job['content_sha256'] == receipt['content_sha256'] == revision['content_sha256']
        assert attempt['job_id'] == receipt['job_id'] == job['id']
        assert attempt['id'] == receipt['attempt_id']
        assert attempt['budget_month'] == budget['month']
        assert attempt['charged_micro_usd'] == budget['spent_micro_usd'] == 30
        assert budget['reserved_micro_usd'] == 0
        assert attempt['result_sha256'] == receipt['result_sha256']
        assert job['policy_id'] == receipt['policy_id']
        assert publication['decision_source'] == 'automated' and publication['reviewer_id'] is None


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_all_migrated_tables_are_copied(all_table_source, postgres,migration_root):
    """Even historical/access/operator tables must not silently disappear."""
    _, schema = transfer.expected_schema(migration_root)
    receipt = transfer.transfer(all_table_source, postgres, apply=True,root=migration_root)
    assert receipt["application_rows"] == len(schema) - 1
    assert set(receipt["tables"]) == set(schema)
    assert all(table["rows"] == 1 for table in receipt["tables"].values())


@pytest.mark.parametrize("migration_root", ["0024"], indirect=True)
def test_real_pg_backup_restores_every_table(all_table_source, postgres, tmp_path,migration_root):
    """An actual logical backup restores to a separate empty fixture database."""
    dump_binary, restore_binary = shutil.which("pg_dump"), shutil.which("pg_restore")
    if not dump_binary or not restore_binary:
        pytest.skip("pg_dump and pg_restore binaries are required for recovery rehearsal")
    receipt = transfer.transfer(all_table_source, postgres, apply=True,root=migration_root)
    head, schema = transfer.expected_schema(migration_root)
    with postgres.connect() as connection:
        server_version = connection.exec_driver_sql("SHOW server_version").scalar_one()
    archive = tmp_path / "synthetic-recovery.dump"
    archive.touch(mode=0o600)
    def pg_environment(url):
        # Avoid inherited service/connection settings; credentials stay in env.
        env = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
        env.update({"PGHOST": url.host, "PGPORT": str(url.port or 5432),
                    "PGUSER": url.username, "PGPASSWORD": url.password or "",
                    "PGDATABASE": url.database, "PGCONNECT_TIMEOUT": "10",
                    "PGSSLMODE": url.query.get("sslmode", "disable")})
        if "sslrootcert" in url.query:
            env["PGSSLROOTCERT"] = url.query["sslrootcert"]
        return env
    dumped = subprocess.run([dump_binary, "--format=custom", "--no-owner", "--no-privileges",
                             "--file=" + str(archive)], env=pg_environment(postgres.url),
                            capture_output=True, text=True, timeout=60)
    assert dumped.returncode == 0, "Synthetic pg_dump failed; no backup evidence claimed"
    assert archive.stat().st_size > 0
    admin = transfer.target_engine(os.environ["CRUCIBLE_BETA_TRANSFER_TEST_DATABASE_URL"], allow_local_test=True)
    restored_name = "crucible_transfer_test_" + uuid.uuid4().hex
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("CREATE DATABASE " + transfer.quoted(restored_name))
    restore_url = admin.url.set(database=restored_name)
    restored = transfer.target_engine(restore_url.render_as_string(hide_password=False), allow_local_test=True)
    try:
        recovered = subprocess.run([restore_binary, "--exit-on-error", "--single-transaction",
                                    "--no-owner", "--no-privileges", "--dbname=" + restored_name,
                                    str(archive)], env=pg_environment(restore_url),
                                   capture_output=True, text=True, timeout=60)
        assert recovered.returncode == 0, "Synthetic pg_restore failed; no recovery evidence claimed"
        with restored.connect() as connection:
            transfer.verify_schema(connection, head, schema, "Restored fixture")
            actual = {name: transfer.fingerprint(connection, name, schema[name]) for name in sorted(schema)}
        assert actual == receipt["tables"]
        print(json.dumps({"recovery_rehearsal": "passed", "python": platform.python_version(),
                          "postgresql": server_version, "schema_head": head,
                          "tables_verified": len(actual), "application_rows": receipt["application_rows"],
                          "method": "pg_dump custom archive; pg_restore single transaction",
                          "database_counts_and_digests_match": True, "cloud_backup_tested": False}, sort_keys=True))
    finally:
        restored.dispose()
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("DROP DATABASE " + transfer.quoted(restored_name))
        admin.dispose()


def journal_fixture():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql('CREATE TABLE bounty_allowance_events (id VARCHAR(36) NOT NULL PRIMARY KEY, original_event_id VARCHAR(36) REFERENCES bounty_allowance_events(id))')
        info = transfer.schema_signature(connection)["bounty_allowance_events"]
    return engine, info


def test_only_exact_reviewed_nullable_journal_reference_is_supported():
    engine, info = journal_fixture()
    try:
        assert transfer.dependency_order({"bounty_allowance_events": info}) == ["bounty_allowance_events"]
        for key, replacement in (("primary_key", ("original_event_id",)),
                                 ("foreign_keys", [(('original_event_id',), 'bounty_allowance_events', ('other',))]),
                                 ("columns", [("id", ("string",36), False), ("original_event_id", ("string",36), False)])):
            with pytest.raises(transfer.TransferError, match="cycles or self references"):
                transfer.dependency_order({"bounty_allowance_events": {**info, key: replacement}})
        with pytest.raises(transfer.TransferError, match="cycles or self references"):
            transfer.dependency_order({"bounty_allowance_events": {**info,"foreign_keys":info['foreign_keys']+[(('user_id',),'users',('id',))]},
                                       "users": {"foreign_keys":[(('event_id',),'bounty_allowance_events',('id',))]}})
    finally:engine.dispose()


def test_compensation_chain_is_ordered_before_bounded_batch_insert():
    source, info = journal_fixture(); destination, _ = journal_fixture()
    try:
        with source.begin() as connection:
            # Child rows precede their parents in storage and lexical order.
            for index in range(501):
                connection.execute(sa.text('INSERT INTO bounty_allowance_events VALUES (:id,:parent)'),
                                   {'id':f'event-{index:04d}', 'parent':f'event-{index+1:04d}' if index<500 else None})
        with source.connect() as src, destination.begin() as dst:
            dst.exec_driver_sql('PRAGMA foreign_keys=ON')
            order=transfer.journal_order(src,'bounty_allowance_events',info)
            assert order[0]=='event-0500' and order[-1]=='event-0000'
            transfer.insert_table(src,dst,'bounty_allowance_events',info,row_order=order)
            assert transfer.fingerprint(src,'bounty_allowance_events',info)==transfer.fingerprint(dst,'bounty_allowance_events',info)
    finally:source.dispose();destination.dispose()


@pytest.mark.parametrize('rows', [[('a','a')],[('a','b'),('b','a')],[('a','missing')]])
def test_journal_cycles_and_missing_parents_are_rejected(rows):
    engine,info=journal_fixture()
    try:
        with engine.begin() as connection:
            connection.execute(sa.text('INSERT INTO bounty_allowance_events VALUES (:id,:parent)'),
                               [{'id':key,'parent':parent} for key,parent in rows])
            with pytest.raises(transfer.TransferError, match='cyclic|missing original'):
                transfer.journal_order(connection,'bounty_allowance_events',info)
    finally:engine.dispose()


@pytest.fixture
def seed_pair():
    head,revisions=transfer.migration_chain();engines=[sa.create_engine('sqlite://') for _ in range(2)]
    for engine in engines:
        with engine.begin() as connection:transfer.migrate_fixture(connection,revisions,head)
    try:
        with engines[0].connect() as source, engines[1].begin() as destination:
            yield source,destination,transfer.schema_signature(source)
    finally:
        for engine in engines:engine.dispose()


def test_exact_reviewed_seed_is_shared_without_copying_or_overwriting(seed_pair):
    source,destination,schema=seed_pair
    assert transfer.checked_seed_rows(source,destination,schema)=={'bounty_policies':{(transfer.INITIAL_BOUNTY_POLICY['id'],)}}
    # Older schemas retain the original empty-target policy, with no invented seed.
    assert transfer.checked_seed_rows(source,destination,{})=={}


@pytest.mark.parametrize('side,change', [('source','configuration'),('destination','created_at'),
                                        ('source','missing'),('destination','missing'),('destination','extra')])
def test_changed_missing_or_extra_seed_state_is_refused(seed_pair,side,change):
    source,destination,schema=seed_pair;connection=source if side=='source' else destination
    if change=='configuration':connection.exec_driver_sql("UPDATE bounty_policies SET configuration='{}'")
    elif change=='created_at':connection.exec_driver_sql('UPDATE bounty_policies SET created_at=0')
    elif change=='missing':connection.exec_driver_sql('DELETE FROM bounty_policies')
    else:connection.exec_driver_sql("INSERT INTO bounty_policies SELECT 'extra', '2027-01', configuration, created_by, created_at FROM bounty_policies")
    with pytest.raises(transfer.TransferError,match='reviewed|initial bounty policy'):
        transfer.checked_seed_rows(source,destination,schema)


def test_real_pg_helpers_preserve_policy_history_and_refund_links(all_table_source,postgres):
    # Component validation only. Full current-schema transfer intentionally
    # rejects the notebook identity allocator until separately reviewed.
    with closing(sqlite3.connect(all_table_source)) as connection:
        connection.execute("INSERT INTO bounty_policies SELECT 'future-policy', '2027-01', configuration, created_by, created_at FROM bounty_policies")
        connection.execute('UPDATE bounty_allowance_events SET task_id=NULL')
        original=connection.execute('SELECT id FROM bounty_allowance_events').fetchone()[0]
        connection.execute("""INSERT INTO bounty_allowance_events
            SELECT 'a-refund',user_id,policy_id,month,'refund','refund-fixture',wallet_version+1,
                   -available_delta,units,reward_points,task_id,task_sequence,terms_sha256,id,created_at+1
            FROM bounty_allowance_events WHERE id=?""",(original,))
        connection.commit()
    _,schema=transfer.expected_schema()
    with transfer.sqlite_snapshot(all_table_source) as source, postgres.begin() as destination:
        seeds=transfer.checked_seed_rows(source,destination,schema)
        assert count(postgres,'bounty_policies')==1
        transfer.insert_table(source,destination,'users',schema['users'])
        transfer.insert_table(source,destination,'bounty_policies',schema['bounty_policies'],skip_primary_keys=seeds['bounty_policies'])
        order=transfer.journal_order(source,'bounty_allowance_events',schema['bounty_allowance_events'])
        transfer.insert_table(source,destination,'bounty_allowance_events',schema['bounty_allowance_events'],row_order=order)
        for name in ('users','bounty_policies','bounty_allowance_events'):
            assert transfer.fingerprint(source,name,schema[name])==transfer.fingerprint(destination,name,schema[name])
    assert count(postgres,'bounty_policies')==2
    with postgres.connect() as connection:
        assert connection.exec_driver_sql("SELECT original_event_id FROM bounty_allowance_events WHERE id='a-refund'").scalar_one()==original


@pytest.mark.parametrize('side', ['source','destination'])
def test_real_pg_seed_helper_rejects_changed_policy_without_writes(source,postgres,side):
    if side=='source':
        with closing(sqlite3.connect(source)) as connection:
            connection.execute('UPDATE bounty_policies SET created_at=0');connection.commit()
    else:
        with postgres.begin() as connection:connection.exec_driver_sql('UPDATE bounty_policies SET created_at=0')
    _,schema=transfer.expected_schema()
    with transfer.sqlite_snapshot(source) as snapshot, postgres.begin() as destination:
        with pytest.raises(transfer.TransferError,match='initial bounty policy'):
            transfer.checked_seed_rows(snapshot,destination,schema)
    assert count(postgres,'users')==0
    assert count(postgres,'bounty_policies')==1


def test_current_schema_identity_allocator_remains_explicitly_unsupported(source,postgres):
    with pytest.raises(transfer.TransferError,match='Generated columns or sequences need a reviewed transfer update'):
        transfer.transfer(source,postgres,apply=True)
    assert count(postgres,'users')==0
    assert count(postgres,'bounty_policies')==1


def test_schema_discovery_never_imports_application_or_native_registry():
    result=subprocess.run([sys.executable,'-c',
        "import sys; from scripts import beta_transfer; beta_transfer.expected_schema(); "
        "assert not any(name == 'crucible' or name.startswith('crucible.') for name in sys.modules)"],
        cwd=transfer.ROOT,capture_output=True,timeout=30)
    assert result.returncode==0, 'Schema-only transfer discovery imported application code or failed.'
