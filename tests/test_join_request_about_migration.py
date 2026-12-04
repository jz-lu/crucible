"""Optional applicant context preserves older requests and refuses authored-text loss."""
from uuid import uuid4
from alembic import command
import pytest
from sqlalchemy import MetaData,text
from crucible.db import Database
from test_researcher_profiles_migration import migration_config,seed_original,snapshot


def test_optional_application_answer_preserves_existing_requests_and_authored_text(tmp_path,monkeypatch):
    url=f"sqlite:///{tmp_path/'about.db'}";config=migration_config(url,tmp_path,monkeypatch)
    command.upgrade(config,'0041');db=Database(url)
    metadata=MetaData();metadata.reflect(bind=db.engine);metadata.remove(metadata.tables['alembic_version'])
    identifier=str(uuid4())
    with db.engine.begin() as connection:
        seed_original(connection,metadata)
        connection.execute(metadata.tables['beta_join_requests'].insert().values(id=identifier,name='Existing applicant',
            email='applicant@example.invalid',institution='Independent',role='Researcher',created_at=4_000_000,
            status='unverified',code_mac='b'*64,code_expires_at=4_000_600,failed_attempts=0,send_count=1,
            last_send_key=str(uuid4()),last_sent_at=4_000_000))
        before=snapshot(connection,metadata)
    command.upgrade(config,'head');command.check(config)
    with db.engine.connect() as connection:
        assert snapshot(connection,metadata)==before
        assert connection.scalar(text('SELECT about FROM beta_join_requests WHERE id=:id'),{'id':identifier})==''
    command.downgrade(config,'0041');command.upgrade(config,'head')
    with db.engine.begin() as connection:
        connection.execute(text('UPDATE beta_join_requests SET about=:about WHERE id=:id'),{'id':identifier,'about':'Authored applicant background and motivation.'})
    with pytest.raises(RuntimeError,match='Preserve applicant background'):command.downgrade(config,'0041')
    with db.engine.connect() as connection:
        assert connection.scalar(text('SELECT version_num FROM alembic_version'))=='0042'
        assert connection.scalar(text('SELECT about FROM beta_join_requests WHERE id=:id'),{'id':identifier})=='Authored applicant background and motivation.'
        assert snapshot(connection,metadata)==before
    db.engine.dispose()
