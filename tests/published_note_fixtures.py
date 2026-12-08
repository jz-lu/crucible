"""Published preconditions for tests of review (not screening) behavior.

These fixtures use the real publication-request route. Portable manual fixtures
seed an independent human approval; automatic fixtures run the real worker with
a synthetic provider, including its consent and immutable receipt checks.
"""
from uuid import uuid4
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import select

from crucible import notebook
from crucible.db import User
from test_notebook import publication_body


@contextmanager
def historical_private_links():
    """Seed pre-policy citations solely for historical read/erasure tests.

    New mutation tests must use the real validator. Keep this scope around
    fixture creation only; today's reads, deletion and publication are real.
    """
    with patch('crucible.notebook_link_policy.validate', lambda *args, **kwargs: None), \
            patch('crucible.notebook_link_policy.require_published', lambda *args, **kwargs: None):
        yield


def legacy_private_retraction(actor, note, body=None):
    """Retain pre-withdrawal privacy history; never exercise a new hide action.

    Used only by compatibility/storage tests which explicitly need an old
    make-private receipt. New author flows use author-withdrawals instead.
    """
    from crucible import notebook_visibility
    body = body or publication_body(note)
    commitment = notebook._hash({'note_id': note['id'], 'revision': body['revision'],
        'content_sha256': body['content_sha256'], 'action': 'retract-note-publications'})
    with actor.app.state.db.transaction(write=True) as session:
        saved = session.get(notebook.NotebookNote, note['id'])
        if not notebook_visibility.replay(session, actor.identifier, body['idempotency_key'], commitment):
            assert saved.author_id == actor.identifier
            publications = session.scalars(select(notebook.NotebookPublication).join(notebook.NotebookRevision,
                notebook.NotebookRevision.id == notebook.NotebookPublication.revision_id)
                .where(notebook.NotebookRevision.note_id == saved.id)).all()
            notebook_visibility.record(session, saved, publications, private=True,
                key=body['idempotency_key'], commitment=commitment, now=actor.app.state.clock())
    return actor.post('/api/notebook/notes/' + note['id'] + '/publication-retractions', body)


def publish_fixture(actor, note):
    if note['id'].startswith('curated:'):
        return note
    app = actor.client.app
    with app.state.db.transaction() as session:
        existing = session.scalar(select(notebook.NotebookPublication.id).join(
            notebook.NotebookRevision, notebook.NotebookRevision.id == notebook.NotebookPublication.revision_id
        ).where(notebook.NotebookRevision.note_id == note['id'],
                notebook.NotebookRevision.revision == note['revision'],
                notebook.publication_screening.approved_clause()))
    if existing:
        return note
    mode = app.state.settings.publication_screening_mode
    assert mode in {'disabled', 'automatic'}
    payload = publication_body(note)
    if mode == 'automatic':
        from crucible import publication_screening_worker as worker
        payload.update(screening_consent=True, screening_policy_id=worker.policy_for(app.state.settings).id)
    response = actor.post('/api/notebook/notes/' + note['id'] + '/publication-requests', payload)
    assert response.status_code == 200, response.text
    if mode == 'automatic':
        from test_publication_screening_integration import SyntheticProvider
        worker.run_once(app.state.db, app.state.settings, SyntheticProvider(), clock=app.state.clock)
        result = actor.client.get('/api/notebook/notes/' + note['id']).json()['note']
        assert next(row for row in result['revisions'] if row['revision'] == note['revision'])['publication_status'] == 'approved'
        return result
    with app.state.db.transaction(write=True) as session:
        publication = session.scalar(select(notebook.NotebookPublication).join(
            notebook.NotebookRevision, notebook.NotebookRevision.id == notebook.NotebookPublication.revision_id
        ).where(notebook.NotebookRevision.note_id == note['id'], notebook.NotebookRevision.revision == note['revision']))
        reviewer = session.scalar(select(User).where(User.id != publication.author_id))
        if reviewer is None:
            reviewer = User(id=str(uuid4()), handle='publication_fixture', password_hash=None, created_at=app.state.clock())
            session.add(reviewer); session.flush()
        publication.decision = 'approved'
        publication.decision_source = 'human'
        publication.reviewer_id = reviewer.id
        publication.reviewed_at = app.state.clock()
        publication.reason = 'Synthetic publication precondition for review tests.'
        publication.test_only_self_review = False
    return note


def legacy_scheme_fixture(actor, note):
    """Seed a pre-publication-first record to check historical privacy/retries."""
    from crucible import proposal_notes, protocol_proposals as proposals
    app = actor.client.app
    with app.state.db.transaction(write=True) as session:
        source = session.get(notebook.NotebookNote, note['id'])
        revision = session.scalar(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == source.id, notebook.NotebookRevision.revision == note['revision']))
        spec, digest = proposals._validated(revision.content['extensions']['kem_specification'])
        record = proposals.ProtocolProposal(id=str(uuid4()), author_id=source.author_id,
            created_at=app.state.clock(), idempotency_key=str(uuid4()), revision=1,
            status='submitted', content_sha256=digest, specification=spec)
        session.add(record); session.flush()
        frozen = proposals.ProtocolProposalRevision(id=str(uuid4()), proposal_id=record.id, revision=1,
            created_at=app.state.clock(), idempotency_key=str(uuid4()), request_sha256=digest,
            content_sha256=digest, specification=spec)
        session.add(frozen); session.flush()
        proposal_notes.link_revision(session, record, frozen, source, revision, app.state.clock(), origin='notebook')
        identifier = record.id
    return actor.client.get('/api/protocol/proposals/' + identifier).json()['proposal']
