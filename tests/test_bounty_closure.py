"""Reviewer closure preserves evidence, public reason and private feedback boundaries."""
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from crucible.bounty_models import BountyAward, BountyDecision, BountySubmission, BountyTask
from test_bounties import (system, opened, create, published, submit, assess, boost, available,
                          historical_decision, post, body)
from test_notebook_agents import agent


def test_closure_moves_to_past_without_award_or_rejection_and_refunds_boosts_once(system):
    app, owner, reviewer, solver, supporter, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    prior = value['receipt']['submission_id']
    value = assess(reviewer, value, 'pipeline', 'declined')
    value = submit(solver, value, published(solver, reviewer))
    pending = value['receipt']['submission_id']
    value = boost(supporter, value, 2)
    identifier = value['bounty']['id']; path = '/api/bounties/' + identifier
    assert available(supporter) == 8
    assert owner.client.get(path).json()['bounty']['capabilities']['close'] is False
    assert reviewer.client.get(path).json()['bounty']['capabilities']['close'] is True
    queue = reviewer.client.get('/api/bounties/review-queue?kind=active').json()['bounties']
    assert [item['id'] for item in queue] == [identifier]
    payload = body(value, reason='An independently published result has made this task obsolete.')
    post(owner, path + '/closures', payload, 403)
    post(supporter, path + '/closures', payload, 403)
    connected = agent(app, reviewer, ['bounties:read', 'bounties:write'])
    assert connected.get(path).json()['bounty']['capabilities']['close'] is False
    assert connected.post(path + '/closures', json=payload).status_code == 403
    post(reviewer, path + '/closures', {**payload, 'expected_version':payload['expected_version']-1}, 409)
    post(reviewer, path + '/closures', {**payload, 'reason':'  '}, 422)
    result = post(reviewer, path + '/closures', payload)
    assert result['bounty']['status'] == 'closed' and result['bounty']['award'] is None
    assert result['bounty']['closure']['reason'] == payload['reason']
    assert all(not result['bounty']['capabilities'][action] for action in ('submit','boost','close','withdraw','delete'))
    assert post(reviewer, path + '/closures', payload)['receipt'] == result['receipt']
    assert available(supporter) == 10 and available(owner) == 9
    assert len(result['receipt']['refunds']) == 1
    for kind in ('active','solutions','proposals'):
        assert reviewer.client.get('/api/bounties/review-queue?kind='+kind).json()['bounties'] == []
    assert owner.client.get('/api/bounties').json()['bounties'] == []
    assert [row['id'] for row in supporter.client.get('/api/bounties?status=past').json()['bounties']] == [identifier]
    own = solver.client.get('/api/bounties?status=mine&participation=solutions&phase=not_reviewed').json()['bounties']
    assert [row['id'] for row in own] == [identifier]
    assert solver.client.get('/api/bounties?status=mine&participation=solutions&phase=pending').json()['bounties'] == []
    assert owner.client.get('/api/bounties?status=mine&participation=proposed&phase=closed_bounty').json()['bounties'][0]['id'] == identifier
    public = supporter.client.get(path).json()['bounty']
    assert public['closure'] == result['bounty']['closure'] and public['decisions'] == []
    assert public['submissions'] == [] and public['pending_claim_count'] is None
    authored = solver.client.get(path).json()['bounty']
    assert next(row for row in authored['submissions'] if row['id'] == prior)['pipeline_decision']['decision'] == 'declined'
    row = next(row for row in authored['submissions'] if row['id'] == pending)
    assert row['status'] == 'pending' and row['pipeline_decision'] is None and not row['capabilities']['qualify']
    with app.state.db.transaction() as session:
        assert session.get(BountySubmission,pending).status == 'pending'
        assert session.get(BountyAward,identifier) is None
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(BountyDecision.kind=='closure')) == 1
    post(reviewer, path + '/submissions/' + pending + '/decisions', body(result,kind='pipeline',decision='approved',reason='Too late.'),409)
    post(solver, path + '/submissions', body(result,terms_sha256=result['bounty']['terms_sha256'],
        contribution_note=published(solver,reviewer),claim='solution',explanation='Too late.'),409)
    post(supporter, path + '/boosts', body(result,terms_sha256=result['bounty']['terms_sha256'],
        policy_id=result['policy']['id'],confirm_cost_units=1,units=1),409)
    post(reviewer, path + '/closures', body(result,reason='A second close.'),409)


@pytest.mark.parametrize('state', ['draft','completed','frozen'])
def test_closure_preserves_completed_awards_and_can_end_historical_frozen_task(system,state):
    app, owner, reviewer, solver, supporter, *_ = system
    if state=='draft':
        value=create(owner)
    else:
        value=submit(solver,opened(system),published(solver,reviewer))
        first=value['receipt']['submission_id']
        if state=='completed':
            value=assess(reviewer,value,'pipeline')
        else:
            value=submit(supporter,value,published(supporter,reviewer))
            value=historical_decision(system,reviewer,value,value['receipt']['submission_id'])
            assert value['bounty']['status']=='frozen'
    path='/api/bounties/'+value['bounty']['id']+'/closures'
    result=post(reviewer,path,body(value,reason='Task is no longer useful.'),200 if state=='frozen' else 409 if state=='completed' else 404)
    with app.state.db.transaction() as session:
        task=session.get(BountyTask,value['bounty']['id'])
        assert task.status==('closed' if state=='frozen' else state)
        award=session.get(BountyAward,task.id)
        assert bool(award) is (state=='completed')
        if award: assert award.submission_id==first and award.points==100


def test_closure_and_award_cannot_both_win_the_same_task_version(system):
    app, owner, reviewer, solver, supporter, reviewer2, *_ = system
    value=boost(supporter,opened(system),2)
    value=submit(solver,value,published(solver,reviewer))
    identifier=value['bounty']['id'];sid=value['receipt']['submission_id']
    barrier=Barrier(2,timeout=10)
    def race(close):
        actor=reviewer2 if close else reviewer
        suffix='/closures' if close else '/submissions/'+sid+'/decisions'
        payload=body(value,reason='Recorded concurrent reviewer action.',**({} if close else {'kind':'pipeline','decision':'approved'}))
        barrier.wait()
        return actor.post('/api/bounties/'+identifier+suffix,payload)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(race,(False,True)))
    assert sorted(row.status_code for row in results)==[200,409]
    with app.state.db.transaction() as session:
        task=session.get(BountyTask,identifier);award=session.get(BountyAward,identifier)
        closed=session.scalar(select(BountyDecision).where(BountyDecision.task_id==identifier,BountyDecision.kind=='closure'))
        assert bool(award) != bool(closed)
        assert task.status==('completed' if award else 'closed')
        if award: assert award.points==300 and award.submission_id==sid
    assert available(supporter)==(8 if award else 10)
