"""0044 preserves exact public/private history and refuses destructive rollback."""
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import MetaData, inspect, text

from crucible.db import Database
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_author_withdrawal_is_additive_and_never_reinterprets_old_privacy(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'author-withdrawal.db'}"
    config = migration_config(url, tmp_path, monkeypatch)
    command.upgrade(config, '0043')
    db = Database(url)
    try:
        original = MetaData(); original.reflect(bind=db.engine)
        original.remove(original.tables['alembic_version'])
        with db.engine.begin() as connection:
            ids, _ = seed_original(connection, original)
            event = str(uuid4())
            connection.execute(original.tables['notebook_visibility_changes'].insert().values(
                id=event, note_id=ids['note'], author_id=ids['user'], created_at=4_000_000,
                private=True, revision_ids=[ids['revision']], previous_publications=[],
                idempotency_key=str(uuid4()), request_sha256='a'*64))
            connection.execute(original.tables['notebook_revision_visibility'].insert().values(
                revision_id=ids['revision'], private=True, change_id=event))
            before = snapshot(connection, original)
        command.upgrade(config, '0044')
        assert set(inspect(db.engine).get_table_names()) == set(original.tables) | {'alembic_version', 'notebook_author_withdrawals'}
        with db.engine.connect() as connection:
            assert snapshot(connection, original) == before
            assert connection.scalar(text('SELECT count(*) FROM notebook_author_withdrawals')) == 0
            assert not connection.execute(text('PRAGMA foreign_key_check')).all()
        command.downgrade(config, '0043'); command.upgrade(config, '0044')
        with db.engine.begin() as connection:
            connection.execute(text('INSERT INTO notebook_author_withdrawals '
                '(note_id,author_id,revision,content_sha256,created_at,idempotency_key,request_sha256) '
                'VALUES (:note,:author,1,:digest,4000001,:key,:digest)'),
                {'note':ids['note'], 'author':ids['user'], 'digest':'b'*64, 'key':str(uuid4())})
        with pytest.raises(RuntimeError, match='Retain terminal author-withdrawal'):
            command.downgrade(config, '0043')
        with db.engine.connect() as connection:
            assert connection.scalar(text('SELECT version_num FROM alembic_version')) == '0044'
            assert connection.scalar(text('SELECT count(*) FROM notebook_author_withdrawals')) == 1
            assert snapshot(connection, original) == before
        command.upgrade(config, 'head'); command.check(config)
    finally:
        db.engine.dispose()
