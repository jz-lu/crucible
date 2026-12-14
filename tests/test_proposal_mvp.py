"""Published evidence, private feedback, explicit review and simple completion."""
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import proposal_implementation, protocol_proposals, registry, research_reviews
from test_notebook import system, create, content, revise, publication_body
from test_proposal_notes import scheme_content
from test_research_reviews import request_body, decision


def publish(owner, reviewer, note):
    path = '/api/notebook/notes/' + note['id']
    result = owner.post(path + '/publication-requests', publication_body(note))
    assert result.status_code == 200, result.text
    result = reviewer.post(path + '/publication-reviews', {
        **publication_body(note), 'decision':'approved', 'reason':'Publication check of synthetic test evidence.'})
    assert result.status_code == 200, result.text


def submission(owner, note, kind):
    if kind == 'scheme':
        return owner.post('/api/notebook/notes/' + note['id'] + '/proposal-submissions', publication_body(note))
    return owner.post('/api/notebook/research-requests', request_body(note, purpose='general_proposal'))


@pytest.mark.parametrize('kind', ['general', 'scheme'])
def test_proposal_waits_for_published_exact_revision(system, kind):
    app, owner, reviewer, reader, _ = system
    note = create(owner, scheme_content() if kind == 'scheme' else content(extensions={'note_type':'proposal'}))
    assert submission(owner, note, kind).status_code == 409
    path = '/api/notebook/notes/' + note['id']
    assert owner.post(path + '/publication-requests', publication_body(note)).status_code == 200
    assert submission(owner, note, kind).status_code == 409
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(protocol_proposals.ProtocolProposal)) == 0
        assert session.scalar(select(func.count()).select_from(research_reviews.ResearchRequest)) == 0
    assert reviewer.post(path + '/publication-reviews', {
        **publication_body(note), 'decision':'approved', 'reason':'Publish this synthetic fixture.'}).status_code == 200
    result = submission(owner, note, kind)
    assert result.status_code == 200, result.text
    assert reader.client.get(path).status_code == 200
    changed = revise(owner, note, scheme_content() if kind == 'scheme' else content(title='Private changed proposal', extensions={'note_type':'proposal'}))
    assert submission(owner, changed, kind).status_code == 409


def test_legacy_spec_only_writes_cannot_create_private_proposals(system):
    app, owner, *_ = system
    specification = scheme_content()['extensions']['kem_specification']
    result = owner.post('/api/protocol/proposals', {'specification':specification,'idempotency_key':str(uuid4())})
    assert result.status_code == 409 and 'Publish' in result.json()['detail']
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(protocol_proposals.ProtocolProposal)) == 0


def test_general_review_accepts_and_starts_once_then_marks_implemented(system):
    app, owner, reviewer, reader, _ = system
    note = create(owner, content(extensions={'note_type':'proposal'})); publish(owner, reviewer, note)
    submitted = submission(owner, note, 'general')
    assert submitted.status_code == 200, submitted.text
    record = submitted.json()['request']; path = '/api/notebook/research-requests/' + record['id']
    before_registry = dict(registry.CURRENT)
    review = decision(record, start_implementation=True,
        checks={'sources':'not_checked','mathematics':'not_checked','reproduction':'not_checked'},
        findings='PRIVATE_REVIEW_FEEDBACK', limitations='No additional verification claims.')
    assert owner.post(path + '/assessments', review).status_code == 403
    assert reader.client.get(path).status_code == 404
    accepted = reviewer.post(path + '/assessments', review)
    assert accepted.status_code == 200, accepted.text
    progress = accepted.json()['request']['implementation']
    assert progress['status'] == 'in_progress'
    assert reviewer.post(path + '/assessments', review).json()['request']['implementation']['head_event_id'] == progress['head_event_id']
    finish = {'decision_id':progress['decision_id'], 'expected_event_id':progress['head_event_id'],
        'status':'completed', 'summary':'Marked implemented.', 'evidence':[], 'idempotency_key':str(uuid4())}
    endpoint = '/api/proposal-implementations/research/' + record['id'] + '/events'
    assert owner.post(endpoint, finish).status_code == 403
    completed = reviewer.post(endpoint, finish)
    assert completed.status_code == 200, completed.text
    assert completed.json()['implementation']['status'] == 'completed'
    assert reviewer.post(endpoint, finish).json()['event'] == completed.json()['event']
    assert owner.client.get(path).json()['request']['assessment']['findings'] == 'PRIVATE_REVIEW_FEEDBACK'
    assert reader.client.get(path).status_code == 404
    assert registry.CURRENT == before_registry
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(proposal_implementation.ImplementationEvent)) == 2


def test_legacy_private_retraction_pauses_review_and_republication_resumes_it(system):
    from published_note_fixtures import legacy_private_retraction
    _, owner, reviewer, _, _ = system
    note = create(owner, content(extensions={'note_type':'proposal'})); publish(owner, reviewer, note)
    record = submission(owner, note, 'general').json()['request']
    path = '/api/notebook/research-requests/' + record['id']
    assert legacy_private_retraction(owner, note).status_code == 200
    queued = reviewer.client.get('/api/notebook/research-requests?review=true').json()['requests']
    assert record['id'] not in {item['id'] for item in queued}
    assert reviewer.client.get(path).json()['request']['can_review'] is False
    assert reviewer.post(path + '/assessments', decision(record)).status_code == 409
    assert owner.post('/api/notebook/notes/' + note['id'] + '/publication-requests', publication_body(note)).status_code == 200
    assert reviewer.client.get(path).json()['request']['can_review'] is True


