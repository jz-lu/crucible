"""One account query, plus one indexed signup lookup only for eligible visitors."""
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, event, update

from crucible import beta_access as beta, github_auth
from crucible.db import LoginSession
from crucible.security import token_hash
from test_browser_admission import selects
from test_beta_boundary import private_app
from test_github_auth import system as github_system, local_user, login


def assert_signup_lookup(queries, *, session_reads=1):
    assert len(queries) == session_reads + 1
    assert all('FROM login_sessions' in query for query in queries[:session_reads])
    assert 'FROM beta_signup_links' in queries[-1]
    assert 'WHERE beta_signup_links.id =' in queries[-1]


@pytest.mark.parametrize('window_available', [False, True])
def test_session_joins_account_and_github_state_without_changing_response(github_system, window_available):
    if window_available:
        with github_system.db.transaction(write=True) as session:
            beta.create_signup_link(session, github_system.settings, 'Public signup', github_system.now[0],
                                    request_id=beta.PUBLIC_SIGNUP_ID)
    identifier = local_user(github_system, linked_id="123456")
    actor = login(github_system)
    with selects(github_system.app) as queries:
        response = actor.client.get('/api/session')
    assert response.status_code == 200 and len(queries) == 1
    assert float(response.headers['server-timing'].removeprefix('app;dur=')) >= 0
    result = response.json()
    assert result['user'] == {'id': identifier, 'handle': 'existing'}
    assert result['access'] == {'mode': 'beta', 'status': 'active', 'allowed': True}
    assert result['public_signup'] is None
    assert result['csrf_token'] == actor.csrf
    assert result['auth'] == {'github_enabled': True, 'github_linked': True,
        'github_login': 'old-login', 'password_enabled': True, 'password_recovery': True,
        'email_verified': False, 'registration_flow': False}
    assert 'JOIN github_identities' in queries[0] and 'JOIN account_states' in queries[0]
    assert 'JOIN verified_mailboxes' in queries[0]
    with github_system.db.transaction(write=True) as session:
        session.add(beta.VerifiedMailbox(user_id=identifier,email='verified@example.invalid',verified_at=github_system.now[0]))
    with selects(github_system.app) as queries:
        verified = actor.client.get('/api/session').json()
    assert len(queries) == 1 and verified['auth']['email_verified'] is True
    with github_system.db.transaction(write=True) as session:
        session.execute(update(github_auth.GitHubIdentity).where(
            github_auth.GitHubIdentity.user_id == identifier).values(github_login='changed-login'))
        session.add(beta.AccountState(user_id=identifier, suspended_at=github_system.now[0]))
    with selects(github_system.app) as queries:
        fresh = actor.client.get('/api/session').json()
    assert len(queries) == 1 and fresh['auth']['github_login'] == 'changed-login'
    assert fresh['access'] == {'mode': 'beta', 'status': 'suspended', 'allowed': False}
    assert fresh['public_signup'] is None
    assert not any(fresh['capabilities'].values())
    with github_system.db.transaction(write=True) as session:
        session.execute(delete(github_auth.GitHubIdentity))
        session.execute(delete(beta.AccountState))
        session.execute(delete(beta.BetaMembership).where(beta.BetaMembership.user_id == identifier))
    with selects(github_system.app) as queries:
        missing = actor.client.get('/api/session').json()
    assert_signup_lookup(queries)
    assert missing['access'] == {'mode': 'beta', 'status': 'pending', 'allowed': False}
    assert (missing['public_signup'] is not None) == window_available
    assert missing['auth']['github_linked'] is False and missing['auth']['github_login'] is None


def test_anonymous_session_creation_and_reuse_keep_csrf_with_one_signup_lookup(private_app):
    client = TestClient(private_app)
    with selects(private_app) as queries:
        first = client.get('/api/session')
    assert first.status_code == 200
    assert_signup_lookup(queries, session_reads=0)
    with selects(private_app) as queries:
        second = client.get('/api/session')
    assert_signup_lookup(queries)
    assert first.json() == second.json()
    assert second.json()['user'] is None and second.json()['access']['allowed'] is False
    assert second.json()['public_signup'] is None
    assert first.headers['cache-control'] == second.headers['cache-control'] == 'no-store'
    assert 'set-cookie' not in second.headers
    client.close()


def test_signup_window_changes_are_fresh_within_the_same_query_budget(private_app):
    app = private_app
    with TestClient(app) as client:
        first = client.get('/api/session').json()
        assert first['public_signup'] is None
        with app.state.db.transaction(write=True) as session:
            link = beta.create_signup_link(session, app.state.settings, 'Public signup', app.test_now[0],
                                           request_id=beta.PUBLIC_SIGNUP_ID)
            expected = beta.signup_link_data(app.state.settings, link, app.test_now[0])
        with selects(app) as queries:
            opened = client.get('/api/session')
        assert_signup_lookup(queries)
        assert opened.json()['public_signup'] == {'url': expected['url'], 'expires_at': expected['expires_at']}
        with app.state.db.transaction(write=True) as session:
            beta.revoke_signup_link(session, beta.PUBLIC_SIGNUP_ID, app.test_now[0], reason='End window')
        with selects(app) as queries:
            closed = client.get('/api/session')
        assert_signup_lookup(queries)
        assert closed.json()['public_signup'] is None
        assert opened.json()['csrf_token'] == closed.json()['csrf_token'] == first['csrf_token']
        assert opened.headers['cache-control'] == closed.headers['cache-control'] == 'no-store'


def test_deleted_session_loses_identity_on_next_request(private_app):
    actor = private_app.test_login('participant')
    with private_app.state.db.transaction(write=True) as session:
        session.execute(delete(LoginSession).where(LoginSession.user_id == private_app.test_member))
    with selects(private_app) as queries:
        response = actor.client.get('/api/session')
    assert_signup_lookup(queries)
    assert response.json()['user'] is None
    assert response.json()['csrf_token'] != actor.csrf and 'set-cookie' in response.headers


def test_session_expiry_is_checked_after_joined_read(private_app):
    actor = private_app.test_login('participant')
    raw = actor.client.cookies[private_app.state.settings.cookie_name]
    with private_app.state.db.transaction() as session:
        expiry = session.get(LoginSession, token_hash(raw)).expires_at
    def advance(_, __, statement, ___, ____, _____):
        if statement.lstrip().lower().startswith('select') and 'FROM login_sessions' in statement:
            private_app.test_now[0] = expiry
    event.listen(private_app.state.db.engine, 'after_cursor_execute', advance)
    try:
        response = actor.client.get('/api/session')
    finally:
        event.remove(private_app.state.db.engine, 'after_cursor_execute', advance)
    assert response.status_code == 200 and response.json()['user'] is None
    assert response.json()['access']['allowed'] is False
    assert response.json()['csrf_token'] != actor.csrf
