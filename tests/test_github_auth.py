"""Real browser/DB boundaries with fake, bounded GitHub HTTP responses only."""
import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
from threading import Event, local
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import MetaData, Table, delete, inspect, select, text

from crucible import beta_access as beta, github_auth as github
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import Database, LoginSession, User
from crucible.security import passwords, token_hash
from test_api import Actor
from test_beta_transfer import postgres  # Explicit local disposable PostgreSQL cluster only.

PASSWORD = "Synthetic local test password"
ACCESS = "gho_synthetic_not_a_real_provider_token"


@pytest.fixture
def system(tmp_path, monkeypatch):
    from crucible import dh_v4, registry
    monkeypatch.setattr(registry, "ADAPTERS", {(dh_v4.SCHEME_ID, dh_v4.SCHEME_VERSION): dh_v4})
    monkeypatch.setattr(registry, "CURRENT", {dh_v4.SCHEME_ID: dh_v4.SCHEME_VERSION})
    settings = Settings(f"sqlite:///{tmp_path / 'github.db'}", b"g" * 32,
        origins=("http://testserver",), access_mode="beta", rate_limits=False,
        github_login_enabled=True, github_client_id="synthetic_client",
        github_client_secret="synthetic-not-a-real-client-secret",
        mail_backend="local", mail_outbox_dir=str(tmp_path / "outbox"), mail_from="test@example.org")
    now = [3_600_600.0]
    app = create_app(settings, clock=lambda: now[0], initialize=True)
    state = SimpleNamespace(app=app, db=app.state.db, settings=settings, now=now, calls=[],
        profile={"id": 123456, "login": "github-person", "type": "User", "email": "ignored@example.org"},
        token={"access_token": ACCESS, "token_type": "bearer", "scope": ""}, response_override=None)
    actual_client = httpx.Client

    def provider(request):
        state.calls.append(request)
        if state.response_override:
            return state.response_override(request)
        if str(request.url) == "https://github.com/login/oauth/access_token":
            return httpx.Response(200, stream=httpx.ByteStream(json.dumps(state.token).encode()))
        assert str(request.url) == "https://api.github.com/user"
        assert request.headers["authorization"] == "Bearer " + ACCESS
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(state.profile).encode()))

    def client(**kwargs):
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        assert kwargs["timeout"].connect == 3 and kwargs["timeout"].read == 5
        return actual_client(transport=httpx.MockTransport(provider), **kwargs)

    monkeypatch.setattr(github.httpx, "Client", client)
    yield state
    app.state.db.engine.dispose()


def invitation(system):
    with system.db.transaction(write=True) as session:
        record, url = beta.create_invitation(session, system.settings, "new@example.org", system.now[0])
        return record.id, url.split("token=", 1)[1]


def local_user(system, handle="existing", *, linked_id=None):
    identifier = str(uuid4())
    with system.db.transaction(write=True) as session:
        session.add(User(id=identifier, handle=handle, password_hash=passwords.hash(PASSWORD), created_at=system.now[0]))
        session.flush()
        beta.set_membership(session, identifier, "active", system.now[0])
        if linked_id:
            session.add(github.GitHubIdentity(github_user_id=linked_id, user_id=identifier,
                github_login="old-login", created_at=system.now[0], last_login_at=system.now[0]))
    return identifier


def login(system, handle="existing"):
    actor = Actor(system.app)
    response = actor.post("/api/auth/login", {"handle": handle, "password": PASSWORD})
    assert response.status_code == 200, response.text
    actor.csrf = response.json()["csrf_token"]
    return actor


def start(system, actor, **body):
    if body.get("mode") == "link":
        body.setdefault("password", PASSWORD)
    response = actor.post("/api/auth/github/start", body)
    assert response.status_code == 200, response.text
    query = parse_qs(urlsplit(response.json()["authorization_url"]).query, keep_blank_values=True)
    assert query["scope"] == [""] and query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [system.settings.github_callback_url]
    assert "HttpOnly" in response.headers["set-cookie"] and "SameSite=lax" in response.headers["set-cookie"]
    return query


def callback(system, actor, query, *, code="synthetic-code", **parameters):
    # Real cross-site top-level callback omits the Strict login session cookie.
    # Supply only the dedicated Lax binding cookie to exercise that boundary.
    cookie = actor.client.cookies.get(system.settings.github_cookie_name)
    return actor.client.get("/api/auth/github/callback?" + urlencode({"state": query["state"][0], "code": code, **parameters}),
        headers={"Cookie": system.settings.github_cookie_name + "=" + cookie}, follow_redirects=False)


def status(response):
    assert response.status_code == 303
    assert response.headers["location"].startswith("/#auth?github=")
    return response.headers["location"].split("=", 1)[1]


