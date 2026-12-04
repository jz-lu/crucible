"""Combined author intent remains pinned, durable and publication-gated."""
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import notebook, protocol_proposals, research_reviews
from test_notebook import system, create, content, revise, publication_body
from test_proposal_notes import scheme_content
from test_research_reviews import decision
from test_publication_screening_integration import screened, configure, run, SyntheticProvider


def proposal_content(kind):
    return scheme_content() if kind == 'scheme' else content(extensions={'note_type':'proposal', 'proposal_kind':'general_proposal'})


def combined(actor, note, body=None):
    return actor.post('/api/notebook/notes/' + note['id'] + '/publish-and-submit', body or publication_body(note))


def counts(app):
    with app.state.db.transaction() as session:
        return tuple(session.scalar(select(func.count()).select_from(model)) for model in
            (notebook.NotebookPublication, protocol_proposals.ProtocolProposal, research_reviews.ResearchRequest))


@pytest.mark.parametrize('kind', ['general', 'scheme'])
def test_combined_action_survives_reload_but_cannot_be_reviewed_before_publication(system, kind):
    app, owner, reviewer, reader, _ = system
    note = create(owner, proposal_content(kind))
    body = publication_body(note)
    response = combined(owner, note, body)
    assert response.status_code == 200, response.text
    expected = (1, 1, 0) if kind == 'scheme' else (1, 0, 1)
    assert counts(app) == expected
    assert combined(owner, note, body).status_code == 200
    assert combined(owner, note).status_code == 200  # A second click, new key.
    assert counts(app) == expected
    path = '/api/notebook/notes/' + note['id']
    saved = owner.client.get(path).json()['note']
    request = saved['revisions'][-1]['requests'][0]
    assert request['review_available'] is False
    assert reader.client.get(path).status_code == 404
    if kind == 'general':
        queue = reviewer.client.get('/api/notebook/research-requests?review=true').json()['requests']
        assert not queue
        record_path = '/api/notebook/research-requests/' + request['id']
        record = reviewer.client.get(record_path).json()['request']
        assert record['can_review'] is False
        assert reviewer.post(record_path + '/assessments', decision(record)).status_code == 409
    approved = reviewer.post(path + '/publication-reviews', {**publication_body(note),
        'decision':'approved', 'reason':'Publication screen passed on the exact synthetic revision.'})
    assert approved.status_code == 200, approved.text
    visible = owner.client.get(path).json()['note']['revisions'][-1]
    assert visible['requests'][0]['id'] == request['id']
    assert visible['requests'][0]['review_available'] is True
    if kind == 'general':
        assert reviewer.client.get(record_path).json()['request']['can_review'] is True
        assert len(reviewer.client.get('/api/notebook/research-requests?review=true').json()['requests']) == 1
    changed = revise(owner, note, {**proposal_content(kind), 'title':'New private revision'})
    assert changed['revision'] == 2
    assert combined(owner, note, body).status_code == 200  # Exact old retry.
    assert counts(app) == expected
    assert not owner.client.get(path).json()['note']['revisions'][-1]['requests']


@pytest.mark.parametrize('kind', ['general', 'scheme'])
def test_publication_alone_does_not_submit_and_pending_publication_can_add_submission(system, kind):
    app, owner, *_ = system
    note = create(owner, proposal_content(kind))
    assert owner.post('/api/notebook/notes/' + note['id'] + '/publication-requests', publication_body(note)).status_code == 200
    assert counts(app) == (1, 0, 0)
    result = combined(owner, note)
    assert result.status_code == 200, result.text
    assert counts(app) == ((1, 1, 0) if kind == 'scheme' else (1, 0, 1))


@pytest.mark.parametrize('kind', ['general', 'scheme'])
def test_combined_action_preserves_ownership_stale_revision_and_screening_decisions(system, kind):
    app, owner, reviewer, reader, _ = system
    note = create(owner, proposal_content(kind))
    assert combined(reader, note).status_code == 404
    assert combined(owner, note, {**publication_body(note), 'content_sha256':'a' * 64}).status_code == 409
    changed = revise(owner, note, {**proposal_content(kind), 'title':'Edited proposal'})
    assert combined(owner, note).status_code == 409
    assert counts(app) == (0, 0, 0)
    result = combined(owner, changed)
    assert result.status_code == 200, result.text
    path = '/api/notebook/notes/' + note['id']
    refused = reviewer.post(path + '/publication-reviews', {**publication_body(changed),
        'decision':'changes_requested', 'reason':'Fix the synthetic publication concern.'})
    assert refused.status_code == 200, refused.text
    assert combined(owner, changed).status_code == 409
    assert owner.client.get(path).json()['note']['revisions'][-1]['requests'][0]['review_available'] is False


@pytest.mark.parametrize('value', [content(), content(extensions={'note_type':'scheme-proposal'}),
    content(extensions={'note_type':'scheme-proposal', 'kem_specification':{'invalid':True}})])
def test_invalid_proposals_never_partially_publish(system, value):
    app, owner, *_ = system
    note = create(owner, value)
    assert combined(owner, note).status_code == 422
    assert counts(app) == (0, 0, 0)


def test_reused_general_request_key_rolls_back_the_new_publication(system):
    app, owner, *_ = system
    first, second = (create(owner, proposal_content('general')) for _ in range(2))
    key = str(uuid4())
    assert combined(owner, first, {**publication_body(first), 'idempotency_key':key}).status_code == 200
    assert combined(owner, second, {**publication_body(second), 'idempotency_key':key}).status_code == 409
    assert counts(app) == (1, 0, 1)


@pytest.mark.parametrize('flagged', [False, True])
def test_automatic_screening_unlocks_only_the_explicitly_submitted_proposal(screened, flagged):
    configure(screened)
    note = create(screened.owner, proposal_content('general'))
    notice = screened.owner.client.get('/api/notebook/publication-policy').json()
    body = publication_body(note, screening_consent=True, screening_policy_id=notice['policy_id'])
    assert combined(screened.owner, note, {**body, 'screening_consent':False}).status_code == 422
    assert counts(screened.app) == (0, 0, 0)
    result = combined(screened.owner, note, body)
    assert result.status_code == 200, result.text
    identity = result.json()['note']['revisions'][-1]['requests'][0]['id']
    run(screened, SyntheticProvider(flagged=flagged))
    read = screened.owner.client.get('/api/notebook/notes/' + note['id']).json()['note']['revisions'][-1]
    assert read['requests'][0]['id'] == identity
    assert read['requests'][0]['review_available'] is (not flagged)
    assert read['publication_status'] == ('changes_requested' if flagged else 'approved')
    assert counts(screened.app) == (1, 0, 1)


def test_pending_review_cannot_run_after_publication_cancellation(system):
    app, owner, reviewer, *_ = system
    note = create(owner, proposal_content('general'))
    result = combined(owner, note)
    assert result.status_code == 200, result.text
    path = '/api/notebook/notes/' + note['id']
    request = result.json()['note']['revisions'][-1]['requests'][0]
    cancel = owner.post(path + '/publication-cancellations', publication_body(note))
    assert cancel.status_code == 200, cancel.text
    record = reviewer.client.get('/api/notebook/research-requests/' + request['id']).json()['request']
    assert record['can_review'] is False
    assert reviewer.post('/api/notebook/research-requests/' + request['id'] + '/assessments', decision(record)).status_code == 409
