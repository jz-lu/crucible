"""Real bounded HTTP workflow on disposable data; no submitted programs execute."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import beta_access, bounties, bounty_allowance as allowance, registry
from crucible.app import create_app
from crucible.bounty_models import (BountyAllowanceEvent as Event, BountyAward, BountyDecision,
                                   BountyPolicy, BountySubmission, BountyTask, BountyWallet,
                                   BountyWriteReceipt, BountyTerms)
from crucible.config import Settings
from crucible.db import User
from test_notebook import Actor, create as create_note, request_publication, approve, content

ORIGIN = 'http://testserver'


def make_system(database_url, monkeypatch, *, initialize=True, seed_policy=True):
    monkeypatch.setattr(registry, 'ADAPTERS', {k:v for k,v in registry.ADAPTERS.items() if k[0] in ('teaching-dh-kem', 'rsa-kem')})
    monkeypatch.setattr(registry, 'CURRENT', {'teaching-dh-kem': '7', 'rsa-kem': '4'})
    now = [datetime(2026,10,29,tzinfo=timezone.utc).timestamp()]
    ids = [str(uuid4()) for _ in range(5)]
    settings = Settings(database_url, b'b' * 32, origins=(ORIGIN,),
                        reviewer_ids=(ids[1], ids[4]), rate_limits=False, access_mode='beta')
    app = create_app(settings, clock=lambda:now[0], initialize=initialize)
    with app.state.db.transaction(write=True) as session:
        session.add_all([User(id=i, handle=h, created_at=now[0]) for i,h in zip(ids, ('poster','reviewer','solver','supporter','reviewer2'))])
        session.flush()
        session.add_all([beta_access.BetaMembership(user_id=i,status='active',updated_at=now[0]) for i in ids])
        if seed_policy:
            session.add(BountyPolicy(id=allowance.INITIAL_ID,effective_month=allowance.INITIAL_MONTH,
                                    configuration=deepcopy(allowance.INITIAL_CONFIGURATION),created_at=now[0]))
    actors = [Actor(app,i) for i in ids]
    return app, *actors, now


@pytest.fixture
def system(tmp_path, monkeypatch):
    value=make_system(f"sqlite:///{tmp_path / 'bounties.db'}",monkeypatch)
    yield value
    value[0].state.db.engine.dispose()


def terms(**changes):
    return {'title':'Reproduce a bounded experiment','summary':'Check the recorded finite result.',
            'background_tags':['finite groups'],'scope':4,'completion_criteria':'Reproduce the specified outputs and document discrepancies.',
            'verification_plan':'Independent reproduction from exact source and inputs; record limitations.',
            'source_notes':[],**changes}


def post(actor,path,body,code=200):
    response = actor.post(path,body)
    assert response.status_code == code,response.text
    return response.json()


def create(actor,**changes):
    return post(actor,'/api/bounties',{'terms':terms(**changes),'idempotency_key':str(uuid4())})


def test_short_description_limit_preserves_drafts_on_rejection(system):
    app, owner, *_ = system
    value = create(owner, summary='a' * 180)
    task = value['bounty']
    for path, extra in [('/api/bounties', {}),
                        ('/api/bounties/' + task['id'] + '/revisions', {'expected_version':task['version']})]:
        error = post(owner, path, {'terms':terms(summary='a' * 181), 'idempotency_key':str(uuid4()), **extra}, 422)
        assert '180 characters' in str(error)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyTask)) == 1
        stored = session.get(BountyTask, task['id'])
        assert stored.summary == 'a' * 180
        assert stored.version == task['version']
        assert stored.terms_sha256 == task['terms_sha256']


def test_historical_long_description_replays_without_rewriting(system, monkeypatch):
    _, owner, *_ = system
    payload = {'terms':terms(summary='a' * 220), 'idempotency_key':str(uuid4())}
    with monkeypatch.context() as legacy:
        legacy.setattr(bounties, 'SUMMARY_MAX_LENGTH', 1200)
        saved = post(owner, '/api/bounties', payload)
    replay = post(owner, '/api/bounties', payload)
    assert replay['receipt'] == saved['receipt']
    assert replay['bounty']['summary'] == 'a' * 220
    assert replay['bounty']['terms_sha256'] == saved['bounty']['terms_sha256']


def body(value,**changes):
    task=value['bounty']
    return {'expected_version':task['version'],'idempotency_key':str(uuid4()),**changes}


def request(actor,value):
    return post(actor,'/api/bounties/'+value['bounty']['id']+'/admission-requests',body(value,
        terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],confirm_cost_units=1))


def decision(actor,value,choice='approved'):
    return post(actor,'/api/bounties/'+value['bounty']['id']+'/admission-decisions',body(value,
        terms_sha256=value['bounty']['terms_sha256'],decision=choice,reason='The scoped brief and evidence have been reviewed.',
        checks={key:True for key in ('scope','evidence','verification','duplicates','ownership')}))


def opened(system):
    _,owner,reviewer,*_=system
    return decision(reviewer,request(owner,create(owner)))


@pytest.mark.parametrize('legacy_evidence', [None, True, False])
def test_admission_verifies_sources_without_a_manual_evidence_check(system, legacy_evidence):
    app, owner, reviewer, *_ = system
    pin = published(owner, reviewer)
    value = request(owner, create(owner, source_notes=[pin]))
    checks = dict(scope=True, verification=True, duplicates=True, ownership=True)
    if legacy_evidence is not None:
        checks['evidence'] = legacy_evidence
    payload = body(value, terms_sha256=value['bounty']['terms_sha256'], decision='approved',
                   reason='The four reviewer checks pass.', checks=checks)
    path = '/api/bounties/' + value['bounty']['id'] + '/admission-decisions'
    result = post(reviewer, path, payload)
    assert result['bounty']['status'] == 'open'
    assert post(reviewer, path, payload)['receipt'] == result['receipt']
    with app.state.db.transaction() as session:
        record = session.get(BountyDecision, result['receipt']['decision_id'])
        assert record.checks == dict(scope=True, verification=True, duplicates=True, ownership=True, evidence=True)


def test_admission_still_requires_each_manual_check_and_exact_published_sources(system):
    app, owner, reviewer, *_ = system
    pin = published(owner, reviewer)
    value = request(owner, create(owner, source_notes=[pin]))
    task = value['bounty']; path = '/api/bounties/' + task['id'] + '/admission-decisions'
    checks = dict(scope=True, verification=True, duplicates=True, ownership=True)
    for missing in checks:
        post(reviewer, path, body(value, terms_sha256=task['terms_sha256'], decision='approved',
             reason='One reviewer check failed.', checks={**checks, missing:False}), 422)
    post(reviewer, '/api/notebook/notes/' + pin['note_id'] + '/publication-withdrawals',
         {**{key:pin[key] for key in ('revision','content_sha256')},
          'reason':'The source needs correction.', 'idempotency_key':str(uuid4())})
    # Neither omitting the old flag nor supplying it can bypass source validation.
    for evidence in ({}, {'evidence':True}):
        post(reviewer, path, body(value, terms_sha256=task['terms_sha256'], decision='approved',
             reason='The manual checks pass.', checks={**checks, **evidence}), 409)
    current = owner.client.get('/api/bounties/' + task['id']).json()['bounty']
    assert (current['status'], current['version']) == ('pending', task['version'])
    assert available(owner) == 9
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyDecision)) == 0


@pytest.mark.parametrize('choice', ['changes_requested', 'declined'])
def test_returning_bounty_does_not_require_passing_manual_checks(system, choice):
    app, owner, reviewer, *_ = system
    value = request(owner, create(owner))
    checks = dict(scope=False, verification=False, duplicates=False, ownership=False)
    result = post(reviewer, '/api/bounties/' + value['bounty']['id'] + '/admission-decisions',
                  body(value, terms_sha256=value['bounty']['terms_sha256'], decision=choice,
                       reason='The brief needs work.', checks=checks))
    assert result['bounty']['status'] == choice
    with app.state.db.transaction() as session:
        assert session.get(BountyDecision, result['receipt']['decision_id']).checks == checks


def boost(actor,value,units=1,key=None):
    return post(actor,'/api/bounties/'+value['bounty']['id']+'/boosts',body(value,
        terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=units,
        confirm_cost_units=units,**({'idempotency_key':key} if key else {})))


def published(actor,reviewer):
    note=create_note(actor,content(title='A reproducible result'))
    request_publication(actor,note)
    approve(reviewer,note)
    return {key:note[key] for key in ('revision','content_sha256')}|{'note_id':note['id']}


def test_withdrawn_note_remains_citable_but_cannot_start_a_new_bounty_solution(system):
    app, poster, reviewer, solver, *_ = system
    value = decision(reviewer, request(poster, create(poster)))
    pin = published(solver, reviewer)
    result = solver.post('/api/notebook/notes/' + pin['note_id'] + '/author-withdrawals', {
        'revision':pin['revision'], 'content_sha256':pin['content_sha256'], 'idempotency_key':str(uuid4())})
    assert result.status_code == 200, result.text
    public = poster.client.get('/api/notebook/notes/' + pin['note_id'], params={'revision': pin['revision']})
    assert public.status_code == 200 and public.json()['note']['author_withdrawal']
    post(solver, '/api/bounties/' + value['bounty']['id'] + '/submissions', body(value,
        terms_sha256=value['bounty']['terms_sha256'], contribution_note=pin, claim='solution',
        explanation='A new submission after withdrawing its source.'), 409)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountySubmission)) == 0


def submit(actor,value,note,claim='solution'):
    return post(actor,'/api/bounties/'+value['bounty']['id']+'/submissions',body(value,
        terms_sha256=value['bounty']['terms_sha256'],contribution_note=note,claim=claim,
        explanation='This exact note gives the specified evidence and its limitations.'))


def assess(actor,value,kind,choice='approved',submission_id=None):
    sid=submission_id or value['receipt']['submission_id']
    return post(actor,'/api/bounties/'+value['bounty']['id']+'/submissions/'+sid+'/decisions',body(value,
        kind=kind,decision=choice,reason='Independent evaluation of the exact scoped result.'))


def historical_partial(system, actor, value, pin):
    """Seed a pre-policy record/receipt, without allowing new partial writes."""
    app = system[0]
    payload = body(value, terms_sha256=value['bounty']['terms_sha256'],
                   contribution_note=pin, claim='partial', explanation='Historical partial work.')
    with app.state.db.transaction(write=True) as session:
        task = session.get(BountyTask, value['bounty']['id'])
        boundary = task.sequence
        task.version += 1; task.sequence += 1
        submission = BountySubmission(id=str(uuid4()), task_id=task.id,
            terms_id=bounties.terms_for(session, task).id, author_id=actor.identifier,
            note_id=pin['note_id'], note_revision=pin['revision'], note_sha256=pin['content_sha256'],
            claim='partial', status='partial', explanation=payload['explanation'],
            receipt_order=task.sequence, reward_boundary=boundary,
            offered_reward_points=task.reward_points, created_at=app.state.clock())
        session.add(submission)
        effect = {'action':'submit', 'task_id':task.id, 'version':task.version,
                  'created_at':app.state.clock(), 'submission_id':submission.id, 'reward_boundary':boundary}
        session.add(BountyWriteReceipt(user_id=actor.identifier, idempotency_key=payload['idempotency_key'],
            task_id=task.id, effect=effect, created_at=app.state.clock(), request_sha256=allowance.digest({
                'action':'submit', 'task_id':task.id,
                'body':{key:val for key,val in payload.items() if key != 'idempotency_key'}})))
    result = actor.client.get('/api/bounties/' + value['bounty']['id']).json()
    return {**result, 'receipt':effect}, payload


def historical_decision(system, actor, value, submission_id, choice='approved'):
    """Seed an old out-of-order decision for compatibility checks only."""
    app = system[0]
    with app.state.db.transaction(write=True) as session:
        task = session.get(BountyTask, value['bounty']['id'])
        record = session.get(BountySubmission, submission_id)
        task.version += 1; task.sequence += 1
        decision = BountyDecision(id=str(uuid4()), task_id=task.id, submission_id=record.id,
            terms_id=record.terms_id, evidence_sha256=record.note_sha256, actor_id=actor.identifier,
            kind='pipeline', decision=choice, reason='Historical independent review.', checks={},
            task_version=task.version, created_at=app.state.clock())
        session.add(decision)
        record.status = 'qualified' if choice == 'approved' else 'declined'
        session.flush()
        bounties.refresh_outcome(session, task, app.state.settings, app.state.clock())
        effect = {'submission_id':record.id, 'decision_id':decision.id}
    return {**actor.client.get('/api/bounties/' + value['bounty']['id']).json(), 'receipt':effect}


def available(actor):return actor.client.get('/api/me/bounty-allowance').json()['allowance']['available_units']


def test_default_board_empty_allowance_read_is_not_a_grant_and_drafting_is_free(system):
    app,owner,*_=system
    result=owner.client.get('/api/bounties').json()
    assert result['bounties']==[] and result['policy']['monthly_units']==10
    value=create(owner)
    assert value['bounty']['status']=='draft' and available(owner)==10
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event))==0
        assert session.scalar(select(func.count()).select_from(BountyAward))==0


def test_composed_proposal_submits_once_without_an_intermediate_draft(system):
    app, owner, reviewer, solver, *_ = system
    payload = {'terms': terms(), 'policy_id': allowance.INITIAL_ID,
               'confirm_cost_units': 1, 'idempotency_key': str(uuid4())}
    result = post(owner, '/api/bounties/proposals', payload)
    replay = post(owner, '/api/bounties/proposals', payload)
    assert result['receipt'] == replay['receipt']
    assert result['bounty']['status'] == 'pending'
    assert result['bounty']['reservation']['status'] == 'held'
    assert available(owner) == 9
    assert solver.client.get('/api/bounties/' + result['bounty']['id']).status_code == 404
    assert decision(reviewer, result)['bounty']['status'] == 'open'
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyTask)) == 1
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind == 'reservation')) == 1
        assert session.scalar(select(func.count()).select_from(BountyAward)) == 0
    post(owner, '/api/bounties/proposals', {**payload, 'terms': terms(title='Changed terms')}, 409)


def test_composed_proposal_rolls_back_terms_and_allowance_on_rejection(system):
    app, owner, *_ = system
    note = create_note(owner, content(title='Unpublished source'))
    pin = {'note_id': note['id'], 'revision': note['revision'], 'content_sha256': note['content_sha256']}
    for changes in ({'confirm_cost_units': 2}, {'policy_id': 'a' * 64},
                    {'terms': terms(source_notes=[pin])}):
        payload = {'terms': terms(), 'policy_id': allowance.INITIAL_ID,
                   'confirm_cost_units': 1, 'idempotency_key': str(uuid4()), **changes}
        post(owner, '/api/bounties/proposals', payload, 409)
        assert available(owner) == 10
        with app.state.db.transaction() as session:
            assert session.scalar(select(func.count()).select_from(BountyTask)) == 0
            assert session.scalar(select(func.count()).select_from(BountyWriteReceipt)) == 0
            assert session.scalar(select(func.count()).select_from(Event)) == 0


def test_revised_proposal_is_atomic_and_reuses_its_existing_reservation(system):
    app, owner, reviewer, *_ = system
    value = decision(reviewer, request(owner, create(owner)), 'changes_requested')
    before = value['bounty']
    payload = {'terms': terms(summary='A corrected brief.'), 'expected_version': before['version'],
               'policy_id': allowance.INITIAL_ID, 'confirm_cost_units': 1, 'idempotency_key': str(uuid4())}
    path = '/api/bounties/' + before['id'] + '/proposals'
    post(owner, path, {**payload, 'confirm_cost_units': 2}, 409)
    unchanged = owner.client.get('/api/bounties/' + before['id']).json()['bounty']
    assert (unchanged['version'], unchanged['revision'], unchanged['terms_sha256']) == (before['version'], before['revision'], before['terms_sha256'])
    result = post(owner, path, payload)
    assert result['bounty']['status'] == 'pending'
    assert result['bounty']['revision'] == before['revision'] + 1
    assert result['bounty']['reservation']['id'] == before['reservation']['id']
    assert result['bounty']['decisions'][0]['terms_revision'] == before['revision']
    assert available(owner) == 9
    assert post(owner, path, payload)['receipt'] == result['receipt']
    post(owner, path, {**payload, 'idempotency_key': str(uuid4())}, 409)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind == 'reservation')) == 1


def test_reserve_admit_boost_and_independent_single_award(system):
    app,owner,reviewer,solver,supporter,_,now=system
    value=request(owner,create(owner))
    assert available(owner)==9 and value['bounty']['reward_points']==0
    value=decision(reviewer,value)
    assert value['bounty']['reward_points']==100 and available(owner)==9
    value=boost(supporter,value)
    assert value['bounty']['reward_points']==200 and available(supporter)==9
    value=submit(solver,value,published(solver,reviewer))
    assert value['bounty']['status']=='open' # A claim is not qualification.
    sid=value['receipt']['submission_id']
    value=assess(reviewer,value,'pipeline',submission_id=sid)
    assert value['bounty']['status']=='completed' and value['bounty']['award']['points']==200
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward))==1
        award=session.get(BountyAward,value['bounty']['id'])
        assert award.poster_decision_id is None
        assert award.pipeline_decision_id==value['receipt']['decision_id']
        points=session.execute(allowance.bounty_points_relation()).one()
        assert points.user_id==solver.identifier and points.bounty_points==200
        assert session.scalar(select(func.sum(Event.available_delta)).where(Event.user_id==owner.identifier))==9


def test_stale_and_changed_idempotent_requests_never_spend_twice(system):
    app,owner,reviewer,solver,supporter,*_=system
    value=opened(system);key=str(uuid4())
    request_body=body(value,terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=1,confirm_cost_units=1,idempotency_key=key)
    path='/api/bounties/'+value['bounty']['id']+'/boosts'
    first=post(supporter,path,request_body)
    retry=post(supporter,path,request_body)
    assert retry['receipt']==first['receipt'] and available(supporter)==9
    post(supporter,path,{**request_body,'units':2,'confirm_cost_units':2},409)
    post(supporter,path,{**request_body,'idempotency_key':str(uuid4())},409)
    assert available(supporter)==9


def test_decline_and_withdraw_return_reservation_once_without_reward(system):
    app,owner,reviewer,*_=system
    value=decision(reviewer,request(owner,create(owner)),'declined')
    assert available(owner)==10 and value['bounty']['status']=='declined'
    value=request(owner,create(owner));path='/api/bounties/'+value['bounty']['id']+'/withdrawals'
    b=body(value,reason='Withdrawing the pending brief.')
    first=post(owner,path,b);post(owner,path,b)
    assert available(owner)==10 and first['bounty']['status']=='withdrawn'
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind=='release'))==2
        assert session.scalar(select(func.count()).select_from(BountyAward))==0


@pytest.mark.parametrize('state',['draft','pending','changes_requested'])
def test_pre_admission_withdrawal_remains_available(system,state):
    _,owner,reviewer,*_=system
    value=create(owner)
    if state=='pending':
        value=request(owner,value)
    elif state=='changes_requested':
        value=decision(reviewer,request(owner,value),'changes_requested')
        value=owner.client.get('/api/bounties/'+value['bounty']['id']).json()
    assert value['bounty']['capabilities']['withdraw'] is (state != 'draft')
    assert value['bounty']['capabilities']['delete'] is (state == 'draft')
    assert value['bounty']['capabilities']['cancel'] is False
    path='/api/bounties/'+value['bounty']['id']+'/withdrawals'
    payload=body(value)
    first=post(owner,path,payload)
    assert first['bounty']['status']=='withdrawn' and available(owner)==10
    assert post(owner,path,payload)['receipt']==first['receipt']


@pytest.mark.parametrize('boost_units',[0,3])
def test_owner_cannot_cancel_admitted_bounty_or_refund_allocations(system,boost_units):
    app,owner,reviewer,solver,supporter,*_=system
    value=opened(system)
    if boost_units:value=boost(supporter,value,boost_units)
    path='/api/bounties/'+value['bounty']['id']
    detail=owner.client.get(path).json()['bounty']
    assert detail['capabilities']['cancel'] is False
    assert detail['capabilities']['withdraw'] is False
    listed=owner.client.get('/api/bounties').json()['bounties'][0]
    assert listed['capabilities']['cancel'] is False

    def snapshot():
        with app.state.db.transaction() as session:
            return {model.__tablename__:list(session.execute(select(model.__table__).order_by(
                *model.__table__.primary_key.columns)).mappings()) for model in
                (BountyTask,Event,BountyWallet,BountyWriteReceipt,BountyAward,BountyDecision,BountySubmission)}

    before=snapshot()
    payload=body(value,reason='An old client still offers cancellation.')
    for _ in range(2):
        failure=post(owner,path+'/cancellations',payload,409)
        assert 'cannot be cancelled after admission' in failure['detail']
    # Withdrawal is not an alternative way to revoke an admitted task.
    post(owner,path+'/withdrawals',payload,409)
    post(supporter,path+'/cancellations',payload,403)
    assert snapshot()==before
    assert owner.client.get(path).json()['bounty']==detail
    assert available(owner)==9 and available(supporter)==10-boost_units


def test_historical_cancelled_bounty_and_exact_receipt_remain_readable(system):
    app,owner,reviewer,solver,*_,now=system
    value=opened(system);task_id=value['bounty']['id']
    payload=body(value,reason='Historical cancellation before owner cancellation was retired.')
    # Represent a record committed by the previous runtime; the new endpoint
    # cannot create this state, but must preserve its visibility and retries.
    with app.state.db.transaction(write=True) as session:
        task=session.get(BountyTask,task_id)
        task.status='cancelled';task.version+=1;task.sequence+=1
        effect={'action':'cancel','task_id':task_id,'version':task.version,
                'created_at':now[0],'reason':payload['reason'],'refunds':[]}
        session.add(BountyWriteReceipt(user_id=owner.identifier,idempotency_key=payload['idempotency_key'],
            request_sha256=allowance.digest({'action':'cancel','task_id':task_id,
                'body':{key:val for key,val in payload.items() if key!='idempotency_key'}}),
            task_id=task_id,effect=effect,created_at=now[0]))
    path='/api/bounties/'+task_id
    retry=post(owner,path+'/cancellations',payload)
    assert retry['receipt']==effect and retry['bounty']['status']=='cancelled'
    assert retry['bounty']['capabilities']['cancel'] is False
    assert solver.client.get(path).json()['bounty']['status']=='cancelled'
    assert task_id in {row['id'] for row in solver.client.get('/api/bounties?status=past').json()['bounties']}
    post(owner,path+'/cancellations',body(retry,reason='A new request is not a historical retry.'),409)
    assert available(owner)==9


def test_revision_feedback_keeps_one_reservation_and_frozen_terms_do_not_edit(system):
    _,owner,reviewer,*_=system
    value=decision(reviewer,request(owner,create(owner)),'changes_requested')
    assert available(owner)==9
    value=post(owner,'/api/bounties/'+value['bounty']['id']+'/revisions',body(value,terms=terms(title='Clarified finite experiment')))
    value=request(owner,value)
    assert available(owner)==9 and value['bounty']['revision']==2
    value=decision(reviewer,value)
    post(owner,'/api/bounties/'+value['bounty']['id']+'/revisions',body(value,terms=terms()),409)


def test_review_completes_and_refunds_boosts_after_the_claim_boundary(system):
    _,owner,reviewer,solver,supporter,second_supporter,_=system
    value=boost(supporter,opened(system))
    value=submit(solver,value,published(solver,reviewer));sid=value['receipt']['submission_id']
    value=boost(second_supporter,value)
    assert value['bounty']['reward_points']==300 and available(supporter)==9 and available(second_supporter)==9
    value=assess(reviewer,value,'pipeline',submission_id=sid)
    assert value['bounty']['status']=='completed'
    assert value['bounty']['reward_points']==200 and available(supporter)==9 and available(second_supporter)==10
    post(supporter,'/api/bounties/'+value['bounty']['id']+'/boosts',body(value,
        terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=1,confirm_cost_units=1),409)
    assert value['bounty']['award']['points']==200 and available(supporter)==9


def test_boosts_exclude_owner_and_repeat_supporters_and_preserve_retries(system):
    app,owner,_,_,supporter,other,now=system
    value=opened(system); path='/api/bounties/'+value['bounty']['id']
    assert value['bounty']['capabilities']['boost'] is True  # Independent reviewer response.
    own=owner.client.get(path).json()['bounty']
    assert own['capabilities']['boost'] is False
    payload=body(value,terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=1,confirm_cost_units=1)
    post(owner,path+'/boosts',payload,403)
    assert available(owner)==9
    first=post(supporter,path+'/boosts',payload)
    assert first['bounty']['boosted_by_you'] is True and first['bounty']['capabilities']['boost'] is False
    assert post(supporter,path+'/boosts',payload)['receipt']==first['receipt']
    repeat={**payload,'expected_version':first['bounty']['version'],'idempotency_key':str(uuid4())}
    rejected=post(supporter,path+'/boosts',repeat,409)
    assert 'already boosted' in rejected['detail'] and available(supporter)==9
    for actor,allowed in [(owner,False),(supporter,False),(other,True)]:
        listed=next(row for row in actor.client.get('/api/bounties').json()['bounties'] if row['id']==value['bounty']['id'])
        assert listed['capabilities']['boost'] is allowed
    now[0]=datetime(2026,11,2,tzinfo=timezone.utc).timestamp()
    supporter=Actor(app,supporter.identifier)
    post(supporter,path+'/boosts',repeat,409)
    assert available(supporter)==10
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind=='boost'))==1


def test_concurrent_distinct_boost_requests_charge_a_supporter_once(system):
    app,_,_,_,supporter,*_=system
    value=opened(system); path='/api/bounties/'+value['bounty']['id']+'/boosts'
    payload=body(value,terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=1,confirm_cost_units=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _: supporter.post(path,{**payload,'idempotency_key':str(uuid4())}),range(2)))
    assert sorted(result.status_code for result in responses)==[200,409]
    assert available(supporter)==9
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind=='boost'))==1


def test_winner_cannot_convert_their_own_boost_to_score(system):
    _,owner,reviewer,solver,supporter,*_=system
    value=boost(solver,opened(system),2)
    assert available(solver)==8
    value=submit(solver,value,published(solver,reviewer));sid=value['receipt']['submission_id']
    value=assess(reviewer,value,'pipeline',submission_id=sid)
    assert value['bounty']['award']['points']==100 and available(solver)==10


def test_earlier_unresolved_claim_blocks_later_award_until_recorded_rejection(system):
    _,owner,reviewer,solver,supporter,*_=system
    value=submit(solver,opened(system),published(solver,reviewer));first=value['receipt']['submission_id']
    value=submit(supporter,value,published(supporter,reviewer));second=value['receipt']['submission_id']
    post(reviewer,'/api/bounties/'+value['bounty']['id']+'/submissions/'+second+'/decisions',
         body(value,kind='pipeline',decision='approved',reason='Out of order.'),409)
    value=assess(reviewer,value,'pipeline','declined',submission_id=first)
    assert value['bounty']['status']=='open' and value['bounty']['award'] is None
    value=assess(reviewer,value,'pipeline',submission_id=second)
    assert value['bounty']['status']=='completed'
    assert value['bounty']['award']['submission_id']==second


def test_only_one_active_claim_and_private_solution_requires_consent(system):
    _,owner,reviewer,solver,*_=system
    value=opened(system);note=create_note(solver)
    pin={'note_id':note['id'],'revision':note['revision'],'content_sha256':note['content_sha256']}
    path='/api/bounties/'+value['bounty']['id']+'/submissions'
    post(solver,path,body(value,terms_sha256=value['bounty']['terms_sha256'],contribution_note=pin,claim='solution',explanation='A result.'),422)
    value=submit(solver,value,published(solver,reviewer))
    post(solver,path,body(value,terms_sha256=value['bounty']['terms_sha256'],contribution_note=published(solver,reviewer),claim='solution',explanation='Another result.'),409)


def test_poster_may_solve_own_admitted_bounty_but_needs_independent_review(system):
    _, owner, reviewer, *_ = system
    value = opened(system)
    assert value['bounty']['capabilities']['submit'] is True
    value = submit(owner, value, published(owner, reviewer))
    sid = value['receipt']['submission_id']
    path = '/api/bounties/' + value['bounty']['id'] + '/submissions/' + sid + '/decisions'
    post(owner, path, body(value, kind='pipeline', decision='approved', reason='My own solution.'), 403)
    value = assess(reviewer, value, 'pipeline', submission_id=sid)
    assert value['bounty']['award']['submission_id'] == sid


@pytest.mark.parametrize('choice', ['approved', 'declined'])
def test_poster_and_solver_without_reviewer_role_cannot_review_solutions(system, choice):
    _,owner,reviewer,solver,*_=system
    value=submit(solver,opened(system),published(solver,reviewer));sid=value['receipt']['submission_id']
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+sid+'/decisions'
    for actor in (owner,solver):post(actor,path,body(value,kind='pipeline',decision=choice,reason='No reviewer role.'),403)


def test_retired_poster_decisions_do_not_change_the_task_or_journal(system):
    app,owner,reviewer,solver,*_=system
    value=submit(solver,opened(system),published(solver,reviewer));sid=value['receipt']['submission_id']
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+sid+'/decisions'
    for choice in ('approved','declined'):
        post(owner,path,body(value,kind='poster',decision=choice,reason='Legacy poster action.'),410)
    detail=owner.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']
    assert detail['version']==value['bounty']['version'] and detail['status']=='open'
    assert detail['award'] is None
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyDecision).where(
            BountyDecision.submission_id==sid))==0
    assert assess(reviewer,value,'pipeline',submission_id=sid)['bounty']['status']=='completed'


def test_month_boundary_refunds_stay_expired_and_grants_do_not_accumulate(system):
    app,owner,reviewer,solver,supporter,_,now=system
    pending=request(owner,create(owner))
    value=submit(solver,opened(system),published(solver,reviewer));sid=value['receipt']['submission_id']
    value=boost(supporter,value,2);boost_id=value['receipt']['boost_id']
    assert available(owner)==8 and available(supporter)==8
    now[0]=datetime(2026,11,1,tzinfo=timezone.utc).timestamp()
    # Renew fixture browser sessions; normal sessions also expire independently.
    for actor in (owner,reviewer,supporter):
        fresh=Actor(app,actor.identifier);actor.client,actor.csrf=fresh.client,fresh.csrf
    assert available(owner)==10 and available(supporter)==10
    decision(reviewer,pending,'declined')
    assert available(owner)==10
    value=assess(reviewer,value,'pipeline',submission_id=sid)
    assert value['bounty']['status']=='completed' and value['bounty']['award']['points']==100
    assert available(supporter)==10
    allowance.grant_current_month(app.state.db,app.state.settings,now=now[0])
    allowance.grant_current_month(app.state.db,app.state.settings,now=now[0])
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind=='grant',Event.month=='2026-11'))==5
        assert session.scalar(select(Event.available_delta).where(Event.kind=='release',Event.original_event_id==pending['receipt']['reservation_id']))==0
        refund=session.scalar(select(Event).where(Event.kind=='refund',Event.original_event_id==boost_id))
        assert (refund.units,refund.available_delta,refund.month)==(2,0,'2026-10')


def test_concurrent_retries_have_one_effect_and_spending_never_goes_negative(system):
    app,owner,reviewer,solver,supporter,*_=system
    value=opened(system);path='/api/bounties/'+value['bounty']['id']+'/boosts'
    b=body(value,terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=10,confirm_cost_units=10)
    def send(_):return supporter.post(path,b)
    with ThreadPoolExecutor(max_workers=4) as pool:responses=list(pool.map(send,range(4)))
    assert all(r.status_code==200 for r in responses)
    assert len({r.json()['receipt']['boost_id'] for r in responses})==1 and available(supporter)==0
    latest=responses[0].json()
    post(supporter,path,body(latest,terms_sha256=latest['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=1,confirm_cost_units=1),409)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind=='boost'))==1
        assert session.get(BountyWallet,supporter.identifier).available_units==0


def test_revocation_private_drafts_and_csrf_are_enforced(system):
    app,owner,reviewer,solver,*_=system
    value=create(owner);path='/api/bounties/'+value['bounty']['id']
    assert solver.client.get(path).status_code==404
    assert reviewer.client.get(path).status_code==404
    assert owner.client.post('/api/bounties',json={'terms':terms(),'idempotency_key':str(uuid4())}).status_code==403
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session,solver.identifier,'revoked',app.state.clock())
    assert solver.client.get('/api/bounties').status_code==401
    solver=Actor(app,solver.identifier)
    assert solver.client.get('/api/bounties').status_code==403
    assert solver.post('/api/bounties',{'terms':terms(),'idempotency_key':str(uuid4())}).status_code==403


def test_private_draft_deletion_erases_all_terms_and_replays_without_recreation(system):
    app, owner, reviewer, solver, *_ = system
    pin = published(owner, reviewer)
    create_payload = {'terms': terms(title='Private draft to delete', source_notes=[pin]), 'idempotency_key': str(uuid4())}
    value = post(owner, '/api/bounties', create_payload)
    path = '/api/bounties/' + value['bounty']['id']
    old = value
    edit_payload = body(value, terms=terms(title='Private revised draft to delete', source_notes=[pin]))
    value = post(owner, path + '/revisions', edit_payload)
    assert value['bounty']['capabilities']['delete'] is True
    assert value['bounty']['capabilities']['withdraw'] is False
    before_allowance = available(owner)
    with app.state.db.transaction() as session:
        before_events = session.scalar(select(func.count()).select_from(Event))
    post(owner, path + '/deletions', body(old), 409)
    for actor in (reviewer, solver):
        post(actor, path + '/deletions', body(value), 404)
    assert owner.client.post(path + '/deletions', json=body(value)).status_code == 403
    payload = body(value)
    first = post(owner, path + '/deletions', payload)
    assert first == {'deleted': True, 'bounty_id': value['bounty']['id'], 'receipt': first['receipt']}
    assert first['receipt']['action'] == 'delete_draft'
    assert first['receipt']['version'] == value['bounty']['version'] + 1
    assert post(owner, path + '/deletions', payload) == first
    for actor in (owner, reviewer, solver):
        assert actor.client.get(path).status_code == 404
        for status in ('mine', 'open', 'past'):
            listed = actor.client.get('/api/bounties', params={'status': status}).json()['bounties']
            assert all(row['id'] != first['bounty_id'] for row in listed)
    # Replaying a lost create/edit or attempting a new mutation cannot resurrect it.
    post(owner, '/api/bounties', create_payload, 404)
    post(owner, path + '/revisions', edit_payload, 404)
    for operation in ('revisions', 'withdrawals', 'deletions'):
        post(owner, path + '/' + operation, body(value, **({'terms':terms()} if operation == 'revisions' else {})), 404)
    assert owner.client.get('/api/notebook/notes/' + pin['note_id']).status_code == 200
    assert available(owner) == before_allowance
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event)) == before_events
        assert session.scalar(select(func.count()).select_from(BountyTerms).where(BountyTerms.task_id == first['bounty_id'])) == 0
        retained = session.get(BountyTask, first['bounty_id'])
        assert retained.status == 'deleted' and retained.title == retained.summary == ''
        assert retained.background_tags == []
        assert retained.terms_sha256 == allowance.digest({})
        assert session.get(BountyWriteReceipt, (owner.identifier, payload['idempotency_key'])).effect == first['receipt']


@pytest.mark.parametrize('state', ['pending', 'changes_requested', 'declined', 'open', 'withdrawn'])
def test_submitted_bounty_cannot_be_deleted(system, state):
    app, owner, reviewer, *_ = system
    value = request(owner, create(owner))
    path = '/api/bounties/' + value['bounty']['id']
    if state in ('changes_requested', 'declined', 'open'):
        value = decision(reviewer, value, 'approved' if state == 'open' else state)
    elif state == 'withdrawn':
        value = post(owner, path + '/withdrawals', body(value))
    assert not value['bounty']['capabilities']['delete']
    post(owner, path + '/deletions', body(value), 409)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyTerms).where(BountyTerms.task_id == value['bounty']['id'])) == 1


def test_deletion_rejects_private_status_with_a_prior_submission(system):
    app, owner, *_ = system
    value = request(owner, create(owner))
    # Defensive legacy-data check: private-looking records may have a history.
    with app.state.db.transaction(write=True) as session:
        session.get(BountyTask, value['bounty']['id']).status = 'draft'
    post(owner, '/api/bounties/' + value['bounty']['id'] + '/deletions', body(value), 409)


def test_private_admission_visibility_requires_human_review_context(system, monkeypatch):
    from crucible import machine_auth
    from test_notebook_agents import agent
    app,owner,reviewer,*_=system
    pending=request(owner,create(owner));path='/api/bounties/'+pending['bounty']['id']
    assert reviewer.client.get(path).status_code==200
    # Isolate object authorization from the separately integrated bounty-scope
    # registry while still exercising real device/token authentication.
    required_scope=machine_auth.required_scope
    monkeypatch.setattr(machine_auth,'required_scope',lambda method,url:
        'notebook:read' if method=='GET' and url==path else required_scope(method,url))
    client=agent(app,reviewer,['notebook:read'])
    for cookies in ({},reviewer.client.cookies,owner.client.cookies):
        client.cookies.clear();client.cookies.update(cookies)
        assert client.get(path).status_code==404
    approved=decision(reviewer,pending)
    assert approved['bounty']['status']=='open'
    response=client.get(path)
    assert response.status_code==200
    assert not response.json()['bounty']['capabilities']['review_admission']


def test_public_bounty_keeps_admission_feedback_private_after_revision_and_retry(system):
    app, owner, reviewer, solver, supporter, reviewer2, _ = system
    value = decision(reviewer, request(owner, create(owner)), 'changes_requested')
    path = '/api/bounties/' + value['bounty']['id']
    value = post(owner, path + '/revisions', body(value, terms=terms(summary='Revised scope.')))
    value = decision(reviewer, request(owner, value))
    for actor in (owner, reviewer, reviewer2):
        result = actor.client.get(path).json()['bounty']
        assert result['capabilities']['read_reviews']
        assert [row['decision'] for row in result['decisions']] == ['changes_requested', 'approved']
        assert [row['terms_revision'] for row in result['decisions']] == [1, 2]
        assert all(row['reason'] and row['checks'] for row in result['decisions'])
    for actor in (solver, supporter):
        response = actor.client.get(path)
        result = response.json()['bounty']
        assert result['status'] == 'open' and result['reward_points'] == 100
        assert not result['capabilities']['read_reviews'] and result['decisions'] == []
        assert 'The scoped brief and evidence have been reviewed.' not in response.text
        assert 'evidence_sha256' not in response.text
    # Mutation responses and idempotent replays must use the same read boundary.
    payload = body(value, terms_sha256=value['bounty']['terms_sha256'],
                   policy_id=value['policy']['id'], units=1, confirm_cost_units=1)
    for _ in range(2):
        result = post(supporter, path + '/boosts', payload)['bounty']
        assert result['decisions'] == [] and result['reward_points'] == 200


def test_solution_feedback_belongs_to_its_author_and_human_reviewers(system):
    app, owner, reviewer, solver, supporter, reviewer2, now = system
    value = opened(system)
    admission_id = value['receipt']['decision_id']
    value = submit(solver, value, published(solver, reviewer))
    first_id = value['receipt']['submission_id']
    value = assess(reviewer, value, 'pipeline', 'declined')
    first_decision = value['receipt']['decision_id']
    value = submit(supporter, value, published(supporter, reviewer))
    second_id = value['receipt']['submission_id']
    value = assess(reviewer2, value, 'pipeline')
    second_decision = value['receipt']['decision_id']
    path = '/api/bounties/' + value['bounty']['id']
    # Retained proposer assessments predate the current independent-review
    # workflow; their reason and actor must obey the same privacy boundary.
    with app.state.db.transaction(write=True) as session:
        first = session.get(BountySubmission, first_id)
        session.add(BountyDecision(id=str(uuid4()), task_id=first.task_id,
            submission_id=first.id, terms_id=first.terms_id, evidence_sha256=first.note_sha256,
            actor_id=owner.identifier, kind='poster', decision='declined', reason='Private historical feedback.',
            checks={}, task_version=1, created_at=now[0]-1))
    for actor in (owner, solver, supporter, reviewer, reviewer2):
        response = actor.client.get(path)
        result = response.json()['bounty']
        assert result['status'] == 'completed' and result['award']['user_id'] == supporter.identifier
        rows = {row['id']: row for row in result['submissions']}
        is_reviewer = actor in (reviewer, reviewer2)
        assert result['award']['author']['handle'] == 'supporter'
        assert result['award']['solution_note']['revision'] == 1
        assert result['pending_claim_count'] == (0 if is_reviewer else None)
        assert {row['id'] for row in result['decisions']} >= ({admission_id} if actor is owner or is_reviewer else set())
        if not is_reviewer:
            assert {row['id'] for row in result['decisions']} == ({admission_id} if actor is owner else set())
        for sid, author, decision_id in ((first_id, solver, first_decision), (second_id, supporter, second_decision)):
            allowed = is_reviewer or actor is author
            if allowed:
                row = rows[sid]
                assert row['status'] == ('declined' if sid == first_id else 'awarded')
                assert row['capabilities']['read_reviews'] is True
                assert row['pipeline_decision']['id'] == decision_id
                assert decision_id in {entry['id'] for entry in row['review_history']}
                if sid == first_id:
                    assert row['poster_decision']['reason'] == 'Private historical feedback.'
            else:
                assert sid not in rows


def test_bounty_read_tokens_do_not_inherit_review_privileges_or_browser_cookies(system):
    from test_notebook_agents import agent
    app, owner, reviewer, solver, supporter, reviewer2, _ = system
    value = opened(system)
    value = submit(solver, value, published(solver, reviewer))
    value = assess(reviewer, value, 'pipeline')
    path = '/api/bounties/' + value['bounty']['id']
    for actor in (owner, solver, supporter, reviewer, reviewer2):
        client = agent(app, actor, ['bounties:read'])
        for cookies in ({}, reviewer.client.cookies, owner.client.cookies):
            client.cookies.clear(); client.cookies.update(cookies)
            response = client.get(path)
            assert response.status_code == 200, response.text
            result = response.json()['bounty']
            assert bool(result['decisions']) is (actor is owner)
            assert result['pending_claim_count'] is None
            assert result['award']['solution_note']['revision'] == 1
            if actor is solver:
                row = result['submissions'][0]
                assert row['review_history'] and row['pipeline_decision']
                assert row['capabilities']['qualify'] is False
            else:
                assert result['submissions'] == []
        client.close()


def test_previous_partial_submission_joins_solution_queue_without_rewriting_or_auto_award(system):
    app,owner,reviewer,solver,supporter,*_=system
    value,payload=historical_partial(system,solver,opened(system),published(solver,reviewer))
    prior=value['receipt']['submission_id'];task_id=value['bounty']['id']
    for reader in (solver,reviewer):
        detail=reader.client.get('/api/bounties/'+task_id).json()['bounty']
        row=detail['submissions'][0]
        assert row['claim']=='solution' and row['status']=='pending'
        assert detail['pending_claim_count']==(1 if reader is reviewer else None) and detail['award'] is None
        assert row['capabilities']['qualify'] is (reader is reviewer)
    assert value['bounty']['submit_blocked_reason']=='awaiting_review'
    queue=reviewer.client.get('/api/bounties/review-queue?kind=solutions').json()['bounties']
    assert [row['id'] for row in queue]==[task_id]
    with app.state.db.transaction() as session:
        stored=session.get(BountySubmission,prior)
        assert stored.claim=='partial' and stored.status=='partial'
        assert stored.explanation==payload['explanation']
        assert session.get(BountyAward,task_id) is None
    retry=post(solver,'/api/bounties/'+task_id+'/submissions',payload)
    assert retry['receipt']==value['receipt']
    fresh={**payload,'idempotency_key':str(uuid4()),'expected_version':value['bounty']['version']}
    post(solver,'/api/bounties/'+task_id+'/submissions',fresh,422)
    value=submit(supporter,value,published(supporter,reviewer));sid=value['receipt']['submission_id']
    post(reviewer,'/api/bounties/'+task_id+'/submissions/'+sid+'/decisions',
         body(value,kind='pipeline',decision='approved',reason='Cannot skip the earlier submission.'),409)
    value=assess(reviewer,value,'pipeline','declined',submission_id=prior)
    value=assess(reviewer,value,'pipeline','declined',submission_id=sid)
    assert value['bounty']['status']=='open' and value['bounty']['award'] is None
    value=boost(supporter,value)
    assert value['bounty']['reward_points']==200


def test_previous_partial_submission_can_receive_normal_independent_review_and_one_award(system):
    app,owner,reviewer,solver,*_=system
    value,_=historical_partial(system,solver,opened(system),published(solver,reviewer))
    sid=value['receipt']['submission_id']
    awarded=assess(reviewer,value,'pipeline',submission_id=sid)
    assert awarded['bounty']['status']=='completed'
    assert awarded['bounty']['award']['submission_id']==sid
    assert awarded['bounty']['award']['points']==100
    with app.state.db.transaction() as session:
        assert session.get(BountySubmission,sid).claim=='partial'
        assert session.scalar(select(func.count()).select_from(BountyAward))==1


def test_withdrawn_exact_evidence_prevents_award_without_substituting_latest_revision(system):
    from crucible import notebook,notebook_moderation
    app,owner,reviewer,solver,supporter,*_=system
    pin=published(solver,reviewer)
    value=submit(supporter,opened(system),published(supporter,reviewer));earlier=value['receipt']['submission_id']
    value=submit(solver,value,pin);sid=value['receipt']['submission_id']
    value=historical_decision(system,reviewer,value,sid)
    assert value['bounty']['status']=='frozen' and value['bounty']['award'] is None
    post(reviewer,'/api/notebook/notes/'+pin['note_id']+'/publication-withdrawals',{
        'revision':pin['revision'],'content_sha256':pin['content_sha256'],'reason':'The source exposes private information.',
        'idempotency_key':str(uuid4())})
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+earlier+'/decisions'
    post(reviewer,path,body(value,kind='pipeline',decision='declined',reason='Earlier claim does not meet the criteria.'),409)
    detail=owner.client.get('/api/bounties/'+value['bounty']['id']).json()
    assert detail['bounty']['submissions']==[]
    authored=solver.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']
    claim=next(row for row in authored['submissions'] if row['id']==sid)
    assert claim['contribution_note']['note_id']==pin['note_id'] and claim['contribution_note']['revision']==pin['revision']
    with app.state.db.transaction() as session:assert session.scalar(select(func.count()).select_from(BountyAward))==0


def test_future_policy_is_versioned_and_existing_offer_keeps_original_value(system):
    app,owner,reviewer,solver,supporter,_,now=system
    value=opened(system)
    next_policy={**allowance.INITIAL_CONFIGURATION,'monthly_units':12,'points_per_boost':150}
    with pytest.raises(ValueError,match='future'):
        allowance.configure_policy(app.state.db,app.state.settings,actor_id=reviewer.identifier,
            effective_month='2026-10',configuration=next_policy,now=now[0])
    configured=allowance.configure_policy(app.state.db,app.state.settings,actor_id=reviewer.identifier,
            effective_month='2026-11',configuration=next_policy,now=now[0])
    assert allowance.configure_policy(app.state.db,app.state.settings,actor_id=reviewer.identifier,
            effective_month='2026-11',configuration=next_policy,now=now[0])==configured
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        allowance.configure_policy(app.state.db,app.state.settings,actor_id=reviewer.identifier,
            effective_month='2026-11',configuration={**next_policy,'monthly_units':13},now=now[0])
    now[0]=datetime(2026,11,2,tzinfo=timezone.utc).timestamp()
    supporter=Actor(app,supporter.identifier)
    latest=supporter.client.get('/api/bounties/'+value['bounty']['id']).json()
    assert latest['policy']['id']==configured['id'] and latest['bounty']['base_reward_points']==100
    assert available(supporter)==12
    post(supporter,'/api/bounties/'+value['bounty']['id']+'/boosts',body(latest,
        terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=1,confirm_cost_units=1),409)
    latest=boost(supporter,latest)
    assert latest['bounty']['reward_points']==250 and available(supporter)==11


def test_owner_and_reviewer_cannot_admit_their_own_task_even_in_development(system):
    _,owner,reviewer,*_=system
    value=request(reviewer,create(reviewer))
    post(reviewer,'/api/bounties/'+value['bounty']['id']+'/admission-decisions',body(value,
        terms_sha256=value['bounty']['terms_sha256'],decision='approved',reason='Own task.',
        checks={key:True for key in ('scope','evidence','verification','duplicates','ownership')}),403)


@pytest.mark.parametrize('units',[0,-1,True,1.5,11])
def test_boost_units_are_bounded_positive_integers(system,units):
    _,_,_,_,supporter,*_=system
    value=opened(system)
    post(supporter,'/api/bounties/'+value['bounty']['id']+'/boosts',body(value,
        terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=units,confirm_cost_units=1),422)
    assert available(supporter)==10


def test_no_same_month_refund_or_expiry_can_increase_original_budget(system):
    _,owner,reviewer,solver,supporter,*_=system
    value=submit(solver,opened(system),published(solver,reviewer));sid=value['receipt']['submission_id']
    value=boost(supporter,value,3)
    assert available(supporter)==7
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+sid+'/decisions'
    b=body(value,kind='pipeline',decision='approved',reason='Independent review of the exact winning evidence.')
    first=post(reviewer,path,b)
    assert post(reviewer,path,b)['receipt']==first['receipt']
    assert available(supporter)==10
    assert first['bounty']['award']['points']==100
    history=supporter.client.get('/api/me/bounty-allowance').json()['ledger']
    assert len([row for row in history if row['kind']=='refund'])==1
    assert sum(row['available_delta'] for row in history)==10


def test_background_tags_reject_duplicates_after_normalization(system):
    _,owner,*_=system
    post(owner,'/api/bounties',{'terms':terms(background_tags=['groups',' groups ']),'idempotency_key':str(uuid4())},422)


def test_personal_activity_includes_contributions_but_not_other_private_tasks(system):
    _,owner,reviewer,solver,*_=system
    private=create(owner)
    value,_=historical_partial(system,solver,opened(system),published(solver,reviewer))
    own=create(solver)
    page=solver.client.get('/api/bounties?status=mine').json()['bounties']
    assert {task['id'] for task in page}=={own['bounty']['id'],value['bounty']['id']}
    assert private['bounty']['id'] not in {task['id'] for task in page}


def test_personal_status_filter_precedes_pagination_and_keeps_private_scope(system):
    _, owner, reviewer, solver, _, _, now = system
    draft = create(owner)
    now[0] += 1
    pending = request(owner, create(owner))
    now[0] += 1
    returned = decision(reviewer, request(owner, create(owner)), 'changes_requested')
    create(solver)
    path = '/api/bounties?status=mine&phase=attention&limit=1'
    first = owner.client.get(path).json()
    second = owner.client.get(path + '&offset=1').json()
    assert [first['bounties'][0]['id'], second['bounties'][0]['id']] == [returned['bounty']['id'], draft['bounty']['id']]
    assert first['pagination']['has_more'] and not second['pagination']['has_more']
    waiting = owner.client.get('/api/bounties?status=mine&phase=pending').json()['bounties']
    assert [task['id'] for task in waiting] == [pending['bounty']['id']]
    assert solver.client.get('/api/bounties?status=mine&phase=pending').json()['bounties'] == []
    assert owner.client.get('/api/bounties?phase=attention').status_code == 422
    assert owner.client.get('/api/bounties?status=mine&phase=unknown').status_code == 422


def test_proposal_stays_in_owner_activity_after_submission(system):
    _,owner,reviewer,solver,*_=system
    value=create(owner)
    for status in ('draft','pending'):
        activity=owner.client.get('/api/bounties?status=mine').json()['bounties']
        assert [(task['id'],task['status']) for task in activity]==[(value['bounty']['id'],status)]
        assert owner.client.get('/api/bounties').json()['bounties']==[]
        assert solver.client.get('/api/bounties?status=mine').json()['bounties']==[]
        if status=='draft':value=request(owner,value)
    queue=reviewer.client.get('/api/bounties/review-queue').json()['bounties']
    assert [(task['id'],task['status']) for task in queue]==[(value['bounty']['id'],'pending')]


def test_rejected_earlier_claim_cannot_destroy_later_qualified_offer(system):
    app,owner,reviewer,solver,supporter,reviewer2,_=system
    # An unresolved first claim keeps the two later approvals reviewable before
    # settlement, so a rejection can change the frozen offer without a refund.
    value=submit(reviewer2,opened(system),published(reviewer2,reviewer));blocker=value['receipt']['submission_id']
    value=submit(solver,value,published(solver,reviewer));first=value['receipt']['submission_id']
    value=boost(reviewer2,value,3)
    value=submit(supporter,value,published(supporter,reviewer));second=value['receipt']['submission_id']
    assert next(row for row in value['bounty']['submissions'] if row['id']==second)['offered_reward_points']==400
    value=historical_decision(system,reviewer,value,second)
    assert value['bounty']['reward_points']==400 and available(reviewer2)==7
    value=historical_decision(system,reviewer,value,first)
    assert value['bounty']['reward_points']==100 and available(reviewer2)==7
    value=historical_decision(system,reviewer,value,first,'declined')
    assert value['bounty']['reward_points']==400 and available(reviewer2)==7
    assert value['bounty']['award'] is None
    value=assess(reviewer,value,'pipeline','declined',submission_id=blocker)
    assert value['bounty']['award']['points']==400 and available(reviewer2)==7
    assert value['bounty']['award']['submission_id']==second
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Event).where(Event.kind=='refund'))==0


def test_review_queues_separate_admission_from_solutions_and_close_on_award(system):
    app,owner,reviewer,solver,*_=system
    proposed=request(owner,create(owner))
    admitted=opened(system)
    submitted=submit(solver,admitted,published(solver,reviewer))
    def queued(kind):return {r['id'] for r in reviewer.client.get('/api/bounties/review-queue?kind='+kind).json()['bounties']}
    assert queued('proposals')=={proposed['bounty']['id']}
    assert queued('solutions')=={submitted['bounty']['id']}
    assert queued('all')==queued('proposals')|queued('solutions')
    assert owner.client.get('/api/bounties/review-queue?kind=solutions').status_code==403
    awarded=assess(reviewer,submitted,'pipeline')
    assert awarded['bounty']['status']=='completed'
    assert queued('solutions')==set()
    assert queued('proposals')=={proposed['bounty']['id']}


def test_negative_bounty_flags_are_optional_atomic_and_target_the_correct_author(system):
    from crucible.account_moderation import AccountModerationEvent
    app,owner,reviewer,solver,*_=system
    proposed=request(owner,create(owner))
    path='/api/bounties/'+proposed['bounty']['id']+'/admission-decisions'
    payload=body(proposed,terms_sha256=proposed['bounty']['terms_sha256'],decision='approved',reason='Check review flag boundary.',checks={key:True for key in ('scope','evidence','verification','duplicates','ownership')},flag_author=True)
    post(reviewer,path,payload,422)
    payload.update(decision='changes_requested')
    result=post(reviewer,path,payload)
    assert post(reviewer,path,payload)['receipt']==result['receipt']
    value=submit(solver,opened(system),published(solver,reviewer))
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+value['receipt']['submission_id']+'/decisions'
    payload=body(value,kind='pipeline',decision='declined',reason='Synthetic negative solution review.',flag_author=True)
    post(owner,path,payload,403)
    result=post(reviewer,path,payload)
    assert post(reviewer,path,payload)['receipt']==result['receipt']
    assert 'flag_author' not in owner.client.get('/api/bounties/'+value['bounty']['id']).text
    with app.state.db.transaction() as session:
        flags=list(session.scalars(select(AccountModerationEvent)))
        assert len(flags)==2 and {r.user_id for r in flags}=={owner.identifier,solver.identifier}
        assert session.scalar(select(func.count()).select_from(BountyAward))==0
