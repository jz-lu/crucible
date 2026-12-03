"""Publication races and exact evidence recovery on the fixed disposable PG17.

Uses only generated fixture roles and invented, explicitly test-only receipts.
The shared fixture rejects ambient endpoints and removes its own schema/roles.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from threading import Barrier

from alembic import command
from fastapi import HTTPException
import pytest
from sqlalchemy import inspect, select, text

from crucible import resource_publications as rp, resource_state as rs
from crucible.db import Database
from test_notebook_numbers_postgresql import pg_tool, preserve_service_identifier
from test_researcher_profiles_postgresql import postgres, assert_original_unchanged
from test_resource_publications import archive, fixture_files, announce, desired_document, IDENTITY, NOW


@pytest.fixture
def publications(preserve_service_identifier, postgres):
    postgres.service_container = preserve_service_identifier
    command.upgrade(postgres.config, 'head')
    command.check(postgres.config)
    db = Database(postgres.runtime_url)
    try:
        announce(db)
        yield postgres, db
    finally:
        db.engine.dispose()


@pytest.mark.parametrize('conflict', [False, True])
def test_competing_uploads_retain_one_exact_receipt(publications, conflict):
    fixture, db = publications
    first = archive(*fixture_files())
    files, publication = fixture_files()
    files['resources.json']['fixture_variant'] = 'conflicting invented measurement'
    second = archive(files, publication) if conflict else first
    barrier = Barrier(2, timeout=5)

    def upload(raw):
        barrier.wait()
        try:
            return 200, rp.ingest(db, raw, IDENTITY, NOW)
        except HTTPException as error:
            return error.status_code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(upload, first), pool.submit(upload, second)
        results = [left.result(timeout=15), right.result(timeout=15)]
    assert sorted(x[0] for x in results) == ([200, 409] if conflict else [200, 200])
    if not conflict:
        assert results[0] == results[1]
    with db.transaction() as session:
        rows = session.scalars(select(rp.ResourcePublication)).all()
        assert len(rows) == 1 and 'bundle' in inspect(rows[0]).unloaded
        assert rows[0].bundle in (first, second)
        assert hashlib.sha256(rows[0].bundle).hexdigest() == rows[0].id
    assert_original_unchanged(fixture)


def test_backup_restore_retains_exact_bundle_and_current_projection(publications):
    fixture, db = publications
    raw = archive(*fixture_files())
    receipt = rp.ingest(db, raw, IDENTITY, NOW)
    with fixture.backup_engine.connect() as connection:
        assert connection.scalar(text('SELECT bundle FROM resource_publications')) == raw
        for privilege in ('INSERT', 'UPDATE', 'DELETE'):
            assert not connection.scalar(text("SELECT has_table_privilege(current_user, 'resource_publications', :p)"), {'p': privilege})
    with pytest.raises(RuntimeError, match='Preserve resource'):
        command.downgrade(fixture.config, '0025')
    dumped = pg_tool(fixture.service_container, 'pg_dump', fixture.backup,
        '--format=custom', '--no-owner', '--no-privileges',
        *[f'--table={fixture.schema}.{table}' for table in ('resource_publications', 'resource_activations', 'resource_events')], 'crucible_metadata_test')
    assert dumped.returncode == 0, dumped.stderr.decode()
    assert dumped.stdout.startswith(b'PGDMP') and len(dumped.stdout) < 4 * 1024 * 1024
    with fixture.owner_engine.begin() as connection:
        connection.exec_driver_sql('DROP TABLE resource_publications, resource_activations, resource_events')
    restored = pg_tool(fixture.service_container, 'pg_restore', fixture.owner,
        '--no-owner', '--no-privileges', '--single-transaction', '--exit-on-error',
        '--dbname=crucible_metadata_test', payload=dumped.stdout)
    assert restored.returncode == 0, restored.stderr.decode()
    with db.transaction() as session:
        row = rp.latest(session, 'dhkem-x25519', '1')
        assert row.id == receipt['publication_id'] and 'bundle' in inspect(row).unloaded
        assert row.bundle == raw and row.publication['source'] == IDENTITY
        assert row.resources['configurations'][0]['sizes_bytes']['public_key'] == 32
    assert rp.ingest(db, raw, IDENTITY, NOW + 1) == receipt
    # Daily inventory uses a JSON-expression/window query on real PostgreSQL;
    # restoration keeps the exact original report eligible without remeasurement.
    inventory = announce(db, {**IDENTITY, 'run_id': '101'})
    assert inventory['measurements'][0]['publication_id'] == receipt['publication_id']
    assert inventory['measurements'][0]['activation_id'] == inventory['bindings'][0]['activation_id']
    assert inventory['terminal_attempts'][0]['evidence_id'] == receipt['publication_id']
    assert inventory['terminal_attempts'][0]['outcome'] == 'complete'
    assert_original_unchanged(fixture)
    command.check(fixture.config)


def test_terminal_attempt_inventory_keeps_incomplete_outcomes_on_postgresql(publications):
    from test_resource_state import event, failure_archive, source
    fixture, db = publications
    empty = announce(db)['terminal_attempts'][0]
    assert empty['evidence_id'] is None and empty['outcome'] is None
    event(db, phase='failed', reason='measurement_incomplete')
    failed = rp.ingest(db, failure_archive(), IDENTITY, NOW)
    receipt = announce(db, source(101))
    assert receipt['measurements'][0]['publication_id'] is None
    assert receipt['terminal_attempts'][0]['evidence_id'] == failed['publication_id']
    assert receipt['terminal_attempts'][0]['outcome'] == 'incomplete'
    event(db, source(101))  # A later queue cannot erase retained terminal evidence.
    assert announce(db, source(101))['terminal_attempts'] == receipt['terminal_attempts']
    assert announce(db, source(102), producer='e'*64)['terminal_attempts'][0]['evidence_id'] is None
    assert_original_unchanged(fixture)


def test_competing_catalogue_snapshots_keep_newest_and_retries_are_stable(publications):
    fixture, db = publications
    barrier = Barrier(2, timeout=5)
    def announce_run(run):
        barrier.wait()
        try:
            return 200, announce(db, {**IDENTITY, 'run_id': str(run)}, producer=str(run % 10) * 64)
        except HTTPException as error:
            return error.status_code, None
    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(announce_run, 101), pool.submit(announce_run, 102)
        a, b = left.result(timeout=15), right.result(timeout=15)
    assert a[0] in (200, 409) and b[0] == 200
    with db.transaction() as session:
        snapshot = rs.latest_snapshot(session)
        assert snapshot.run_id == 102
        active = rs.desired(session, 'dhkem-x25519', '1')
        activation_id = active.id
    retry = announce(db, {**IDENTITY, 'run_id': '102'}, producer='2' * 64)
    assert retry['bindings'][0]['activation_id'] == activation_id
    with fixture.backup_engine.connect() as connection:
        assert connection.scalar(text('SELECT count(*) FROM resource_events')) >= 2
        assert connection.scalar(text('SELECT count(*) FROM resource_activations')) >= 2
        for table in ('resource_activations', 'resource_events'):
            assert connection.scalar(text('SELECT has_table_privilege(current_user, :table, :p)'), {'table':table, 'p':'SELECT'})
            for privilege in ('INSERT','UPDATE','DELETE'):
                assert not connection.scalar(text('SELECT has_table_privilege(current_user, :table, :p)'), {'table':table, 'p':privilege})
    assert_original_unchanged(fixture)


def test_publisher_cutover_checks_the_real_retained_report_maximum(publications):
    fixture, db = publications
    old = {**IDENTITY, 'repository': 'countableclouds/crucible-schemes',
           'repository_id': '1435154180', 'run_id': '101'}
    activation = announce(db, old)['bindings'][0]
    later = {**old, 'run_id': '200'}
    files, report = fixture_files(later)
    report['expected'] = {k: activation[k] for k in ('activation_id', 'fingerprint', 'producer_sha256')}
    retained = rp.ingest(db, archive(files, report), later, NOW)
    with pytest.raises(HTTPException, match='Publisher transition') as exc:
        announce(db, {**IDENTITY, 'run_id': '150'})
    assert exc.value.status_code == 409
    switched = announce(db, {**IDENTITY, 'run_id': '201'})
    assert switched['publisher_cutover']['previous_maximum_order'] == ['200', '1']
    assert switched['measurements'][0]['publication_id'] == retained['publication_id']
    assert_original_unchanged(fixture)
