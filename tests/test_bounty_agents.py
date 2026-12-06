"""Explicit bounty scopes never inherit human review or default-token powers."""
from uuid import uuid4

import pytest

from crucible import machine_auth
from test_bounties import system, create, request, opened, decision, body, terms, submit, published, allowance
from test_notebook_agents import agent


def test_bounty_routes_are_explicit_and_absent_from_default_scopes(system):
    app, owner, *_ = system
    assert not set(machine_auth.BOUNTY_SCOPES) & set(machine_auth.DEFAULT_SCOPES)
    default = agent(app, owner, machine_auth.DEFAULT_SCOPES)
    for path in ['/api/bounties', '/api/me/bounty-allowance']:
        assert default.get(path).status_code == 403
    assert default.post('/api/bounties', json={'terms': terms(), 'idempotency_key': str(uuid4())}).status_code == 403
    assert machine_auth.required_scope('GET', '/api/bounties/review-queue') is None
    assert machine_auth.required_scope('POST', '/api/bounties/not-a-uuid/boosts') is None


def test_read_and_write_scopes_cannot_allocate_monthly_allowance(system):
    app, owner, *_ = system
    value = create(owner)
    for scopes in [('bounties:read',), ('bounties:write',)]:
        client = agent(app, owner, scopes)
        path = '/api/bounties/' + value['bounty']['id']
        assert client.get(path).status_code == (200 if scopes[0].endswith('read') else 403)
        assert client.post(path + '/admission-requests', json=body(value,
            terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],confirm_cost_units=1)).status_code == 403
    assert owner.client.get('/api/me/bounty-allowance').json()['allowance']['available_units'] == 10


def test_draft_deletion_requires_write_scope_and_ownership(system):
    app, owner, reviewer, solver, *_ = system
    value = create(owner)
    path = '/api/bounties/' + value['bounty']['id'] + '/deletions'
    payload = body(value)
    for scopes in (machine_auth.DEFAULT_SCOPES, ['bounties:read'], ['bounties:spend']):
        assert agent(app, owner, scopes).post(path, json=payload).status_code == 403
    assert agent(app, solver, ['bounties:write']).post(path, json=payload).status_code == 404
    writer = agent(app, owner, ['bounties:write'])
    first = writer.post(path, json=payload)
    assert first.status_code == 200 and first.json()['deleted'] is True
    assert writer.post(path, json=payload).json() == first.json()


def test_spend_scope_authorizes_only_exact_allowance_operations(system):
    app, owner, *_ = system
    value = create(owner)
    client = agent(app, owner, ['bounties:spend'])
    assert client.get('/api/bounties').status_code == 403
    assert client.post('/api/bounties',json={'terms':terms(),'idempotency_key':str(uuid4())}).status_code == 403
    payload = body(value,terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],confirm_cost_units=1)
    path='/api/bounties/'+value['bounty']['id']+'/admission-requests'
    assert client.post(path,json=payload).status_code == 200
    assert client.post(path,json=payload).status_code == 200
    assert owner.client.get('/api/me/bounty-allowance').json()['allowance']['available_units'] == 9


def test_atomic_proposals_require_both_writing_and_spending_permissions(system):
    app, owner, *_ = system
    existing = create(owner)['bounty']
    payload = {'terms': terms(), 'policy_id': allowance.INITIAL_ID,
               'confirm_cost_units': 1, 'idempotency_key': str(uuid4())}
    for scopes in (['bounties:read'], ['bounties:write'], ['bounties:spend']):
        client = agent(app, owner, scopes)
        assert client.post('/api/bounties/proposals', json=payload).status_code == 403
        assert client.post('/api/bounties/' + existing['id'] + '/proposals',
            json={**payload, 'expected_version': existing['version']}).status_code == 403
    client = agent(app, owner, ['bounties:write', 'bounties:spend'])
    created = client.post('/api/bounties/proposals', json=payload)
    assert created.status_code == 200 and created.json()['bounty']['status'] == 'pending'
    assert client.post('/api/bounties/proposals', json=payload).json()['receipt'] == created.json()['receipt']
    assert owner.client.get('/api/me/bounty-allowance').json()['allowance']['available_units'] == 9


def test_even_reviewer_agents_cannot_decide_or_discover_private_review_queue(system):
    app, owner, reviewer, *_ = system
    value=request(owner,create(owner))
    client=agent(app,reviewer,machine_auth.BOUNTY_SCOPES)
    client.cookies.update(reviewer.client.cookies)
    assert client.get('/api/bounties/review-queue').status_code == 403
    assert client.get('/api/bounties/'+value['bounty']['id']).status_code == 404
    identifier=value['bounty']['id']
    for suffix in ('/admission-decisions','/submissions/'+str(uuid4())+'/decisions'):
        assert machine_auth.required_scope('POST','/api/bounties/'+identifier+suffix) is None


@pytest.mark.parametrize('also_poster', [False, True])
def test_reviewer_token_cannot_complete_a_claim_even_with_human_cookies(system, also_poster):
    app,owner,reviewer,solver,_,reviewer2,_=system
    task=decision(reviewer2,request(reviewer,create(reviewer))) if also_poster else opened(system)
    value=submit(solver,task,published(solver,reviewer))
    sid=value['receipt']['submission_id']
    client=agent(app,reviewer,machine_auth.BOUNTY_SCOPES)
    client.cookies.update(reviewer.client.cookies)
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+sid+'/decisions'
    response=client.post(path,json=body(value,kind='pipeline',decision='approved',reason='Agent decision is forbidden.'))
    assert response.status_code==403
    detail=reviewer.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']
    assert detail['version']==value['bounty']['version'] and detail['award'] is None


def test_guidance_is_available_without_granting_other_private_resources(system):
    app,owner,*_=system
    client=agent(app,owner,['bounties:read'])
    assert client.get('/api/agent/pipeline').status_code == 200
    assert client.get('/api/notebook/export').status_code == 403
    assert client.get('/api/me/submissions').status_code == 403