def test_invitation_inspection_is_read_only_and_discloses_no_recipient(system):
    identifier, token = invitation(system)
    actor = Actor(system.app)
    for _ in range(2):
        response = actor.post('/api/access/invitations/inspect', {'token': token})
        assert response.status_code == 200
        assert set(response.json()) == {'status', 'expires_at'}
        assert response.json()['status'] == 'available'
        assert token not in response.text and 'new@example.org' not in response.text
    with system.db.transaction() as session:
        row = session.get(beta.BetaInvitation, identifier)
        assert row.redeemed_at is None and row.redeemed_by is None
        assert row.send_count == row.failed_attempts == 0
        assert session.get(beta.MailboxVerification, identifier) is None
        expiry = row.expires_at
    system.now[0] = expiry
    actor = Actor(system.app)  # The original browser session also expired.
    expired = actor.post('/api/access/invitations/inspect', {'token': token})
    assert expired.status_code == 403
    assert expired.json()['detail']['code'] == 'invitation_expired'
    with system.db.transaction() as session:
        assert session.get(beta.BetaInvitation, identifier).expires_at == expiry


def test_invitation_inspection_requires_browser_csrf(system):
    _, token = invitation(system)
    actor = Actor(system.app)
    rejected = actor.client.post('/api/access/invitations/inspect', json={'token': token})
    assert rejected.status_code == 403


def test_invited_provider_signup_chooses_handle_then_still_requires_mailbox_redemption(system):
    actor = Actor(system.app)
    invite_id, invite_token = invitation(system)
    old_session = actor.client.cookies[system.settings.cookie_name]
    query = start(system, actor, invitation_token=invite_token, return_route="#connect?code=ABCD-EFGH")
    flow_cookie = actor.client.cookies[system.settings.github_cookie_name]
    with system.db.transaction() as session:
        flow = session.get(github.GitHubFlow, token_hash(query["state"][0]))
        assert flow.original_session_hash == token_hash(old_session)
        assert flow.binding_hash == token_hash(flow_cookie.split(".")[1])
        assert invite_token not in flow.invitation_encrypted
        assert flow.invitation_id == invite_id
    assert status(callback(system, actor, query)) == "choose-handle"
    exchange = parse_qs(system.calls[0].content.decode())
    verifier = exchange["code_verifier"][0]
    assert base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=") == query["code_challenge"][0]
    pending = actor.client.get("/api/auth/github/pending").json()
    assert pending == {"pending": True, "github_login": "github-person", "suggested_handle": "github_person",
                       "return_route": "#connect?code=ABCD-EFGH", "invitation_token": invite_token}
    response = actor.post("/api/auth/github/complete", {"handle": "Chosen_Name"})
    assert response.status_code == 200, response.text
    actor.csrf = response.json()["csrf_token"]
    payload = response.json()
    assert payload["user"]["handle"] == "chosen_name" and payload["access"]["status"] == "pending"
    assert payload["auth"]["github_linked"] and not payload["auth"]["password_enabled"]
    assert actor.client.cookies[system.settings.cookie_name] != old_session
    with system.db.transaction() as session:
        user = session.get(User, payload["user"]["id"])
        assert user.password_hash is None
        assert session.get(github.GitHubIdentity, "123456").user_id == user.id
        assert session.get(LoginSession, token_hash(old_session)) is None
        assert session.get(beta.BetaMembership, user.id) is None
        assert session.get(beta.VerifiedMailbox, user.id) is None
        assert ACCESS not in json.dumps([dict(row) for row in session.execute(select(github.GitHubFlow.__table__)).mappings()])
    assert actor.client.get("/api/schemes").status_code == 403
    assert actor.post("/api/access/invitations/verify/start", {"token": invite_token}).status_code == 200
    import re
    code = re.search(r"code is: ([0-9]{8})", next(Path(system.settings.mail_outbox_dir).glob("*.eml")).read_text())[1]
    assert actor.post("/api/access/invitations/redeem", {"token": invite_token, "code": code}).status_code == 200
    assert actor.client.get("/api/session").json()["access"]["allowed"]
    assert status(callback(system, actor, query)) == "expired"
    assert len(system.calls) == 2


def test_password_signup_with_github_enabled_preserves_existing_accounts(system):
    local_user(system, "password_member")
    local_user(system, "linked_member", linked_id="123456")
    invite_id, invite_token = invitation(system)
    actor = Actor(system.app)
    with system.db.transaction() as session:
        before = session.execute(select(User.id, User.handle, User.password_hash, User.created_at).order_by(User.id)).all()
        links = session.execute(select(github.GitHubIdentity.__table__)).all()
    response = actor.post("/api/auth/register", {"handle": "new_person", "password": PASSWORD, "invitation_token": invite_token})
    assert response.status_code == 200, response.text
    payload = response.json()
    user_id = payload["user"]["id"]
    assert payload["auth"]["password_enabled"] and not payload["auth"]["github_linked"]
    assert payload["access"]["status"] == "pending" and not payload["access"]["allowed"]
    assert actor.client.get("/api/schemes").status_code == 403
    with system.db.transaction() as session:
        assert session.execute(select(User.id, User.handle, User.password_hash, User.created_at)
            .where(User.id != user_id).order_by(User.id)).all() == before
        assert session.execute(select(github.GitHubIdentity.__table__)).all() == links
        assert session.get(beta.BetaInvitation, invite_id).redeemed_at is None
    assert login(system, "new_person").client.get("/api/session").json()["user"]["id"] == user_id


