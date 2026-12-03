"""Published preconditions for tests of review (not screening) behavior.

Publication/consent itself is exercised end to end in the screening and MVP
suites. These fixtures use the real publication-request route, then seed an
independent human approval so review tests need no additional reviewer account.
"""
from uuid import uuid4

from sqlalchemy import select

from crucible import notebook
from crucible.db import User
from test_notebook import publication_body


def publish_fixture(actor, note):
    if note['id'].startswith('curated:'):
        return note
    app = actor.client.app
    assert app.state.settings.publication_screening_mode == "disabled"
    with app.state.db.transaction() as session:
        existing = session.scalar(select(notebook.NotebookPublication.id).join(
            notebook.NotebookRevision, notebook.NotebookRevision.id == notebook.NotebookPublication.revision_id
        ).where(notebook.NotebookRevision.note_id == note['id'],
                notebook.NotebookRevision.revision == note['revision'],
                notebook.publication_screening.approved_clause()))
    if existing:
        return note
    response = actor.post('/api/notebook/notes/' + note['id'] + '/publication-requests', publication_body(note))
    assert response.status_code == 200, response.text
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
