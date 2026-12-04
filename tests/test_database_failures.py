"""Real failed writes and admission failures must not escape as private logs."""
import logging
import re
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from crucible import beta_access, dh_v7, notebook, registry
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import User
from test_notebook import Actor, content

SENTINELS = ('PRIVATE_NOTE_SENTINEL', 'private-mailbox@example.invalid', 'PRIVATE_PASSWORD_SENTINEL')


@pytest.fixture
def system(tmp_path, monkeypatch):
    yield from database_system(f"sqlite:///{tmp_path / 'failures.db'}", monkeypatch)


def database_system(url, monkeypatch):
    monkeypatch.setattr(registry, 'ADAPTERS', {(dh_v7.SCHEME_ID, dh_v7.SCHEME_VERSION): dh_v7})
    monkeypatch.setattr(registry, 'CURRENT', {dh_v7.SCHEME_ID: dh_v7.SCHEME_VERSION})
    settings = Settings(url, b'f' * 32,
                        origins=('http://testserver',), access_mode='beta', rate_limits=False)
    app = create_app(settings, initialize=url.startswith('sqlite:'))
    identifier = str(uuid4())
    with app.state.db.transaction(write=True) as session:
        session.add(User(id=identifier, handle='failure_fixture', password_hash=None, created_at=1))
        session.flush()
        beta_access.set_membership(session, identifier, 'active', app.state.clock())
    actor = Actor(app, identifier)
    try:
        yield app, actor
    finally:
        actor.client.close()
        app.state.db.engine.dispose()


def assert_private_failure(response, caplog, status):
    assert response.status_code == status
    receipt = response.json()
    assert re.fullmatch(r'[a-f0-9]{24}', receipt['error_id'])
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert receipt['error_id'] in caplog.text
    for value in SENTINELS:
        assert value not in response.text and value not in caplog.text
    records = [record for record in caplog.records if record.name == 'crucible.database']
    assert len(records) == 1 and records[0].exc_info is None


def test_failed_note_write_hides_driver_diagnostics_and_rolls_back(system, caplog):
    app, actor = system
    # Driver diagnostic deliberately contains private values, independently of
    # SQLAlchemy's parameter list. hide_parameters alone cannot hide this.
    with app.state.db.engine.begin() as connection:
        if connection.dialect.name == 'sqlite':
            connection.exec_driver_sql("CREATE TRIGGER reject_revision BEFORE INSERT ON notebook_revisions "
                "BEGIN SELECT RAISE(ABORT, 'PRIVATE_NOTE_SENTINEL private-mailbox@example.invalid PRIVATE_PASSWORD_SENTINEL'); END")
        else:
            connection.exec_driver_sql("""CREATE FUNCTION reject_revision() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'PRIVATE_NOTE_SENTINEL private-mailbox@example.invalid PRIVATE_PASSWORD_SENTINEL'
                  USING ERRCODE='23514'; END $$""")
            connection.exec_driver_sql("CREATE TRIGGER reject_revision BEFORE INSERT ON notebook_revisions "
                "FOR EACH ROW EXECUTE FUNCTION reject_revision()")
    key = str(uuid4())
    body = {'content':content(body=' '.join(SENTINELS)), 'idempotency_key':key}
    with caplog.at_level(logging.DEBUG):
        result = actor.post('/api/notebook/notes', body)
    assert_private_failure(result, caplog, 500)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(notebook.NotebookNote)) == 0
        assert session.scalar(select(func.count()).select_from(notebook.NotebookRevision)) == 0
    with app.state.db.engine.begin() as connection:
        connection.exec_driver_sql('DROP TRIGGER reject_revision' +
            (' ON notebook_revisions' if connection.dialect.name == 'postgresql' else ''))
    retry = actor.post('/api/notebook/notes', body)
    assert retry.status_code == 200
    assert actor.post('/api/notebook/notes', body).json() == retry.json()
    changed = {**body, 'content':content(body='Different content')}
    assert actor.post('/api/notebook/notes', changed).status_code == 409


def test_failed_member_admission_is_sanitized_outside_the_router(system, caplog, monkeypatch):
    app, actor = system
    def unavailable(*args, **kwargs):
        raise OperationalError('SELECT PRIVATE_NOTE_SENTINEL', SENTINELS,
                               RuntimeError(' '.join(SENTINELS)))
    with monkeypatch.context() as patch:
        patch.setattr(beta_access, 'browser_account', unavailable)
        with caplog.at_level(logging.DEBUG):
            response = actor.client.get('/api/notebook/notes')
    assert_private_failure(response, caplog, 503)
    assert response.headers['retry-after'] == '2'
    assert actor.client.get('/api/notebook/notes').status_code == 200


def test_engine_diagnostics_hide_bound_parameters(system):
    app, _ = system
    assert app.state.db.engine.hide_parameters is True


def test_a_started_response_stops_without_printing_the_original_driver_error(caplog):
    import asyncio
    import traceback
    from crucible.database_errors import DatabaseErrorBoundary
    sent = []
    async def application(scope, receive, send):
        await send({'type':'http.response.start', 'status':200, 'headers':[]})
        await send({'type':'http.response.body', 'body':b'partial', 'more_body':True})
        raise OperationalError('query', SENTINELS, RuntimeError(' '.join(SENTINELS)))
    async def receive():
        return {'type':'http.request', 'body':b''}
    async def send(message):
        sent.append(message)
    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError, match='Database response interrupted') as caught:
        asyncio.run(DatabaseErrorBoundary(application)({'type':'http', 'path':'/'.join(SENTINELS)}, receive, send))
    assert len(sent) == 2  # No invented second response or successful stream end.
    rendered = ''.join(traceback.format_exception(caught.value))
    for value in SENTINELS:
        assert value not in rendered and value not in caplog.text
