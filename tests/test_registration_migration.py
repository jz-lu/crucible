"""Additive signup/authentication schema retains existing accounts and history."""
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import MetaData, inspect, text

from crucible.db import Database
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_signup_and_auth_time_upgrade_preserves_existing_rows_and_blocks_live_flow_rollback(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'registration-migration.db'}"
    config = migration_config(url, tmp_path, monkeypatch)
    command.upgrade(config, '0044')
    db = Database(url)
    try:
        original=MetaData();original.reflect(bind=db.engine);original.remove(original.tables['alembic_version'])
        with db.engine.begin() as connection:
            seed_original(connection, original)
            before = snapshot(connection, original)
        command.upgrade(config, 'head');command.check(config)
        assert set(inspect(db.engine).get_table_names()) == set(original.tables) | {
            'alembic_version','registration_flows','registration_mail','registration_oauth'}
        with db.engine.connect() as connection:
            assert snapshot(connection, original) == before
            assert connection.scalar(text('SELECT count(*) FROM login_sessions WHERE authenticated_at IS NOT NULL')) == 0
            assert not connection.execute(text('PRAGMA foreign_key_check')).all()
        command.downgrade(config, '0044');command.upgrade(config, 'head')
        with db.engine.begin() as connection:
            connection.execute(text('INSERT INTO registration_flows '
                '(id,binding_hash,session_hash,request_hash,state,created_at,expires_at,guesses,generation) '
                "VALUES (:id,:hash,:hash,:hash,'email',1,999,0,0)"), {'id':str(uuid4()),'hash':'a'*64})
        with pytest.raises(RuntimeError, match='Disable new signup'):
            command.downgrade(config, '0044')
        # Returning to the same head is safe after the deliberate downgrade refusal.
        command.upgrade(config, 'head');command.check(config)
        with db.engine.connect() as connection:
            assert snapshot(connection, original) == before
            assert connection.scalar(text('SELECT count(*) FROM registration_flows')) == 1
    finally:
        db.engine.dispose()
