"""Reviewer-only completion preserves exact evidence, fairness and atomic awards."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import beta_access
from crucible.bounty_models import BountyAllowanceEvent, BountyAward, BountyDecision, BountySubmission, BountyTask
from test_bounties import (system, assess, available, body, boost, create, decision,
                          opened, post, published, request, submit, historical_decision, historical_partial)


def decision_path(value, submission_id=None):
    return '/api/bounties/' + value['bounty']['id'] + '/submissions/' + (submission_id or value['receipt']['submission_id']) + '/decisions'


def test_independent_review_completes_without_poster_and_replay_has_one_award(system):
    app, owner, reviewer, solver, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    path = decision_path(value)
    payload = body(value, kind='pipeline', decision='approved', reason='Independent exact-evidence evaluation.')
    result = post(reviewer, path, payload)
    assert result['bounty']['status'] == 'completed'
    assert result['bounty']['award']['user_id'] == solver.identifier
    assert result['bounty']['award']['points'] == 100
    assert post(reviewer, path, payload)['receipt'] == result['receipt']
    with app.state.db.transaction() as session:
        award = session.get(BountyAward, value['bounty']['id'])
        assert award.poster_decision_id is None
        assert session.get(BountyDecision, award.pipeline_decision_id).actor_id == reviewer.identifier
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 1
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'poster')) == 0


def test_poster_mutation_is_retired_and_only_independent_review_controls_are_offered(system):
    app, owner, reviewer, solver, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    task_path = '/api/bounties/' + value['bounty']['id']
    for actor in (owner, solver, reviewer):
        rows = actor.client.get(task_path).json()['bounty']['submissions']
        if actor is owner:
            assert rows == []
            continue
        capabilities = rows[0]['capabilities']
        assert capabilities['accept'] is False and capabilities['reject'] is False
        assert capabilities['qualify'] == (actor is reviewer)
    for choice in ('approved', 'declined'):
        post(owner, decision_path(value), body(value, kind='poster', decision=choice, reason='Legacy client request.'), 410)
    with app.state.db.transaction() as session:
        assert session.get(BountyTask, value['bounty']['id']).version == value['bounty']['version']
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'poster')) == 0


@pytest.mark.parametrize('choice', ['approved', 'declined'])
def test_configured_reviewer_can_assess_another_authors_solution_to_their_bounty(system, choice):
    app, outsider, poster, solver, _, reviewer2, _ = system
    value = decision(reviewer2, request(poster, create(poster)))
    value = submit(solver, value, published(solver, reviewer2))
    path = '/api/bounties/' + value['bounty']['id']
    detail = poster.client.get(path).json()['bounty']
    assert detail['submissions'][0]['capabilities']['qualify'] is True
    queue = poster.client.get('/api/bounties/review-queue', params={'kind': 'solutions'}).json()
    assert value['bounty']['id'] in [item['id'] for item in queue['bounties']]
    payload = body(value, kind='pipeline', decision=choice, reason='Private assessment of another author’s exact evidence.')
    result = post(poster, decision_path(value), payload)
    assert post(poster, decision_path(value), payload)['receipt'] == result['receipt']
    assert result['bounty']['status'] == ('completed' if choice == 'approved' else 'open')
    assert result['bounty']['submissions'][0]['status'] == ('awarded' if choice == 'approved' else 'declined')
    assert solver.client.get(path).json()['bounty']['submissions'][0]['pipeline_decision']['reason'] == payload['reason']
    public = outsider.client.get(path).json()['bounty']
    assert public['submissions'] == [] and public['pending_claim_count'] is None
    with app.state.db.transaction() as session:
        review = session.get(BountyDecision, result['receipt']['decision_id'])
        assert review.actor_id == poster.identifier and review.kind == 'pipeline'
        assert review.evidence_sha256 == value['bounty']['submissions'][0]['contribution_note']['content_sha256']
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'pipeline')) == 1
        assert session.scalar(select(func.count()).select_from(BountyAward)) == (1 if choice == 'approved' else 0)
        if choice == 'approved':
            award = session.get(BountyAward, value['bounty']['id'])
            assert award.user_id == solver.identifier and award.points == 100
            assert award.pipeline_decision_id == review.id and award.poster_decision_id is None


@pytest.mark.parametrize('also_poster', [False, True])
@pytest.mark.parametrize('choice', ['approved', 'declined'])
def test_configured_reviewer_cannot_review_their_own_solution(system, also_poster, choice):
    app, _, reviewer, _, _, solver, _ = system
    value = decision(reviewer, request(solver, create(solver))) if also_poster else opened(system)
    value = submit(solver, value, published(solver, reviewer))
    path = '/api/bounties/' + value['bounty']['id']
    assert solver.client.get(path).json()['bounty']['submissions'][0]['capabilities']['qualify'] is False
    post(solver, decision_path(value), body(value, kind='pipeline', decision=choice, reason='Self review.'), 403)
    with app.state.db.transaction() as session:
        assert session.get(BountyTask, value['bounty']['id']).version == value['bounty']['version']
        assert session.get(BountySubmission, value['receipt']['submission_id']).status == 'pending'
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'pipeline')) == 0


@pytest.mark.parametrize('choice', ['approved', 'changes_requested', 'declined'])
def test_configured_reviewer_still_cannot_admit_their_own_bounty(system, choice):
    app, _, poster, *_ = system
    value = request(poster, create(poster))
    task = value['bounty']
    assert task['capabilities']['review_admission'] is False
    post(poster, '/api/bounties/' + task['id'] + '/admission-decisions', body(value,
        terms_sha256=task['terms_sha256'], decision=choice, reason='Self review.',
        checks=dict(scope=True, verification=True, duplicates=True, ownership=True)), 403)
    with app.state.db.transaction() as session:
        stored = session.get(BountyTask, task['id'])
        assert stored.status == 'pending' and stored.version == task['version']
        assert session.scalar(select(func.count()).select_from(BountyDecision)) == 0


def test_poster_review_settles_later_solution_only_after_earlier_claim_is_resolved(system):
    _, _, poster, solver, supporter, reviewer2, _ = system
    value = decision(reviewer2, request(poster, create(poster)))
    value = submit(solver, value, published(solver, reviewer2))
    first = value['receipt']['submission_id']
    value = submit(supporter, value, published(supporter, reviewer2))
    second = value['receipt']['submission_id']
    post(poster, decision_path(value, second), body(value, kind='pipeline', decision='approved', reason='Out of order.'), 409)
    value = assess(poster, value, 'pipeline', 'declined', submission_id=first)
    assert value['bounty']['status'] == 'open' and value['bounty']['award'] is None
    value = assess(poster, value, 'pipeline', submission_id=second)
    assert value['bounty']['status'] == 'completed'
    assert value['bounty']['award']['submission_id'] == second
    assert value['bounty']['award']['user_id'] == supporter.identifier


def test_ordered_review_awards_immediately_and_refunds_only_late_boosts(system):
    app, owner, reviewer, solver, supporter, funder, _ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    first = value['receipt']['submission_id']
    value = boost(funder, value, 3)
    value = submit(supporter, value, published(supporter, reviewer))
    second = value['receipt']['submission_id']
    value = boost(reviewer, value)
    value = assess(reviewer, value, 'pipeline', 'declined', submission_id=first)
    assert value['bounty']['status'] == 'open' and value['bounty']['award'] is None
    assert available(funder) == 7 and available(reviewer) == 9
    value = assess(reviewer, value, 'pipeline', submission_id=second)
    assert value['bounty']['status'] == 'completed'
    assert value['bounty']['award']['submission_id'] == second
    assert value['bounty']['award']['points'] == 400 and available(funder) == 7 and available(reviewer) == 10
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAllowanceEvent).where(BountyAllowanceEvent.kind == 'refund')) == 1


def test_single_reviewer_award_cannot_convert_winners_own_funding_to_points(system):
    _, _, reviewer, solver, supporter, *_ = system
    value = boost(solver, opened(system), 2)
    value = submit(solver, value, published(solver, reviewer))
    claim = value['receipt']['submission_id']
    value = boost(supporter, value)
    result = assess(reviewer, value, 'pipeline', submission_id=claim)
    assert result['bounty']['award']['points'] == 100
    assert available(solver) == 10 and available(supporter) == 10


@pytest.mark.parametrize('revoked_role', ['poster', 'solver'])
def test_inactive_participant_prevents_award_and_rolls_back_review(system, revoked_role):
    app, owner, reviewer, solver, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    revoked = owner if revoked_role == 'poster' else solver
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session, revoked.identifier, 'revoked', app.state.clock())
    post(reviewer, decision_path(value), body(value, kind='pipeline', decision='approved', reason='Exact review.'), 409)
    with app.state.db.transaction() as session:
        assert session.get(BountyTask, value['bounty']['id']).version == value['bounty']['version']
        assert session.get(BountySubmission, value['receipt']['submission_id']).status == 'pending'
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'pipeline')) == 0


def test_withdrawn_exact_contribution_is_rechecked_before_reviewer_award(system):
    app, _, reviewer, solver, *_ = system
    pin = published(solver, reviewer)
    value = submit(solver, opened(system), pin)
    post(reviewer, '/api/notebook/notes/' + pin['note_id'] + '/publication-withdrawals', {
        'revision': pin['revision'], 'content_sha256': pin['content_sha256'],
        'reason': 'The exact claim needs correction.', 'idempotency_key': str(uuid4())})
    post(reviewer, decision_path(value), body(value, kind='pipeline', decision='approved', reason='Review withdrawn evidence.'), 409)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
        assert session.get(BountySubmission, value['receipt']['submission_id']).status == 'pending'


@pytest.mark.parametrize('changed', ['reviewer-access', 'exact-publication'])
def test_later_qualified_claim_is_revalidated_when_another_reviewer_clears_the_queue(system, changed):
    app, _, reviewer, solver, supporter, reviewer2, _ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    first = value['receipt']['submission_id']
    later_pin = published(supporter, reviewer)
    value = submit(supporter, value, later_pin)
    second = value['receipt']['submission_id']
    value = historical_decision(system, reviewer, value, second)
    if changed == 'reviewer-access':
        with app.state.db.transaction(write=True) as session:
            beta_access.set_membership(session, reviewer.identifier, 'revoked', app.state.clock())
    else:
        post(reviewer2, '/api/notebook/notes/' + later_pin['note_id'] + '/publication-withdrawals', {
            'revision': later_pin['revision'], 'content_sha256': later_pin['content_sha256'],
            'reason': 'Withdraw this exact publication.', 'idempotency_key': str(uuid4())})
    post(reviewer2, decision_path(value, first), body(value, kind='pipeline', decision='declined',
        reason='The earlier claim does not meet the criteria.'), 409)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
        assert session.get(BountyTask, value['bounty']['id']).version == value['bounty']['version']
        assert session.get(BountySubmission, first).status == 'pending'
        assert session.get(BountySubmission, second).status == 'qualified'


def test_historical_poster_decision_remains_but_is_not_linked_to_new_award(system):
    app, owner, reviewer, solver, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    legacy_id = str(uuid4())
    with app.state.db.transaction(write=True) as session:
        task = session.get(BountyTask, value['bounty']['id'])
        claim = session.get(BountySubmission, value['receipt']['submission_id'])
        task.version += 1
        task.sequence += 1
        session.add(BountyDecision(id=legacy_id, task_id=task.id, submission_id=claim.id, terms_id=claim.terms_id,
            evidence_sha256=claim.note_sha256, actor_id=owner.identifier, kind='poster', decision='approved',
            reason='Historical proposer approval.', checks={}, task_version=task.version, created_at=app.state.clock()))
    current = reviewer.client.get('/api/bounties/' + value['bounty']['id']).json()
    result = assess(reviewer, current, 'pipeline', submission_id=value['receipt']['submission_id'])
    assert result['bounty']['status'] == 'completed'
    with app.state.db.transaction() as session:
        assert session.get(BountyDecision, legacy_id).reason == 'Historical proposer approval.'
        assert session.get(BountyAward, value['bounty']['id']).poster_decision_id is None


def test_two_independent_reviewers_cannot_award_same_claim_twice(system):
    app, _, reviewer, solver, _, reviewer2, _ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    barrier = Barrier(2, timeout=10)
    def review(actor):
        payload = body(value, kind='pipeline', decision='approved', reason='Independent simultaneous review.')
        barrier.wait()
        return actor.post(decision_path(value), payload)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(review, [reviewer, reviewer2]))
    assert sorted(response.status_code for response in results) == [200, 409]
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 1
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'pipeline')) == 1


@pytest.mark.parametrize('choice', ['approved', 'declined'])
def test_later_solution_cannot_be_reviewed_or_flagged_ahead_of_earlier_solution(system, choice):
    app, _, reviewer, solver, other, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    first = value['receipt']['submission_id']
    value = submit(other, value, published(other, reviewer))
    second = value['receipt']['submission_id']
    detail = reviewer.client.get('/api/bounties/' + value['bounty']['id']).json()['bounty']
    assert [r['capabilities']['qualify'] for r in detail['submissions']] == [True, False]
    assert [r['review_blocked_reason'] for r in detail['submissions']] == [None, 'earlier_submission']
    payload = body(value, kind='pipeline', decision=choice, reason='Out-of-order assessment.', flag_author=choice == 'declined')
    rejected = post(reviewer, decision_path(value, second), payload, 409)
    assert 'earlier solution' in rejected['detail']
    with app.state.db.transaction() as session:
        assert session.get(BountyTask, value['bounty']['id']).version == value['bounty']['version']
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'pipeline')) == 0
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
    result = assess(reviewer, value, 'pipeline', submission_id=first)
    assert result['bounty']['status'] == 'completed'
    assert result['bounty']['award']['submission_id'] == first
    assert [s['status'] for s in result['bounty']['submissions']] == ['awarded', 'pending']
    assert not any(s['capabilities']['qualify'] for s in result['bounty']['submissions'])


def test_new_partial_submission_is_rejected_but_historical_receipt_replays(system):
    app, _, reviewer, solver, *_ = system
    value = opened(system)
    pin = published(solver, reviewer)
    path = '/api/bounties/' + value['bounty']['id'] + '/submissions'
    payload = body(value, terms_sha256=value['bounty']['terms_sha256'], contribution_note=pin,
                   claim='partial', explanation='This is incomplete supporting work.')
    assert 'complete solution' in post(solver, path, payload, 422)['detail']
    with app.state.db.transaction() as session:
        assert session.get(BountyTask, value['bounty']['id']).version == value['bounty']['version']
        assert session.scalar(select(func.count()).select_from(BountySubmission)) == 0
    legacy, old_payload = historical_partial(system, solver, value, pin)
    replay = post(solver, path, old_payload)
    assert replay['receipt'] == legacy['receipt']
    assert replay['bounty']['submissions'][0]['claim'] == 'solution'
    assert replay['bounty']['submissions'][0]['status'] == 'pending'
    assert not replay['bounty']['submissions'][0]['capabilities']['qualify']
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountySubmission)) == 1
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
        assert session.get(BountySubmission,legacy['receipt']['submission_id']).claim == 'partial'


def test_simultaneous_approvals_cannot_skip_the_first_solution(system):
    app, _, reviewer, solver, other, reviewer2, _ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    first = value['receipt']['submission_id']
    value = submit(other, value, published(other, reviewer))
    second = value['receipt']['submission_id']
    barrier = Barrier(2, timeout=10)
    def review(item):
        actor, identifier = item
        payload = body(value, kind='pipeline', decision='approved', reason='Simultaneous independent review.')
        barrier.wait()
        return actor.post(decision_path(value, identifier), payload)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(review, [(reviewer, first), (reviewer2, second)]))
    assert [result.status_code for result in results] == [200, 409]
    with app.state.db.transaction() as session:
        assert session.get(BountyAward, value['bounty']['id']).submission_id == first
        assert session.get(BountySubmission, second).status == 'pending'
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind == 'pipeline')) == 1
