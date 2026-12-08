"""Actual future migrations against the unchanged 0044 application model.

The two retained migration fixtures are hash-identical to the final candidate.
They are never on this bridge checkout's runtime migration path.
"""
import hashlib
import json
from pathlib import Path
import shutil
from uuid import uuid4

from alembic import command
from sqlalchemy import create_engine, event, text
import pytest

from crucible.config import Settings
from crucible.db import User
from scripts import beta_preflight, registration_schema_bridge as bridge
from test_beta_transfer import postgres
from test_researcher_profiles_migration import migration_config

FIXTURES = Path(__file__).parent / 'fixtures/registration_schema_bridge'


def expanded_config(url, tmp_path, monkeypatch):
    config = migration_config(url, tmp_path, monkeypatch)
    original = Path(config.get_main_option('script_location'))
    destination = tmp_path / 'expanded-migrations'
    shutil.copytree(original, destination)
    contract = json.loads(bridge.CONTRACT.read_text())
    for name, digest in contract['migration_sha256'].items():
        raw = (FIXTURES / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest
        (destination / 'versions' / name).write_bytes(raw)
    config.set_main_option('script_location', str(destination))
    return config


def schema_result(connection, heads=('0044',)):
    settings = Settings('sqlite://', b's' * 32, origins=('http://testserver',))
    return beta_preflight.inspect_database(connection, settings, heads, {})[0]


def test_exact_migrations_keep_old_model_read_write_and_read_only_schema_check(tmp_path, monkeypatch):
    url = 'sqlite:///' + str(tmp_path / 'bridge.db')
    config = expanded_config(url, tmp_path, monkeypatch)
    command.upgrade(config, '0044')
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            assert schema_result(connection)['status'] == 'pass'
            connection.execute(text("INSERT INTO users VALUES (:id,'bridge_user',NULL,1)"), {'id': str(uuid4())})
        command.upgrade(config, '0046')
        statements = []
        event.listen(engine, 'before_cursor_execute', lambda c, u, s, p, x, m: statements.append(s))
        with engine.connect() as connection:
            assert schema_result(connection)['status'] == 'pass'
            assert 'compatibility bridge' in schema_result(connection)['message']
        assert all(s.lstrip().upper().startswith(('SELECT', 'PRAGMA')) for s in statements)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO login_sessions (token_hash,user_id,expires_at) VALUES (:token,NULL,100)"), {'token':'a' * 64})
            assert connection.scalar(text('SELECT authenticated_at FROM login_sessions')) is None
            connection.execute(text('ALTER TABLE login_sessions ADD COLUMN unexpected TEXT'))
            assert schema_result(connection)['status'] == 'fail'
    finally:
        engine.dispose()


@pytest.mark.parametrize('expected,actual', [
    (['0044'], ['0045']), (['0044'], ['0047']), (['0044'], ['0044','0046']),
    (['0045'], ['0046']), (['0046'], ['0047']), (['0043'], ['0046']),
    (['0044','0045'], ['0046']), (['0044'], []),
])
def test_unknown_intermediate_or_other_checkout_never_uses_bridge(expected, actual):
    # A rejected version pair does not even inspect a connection.
    assert not bridge.accepts_expansion(None, expected, actual)


def test_real_pg_old_app_continues_and_restarts_after_exact_expansion(postgres, tmp_path, monkeypatch):
    from crucible import registry, kem, dh_v3, dh_v4
    from crucible.app import create_app
    from test_notebook import Actor, create
    monkeypatch.setattr(registry, 'ADAPTERS', {(a.SCHEME_ID,a.SCHEME_VERSION):a for a in (kem,dh_v3,dh_v4)})
    monkeypatch.setattr(registry, 'CURRENT', {dh_v4.SCHEME_ID:dh_v4.SCHEME_VERSION})
    url = postgres.url.render_as_string(hide_password=False)
    settings = Settings(url, b'b' * 32, origins=('http://testserver',), rate_limits=False)
    app = create_app(settings, clock=lambda: 3600600, initialize=False)
    user = str(uuid4())
    with app.state.db.transaction(write=True) as session:
        session.add(User(id=user,handle='bridge_user',password_hash=None,created_at=1))
    actor = Actor(app, user)
    before = create(actor)
    config = expanded_config(url, tmp_path, monkeypatch)
    command.upgrade(config, '0046')
    try:
        assert actor.client.get('/api/session').status_code == 200
        assert actor.client.get('/api/notebook/notes/'+before['id']).json()['note']['content_sha256'] == before['content_sha256']
        after = create(actor)
        with postgres.connect() as connection:
            assert schema_result(connection)['status'] == 'pass'
        restarted = create_app(settings, clock=lambda: 3600600, initialize=False)
        later = Actor(restarted, user)
        try:
            assert later.client.get('/api/notebook/notes/'+after['id']).status_code == 200
            create(later)
        finally:
            later.client.close()
            restarted.state.db.engine.dispose()
    finally:
        actor.client.close()
        app.state.db.engine.dispose()


@pytest.mark.parametrize('table,column', [
    ('login_sessions', 'user_id'), ('registration_flows', 'session_hash'),
    ('registration_mail', 'flow_id'), ('registration_oauth', 'flow_id'),
])
def test_real_pg_bridge_rejects_standalone_unique_indexes(postgres, tmp_path, monkeypatch, table, column):
    config = expanded_config(postgres.url.render_as_string(hide_password=False), tmp_path, monkeypatch)
    command.upgrade(config, '0046')
    with postgres.begin() as connection:
        # Includes the legitimate unique-constraint index on OAuth flow_id.
        assert schema_result(connection)['status'] == 'pass'
        connection.exec_driver_sql(f'CREATE UNIQUE INDEX unexpected_unique ON {table} ({column})')
        assert schema_result(connection)['status'] == 'fail'
        connection.exec_driver_sql('DROP INDEX unexpected_unique')
        assert schema_result(connection)['status'] == 'pass'


@pytest.mark.parametrize('table,column', [
    ('login_sessions', 'expires_at'), ('login_sessions', 'authenticated_at'),
    ('registration_flows', 'expires_at'), ('registration_mail', 'lease_until'),
])
def test_real_pg_bridge_rejects_narrowed_timestamps(postgres, tmp_path, monkeypatch, table, column):
    config = expanded_config(postgres.url.render_as_string(hide_password=False), tmp_path, monkeypatch)
    command.upgrade(config, '0046')
    with postgres.begin() as connection:
        assert schema_result(connection)['status'] == 'pass'
        connection.exec_driver_sql(f'ALTER TABLE {table} ALTER COLUMN {column} TYPE REAL')
        assert schema_result(connection)['status'] == 'fail'
        connection.exec_driver_sql(f'ALTER TABLE {table} ALTER COLUMN {column} TYPE DOUBLE PRECISION')
        assert schema_result(connection)['status'] == 'pass'
