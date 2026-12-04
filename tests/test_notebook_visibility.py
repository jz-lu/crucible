"""Retained pre-withdrawal privacy receipts keep their original promises."""
from sqlalchemy import func, select
from uuid import uuid4

from crucible import notebook, notebook_visibility
from crucible.publication_screening_models import ScreeningAttempt, ScreeningJob
from test_notebook import system, approve, create, publication_body, request_publication
from test_notebook_moderation import endpoint, shared, withdraw
from test_research_reviews import submit
from test_publication_screening_integration import screened, configure, request, run, SyntheticProvider, counts
from published_note_fixtures import legacy_private_retraction


def retract(owner, saved, body=None):
    return legacy_private_retraction(owner, saved, body)


def test_approved_visibility_toggles_keep_review_content_and_old_retry_intents(system):
    app, owner, reviewer, reader, _ = system
    saved = shared(owner, reviewer)
    before = owner.client.get(endpoint(saved)).json()['note']['revisions'][0]
    hide, show = publication_body(saved), publication_body(saved)
    assert retract(owner, saved, hide).status_code == 200
    assert reader.client.get(endpoint(saved)).status_code == 404
    response = owner.post(endpoint(saved) + '/publication-requests', show)
    assert response.status_code == 200, response.text
    current = response.json()['note']
    assert current['revision_count'] == 1
    assert current['revisions'][0]['content'] == before['content']
    assert current['revisions'][0]['publication'] == before['publication']
    assert current['publication_status'] == 'approved'
    assert reader.client.get(endpoint(saved)).status_code == 200
    assert retract(owner, saved, hide).status_code == 200  # Lost old response, not a new action.
    assert reader.client.get(endpoint(saved)).status_code == 200
    assert retract(owner, saved).status_code == 200
    assert owner.post(endpoint(saved) + '/publication-requests', show).status_code == 200
    assert reader.client.get(endpoint(saved)).status_code == 404  # Old restore cannot override a newer hide.
    assert owner.post(endpoint(saved) + '/publication-requests', {**show,'content_sha256':'e'*64}).status_code == 409
    assert withdraw(reviewer, saved).status_code == 200
    assert owner.post(endpoint(saved) + '/publication-requests', publication_body(saved)).status_code == 409
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(notebook.NotebookRevision)) == 1
        assert session.scalar(select(func.count()).select_from(notebook_visibility.VisibilityChange)) == 3


def test_retraction_withholds_frozen_third_party_packet_and_search(system):
    _, owner, reviewer, reader, _ = system
    saved = shared(owner, reviewer)
    packet = submit(reader, saved)
    assert retract(owner, saved).status_code == 200
    assert reader.client.get('/api/notebook/notes?q=Sensitive').json()['notes'] == []
    assert reader.client.get('/api/notebook/notes?tag=sensitive-fixture').json()['notes'] == []
    result = reader.client.get('/api/notebook/research-requests/' + packet['id'])
    assert result.status_code == 200 and result.json()['request']['withdrawn_source'] is True
    assert 'Sensitive fixture' not in result.text


def test_queued_retracted_request_waits_and_resumes_same_revision(screened):
    configure(screened)
    saved = create(screened.owner)
    assert request(screened.owner, saved).status_code == 200
    assert retract(screened.owner, saved).status_code == 200
    provider = SyntheticProvider()
    run(screened, provider)
    assert provider.inputs == []
    assert screened.reader.client.get(endpoint(saved)).status_code == 404
    assert screened.reviewer.client.get('/api/notebook/review-queue').json()['notes'] == []
    assert request(screened.owner, saved).status_code == 200
    run(screened, provider)
    assert len(provider.inputs) == 1
    assert screened.reader.client.get(endpoint(saved)).status_code == 200
    assert counts(screened, (ScreeningJob, ScreeningAttempt)) == {'publication_screening_jobs':1,'publication_screening_attempts':1}


def test_inflight_approval_stays_private_then_can_be_restored_without_another_call(screened):
    configure(screened)
    saved = create(screened.owner)
    assert request(screened.owner, saved).status_code == 200
    def hide():
        assert retract(screened.owner, saved).status_code == 200
    provider = SyntheticProvider(callback=hide)
    run(screened, provider)
    assert len(provider.inputs) == 1
    own = screened.owner.client.get(endpoint(saved)).json()['note']
    assert own['publication_status'] == 'private'
    assert own['revisions'][0]['publication']['decision'] == 'approved'
    assert screened.reader.client.get(endpoint(saved)).status_code == 404
    assert request(screened.owner, saved).status_code == 200
    assert screened.reader.client.get(endpoint(saved)).status_code == 200
    assert screened.owner.client.get(endpoint(saved)).json()['note']['revision_count'] == 1
    assert counts(screened, (ScreeningJob, ScreeningAttempt)) == {'publication_screening_jobs':1,'publication_screening_attempts':1}


def test_restored_historical_shadow_review_keeps_its_result_without_repeated_screening(screened):
    configure(screened, mode='shadow')
    saved = create(screened.owner)
    assert request(screened.owner, saved).status_code == 200
    provider = SyntheticProvider(flagged=True)
    assert run(screened, provider)['status'] == 'human_review'
    assert retract(screened.owner, saved).status_code == 200
    assert request(screened.owner, saved).status_code == 200
    run(screened, provider)
    assert len(provider.inputs) == 1
    assert counts(screened, (ScreeningJob, ScreeningAttempt)) == {'publication_screening_jobs':1,'publication_screening_attempts':1}
    assert screened.reader.client.get(endpoint(saved)).status_code == 404


def test_legacy_unscreened_request_requires_current_consent_and_queues_on_resubmission(screened):
    configure(screened)
    saved = create(screened.owner)
    # A pre-automation pending request has a publication record but no job or
    # processing consent. Reopening it must not silently leave it unprocessed.
    with screened.app.state.db.transaction(write=True) as session:
        revision = session.scalar(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == saved['id']))
        session.add(notebook.NotebookPublication(id=str(uuid4()), revision_id=revision.id,
            author_id=screened.owner.identifier, requested_at=screened.now[0],
            idempotency_key=str(uuid4()), request_sha256=notebook._hash({'note_id':saved['id'],
                'revision':saved['revision'], 'content_sha256':saved['content_sha256']}), test_only_self_review=False))
    assert retract(screened.owner, saved).status_code == 200
    assert screened.owner.post(endpoint(saved) + '/publication-requests', publication_body(saved)).status_code == 422
    assert counts(screened, (ScreeningJob, ScreeningAttempt)) == {'publication_screening_jobs':0,'publication_screening_attempts':0}
    assert request(screened.owner, saved).status_code == 200
    provider = SyntheticProvider()
    run(screened, provider)
    assert len(provider.inputs) == 1
    assert screened.reader.client.get(endpoint(saved)).status_code == 200


def test_legacy_cancelled_request_can_resume_and_old_cancel_retry_cannot_cancel_it(screened):
    configure(screened)
    saved = create(screened.owner)
    assert request(screened.owner, saved).status_code == 200
    cancel = publication_body(saved)
    route = endpoint(saved) + '/publication-cancellations'
    first = screened.owner.post(route, cancel)
    assert first.status_code == 200
    assert request(screened.owner, saved).status_code == 200
    assert screened.owner.post(route, cancel).json() == first.json()
    provider = SyntheticProvider(); run(screened, provider)
    assert len(provider.inputs) == 1
    assert screened.reader.client.get(endpoint(saved)).status_code == 200
    assert screened.owner.client.get(endpoint(saved)).json()['note']['revision_count'] == 1