def test_production_allows_password_signup_alongside_github(system):
    _, invite_token = invitation(system)
    settings = replace(system.settings, production=True,
        origins=("https://testserver",), mail_backend="disabled")
    app = create_app(settings, clock=lambda: system.now[0])
    try:
        with TestClient(app, base_url="https://testserver") as client:
            payload = client.get("/api/session").json()
            assert payload["auth"]["github_enabled"] is True
            response = client.post("/api/auth/register", json={"handle": "new_person", "password": PASSWORD, "invitation_token": invite_token},
                headers={"Origin": "https://testserver", "X-CSRF-Token": payload["csrf_token"]})
            assert response.status_code == 200, response.text
            assert response.json()["auth"]["password_enabled"] is True
            assert response.json()["access"]["allowed"] is False
    finally:
        app.state.db.engine.dispose()


def test_existing_linked_account_uses_numeric_id_despite_provider_rename(system):
    user_id = local_user(system, linked_id="123456")
    actor = Actor(system.app)
    old_session = actor.client.cookies[system.settings.cookie_name]
    query = start(system, actor, return_route="#notebook?view=map")
    system.profile["login"] = "renamed-person"
    response = callback(system, actor, query)
    assert response.status_code == 303 and response.headers["location"] == "/#notebook?view=map"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert actor.client.cookies[system.settings.cookie_name] != old_session
    payload = actor.client.get("/api/session").json()
    assert payload["user"] == {"id": user_id, "handle": "existing"}
    assert payload["auth"]["github_login"] == "renamed-person"
    assert actor.client.get("/api/auth/github/pending").json()["pending"] is False


def test_legacy_github_account_reports_missing_verified_mailbox_without_sending_recovery(system):
    from crucible.password_recovery import GENERIC_RESULT
    identifier = local_user(system, linked_id="123456")
    with system.db.transaction(write=True) as session:
        session.get(User, identifier).password_hash = None
    actor = Actor(system.app)
    query = start(system, actor)
    assert callback(system, actor, query).status_code == 303
    payload = actor.client.get('/api/session').json()
    actor.csrf = payload['csrf_token']
    assert payload['access']['allowed'] and payload['auth']['github_linked']
    assert payload['auth']['password_recovery'] and not payload['auth']['password_enabled']
    assert payload['auth']['email_verified'] is False
    with system.db.transaction() as session:
        assert github.auth_payload(session, system.settings, session.get(User, identifier))['email_verified'] is False
    response = actor.post('/api/auth/password/reset/start', {'handle':'existing'})
    assert response.status_code == 200 and response.json() == GENERIC_RESULT
    assert not list(Path(system.settings.mail_outbox_dir).glob('*.eml'))
    with system.db.transaction(write=True) as session:
        session.add(beta.VerifiedMailbox(user_id=identifier, email='verified@example.invalid', verified_at=system.now[0]))
    fresh = actor.client.get('/api/session').json()
    assert fresh['auth']['email_verified'] is True and fresh['user'] == payload['user']
    with system.db.transaction() as session:
        assert github.auth_payload(session, system.settings, session.get(User, identifier))['email_verified'] is True
    actor.client.close()


def test_existing_linked_invitee_keeps_browser_bound_invitation_continuation(system):
    user_id = local_user(system, linked_id="123456")
    with system.db.transaction(write=True) as session:
        session.execute(delete(beta.BetaMembership).where(beta.BetaMembership.user_id == user_id))
    _, token = invitation(system)
    actor = Actor(system.app)
    query = start(system, actor, invitation_token=token, return_route="#notebook")
    assert status(callback(system, actor, query)) == "complete"
    pending = actor.client.get("/api/auth/github/pending").json()
    assert pending["invitation_token"] == token and pending["return_route"] == "#notebook"
    assert actor.client.get("/api/session").json()["access"]["allowed"] is False
    assert actor.client.get("/api/schemes").status_code == 403


def unavailable_invitation(system, kind, user_id=None):
    identifier, token = invitation(system)
    with system.db.transaction(write=True) as session:
        record = session.get(beta.BetaInvitation, identifier)
        if kind.startswith("redeemed"):
            record.redeemed_at, record.redeemed_by = system.now[0] - 30, user_id
        if kind in {"expired", "redeemed_expired"}:
            record.expires_at = system.now[0] - 1
        if kind == "revoked":
            record.revoked_at = system.now[0]
        if kind == "locked":
            record.failed_attempts = beta.MAX_CODE_FAILURES
    if kind == "unknown":
        token = "cri_" + "z" * 43
    if kind == "malformed":
        token = "☃" * 47
    return identifier, token


