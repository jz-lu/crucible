"""Signup-link tables preserve existing accounts, research and admission evidence."""
from types import SimpleNamespace
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import MetaData, inspect, text

from crucible import beta_access as beta
from crucible.db import Database
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_signup_migration_is_additive_and_downgrade_preserves_admission_provenance(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'signup-migration.db'}"
    config = migration_config(url, tmp_path, monkeypatch)
    command.upgrade(config, '0031')
    db = Database(url)
    try:
        original = MetaData()
        original.reflect(bind=db.engine)
        original.remove(original.tables['alembic_version'])
        with db.engine.begin() as connection:
            ids, _ = seed_original(connection, original)
            before = snapshot(connection, original)
        command.upgrade(config, '0032')
        with db.engine.connect() as connection:
            assert snapshot(connection, original) == before
            assert not connection.execute(text('PRAGMA foreign_key_check')).all()
        assert set(inspect(db.engine).get_table_names()) - {'alembic_version'} == set(original.tables) | {
            'beta_signup_links', 'beta_signup_invitations'}
        # Compare current ORM metadata only at the integrated application head.
        command.upgrade(config, 'head')
        command.check(config)
        command.downgrade(config, '0032')
        command.downgrade(config, '0031')  # Empty additive tables are safely reversible.
        command.upgrade(config, '0032')
        # Seed the historical0032 shape through its own reflected tables. The
        # current ORM intentionally requires the expanded application schema.
        historical = MetaData()
        historical.reflect(bind=db.engine)
        with db.engine.begin() as connection:
            link_id, invitation_id = str(uuid4()), str(uuid4())
            connection.execute(historical.tables['beta_signup_links'].insert().values(
                id=link_id, token_hash='a' * 64, label='Trial', created_by=ids['user'],
                created_at=4_000_000, expires_at=4_001_000))
            connection.execute(historical.tables['beta_invitations'].insert().values(
                id=invitation_id, token_hash='b' * 64, email='synthetic@example.org', created_at=4_000_001,
                expires_at=4_001_000, send_count=0, failed_attempts=0))
            connection.execute(historical.tables['beta_signup_invitations'].insert().values(
                invitation_id=invitation_id, signup_link_id=link_id, email='synthetic@example.org'))
        current = MetaData()
        current.reflect(bind=db.engine)
        with db.engine.connect() as connection:
            durable = snapshot(connection, current)
        with pytest.raises(RuntimeError, match='Preserve signup links'):
            command.downgrade(config, '0031')
        with db.engine.connect() as connection:
            assert snapshot(connection, current) == durable
            assert connection.scalar(text('SELECT version_num FROM alembic_version')) == '0032'
    finally:
        db.engine.dispose()
