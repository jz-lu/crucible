"""Storage accounting is additive and does not rewrite historical evidence."""
from alembic import command
from sqlalchemy import MetaData, select, text

from crucible.db import Database
from crucible.notebook_limits import revision_storage_bytes
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_storage_backfill_preserves_content_hashes_metadata_and_is_replayable(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'storage.db'}"
    config = migration_config(url, tmp_path, monkeypatch)
    command.upgrade(config, '0037')
    db = Database(url)
    try:
        old = MetaData(); old.reflect(bind=db.engine); old.remove(old.tables['alembic_version'])
        revisions = old.tables['notebook_revisions']
        with db.engine.begin() as connection:
            ids, _ = seed_original(connection, old)
            source = {'revision': 1, 'createdAt': 100, 'body': 'λ × 数学', 'title': 'Preserved',
                'claim': '', 'conditions': '', 'tags': [], 'extensions': {'historical': 'kept'}}
            connection.execute(revisions.update().where(revisions.c.id == ids['revision']).values(source_revision=source))
            before = snapshot(connection, old)
        for iteration in range(2):
            command.upgrade(config, 'head'); command.check(config)
            with db.engine.connect() as connection:
                assert snapshot(connection, old) == before
                assert connection.scalar(text('SELECT storage_bytes FROM notebook_revisions WHERE id=:id'),
                    {'id': ids['revision']}) == revision_storage_bytes({}, source)
                assert not connection.execute(text('PRAGMA foreign_key_check')).all()
            if iteration == 0:
                command.downgrade(config, '0037')
    finally:
        db.engine.dispose()
