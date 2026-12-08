"""Real account deletion boundaries: replay, retention and fresh identities."""
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from crucible import account_deletion as deletion, beta_access as beta, notebook, registration
from crucible.account_identity import display_handle
from crucible.db import LoginSession, User
from crucible.machine_auth import MachineToken
from crucible.security import token_hash
from test_api import Actor
from test_registration_flow import signup_app, verified, complete, count, PASSWORD
from test_notebook import create, content, request_publication, approve


def joined(app, handle='participant', email='person@example.invalid'):
    actor, flow, _ = verified(app, email=email)
    request, response = complete(actor, flow, handle=handle)
    assert response.status_code == 200, response.text
    actor.csrf = response.json()['csrf_token']
    actor.user = response.json()['user']
    actor.flow, actor.join_request = flow, request
    return actor


def body(actor, **extra):
    return {'request_id': str(uuid4()), 'expected_handle': actor.user['handle'], **extra}


def remove(actor, payload=None):
    return actor.post('/api/auth/account/delete', payload or body(actor))


def admin(app):
    actor = joined(app, 'administrator', 'administrator@example.invalid')
    # Synthetic role configuration, held by the same real route closures.
    object.__setattr__(app.state.settings, 'access_admin_ids', (actor.user['id'],))
    return actor


def test_unused_deletion_frees_email_and_handle_without_reusing_identity(signup_app):
    app = signup_app
    actor = joined(app)
    old = actor.user['id']
    raw = actor.client.cookies.get(app.state.settings.cookie_name)
    payload = body(actor)
    result = remove(actor, payload)
    assert result.status_code == 200, result.text
    assert result.json() == {'deleted': True, 'retention': 'removed', 'receipt_id': payload['request_id']}
    assert 'set-cookie' not in result.headers  # exact lost-reply retry retains only a revoked opaque credential
    assert count(app, User) == count(app, beta.VerifiedMailbox) == count(app, registration.RegistrationFlow) == 0
    with app.state.db.transaction() as session:
        assert session.get(LoginSession, token_hash(raw)) is None
        old_invitation = session.scalar(select(beta.BetaInvitation))
        assert old_invitation.revoked_at == app.test_now[0]
        old_invitation_hash = old_invitation.token_hash
    assert actor.client.get('/api/methods').status_code == 401
    assert actor.post('/api/auth/registration/complete', actor.join_request).status_code in (404, 409)
    fresh = joined(app)
    assert fresh.user['id'] != old
    assert fresh.client.get('/api/methods').json()['methods'] == []
    assert count(app, beta.BetaMembership) == 1
    with app.state.db.transaction() as session:
        assert session.scalar(select(beta.BetaInvitation).where(beta.BetaInvitation.redeemed_by == fresh.user['id'])).token_hash != old_invitation_hash


def test_exact_lost_response_replay_cannot_be_changed_or_used_as_auth(signup_app):
    app = signup_app
    actor = joined(app)
    payload = body(actor)
    result = remove(actor, payload)
    assert result.status_code == 200, result.text
    assert remove(actor, payload).json() == result.json()
    assert remove(actor, {**payload, 'expected_handle': 'someone_else'}).status_code == 409
    assert remove(Actor(app), payload).status_code == 409
    assert actor.post('/api/notebook/notes', {'content': content(), 'idempotency_key': str(uuid4())}).status_code == 401
    assert actor.client.get('/api/session').json()['user'] is None
    assert count(app, User) == 0


def test_browser_csrf_recent_auth_and_expected_account_are_required(signup_app):
    app = signup_app
    actor = joined(app)
    payload = body(actor)
    assert actor.client.post('/api/auth/account/delete', json=payload).status_code == 403
    assert actor.client.post('/api/auth/account/delete', json=payload, headers={
        'Origin': 'http://testserver', 'X-CSRF-Token': actor.csrf, 'Authorization': 'Bearer fake'}).status_code in (401, 403)
    assert remove(actor, {**payload, 'expected_handle': 'wrong_person'}).status_code == 409
    app.test_now[0] += deletion.RECENT_SECONDS + 1
    denied = remove(actor, payload)
    assert denied.status_code == 409 and 'sign in again' in denied.json()['detail']
    assert count(app, User) == 1
    login = actor.post('/api/auth/login', {'handle': 'person@example.invalid', 'password': PASSWORD})
    assert login.status_code == 200, login.text
    actor.csrf = login.json()['csrf_token']
    assert remove(actor, payload).status_code == 200


def test_preexisting_session_without_auth_time_is_not_recent(signup_app):
    actor = joined(signup_app)
    raw = actor.client.cookies.get(signup_app.state.settings.cookie_name)
    with signup_app.state.db.transaction(write=True) as session:
        session.get(LoginSession, token_hash(raw)).authenticated_at = None
    assert actor.client.get('/api/session').json()['user'] == actor.user
    assert remove(actor).status_code == 409


