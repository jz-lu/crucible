"""Retired specification writes still resolve exact historical receipts."""
from uuid import uuid4

from sqlalchemy import select

from crucible import protocol_proposals as proposals
from published_note_fixtures import legacy_scheme_fixture
from test_notebook import system, create
from test_proposal_notes import scheme_content
from test_protocol_proposals import digest


def test_legacy_initial_and_revision_receipts_replay_without_new_private_writes(system):
    app, owner, *_ = system
    original = legacy_scheme_fixture(owner, create(owner, scheme_content()))
    with app.state.db.transaction() as session:
        record = session.get(proposals.ProtocolProposal, original['id'])
        initial_key = record.idempotency_key
    initial = {'specification':original['specification'], 'idempotency_key':initial_key}
    result = owner.post('/api/protocol/proposals', initial)
    assert result.status_code == 200, result.text
    assert result.json()['proposal'] == original
    assert owner.post('/api/protocol/proposals', {**initial,'idempotency_key':str(uuid4())}).status_code == 409

    specification = {**original['specification'],'summary':'Historical second revision, seeded as already committed.'}
    revision_key = str(uuid4())
    payload = {'specification':specification,'expected_revision':1,
               'content_sha256':original['content_sha256'],'idempotency_key':revision_key}
    checksum = digest(specification)
    with app.state.db.transaction(write=True) as session:
        record = session.get(proposals.ProtocolProposal, original['id'])
        record.revision = 2; record.specification = specification; record.content_sha256 = checksum
        session.add(proposals.ProtocolProposalRevision(id=str(uuid4()),proposal_id=record.id,revision=2,
            created_at=app.state.clock(),idempotency_key=revision_key,content_sha256=checksum,specification=specification,
            request_sha256=digest({'expected_revision':1,'content_sha256':original['content_sha256'],
                                   'new_content_sha256':checksum})))
    path = '/api/protocol/proposals/' + original['id'] + '/revisions'
    retry = owner.post(path, payload)
    assert retry.status_code == 200, retry.text
    assert retry.json()['proposal']['revision'] == 2
    assert owner.post(path, payload).json() == retry.json()
    assert owner.post(path, {**payload,'idempotency_key':str(uuid4())}).status_code == 409
    assert owner.post(path, {**payload,'specification':{**specification,'summary':'Changed under an old key.'}}).status_code == 409
    assert owner.post('/api/protocol/proposals', initial).json()['proposal']['revision'] == 1
    with app.state.db.transaction() as session:
        assert len(session.scalars(select(proposals.ProtocolProposalRevision)).all()) == 2
