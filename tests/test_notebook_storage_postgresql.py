"""Storage sums, downloads and competing saves on the fixed disposable PG17."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select

from crucible import notebook
from test_notebook import Actor, content, create, publication_body
from test_publication_screening_postgresql import pg_screened
from test_researcher_profiles_postgresql import postgres
from published_note_fixtures import publish_fixture, legacy_private_retraction


@pytest.mark.parametrize('kind', ['scheme', 'research'])
def test_pg_private_note_erasure_preserves_review_fks_and_removes_active_work(pg_screened, kind):
    from test_proposal_implementation import test_deleted_sources_leave_history_but_no_actionable_implementation as check
    s = pg_screened
    check((s.app, s.owner, s.reviewer, s.reader, s.now), kind)


@pytest.mark.parametrize('kind', ['scheme', 'research'])
def test_pg_legacy_private_source_deletion_competes_safely_with_a_new_review(pg_screened, kind):
    from test_notebook_trash import delete
    from test_proposal_notes import scheme_content, submit as scheme_submit
    from test_protocol_proposals import review_body
    from test_research_reviews import submit as research_submit, decision
    s = pg_screened
    note = publish_fixture(s.owner, create(s.owner, scheme_content() if kind == 'scheme' else content()))
    if kind == 'scheme':
        response = scheme_submit(s.owner, note, publication_body(note,
            screening_consent=True, screening_policy_id=s.policy.id))
        assert response.status_code == 200, response.text
        record = response.json()['proposal']
        path, payload = '/api/protocol/proposals/' + record['id'] + '/reviews', review_body(record)
    else:
        record = research_submit(s.owner, note, purpose='procedure')
        path, payload = '/api/notebook/research-requests/' + record['id'] + '/assessments', decision(record)
    # Existing private retractions remain private/deletable. New published
    # records use terminal author withdrawal and are never physically erased.
    legacy_private_retraction(s.owner, note)
    barrier = Barrier(2, timeout=10)
    def operation(identifier, action):
        actor = Actor(s.app, identifier)
        try:
            barrier.wait()
            return action(actor).status_code
        finally:
            actor.client.close()
    with ThreadPoolExecutor(max_workers=2) as executor:
        removing = executor.submit(operation, s.owner.identifier, lambda actor: delete(actor, note))
        reviewing = executor.submit(operation, s.reviewer.identifier, lambda actor: actor.post(path, payload))
        assert removing.result(timeout=20) == 200
        assert reviewing.result(timeout=20) in (200, 409)
    assert s.owner.client.get('/api/notebook/notes/' + note['id']).status_code == 410
    with s.db.transaction() as session:
        revisions = session.scalars(select(notebook.NotebookRevision).where(notebook.NotebookRevision.note_id == note['id'])).all()
        assert all(revision.content == {} for revision in revisions)


def test_pg_storage_and_complete_readonly_download(pg_screened):
    system = pg_screened
    saved = create(system.owner, content(body='Unicode research: λ 数学'))
    used = system.owner.client.get('/api/notebook/storage').json()['used_bytes']
    assert 0 < used < 256 * 1024 * 1024
    # An older process may insert the rolling-deploy default. Count its payload
    # in SQL rather than letting that row bypass the allowance.
    with system.db.transaction(write=True) as session:
        row = session.scalar(select(notebook.NotebookRevision).where(notebook.NotebookRevision.note_id == saved['id']))
        row.storage_bytes = 0
    assert system.owner.client.get('/api/notebook/storage').json()['used_bytes'] >= used
    response = system.owner.client.get('/api/notebook/export?download=true')
    assert response.status_code == 200, response.text[:200]
    assert response.json()['notes'][0]['revisions'][0]['body'] == 'Unicode research: λ 数学'
    assert response.headers['x-crucible-note-count'] == '1'


def test_pg_competing_new_notes_cannot_both_spend_the_remaining_allowance(pg_screened, monkeypatch):
    system = pg_screened
    value = content(body='One remaining note-sized allocation.')
    create(system.owner, value)
    used = system.owner.client.get('/api/notebook/storage').json()['used_bytes']
    monkeypatch.setattr(notebook, 'MAX_ACCOUNT_BYTES', 2 * used)
    barrier = Barrier(2, timeout=10)
    def save():
        actor = Actor(system.app, system.owner.identifier)
        try:
            barrier.wait()
            return actor.post('/api/notebook/notes', {'content': value, 'idempotency_key': str(uuid4())}).status_code
        finally:
            actor.client.close()
    with ThreadPoolExecutor(max_workers=2) as executor:
        tasks = [executor.submit(save) for _ in range(2)]
        assert sorted(task.result(timeout=20) for task in tasks) == [200, 409]
    assert system.owner.client.get('/api/notebook/storage').json()['used_bytes'] == 2 * used
