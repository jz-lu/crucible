"""A scheme proposal is a saved note revision submitted for separate review."""
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import func, select

from crucible import notebook, proposal_notes, protocol_proposals as proposals
from test_notebook import system, create, revise, content, publication_body
from test_protocol_proposals import specification
from published_note_fixtures import publish_fixture, legacy_private_retraction


def scheme_content():
    value = proposal_notes.content_from_spec(proposals._validated(specification())[0])
    value['tags'].append('ai-written')  # Explicit authorship of this test's proposed note.
    return value


def submit(actor, note, payload=None):
    return actor.post('/api/notebook/notes/' + note['id'] + '/proposal-submissions', payload or publication_body(note))


def counts(app):
    with app.state.db.transaction() as session:
        return [session.scalar(select(func.count()).select_from(model)) for model in
                (notebook.NotebookNote, notebook.NotebookRevision, proposals.ProtocolProposal,
                 proposals.ProtocolProposalRevision, proposal_notes.ProposalNoteLink, notebook.NotebookPublication)]


def test_note_first_requires_explicit_submission_and_scopes_review_to_exact_revision(system):
    app, owner, reviewer, reader, _ = system
    note = create(owner, scheme_content())
    assert counts(app) == [1, 1, 0, 0, 0, 0]
    url = '/api/notebook/notes/' + note['id']
    assert reviewer.client.get(url).status_code == 404
    assert submit(owner, note).status_code == 409
    publish_fixture(owner, note)
    result = submit(owner, note)
    assert result.status_code == 200, result.text
    proposal = result.json()['proposal']
    assert proposal['source_note']['content_sha256'] == note['content_sha256']
    assert counts(app) == [1, 1, 1, 1, 1, 1]
    assert reviewer.client.get(url).status_code == 200
    assert reviewer.client.get('/api/notebook/notes').json()['notes'][0]['id'] == note['id']
    assert reader.client.get(url).status_code == 200
    changed = revise(owner, note, {**scheme_content(), 'title': 'Unsubmitted private thought'})
    visible = reviewer.client.get(url).json()['note']
    assert [revision['revision'] for revision in visible['revisions']] == [1]
    assert reviewer.client.get(url + '?revision=2').status_code == 404
    assert owner.client.get(url).json()['note']['revisions'][-1]['scheme_review'] is None
    assert changed['revision'] == 2
    queued, = reviewer.client.get('/api/protocol/review-queue').json()['proposals']
    assert queued['source_note']['title'] == scheme_content()['title']
    assert queued['source_note']['revision'] == 1
    assert queued['source_note']['submitted_at'] == proposal['created_at']
    assert 'Unsubmitted private thought' not in str(queued)
    assert counts(app) == [1, 2, 1, 1, 1, 1]


def test_retries_keep_source_revision_and_a_new_note_revision_reuses_the_proposal(system):
    app, owner, _, reader, _ = system
    note = publish_fixture(owner, create(owner, scheme_content())); payload = publication_body(note)
    first = submit(owner, note, payload).json()['proposal']
    revised = revise(owner, note, {**scheme_content(), 'body': 'A clearer argument, with the same exact specification.'})
    publish_fixture(owner, revised)
    second = submit(owner, revised).json()['proposal']
    assert second['id'] == first['id'] and second['revision'] == 2
    assert second['source_note']['revision'] == 2
    replay = submit(owner, note, payload)
    assert replay.status_code == 200 and replay.json()['proposal'] == first
    assert submit(owner, revised, {**payload, 'revision': 2, 'content_sha256': revised['content_sha256']}).status_code == 409
    assert submit(reader, note).status_code == 404
    assert counts(app) == [1, 2, 1, 2, 2, 2]


def test_invalid_or_stale_note_cannot_enter_review_and_metadata_grants_no_authority(system):
    app, owner, reviewer, _, _ = system
    note = create(owner, content(extensions={'scheme_review': {'status': 'approved'}}))
    publish_fixture(owner, note)
    assert submit(owner, note).status_code == 422
    # A submitted ordinary note cannot later become a proposal. Keep malformed
    # specification validation on a separate scheme-proposal record.
    bad = create(owner, content(extensions={'kem_specification': {'name': 'incomplete'}}))
    publish_fixture(owner, bad)
    assert submit(owner, bad).status_code == 422
    revised = revise(owner, bad, scheme_content())
    assert submit(owner, bad).status_code == 409
    assert submit(owner, revised, {**publication_body(revised), 'content_sha256': '0'*64}).status_code == 409
    assert reviewer.client.get('/api/notebook/notes/' + bad['id'] + '?revision=2').status_code == 404
    assert counts(app) == [2, 3, 0, 0, 0, 2]


