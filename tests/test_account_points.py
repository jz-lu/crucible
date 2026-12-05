"""The header balance uses canonical scores and only the signed-in account."""
from dataclasses import replace

from fastapi.testclient import TestClient
import pytest

from crucible import beta_access, machine_auth
from crucible.app import create_app
from test_api import Actor
from test_beta_boundary import private_app
from test_calibrated_api import current_system
from test_people import receipt


def connect(app, browser, scopes=None):
    response = TestClient(app).post('/api/agent/connect/start', json={
        'label': 'Points read test', **({'scopes': scopes} if scopes is not None else {})})
    assert response.status_code == 200, response.text
    pending = response.json()
    path = '/api/agent/connect/' + pending['user_code']
    assert browser.client.get(path).json()['connection']['scopes'] == pending['scopes']
    assert browser.post(path + '/approve', {}).status_code == 200
    response = TestClient(app).post('/api/agent/connect/poll', json={'device_code': pending['device_code']})
    assert response.status_code == 200, response.text
    granted = response.json()
    assert granted['scopes'] == pending['scopes']
    client = TestClient(app, headers={'Authorization': 'Bearer ' + granted['access_token']})
    return client, granted


def test_own_points_matches_profile_and_cannot_select_a_different_account(current_system):
    app, _, _ = current_system
    assert TestClient(app).get('/api/me/points').status_code == 401
    alice, bob = Actor(app), Actor(app)
    a, b = alice.register('points_alice'), bob.register('points_bob')
    assert alice.client.get('/api/me/points').json()['account_points']['points'] == 0
    receipt(app, a['id'], 1)
    receipt(app, b['id'], 1, tick=1)
    for actor, owner, expected in ((alice, a, 100), (bob, b, 0)):
        response = actor.client.get('/api/me/points', params={'user_id': b['id']})
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        value = response.json()['account_points']
        assert value == {'user_id': owner['id'], 'points': expected,
                         'score_status': 'active', 'policy_id': 'crucible-points-v14'}
        assert actor.client.get('/api/people/'+owner['handle']).json()['person']['points'] == expected
        assert not {'records', 'methods', 'compute', 'rank'} & value.keys()
    alice.post('/api/auth/logout', {})
    assert alice.client.get('/api/me/points').status_code == 401


def test_reviewer_points_use_the_same_exclusion_policy(current_system):
    app, clock, settings = current_system
    actor = Actor(app)
    owner = actor.register('points_reviewer')
    receipt(app, owner['id'], 1)
    reviewer_app = create_app(replace(settings, reviewer_ids=(owner['id'],)), clock=lambda: clock[0], initialize=False)
    try:
        client = TestClient(reviewer_app)
        client.cookies.update(actor.client.cookies)
        response = client.get('/api/me/points')
        assert response.status_code == 200
        assert response.json()['account_points']['points'] == 0
        assert response.json()['account_points']['score_status'] == 'reviewer'
        assert client.get('/api/me/points', headers={'Authorization': 'Bearer invalid'}).status_code in (401,403)
        agent, _ = connect(reviewer_app, actor, ['points:read'])
        assert agent.get('/api/me/points').json()['account_points'] == response.json()['account_points']
    finally:
        reviewer_app.state.db.engine.dispose()


def test_points_scope_reads_only_its_owner_and_canonical_total(current_system):
    app, _, _ = current_system
    alice, bob = Actor(app), Actor(app)
    a, b = alice.register('points_alice'), bob.register('points_bob')
    receipt(app, a['id'], 1)
    receipt(app, b['id'], 1, tick=1)
    agent, _ = connect(app, alice, ['points:read'])
    # A different signed-in browser and caller-supplied selector cannot switch
    # the identity of the bearer connection or reveal the other account.
    agent.cookies.update(bob.client.cookies)
    response = agent.get('/api/me/points', params={'user_id': b['id'], 'handle': b['handle']})
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    assert response.json()['account_points'] == {
        'user_id': a['id'], 'points': 100, 'score_status': 'active', 'policy_id': 'crucible-points-v14'}
    assert response.json()['account_points'] == alice.client.get('/api/me/points').json()['account_points']
    assert bob.client.get('/api/me/points').json()['account_points']['points'] == 0
    for path in ('/api/session', '/api/agent/tokens', '/api/me/submissions',
                 '/api/me/source-usage', '/api/leaderboard', '/api/access/accounts'):
        assert agent.get(path).status_code == 403, path
    assert agent.post('/api/methods', json={'name': 'Forbidden', 'pseudocode': 'No write grant'}).status_code == 403
    assert machine_auth.required_scope('POST', '/api/me/points') is None
    for header in ('Bearer invalid', 'Bearer cru_' + 'x' * 43, ''):
        assert agent.get('/api/me/points', headers={'Authorization': header}).status_code == 401


def test_default_and_already_approved_connections_do_not_gain_points(current_system):
    app, _, _ = current_system
    actor = Actor(app)
    actor.register('points_default')
    agent, granted = connect(app, actor)
    assert 'points:read' not in granted['scopes']
    agent.cookies.update(actor.client.cookies)
    assert agent.get('/api/me/points').status_code == 403
    # A second, explicitly approved grant does not change the old credential.
    permitted, _ = connect(app, actor, ['points:read'])
    assert permitted.get('/api/me/points').status_code == 200
    assert agent.get('/api/me/points').status_code == 403


@pytest.mark.parametrize('state', ['expired', 'revoked', 'suspended', 'membership-revoked'])
def test_points_read_rechecks_credential_and_membership(private_app, state):
    app = private_app
    actor = app.test_login('participant')
    agent, granted = connect(app, actor, ['points:read'])
    assert agent.get('/api/me/points').status_code == 200
    with app.state.db.transaction(write=True) as session:
        token = session.get(machine_auth.MachineToken, granted['token']['id'])
        if state == 'expired':
            token.expires_at = app.test_now[0]
        elif state == 'revoked':
            token.revoked_at = app.test_now[0]
        elif state == 'suspended':
            session.add(beta_access.AccountState(user_id=app.test_member, suspended_at=app.test_now[0], reason='Fixture'))
        else:
            session.get(beta_access.BetaMembership, app.test_member).status = 'revoked'
    agent.cookies.update(actor.client.cookies)
    denied = agent.get('/api/me/points')
    assert denied.status_code == (401 if state in {'expired', 'revoked'} else 403)
    assert 'account_points' not in denied.json()
    assert denied.headers['cache-control'] == 'no-store'