@pytest.mark.parametrize("kind", ["redeemed", "redeemed_expired", "expired", "revoked", "locked", "unknown", "malformed"])
def test_existing_github_member_can_sign_in_through_an_unavailable_invite(system, kind):
    user_id = local_user(system, linked_id="123456")
    identifier, token = unavailable_invitation(system, kind, user_id)
    with system.db.transaction() as session:
        before_user = session.execute(select(User.id, User.handle, User.password_hash)).one()
        before_invite = dict(session.execute(select(beta.BetaInvitation.__table__).where(beta.BetaInvitation.id == identifier)).mappings().one())
    actor = Actor(system.app)
    query = start(system, actor, invitation_token=token, return_route="#notebook")
    response = callback(system, actor, query)
    assert response.status_code == 303 and response.headers["location"] == "/#notebook"
    payload = actor.client.get("/api/session").json()
    assert payload["user"]["id"] == user_id and payload["access"]["allowed"]
    assert login(system).client.get("/api/session").json()["user"]["id"] == user_id
    with system.db.transaction() as session:
        assert session.execute(select(User.id, User.handle, User.password_hash)).one() == before_user
        assert dict(session.execute(select(beta.BetaInvitation.__table__).where(beta.BetaInvitation.id == identifier)).mappings().one()) == before_invite


@pytest.mark.parametrize("kind", ["redeemed", "redeemed_expired", "expired", "revoked", "locked", "unknown"])
def test_unavailable_invite_cannot_create_an_account_by_either_method(system, kind):
    existing_id = local_user(system, "original")
    identifier, token = unavailable_invitation(system, kind, existing_id)
    actor = Actor(system.app)
    query = start(system, actor, invitation_token=token)
    expected = "invitation_redeemed" if kind.startswith("redeemed") else "invitation_expired" if kind == "expired" else "invitation_unavailable"
    assert status(callback(system, actor, query)) == expected
    assert actor.post("/api/auth/github/complete", {"handle": "duplicate"}).status_code == 409
    rejected = actor.post("/api/auth/register", {"handle": "duplicate", "password": PASSWORD, "invitation_token": token})
    assert rejected.status_code == 403 and rejected.json()["detail"]["code"] == expected
    assert actor.client.get("/api/session").json()["user"] is None
    with system.db.transaction() as session:
        assert session.scalars(select(User.id)).all() == [existing_id]
        assert session.scalars(select(github.GitHubIdentity)).all() == []


def test_old_invite_does_not_regrant_revoked_existing_membership(system):
    user_id = local_user(system, linked_id="123456")
    _, token = unavailable_invitation(system, "redeemed", user_id)
    with system.db.transaction(write=True) as session:
        beta.set_membership(session, user_id, "revoked", system.now[0])
    actor = Actor(system.app)
    query = start(system, actor, invitation_token=token)
    assert status(callback(system, actor, query)) == "complete"
    assert actor.client.get("/api/session").json()["user"]["id"] == user_id
    assert actor.client.get("/api/schemes").status_code == 403
    with system.db.transaction() as session:
        assert session.get(beta.BetaMembership, user_id).status == "revoked"


@pytest.mark.parametrize("stored_route", ["https://evil.invalid", "//evil.invalid", "#challenge\r\nLocation: https://evil.invalid"])
def test_completed_login_rechecks_stored_return_route(system, stored_route):
    local_user(system, linked_id="123456")
    actor = Actor(system.app)
    query = start(system, actor)
    with system.db.transaction(write=True) as session:
        session.get(github.GitHubFlow, token_hash(query["state"][0])).return_route = stored_route
    response = callback(system, actor, query)
    assert response.status_code == 303 and response.headers["location"] == "/#challenge"
    assert actor.client.get("/api/session").json()["user"]["handle"] == "existing"


def test_no_email_or_handle_merge_and_no_new_account_without_invitation(system):
    existing_id = local_user(system, "github_person")
    actor = Actor(system.app)
    query = start(system, actor)
    assert status(callback(system, actor, query)) == "invite-required"
    with system.db.transaction() as session:
        assert session.scalars(select(User.id)).all() == [existing_id]
        assert session.get(github.GitHubIdentity, "123456") is None
    _, token = invitation(system)
    query = start(system, actor, invitation_token=token)
    assert status(callback(system, actor, query)) == "choose-handle"
    assert actor.post("/api/auth/github/complete", {"handle": "github_person"}).status_code == 409
    result = actor.post("/api/auth/github/complete", {"handle": "separate_account"})
    assert result.status_code == 200 and result.json()["user"]["id"] != existing_id