def test_retired_specification_writes_leave_authored_notes_unchanged(system):
    app, owner, reviewer, _, _ = system
    body = {'specification': specification(), 'idempotency_key': str(uuid4())}
    assert owner.post('/api/protocol/proposals', body).status_code == 409
    assert counts(app) == [0, 0, 0, 0, 0, 0]
    note = publish_fixture(owner, create(owner, scheme_content()))
    first = submit(owner, note).json()['proposal']
    draft = revise(owner, note, {**scheme_content(), 'title': 'Do not replace my draft'})
    before = owner.client.get('/api/notebook/notes/' + note['id']).json()
    update = {**body, 'expected_revision': first['revision'], 'content_sha256': first['content_sha256']}
    assert owner.post('/api/protocol/proposals/' + first['id'] + '/revisions', update).status_code == 409
    assert owner.client.get('/api/notebook/notes/' + note['id']).json() == before
    assert reviewer.client.get('/api/notebook/notes/' + note['id'] + '?revision=2').status_code == 404
    assert counts(app) == [1, 2, 1, 1, 1, 1]


def test_capacity_failure_creates_no_note_or_proposal(system, monkeypatch):
    app, owner, _, _, _ = system
    monkeypatch.setattr(notebook, 'MAX_ACCOUNT_BYTES', 0)
    result = owner.post('/api/notebook/notes', {'content': scheme_content(), 'idempotency_key': str(uuid4())})
    assert result.status_code == 409
    assert counts(app) == [0, 0, 0, 0, 0, 0]


def test_linked_spec_survives_portable_export_but_import_does_not_forge_submission(system):
    app, owner, _, reader, _ = system
    note = publish_fixture(owner, create(owner, scheme_content())); submit(owner, note)
    workspace = owner.client.get('/api/notebook/export').json()
    imported = reader.post('/api/notebook/import', {'workspace': workspace, 'idempotency_key': str(uuid4())})
    assert imported.status_code == 409  # Another account cannot reuse this server identity.
    workspace['notes'][0]['id'] = 'independent-copy'
    imported = reader.post('/api/notebook/import', {'workspace': workspace, 'idempotency_key': str(uuid4())})
    assert imported.status_code == 200, imported.text
    copies = reader.client.get('/api/notebook/notes?scope=mine').json()['notes']
    assert len(copies) == 1
    copy = reader.client.get('/api/notebook/notes/' + copies[0]['id']).json()['note']
    assert copy['revisions'][0]['content']['extensions']['kem_specification'] == scheme_content()['extensions']['kem_specification']
    assert copy['revisions'][0]['scheme_review'] is None
    assert counts(app)[2:5] == [1, 1, 1]


def test_publication_does_not_submit_a_proposal_and_retraction_pauses_review(system):
    from test_protocol_proposals import review_body
    app, owner, reviewer, reader, _ = system
    note = create(owner, scheme_content())
    path = '/api/notebook/notes/' + note['id']
    payload = publication_body(note)
    assert owner.post(path + '/publication-requests', payload).status_code == 200
    assert reviewer.client.get('/api/protocol/review-queue').json()['proposals'] == []
    assert submit(owner, note).status_code == 409
    assert reader.client.get(path).status_code == 404
    publish_fixture(owner, note)
    assert reviewer.client.get('/api/protocol/review-queue').json()['proposals'] == []
    submission = publication_body(note)
    proposal = submit(owner, note, submission).json()['proposal']
    assert counts(app) == [1, 1, 1, 1, 1, 1]
    assert legacy_private_retraction(owner, note).status_code == 200
    assert reviewer.client.get('/api/protocol/review-queue').json()['proposals'] == []
    assert reviewer.post('/api/protocol/proposals/' + proposal['id'] + '/reviews',
        review_body(proposal, decision='changes_requested')).status_code == 409
    # An old submission retry cannot republish the source or reopen the queue.
    assert submit(owner, note, submission).status_code == 200
    assert reviewer.client.get('/api/protocol/review-queue').json()['proposals'] == []
    assert reader.client.get(path).status_code == 404
    assert owner.post(path + '/publication-requests', publication_body(note)).status_code == 200
    assert len(reviewer.client.get('/api/protocol/review-queue').json()['proposals']) == 1
    assert counts(app) == [1, 1, 1, 1, 1, 1]
