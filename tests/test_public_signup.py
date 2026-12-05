"""Public discovery reuses the existing recipient-bound mailbox proof."""
from pathlib import Path
from dataclasses import replace
import re

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from crucible import beta_access as beta
from crucible.db import User
from test_api import Actor
from test_beta_boundary import PASSWORD, private_app


def open_window(app):
    with app.state.db.transaction(write=True) as session:
        link = beta.create_signup_link(session, app.state.settings, "Public signup", app.test_now[0],
                                       request_id=beta.PUBLIC_SIGNUP_ID)
        session.flush()
        return beta.signup_link_data(app.state.settings, link, app.test_now[0])


def claim(visitor, email):
    response = visitor.client.get('/api/session')
    assert response.headers['cache-control'] == 'no-store'
    window = response.json()['public_signup']
    token = window['url'].split('token=')[1]
    response = visitor.post('/api/access/signup-links/invitations', {'token': token, 'email': email})
    assert response.status_code == 200, response.text
    return response.json()['invitation']['url'].split('token=')[1]


def test_window_is_explicit_and_never_exposes_private_campaigns(private_app):
    app = private_app
    client = TestClient(app)
    with app.state.db.transaction(write=True) as session:
        beta.create_signup_link(session, app.state.settings, 'Private group', app.test_now[0])
    assert client.get('/api/session').json()['public_signup'] is None
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(beta.BetaSignupLink)) == 1
    link = open_window(app)
    response = client.get('/api/session')
    assert response.json()['public_signup'] == {'url': link['url'], 'expires_at': link['expires_at']}
    assert response.json()['access'] == {'mode': 'beta', 'allowed': False, 'status': 'anonymous'}
    assert client.get('/api/schemes').status_code == 401
    assert app.test_login('participant').client.get('/api/session').json()['public_signup'] is None
    with app.state.db.transaction(write=True) as session:
        beta.set_membership(session, app.test_member, 'revoked', app.test_now[0])
    assert app.test_login('participant').client.get('/api/session').json()['public_signup'] is None
    with app.state.db.transaction() as session:
        assert beta.public_signup_data(session, replace(app.state.settings, secret=b'c' * 32), app.test_now[0]) is None


def test_public_join_requires_verified_email_and_grants_only_participant_access(private_app):
    app = private_app
    window = open_window(app)
    visitor = Actor(app)
    credentials = {'handle': 'public_researcher', 'password': PASSWORD}
    assert visitor.post('/api/auth/register', credentials).status_code == 403
    token = claim(visitor, 'new@example.org')
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(User)) == 2
    response = visitor.post('/api/auth/register', {**credentials, 'invitation_token': token})
    assert response.status_code == 200, response.text
    visitor.csrf = response.json()['csrf_token']
    assert not response.json()['access']['allowed']
    assert visitor.client.get('/api/schemes').status_code == 403
    assert visitor.post('/api/access/invitations/verify/start', {'token': token}).status_code == 200
    mail = next(Path(app.state.settings.mail_outbox_dir).glob('*.eml')).read_text()
    code = re.search(r'code is: ([0-9]{8})', mail).group(1)
    assert 'To: new@example.org' in mail
    wrong = '00000000' if code != '00000000' else '00000001'
    assert visitor.post('/api/access/invitations/redeem', {'token': token, 'code': wrong}).status_code == 403
    assert visitor.post('/api/access/invitations/redeem', {'token': token, 'code': code}).status_code == 200
    payload = visitor.client.get('/api/session').json()
    assert payload['access']['allowed'] and payload['public_signup'] is None
    for name in ('manage_beta_access', 'invite_participants', 'moderate_accounts', 'review_protocol_proposals'):
        assert payload['capabilities'][name] is False
    app.test_now[0] = window['expires_at']
    # The browser session itself expires independently of the signup window.
    visitor.csrf = visitor.client.get('/api/session').json()['csrf_token']
    response = visitor.post('/api/auth/login', credentials)
    assert response.status_code == 200
    assert visitor.client.get('/api/session').json()['access']['allowed']
    assert TestClient(app).get('/api/session').json()['public_signup'] is None


@pytest.mark.parametrize('close', ['expire', 'revoke'])
def test_closing_public_window_invalidates_already_claimed_invitations(private_app, close):
    app = private_app
    window = open_window(app)
    visitor = Actor(app)
    token = claim(visitor, 'pending@example.org')
    if close == 'expire':
        app.test_now[0] = window['expires_at']
    else:
        with app.state.db.transaction(write=True) as session:
            beta.revoke_signup_link(session, beta.PUBLIC_SIGNUP_ID, app.test_now[0], reason='End signup')
    assert visitor.client.get('/api/session').json()['public_signup'] is None
    assert visitor.post('/api/auth/register', {'handle': 'too_late', 'password': PASSWORD,
                                             'invitation_token': token}).status_code == 403
    assert visitor.post('/api/access/signup-links/inspect', {'token': window['url'].split('token=')[1]}).status_code == 403
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(User)) == 2


def test_public_window_does_not_restore_revoked_or_suspended_accounts(private_app):
    app = private_app
    open_window(app)
    visitor = Actor(app)
    token = claim(visitor, 'revoked@example.org')
    member = app.test_login('participant')
    with app.state.db.transaction(write=True) as session:
        beta.set_membership(session, app.test_member, 'revoked', app.test_now[0])
    member = app.test_login('participant')
    assert member.post('/api/access/invitations/verify/start', {'token': token}).status_code == 403
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session, app.test_member, True, app.test_now[0], reason='Test')
    assert member.post('/api/access/invitations/verify/start', {'token': token}).status_code == 401
    assert Actor(app).post('/api/auth/login', {'handle': 'participant', 'password': PASSWORD}).status_code == 403