def test_published_history_survives_without_old_profile_or_new_account_access(signup_app):
    app = signup_app
    reviewer, author = admin(app), joined(app)
    saved = create(author, content(title='Retained public result'))
    request_publication(author, saved)
    approve(reviewer, saved)
    pin = (saved['id'], saved['revision'], saved['content_sha256'])
    private = create(author, content(title='Private unsent text', body='secret unsent text'))
    result = remove(author)
    assert result.status_code == 200, result.text
    assert result.json()['retention'] == 'history_retained'
    with app.state.db.transaction() as session:
        retained = session.get(User, author.user['id'])
        assert display_handle(retained.handle) == 'Deleted account' and retained.password_hash is None
        assert session.get(notebook.NotebookNote, private['id']).latest_revision == 0
        assert session.scalar(select(func.count()).select_from(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == private['id'])) == 0
        assert session.scalar(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == pin[0])).content_sha256 == pin[2]
    public = reviewer.client.get('/api/notebook/notes/' + pin[0]).json()['note']
    assert public['owner']['handle'] == 'Deleted account'
    assert public['content_sha256'] == pin[2]
    assert reviewer.client.get('/api/people/participant').status_code == 404
    assert all(row['handle'] != 'Deleted account' for row in reviewer.client.get('/api/people').json()['people'])
    assert author.user['id'] not in [row['id'] for row in reviewer.client.get('/api/access/accounts?status=all').json()['accounts']]
    fresh = joined(app)
    assert fresh.user['id'] != author.user['id']
    assert fresh.client.get('/api/notebook/notes/' + private['id']).status_code == 404
    assert fresh.post('/api/notebook/notes/' + pin[0] + '/revisions', {
        'expected_revision': pin[1], 'content_sha256': pin[2], 'content': content(),
        'idempotency_key': str(uuid4())}).status_code in (403, 404)


def test_unpublished_but_submitted_note_is_not_erased(signup_app):
    app = signup_app
    reviewer, author = admin(app), joined(app)
    submitted = request_publication(author, create(author, content(title='Submitted for review')))
    result = remove(author)
    assert result.status_code == 200, result.text
    row = reviewer.client.get('/api/notebook/notes/' + submitted['id']).json()['note']
    assert row['revisions'][0]['content']['title'] == 'Submitted for review'
    assert row['owner']['handle'] == 'Deleted account'
    fresh = joined(app)
    assert fresh.client.get('/api/notebook/notes/' + submitted['id']).status_code == 404


def test_admin_can_remove_unused_or_suspended_accounts_but_not_self_or_configured_roles(signup_app):
    app = signup_app
    reviewer, target, other = admin(app), joined(app), joined(app, 'other', 'other@example.invalid')
    endpoint = '/api/access/accounts/' + target.user['id'] + '/delete'
    payload = body(target)
    assert other.post(endpoint, payload).status_code == 403
    assert remove(reviewer).status_code == 403
    assert reviewer.post('/api/access/accounts/' + reviewer.user['id'] + '/delete', body(reviewer)).status_code == 403
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session, target.user['id'], True, app.test_now[0], reason='Synthetic fixture')
    result = reviewer.post(endpoint, payload)
    assert result.status_code == 200, result.text
    assert reviewer.post(endpoint, payload).json() == result.json()
    assert reviewer.post(endpoint, {**payload, 'expected_handle': 'different'}).status_code == 409
    assert target.client.get('/api/methods').status_code == 401


def test_connected_agents_are_revoked_and_unknown_work_keeps_disabled_identity(signup_app):
    app = signup_app
    actor = joined(app)
    from crucible.db import Method
    from crucible.machine_auth import DeviceConnection
    token_id, token = str(uuid4()), 'synthetic-old-agent-token'
    with app.state.db.transaction(write=True) as session:
        session.add(MachineToken(id=token_id, user_id=actor.user['id'], token_hash=token_hash(token),
            label='Fixture', scopes=['challenges:read'], created_at=app.test_now[0], expires_at=app.test_now[0] + 1000))
        session.flush()
        session.add(DeviceConnection(id=str(uuid4()), user_code='ABCD-ABCD', device_hash=token_hash('fixture-device'),
            label='Fixture', scopes=['challenges:read'], created_at=app.test_now[0], expires_at=app.test_now[0] + 1000,
            approved_user_id=actor.user['id'], approved_at=app.test_now[0], token_id=token_id))
    response = actor.post('/api/methods', {'name': 'Retained method', 'pseudocode': 'A public-input bounded test.'})
    assert response.status_code == 200, response.text
    result = remove(actor)
    assert result.status_code == 200, result.text
    assert result.json()['retention'] == 'history_retained'
    with app.state.db.transaction() as session:
        assert session.get(MachineToken, token_id) is None
        connection = session.scalar(select(DeviceConnection))
        assert connection.denied_at is not None and connection.approved_user_id is None and connection.token_id is None
        assert session.scalar(select(Method)).name == 'Retained method'
        with pytest.raises(HTTPException) as denied:
            beta.set_membership(session, actor.user['id'], 'active', app.test_now[0])
        assert denied.value.status_code == 404


def test_automatic_legacy_cleanup_only_expires_inactive_never_admitted_accounts(signup_app):
    app = signup_app
    now = app.test_now[0]
    cases = {name: str(uuid4()) for name in ('expired', 'recent', 'session', 'verified', 'admitted', 'suspended', 'history')}
    from crucible.db import Method
    with app.state.db.transaction(write=True) as session:
        session.add_all(User(id=uid, handle=name, created_at=now - (1 if name == 'recent' else 8 * 86400)) for name, uid in cases.items())
        session.flush()
        session.add(LoginSession(token_hash=token_hash('live-fixture'), user_id=cases['session'], expires_at=now + 60))
        session.add(beta.VerifiedMailbox(user_id=cases['verified'], email='verified@example.invalid', verified_at=now))
        beta.set_membership(session, cases['admitted'], 'active', now)
        beta.set_suspension(session, cases['suspended'], True, now)
        session.add(Method(id=str(uuid4()), user_id=cases['history'], name='Historical method', pseudocode='Retained work', created_at=now))
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 1
    with app.state.db.transaction() as session:
        assert session.get(User, cases['expired']) is None
        assert all(session.get(User, uid) is not None for name, uid in cases.items() if name != 'expired')
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 0