def test_existing_account_links_explicitly_without_changing_password_or_account(system):
    user_id = local_user(system)
    actor = login(system)
    content = {"title": "Existing private note", "claim": "Synthetic account continuity check.",
        "conditions": "Disposable test database only.", "body": "Keep this note under the original account.", "tags": []}
    saved = actor.post("/api/notebook/notes", {"content": content, "idempotency_key": str(uuid4())})
    assert saved.status_code == 200, saved.text
    note_id = saved.json()["note"]["id"]
    note_before = actor.client.get("/api/notebook/notes/" + note_id).json()
    assert actor.post("/api/auth/github/start", {"mode": "login"}).status_code == 409
    with system.db.transaction() as session:
        before = session.get(User, user_id).password_hash
    query = start(system, actor, mode="link", return_route="#person/existing")
    response = callback(system, actor, query)
    assert response.status_code == 303 and response.headers["location"] == "/#person/existing"
    payload = actor.client.get("/api/session").json()
    assert payload["user"]["id"] == user_id and payload["auth"]["github_linked"]
    assert actor.client.get("/api/notebook/notes/" + note_id).json() == note_before
    password_actor = login(system)
    assert password_actor.client.get("/api/session").json()["user"]["id"] == user_id
    assert password_actor.client.get("/api/notebook/notes/" + note_id).json() == note_before
    github_actor = Actor(system.app)
    query = start(system, github_actor, return_route="#notebook")
    response = callback(system, github_actor, query)
    assert response.status_code == 303 and response.headers["location"] == "/#notebook"
    assert github_actor.client.get("/api/session").json()["user"]["id"] == user_id
    assert github_actor.client.get("/api/notebook/notes/" + note_id).json() == note_before
    with system.db.transaction() as session:
        assert session.get(User, user_id).password_hash == before
        assert session.get(github.GitHubIdentity, "123456").user_id == user_id


def test_cannot_link_provider_already_linked_to_other_account(system):
    first = local_user(system, "first", linked_id="123456")
    local_user(system, "second")
    actor = login(system, "second")
    query = start(system, actor, mode="link")
    assert status(callback(system, actor, query)) == "identity-in-use"
    with system.db.transaction() as session:
        assert session.get(github.GitHubIdentity, "123456").user_id == first


def test_linking_requires_fresh_local_password_and_rejects_provider_only(system):
    user_id = local_user(system)
    actor = login(system)
    assert actor.post("/api/auth/github/start", {"mode": "link"}).status_code == 403
    assert actor.post("/api/auth/github/start", {"mode": "link", "password": "wrong password"}).status_code == 403
    with system.db.transaction(write=True) as session:
        assert session.scalars(select(github.GitHubFlow)).all() == []
        session.get(User, user_id).password_hash = None
    assert actor.post("/api/auth/github/start", {"mode": "link", "password": PASSWORD}).status_code == 403
    assert not system.calls


def test_password_changed_during_link_confirmation_cannot_issue_flow(system, monkeypatch):
    user_id = local_user(system)
    actor = login(system)
    actual = github.verify_password
    def verify(encoded, candidate):
        result = actual(encoded, candidate)
        with system.db.transaction(write=True) as session:
            session.get(User, user_id).password_hash = "changed-by-other-request"
        return result
    monkeypatch.setattr(github, "verify_password", verify)
    response = actor.post("/api/auth/github/start", {"mode": "link", "password": PASSWORD})
    assert response.status_code == 409
    with system.db.transaction() as session:
        assert session.scalars(select(github.GitHubFlow)).all() == []


def test_provider_only_user_cannot_enter_password_path_even_if_dummy_check_matches(system, monkeypatch):
    from crucible import app as app_module
    user_id = local_user(system)
    with system.db.transaction(write=True) as session:
        session.get(User, user_id).password_hash = None
    monkeypatch.setattr(app_module, "verify_password", lambda *_: True)
    actor = Actor(system.app)
    assert actor.post("/api/auth/login", {"handle": "existing", "password": PASSWORD}).status_code == 401
    assert actor.client.get("/api/session").json()["user"] is None


def test_state_browser_binding_csrf_origin_and_machine_boundary(system):
    actor = Actor(system.app)
    assert actor.client.get("/api/auth/github/start").status_code == 404
    assert actor.client.post("/api/auth/github/start", json={}, headers={"Origin": "http://testserver"}).status_code == 403
    assert actor.client.post("/api/auth/github/start", json={}, headers={"Origin": "https://evil.invalid", "X-CSRF-Token": actor.csrf}).status_code == 403
    assert actor.post("/api/auth/github/start", {"return_route": "https://evil.invalid"}).status_code == 422
    assert actor.post("/api/auth/github/start", {"return_route": "#join?token=unexpected"}).status_code == 422
    query = start(system, actor)
    attacker = Actor(system.app)
    response = attacker.client.get("/api/auth/github/callback?" + urlencode({"state": query["state"][0], "code": "code"}), follow_redirects=False)
    assert status(response) == "session-changed"
    assert not system.calls
    bad = {"state": ["A" * 43]}
    assert status(callback(system, actor, bad)) == "failed"
    assert not system.calls
    duplicate = actor.client.get("/api/auth/github/callback?" + urlencode({"state": query["state"][0], "code": "code"}) + "&state=duplicate", follow_redirects=False)
    assert status(duplicate) == "failed" and not system.calls
    assert actor.client.post("/api/auth/github/start", json={}, headers={"Authorization": "Bearer cru_" + "a" * 43}).status_code in {401, 403}


