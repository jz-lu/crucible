from uuid import uuid4
from alembic import command
import pytest
from sqlalchemy import MetaData,text
from crucible import account_moderation as moderation
from crucible.db import Database
from test_researcher_profiles_migration import migration_config,seed_original,snapshot


def test_moderation_migration_preserves_accounts_and_refuses_history_loss(tmp_path,monkeypatch):
    url=f"sqlite:///{tmp_path/'moderation.db'}";config=migration_config(url,tmp_path,monkeypatch)
    command.upgrade(config,'0040');db=Database(url)
    metadata=MetaData();metadata.reflect(bind=db.engine);metadata.remove(metadata.tables['alembic_version'])
    with db.engine.begin() as connection:
        ids,_=seed_original(connection,metadata);before=snapshot(connection,metadata)
    command.upgrade(config,'head');command.check(config)
    with db.engine.connect() as connection:assert snapshot(connection,metadata)==before
    command.downgrade(config,'0040');command.upgrade(config,'head')
    with db.transaction(write=True) as session:
        session.add(moderation.AccountModerationEvent(id=str(uuid4()),user_id=ids['user'],actor_id=ids['user'],
            action='flag',note='Preserved private history',created_at=4_000_000,request_sha256='a'*64))
    with pytest.raises(RuntimeError,match='Preserve account moderation history'):command.downgrade(config,'0040')
    with db.engine.connect() as connection:
        assert connection.scalar(text('SELECT version_num FROM alembic_version'))=='0041'
        assert snapshot(connection,metadata)==before
    db.engine.dispose()
