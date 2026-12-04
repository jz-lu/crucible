from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import MetaData, text

from crucible.db import Database
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_review_draft_migration_preserves_existing_data_and_guards_nonempty_downgrade(tmp_path,monkeypatch):
    url=f'sqlite:///{tmp_path / "review-drafts.db"}'
    config=migration_config(url,tmp_path,monkeypatch);command.upgrade(config,'0038');db=Database(url)
    try:
        original=MetaData();original.reflect(bind=db.engine);original.remove(original.tables['alembic_version'])
        with db.engine.begin() as connection:
            ids,_=seed_original(connection,original)
            before=snapshot(connection,original)
        command.upgrade(config,'head');command.check(config)
        with db.engine.begin() as connection:
            assert snapshot(connection,original)==before
            publication=str(uuid4())
            connection.execute(original.tables['notebook_publications'].insert().values(id=publication,revision_id=ids['revision'],author_id=ids['user'],requested_at=100,idempotency_key=str(uuid4()),request_sha256='a'*64,test_only_self_review=False))
            connection.execute(text('INSERT INTO notebook_publication_review_drafts(publication_id,reviewer_id,requested_at,content_sha256,decision,reason,flag_author,flag_reason,version,updated_at,save_key,save_sha256) VALUES(:p,:r,100,:h,NULL,:reason,0,:flag,1,101,:key,:h)'),{'p':publication,'r':ids['user'],'h':'a'*64,'reason':'Private review draft.','flag':'','key':str(uuid4())})
        with pytest.raises(RuntimeError,match='Preserve private reviewer drafts'):
            command.downgrade(config,'0038')
        with db.engine.connect() as connection:
            assert connection.scalar(text('SELECT reason FROM notebook_publication_review_drafts'))=='Private review draft.'
            assert not connection.execute(text('PRAGMA foreign_key_check')).all()
    finally:
        db.engine.dispose()