def test_author_can_retract_without_a_reason_and_retry_exactly(system):
    _, owner, reviewer, _, _ = system
    note = create(owner, content(extensions={'note_type':'proposal'})); publish(owner, reviewer, note)
    record = submission(owner, note, 'general').json()['request']
    path = '/api/notebook/research-requests/' + record['id'] + '/retraction'
    body = {'packet_sha256':record['packet_sha256'], 'idempotency_key':str(uuid4())}
    assert reviewer.post(path, body).status_code == 404
    first = owner.post(path, body)
    assert first.status_code == 200, first.text
    assert first.json()['request']['retracted'] is True
    assert owner.post(path, body).json()['request']['retraction'] == first.json()['request']['retraction']


@pytest.mark.parametrize('kind', ['general', 'scheme'])
def test_public_proposal_status_and_completed_queue_preserve_private_feedback(system, kind):
    from test_protocol_proposals import review_body
    _, owner, reviewer, reader, _ = system
    note = create(owner, scheme_content() if kind == 'scheme' else content(extensions={'note_type':'proposal'}))
    publish(owner, reviewer, note)
    result = submission(owner, note, kind)
    assert result.status_code == 200, result.text
    record = result.json()['proposal' if kind == 'scheme' else 'request']
    record_path = ('/api/protocol/proposals/' if kind == 'scheme' else '/api/notebook/research-requests/') + record['id']
    note_path = '/api/notebook/notes/' + note['id']

    def public_status(expected, implementation=None):
        detail = reader.client.get(note_path)
        assert detail.status_code == 200, detail.text
        selected = next(rev for rev in detail.json()['note']['revisions'] if rev['revision'] == note['revision'])
        statuses = selected['requests']
        assert len(statuses) == 1
        status = statuses[0]
        assert status['status'] == expected
        assert status['can_read_review'] is False
        assert set(status) <= {'id','kind','status','retracted','test_only_self_review','effective','can_read_review','implementation'}
        if implementation:
            assert status['implementation'] == {'status':implementation}
        for query in ('?summary=true', '?summary=true&proposals_only=true'):
            listed = reader.client.get('/api/notebook/notes' + query)
            assert listed.status_code == 200, listed.text
            listed_note = next(item for item in listed.json()['notes'] if item['id'] == note['id'])
            assert listed_note['proposal_revision']['requests'] == statuses
            assert 'PRIVATE_REVIEW' not in listed.text
        assert 'PRIVATE_REVIEW' not in detail.text
        assert reader.client.get(record_path).status_code == 404

    public_status('submitted')
    source_check = owner.post('/api/notebook/research-requests', request_body(note))
    assert source_check.status_code == 200, source_check.text
    public_status('submitted')  # Source checks and their existence remain private.
    if kind == 'scheme':
        reviewed = reviewer.post(record_path + '/reviews', review_body(record, start_implementation=True,
            notes='PRIVATE_REVIEW_FEEDBACK', evidence='PRIVATE_REVIEW_EVIDENCE'))
    else:
        reviewed = reviewer.post(record_path + '/assessments', decision(record, start_implementation=True,
            findings='PRIVATE_REVIEW_FEEDBACK', limitations='PRIVATE_REVIEW_LIMITATIONS'))
    assert reviewed.status_code == 200, reviewed.text
    progress_kind = 'scheme' if kind == 'scheme' else 'research'
    progress_path = '/api/proposal-implementations/' + progress_kind + '/' + record['id']
    progress = reviewer.client.get(progress_path).json()['implementation']
    expected = 'approved' if kind == 'scheme' else 'recommend'
    public_status(expected, 'in_progress')
    owned = owner.client.get(record_path).json()
    if kind == 'scheme':
        assert 'reviewer' not in owned['reviews'][0]
    else:
        assert 'reviewer' not in owned['request']['assessment']
        assert 'reviewer' not in owner.client.get(record_path + '/feedback').json()['assessment']
    current = owner.client.get(progress_path).json()['implementation']
    assert current['actor'] is None
    assert current['events'][0]['actor'] is None
    assert owner.client.get('/api/proposal-implementations?scope=mine').json()['implementations'][0]['actor'] is None
    requests = owner.client.get(note_path).json()['note']['revisions'][0]['requests']
    pinned = next(row for row in requests if row['id'] == record['id'])
    assert pinned['implementation']['actor'] is None
    queue = reviewer.client.get('/api/proposal-implementations?limit=1').json()
    assert [row['target_id'] for row in queue['implementations']] == [record['id']]

    completed = reviewer.post(progress_path + '/events', {'decision_id':progress['decision_id'],
        'expected_event_id':progress['head_event_id'], 'status':'completed', 'summary':'PRIVATE_REVIEW_COMPLETION',
        'evidence':[], 'idempotency_key':str(uuid4())})
    assert completed.status_code == 200, completed.text
    public_status(expected, 'completed')
    updated = owner.client.get(progress_path).json()['implementation']
    assert updated['events'][0]['actor'] is None
    assert updated['actor'] == updated['events'][1]['actor']
    assert updated['actor']['handle']
    assert reader.client.get(progress_path).status_code == 404
    assert reviewer.client.get('/api/proposal-implementations?limit=1').json() == {'implementations':[], 'next_after':None}
    assert owner.client.get('/api/proposal-implementations?scope=mine').json()['implementations'][0]['status'] == 'completed'
    assert owner.client.get(record_path).status_code == 200
    assert 'PRIVATE_REVIEW_FEEDBACK' in owner.client.get(record_path).text
    from published_note_fixtures import legacy_private_retraction
    assert legacy_private_retraction(owner, note).status_code == 200
    assert reader.client.get(note_path).status_code == 404
    assert reader.client.get('/api/notebook/notes?summary=true&proposals_only=true').json()['notes'] == []
