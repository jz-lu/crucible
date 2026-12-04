"""Expand0038 without rewriting existing accounts, shared links or research."""
from uuid import uuid4
from types import SimpleNamespace

from alembic import command
import pytest
from sqlalchemy import MetaData, select, text

from crucible import beta_access as beta, join_requests as joins
from crucible.db import Database
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_access_migrations_preserve_old_rows_and_refuse_destructive_rollback(tmp_path,monkeypatch):
    url=f"sqlite:///{tmp_path/'access.db'}"
    config=migration_config(url,tmp_path,monkeypatch)
    command.upgrade(config,'0038')
    db=Database(url)
    old=MetaData();old.reflect(bind=db.engine);old.remove(old.tables['alembic_version'])
    link_id=str(uuid4())
    with db.engine.begin() as connection:
        ids,_=seed_original(connection,old)
        connection.execute(old.tables['beta_signup_links'].insert().values(id=link_id,token_hash='a'*64,label='Original shared link',
            created_by=ids['user'],created_at=4_000_000,expires_at=4_100_000))
        before=snapshot(connection,old)
    command.upgrade(config,'head');command.check(config)
    with db.engine.connect() as connection:
        assert snapshot(connection,old)==before
        assert not connection.execute(text('PRAGMA foreign_key_check')).all()
    with db.transaction() as session:
        assert session.get(beta.BetaSignupLink,link_id).single_use is False
    command.downgrade(config,'0038')
    with db.engine.connect() as connection:
        assert snapshot(connection,old)==before
    command.upgrade(config,'head')
    settings=SimpleNamespace(secret=b'm'*32,origins=('http://testserver',))
    with db.transaction(write=True) as session:
        beta.create_signup_link(session,settings,'Prepared',4_000_000,single_use=True)
    with pytest.raises(RuntimeError,match='Preserve single-use'):
        command.downgrade(config,'0038')
    command.upgrade(config,'head')
    with db.transaction(write=True) as session:
        session.add(joins.JoinRequest(id=str(uuid4()),name='Synthetic',email='synthetic@example.org',institution='',role='',
            created_at=4_000_000,status='unverified',code_mac='b'*64,code_expires_at=4_000_600,failed_attempts=0,send_count=1,
            last_send_key=str(uuid4()),last_sent_at=4_000_000))
    with db.engine.connect() as connection:
        populated=snapshot(connection,old)
    with pytest.raises(RuntimeError,match='Preserve join requests'):
        command.downgrade(config,'0039')
    with db.engine.connect() as connection:
        assert connection.scalar(text('SELECT version_num FROM alembic_version'))=='0040'
        assert snapshot(connection,old)==populated
    db.engine.dispose()