@pytest.mark.parametrize("change", ["logout", "suspend", "revoke"])
def test_session_revocation_during_provider_roundtrip_cannot_link(system, monkeypatch, change):
    user_id = local_user(system)
    actor = login(system)
    query = start(system, actor, mode="link")
    entered, release = Event(), Event()
    original = github.fetch_identity
    def delayed(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(github, "fetch_identity", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(callback, system, actor, query)
        assert entered.wait(3)
        try:
            with system.db.transaction(write=True) as session:
                if change == "logout":
                    session.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
                elif change == "suspend":
                    beta.set_suspension(session, user_id, True, system.now[0])
                else:
                    beta.set_membership(session, user_id, "revoked", system.now[0])
        finally:
            release.set()
        assert status(future.result(timeout=5)) == "session-changed"
    with system.db.transaction() as session:
        assert session.get(github.GitHubIdentity, "123456") is None


def test_callback_one_use_before_outbound_http_and_expiry(system, monkeypatch):
    local_user(system, linked_id="123456")
    actor = Actor(system.app)
    query = start(system, actor)
    entered, release = Event(), Event()
    original = github.fetch_identity
    def delayed(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(github, "fetch_identity", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(callback, system, actor, query)
        assert entered.wait(3)
        try:
            assert status(callback(system, actor, query)) == "expired"
        finally:
            release.set()
        completed = future.result(timeout=5)
        assert completed.status_code == 303 and completed.headers["location"] == "/#challenge"
    assert len(system.calls) == 2
    actor = Actor(system.app)
    query = start(system, actor)
    system.now[0] += 601
    assert status(callback(system, actor, query)) == "session-changed"
    assert len(system.calls) == 2


def test_pending_signup_rechecks_invitation_and_original_session(system):
    actor = Actor(system.app)
    invite_id, token = invitation(system)
    query = start(system, actor, invitation_token=token)
    assert status(callback(system, actor, query)) == "choose-handle"
    with system.db.transaction(write=True) as session:
        beta.invalidate_invitation(session, invite_id, system.now[0])
    assert actor.post("/api/auth/github/complete", {"handle": "new_person"}).status_code == 403
    with system.db.transaction() as session:
        assert session.scalars(select(User)).all() == []
    actor.post("/api/auth/logout", {})
    assert actor.client.get("/api/auth/github/pending").json() == {"pending": False}


def shared_invitation(system):
    with system.db.transaction(write=True) as session:
        link = beta.create_signup_link(session, system.settings, "Shared signup", system.now[0])
        session.flush()
        raw = beta.signup_link_data(system.settings, link, system.now[0])["url"].split("token=", 1)[1]
        _, url = beta.signup_invitation(session, system.settings, raw, "new@example.org", system.now[0])
        return link.id, url.split("token=", 1)[1]


@pytest.mark.parametrize("stage", ["callback", "complete"])
def test_parent_link_closed_during_github_signup_prevents_new_account(system, stage):
    identifier, token = shared_invitation(system)
    actor = Actor(system.app)
    query = start(system, actor, invitation_token=token)
    if stage == "complete":
        assert status(callback(system, actor, query)) == "choose-handle"
    with system.db.transaction(write=True) as session:
        beta.revoke_signup_link(session, identifier, system.now[0])
    if stage == "callback":
        assert status(callback(system, actor, query)) == "invitation_unavailable"
    else:
        assert actor.post("/api/auth/github/complete", {"handle": "closed_shared"}).status_code == 403
    with system.db.transaction() as session:
        assert session.scalar(select(User)) is None


@pytest.mark.parametrize("window_end", ["expiry", "closure"])
def test_password_signup_survives_launch_window_and_can_link_github_later(system, window_end):
    import re

    identifier, token = shared_invitation(system)
    with system.db.transaction() as session:
        link = session.get(beta.BetaSignupLink, identifier)
        deadline = link.expires_at
        shared_token = beta.signup_link_data(system.settings, link, system.now[0])["url"].split("token=", 1)[1]
    actor = Actor(system.app)
    response = actor.post("/api/auth/register", {
        "handle": "launch_researcher", "password": PASSWORD, "invitation_token": token,
    })
    assert response.status_code == 200, response.text
    registered = response.json()
    actor.csrf = registered["csrf_token"]
    user_id = registered["user"]["id"]
    assert registered["auth"]["password_enabled"] and not registered["auth"]["github_linked"]
    assert not registered["access"]["allowed"]
    assert actor.post("/api/access/invitations/verify/start", {"token": token}).status_code == 200
    mail = next(Path(system.settings.mail_outbox_dir).glob("*.eml")).read_text()
    code = re.search(r"code is: ([0-9]{8})", mail)[1]
    admitted = actor.post("/api/access/invitations/redeem", {"token": token, "code": code})
    assert admitted.status_code == 200 and admitted.json()["access"]["allowed"]
    assert actor.post("/api/auth/logout", {}).status_code == 200
    assert actor.client.get("/api/session").json()["user"] is None
    assert login(system, "launch_researcher").client.get("/api/session").json()["user"]["id"] == user_id

    if window_end == "expiry":
        system.now[0] = deadline
    else:
        with system.db.transaction(write=True) as session:
            beta.revoke_signup_link(session, identifier, system.now[0])
    newcomer = Actor(system.app)
    assert newcomer.post("/api/access/signup-links/invitations", {
        "token": shared_token, "email": "later@example.org",
    }).status_code == 403
    member = login(system, "launch_researcher")
    existing = member.client.get("/api/session").json()
    assert existing["user"]["id"] == user_id and existing["access"]["allowed"]
    assert system.calls == [], "Password signup and continued access must not contact GitHub"

    query = start(system, member, mode="link", return_route="#person/launch_researcher")
    linked = callback(system, member, query)
    assert linked.status_code == 303 and linked.headers["location"] == "/#person/launch_researcher"
    after = member.client.get("/api/session").json()
    assert after["user"]["id"] == user_id and after["auth"]["github_linked"]
    assert login(system, "launch_researcher").client.get("/api/session").json()["user"]["id"] == user_id


def test_available_shared_link_allows_github_account_but_still_requires_mailbox_proof(system):
    _, token = shared_invitation(system)
    actor = Actor(system.app)
    query = start(system, actor, invitation_token=token)
    assert status(callback(system, actor, query)) == "choose-handle"
    response = actor.post("/api/auth/github/complete", {"handle": "shared_github"})
    assert response.status_code == 200, response.text
    assert response.json()["access"]["allowed"] is False
    with system.db.transaction() as session:
        user = session.scalar(select(User).where(User.handle == "shared_github"))
        assert user is not None
        assert session.get(beta.BetaMembership, user.id) is None


@pytest.mark.parametrize("kind", ["scope", "bad_token_type", "invalid_id", "bot", "oversized", "compressed", "deep_json", "redirect", "timeout"])
def test_provider_failures_use_fixed_errors_without_credentials(system, kind):
    actor = Actor(system.app)
    query = start(system, actor)
    if kind == "scope":
        system.token["scope"] = "repo"
    elif kind == "bad_token_type":
        system.token["token_type"] = {"sensitive": ACCESS}
    elif kind == "invalid_id":
        system.profile["id"] = True
    elif kind == "bot":
        system.profile["type"] = "Bot"
    elif kind == "oversized":
        system.response_override = lambda request: httpx.Response(200, stream=httpx.ByteStream(b"x" * 65537))
    elif kind == "compressed":
        system.response_override = lambda request: httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"unused"))
    elif kind == "deep_json":
        system.response_override = lambda request: httpx.Response(200, stream=httpx.ByteStream(b"[" * 2000 + b"0" + b"]" * 2000))
    elif kind == "redirect":
        system.response_override = lambda request: httpx.Response(302, headers={"Location": "https://evil.invalid"})
    else:
        def fail(request):
            raise httpx.ReadTimeout(ACCESS, request=request)
        system.response_override = fail
    response = callback(system, actor, query)
    assert status(response) == "failed"
    assert ACCESS not in response.text and ACCESS not in str(response.headers)
    with system.db.transaction() as session:
        assert session.scalars(select(github.GitHubIdentity)).all() == []


def test_disabled_default_does_not_advertise_provider_or_break_password_login(system):
    local_user(system)
    app = create_app(replace(system.settings, github_login_enabled=False), clock=lambda: system.now[0])
    try:
        actor = Actor(app)
        assert actor.client.get("/api/session").json()["auth"]["github_enabled"] is False
        assert actor.post("/api/auth/github/start", {}).status_code == 404
        assert actor.post("/api/auth/login", {"handle": "existing", "password": PASSWORD}).status_code == 200
    finally:
        app.state.db.engine.dispose()


def test_configuration_requires_explicit_enable_credentials_and_one_canonical_origin(system):
    for changes in ({"github_client_id": ""}, {"github_client_secret": ""},
                    {"origins": ("http://localhost:8000", "http://127.0.0.1:8000")},
                    {"origins": ("http://testserver/path",)}, {"github_login_enabled": "true"}):
        with pytest.raises(RuntimeError):
            replace(system.settings, **changes)


@pytest.mark.parametrize("route", ["#home", "#challenge", "#challenge/teaching-dh-kem/7?profile=dh-v7-tier-1",
    "#scheme/ml-kem/compressed-v4/assumptions", "#assumptions", "#person/countableclouds", "#people",
    "#notebook?note=fixture", "#propose", "#reviews?section=schemes", "#about", "#connect?code=ABCD-EFGH"])
def test_actual_frontend_routes_can_be_preserved_through_oauth(system, route):
    actor = Actor(system.app)
    start(system, actor, return_route=route)
    assert actor.client.get("/api/auth/github/pending").json()["return_route"] == route


@pytest.fixture
def postgres_system(system, postgres):
    settings = replace(system.settings, database_url=postgres.url.render_as_string(hide_password=False))
    app = create_app(settings, clock=lambda: system.now[0])
    system.app, system.db, system.settings = app, app.state.db, settings
    try:
        yield system
    finally:
        app.state.db.engine.dispose()


def test_real_pg_link_restart_during_callback_does_not_invert_user_flow_locks(postgres_system, monkeypatch):
    system = postgres_system
    local_user(system)
    actor = login(system)
    query = start(system, actor, mode="link")
    callback_at_user, restart_has_user, release_callback = Event(), Event(), Event()
    context = local()
    original_fetch, original_lock = github.fetch_identity, beta.lock_user

    def fetch(*args):
        result = original_fetch(*args)
        context.callback = True
        return result

    def lock(session, user_id):
        if getattr(context, "callback", False):
            callback_at_user.set()
            assert release_callback.wait(5)
            return original_lock(session, user_id)
        user = original_lock(session, user_id)
        if callback_at_user.is_set():
            restart_has_user.set()
        return user

    monkeypatch.setattr(github, "fetch_identity", fetch)
    monkeypatch.setattr(beta, "lock_user", lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        callback_result = pool.submit(callback, system, actor, query)
        assert callback_at_user.wait(3)
        restart_result = pool.submit(actor.post, "/api/auth/github/start", {"mode": "link", "password": PASSWORD})
        try:
            assert restart_has_user.wait(3)
        finally:
            release_callback.set()
        assert restart_result.result(timeout=8).status_code == 200
        assert status(callback_result.result(timeout=8)) == "session-changed"
    with system.db.transaction() as session:
        assert session.scalars(select(github.GitHubIdentity)).all() == []
        flows = session.scalars(select(github.GitHubFlow)).all()
        assert len(flows) == 1 and flows[0].status == "started"


def test_real_pg_concurrent_signup_for_same_provider_cannot_create_duplicate_accounts(postgres_system):
    system = postgres_system
    actors = [Actor(system.app), Actor(system.app)]
    for actor in actors:
        _, token = invitation(system)
        query = start(system, actor, invitation_token=token)
        assert status(callback(system, actor, query)) == "choose-handle"
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(actor.post, "/api/auth/github/complete", {"handle": "concurrent_" + str(index)})
                   for index, actor in enumerate(actors)]
        assert sorted(future.result(timeout=8).status_code for future in futures) == [200, 409]
    with system.db.transaction() as session:
        assert len(session.scalars(select(User)).all()) == 1
        assert len(session.scalars(select(github.GitHubIdentity)).all()) == 1


def test_github_migration_preserves_existing_identity_and_rejects_destructive_downgrade(tmp_path, monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("CRUCIBLE_") or name == "DATABASE_URL":
            monkeypatch.delenv(name)
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("CRUCIBLE_DATA_DIR", str(tmp_path))
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "0020")
    db = Database(url)
    legacy_sessions = Table('login_sessions', MetaData(), autoload_with=db.engine)
    try:
        with db.transaction(write=True) as session:
            session.add(User(id="retained", handle="retained", password_hash="original-password-hash", created_at=1))
            session.flush()
            session.execute(legacy_sessions.insert().values(token_hash="a" * 64, user_id="retained", expires_at=12345))
        def snapshot():
            with db.engine.connect() as connection:
                return [tuple(row) for row in connection.execute(text("SELECT * FROM users"))], [tuple(row) for row in connection.execute(select(legacy_sessions))]
        before = snapshot()
        command.upgrade(config, "head")
        command.check(config)
        assert snapshot() == before
        assert next(c for c in inspect(db.engine).get_columns("users") if c["name"] == "password_hash")["nullable"]
        with db.transaction(write=True) as session:
            session.add(User(id="provider-only", handle="provider_only", password_hash=None, created_at=2))
        with pytest.raises(RuntimeError, match="provider-only"):
            command.downgrade(config, "0020")
        with db.transaction(write=True) as session:
            assert session.get(User, "provider-only").password_hash is None
            session.delete(session.get(User, "provider-only"))
        command.downgrade(config, "0020")
        assert snapshot() == before
    finally:
        db.engine.dispose()
