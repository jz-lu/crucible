"""Discard is explicit, transactional, admin-only and never removes contributions."""
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from crucible import beta_access as beta, machine_auth
from crucible.db import LoginSession, User, Method
from crucible.github_auth import GitHubIdentity
from crucible.security import token_hash
from test_account_moderation import system, get
from test_beta_invitations import beta_system


def pending(s):
    identifier = s.users['unfinished'] = str(uuid4())
    with s.db.transaction(write=True) as session:
        session.add(User(id=identifier, handle='unfinished', password_hash='private fixture', created_at=s.now[0]))
        session.flush()
        session.add(LoginSession(token_hash=token_hash('old-pending-session'), user_id=identifier, expires_at=s.now[0]+3600))
        session.add(GitHubIdentity(github_user_id='fixture-identity', user_id=identifier,
            github_login='fixture-pending', created_at=s.now[0], last_login_at=s.now[0]))
    return identifier


def discard(s, identifier, *, key=None, handle='unfinished', actor='alice'):
    return s.post('/api/access/accounts/' + identifier + '/discard-registration',
        {'request_id': key or str(uuid4()), 'expected_handle': handle}, actor)


def test_discard_releases_only_username_and_credentials_and_replays_exactly(system):
    s = system; identifier = pending(s); key = str(uuid4())
    controls = get(s, '/api/access/accounts/' + identifier).json()['account']
    assert controls['can_discard_registration'] is False  # Superseded in the UI by account deletion.
    assert controls['can_delete'] is True
    result = discard(s, identifier, key=key)
    assert result.status_code == 200, result.text
    assert result.json()['released_handle'] == 'unfinished'
    assert discard(s, identifier, key=key).json()['replayed'] is True
    assert discard(s, identifier, key=key, handle='different').status_code == 409
    assert get(s, '/api/access/accounts/' + identifier).status_code == 404
    assert identifier not in [row['id'] for row in get(s).json()['accounts']]
    with s.db.transaction(write=True) as session:
        old = session.get(User, identifier)
        assert old.password_hash is None and old.handle != 'unfinished'
        assert session.get(beta.AccountState, identifier).suspended_at is not None
        assert session.get(LoginSession, token_hash('old-pending-session')) is None
        assert session.scalar(select(GitHubIdentity).where(GitHubIdentity.user_id == identifier)) is None
        assert session.get(beta.AccessEvent, key).details == {'released_handle': 'unfinished'}
        replacement = User(id=str(uuid4()), handle='unfinished', created_at=s.now[0])
        session.add(replacement); session.flush()
        assert replacement.id != old.id
        assert session.get(beta.BetaMembership, replacement.id) is None


@pytest.mark.parametrize('existing', ['active', 'revoked', 'mailbox', 'contribution', 'past_membership'])
def test_admitted_verified_or_contributing_accounts_are_not_discardable(system, existing):
    s = system; identifier = pending(s)
    with s.db.transaction(write=True) as session:
        if existing in {'active', 'revoked'}:
            beta.set_membership(session, identifier, existing, s.now[0])
        elif existing == 'mailbox':
            session.add(beta.VerifiedMailbox(user_id=identifier, email='verified@example.invalid', verified_at=s.now[0]))
        elif existing == 'contribution':
            session.add(Method(id=str(uuid4()), user_id=identifier, name='Retained work', pseudocode='Keep this.', created_at=s.now[0]))
        else:
            session.add(beta.AccessEvent(id=str(uuid4()), user_id=identifier, actor_id=s.users['alice'],
                action='membership_granted', created_at=s.now[0], details={}))
    response = discard(s, identifier)
    assert response.status_code == 409, response.text
    with s.db.transaction() as session:
        assert session.get(User, identifier).handle == 'unfinished'
        assert (session.get(LoginSession, token_hash('old-pending-session')) is None) == (existing == 'revoked')


def test_state_rechecked_after_inspection_and_csrf_roles_and_handle_are_enforced(system):
    s = system; identifier = pending(s)
    assert discard(s, identifier, actor='bob').status_code == 403
    assert discard(s, s.users['alice'], handle='alice').status_code == 403
    assert discard(s, identifier, handle='wrong_name').status_code == 409
    path = '/api/access/accounts/' + identifier + '/discard-registration'
    assert machine_auth.required_scope('POST', path) is None
    assert s.client.post(path, json={'request_id':str(uuid4()), 'expected_handle':'unfinished'},
                         headers={'x-user':s.users['alice']}).status_code == 403
    def admit_before_write():
        with s.db.transaction(write=True) as session:
            beta.set_membership(session, identifier, 'active', s.now[0])
    s.before_write = admit_before_write
    assert discard(s, identifier).status_code == 409


def test_cleanup_failure_rolls_back_username_credentials_and_suspension_together(system):
    s = system; identifier = pending(s); key = str(uuid4())
    def denied(_, __, statement, ___, ____, _____):
        if statement.lower().startswith('delete from github_identities'):
            raise RuntimeError('Synthetic runtime permission failure')
    event.listen(s.db.engine, 'before_cursor_execute', denied)
    try:
        with pytest.raises(RuntimeError, match='Synthetic runtime permission failure'):
            discard(s, identifier, key=key)
    finally:
        event.remove(s.db.engine, 'before_cursor_execute', denied)
    with s.db.transaction() as session:
        assert session.get(User, identifier).handle == 'unfinished'
        assert session.get(User, identifier).password_hash == 'private fixture'
        assert session.get(LoginSession, token_hash('old-pending-session')) is not None
        assert session.get(beta.AccountState, identifier) is None
        assert session.get(beta.AccessEvent, key) is None
        assert session.scalar(select(GitHubIdentity).where(GitHubIdentity.user_id == identifier)) is not None
    assert discard(s, identifier, key=key).status_code == 200
