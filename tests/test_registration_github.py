"""Real signup/callback boundaries with synthetic, bounded provider replies."""
from dataclasses import replace
import json
import secrets
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from crucible import beta_access as beta, github_auth as github, registration as reg
from crucible.app import create_app
from crucible.db import User
from test_api import Actor
from test_github_auth import system as github_system, callback, status, local_user, ACCESS
from test_registration_flow import count, code, complete


@pytest.fixture
def signup(github_system):
    system = github_system
    system.app.state.db.engine.dispose()
    system.settings = replace(system.settings, registration_flow_enabled=True)
    system.app = create_app(system.settings, clock=lambda:system.now[0])
    system.db = system.app.state.db
    system.app.test_now = system.now
    with system.db.transaction(write=True) as session:
        record = beta.create_signup_link(session, system.settings, 'Synthetic signup', system.now[0],
                                         request_id=beta.PUBLIC_SIGNUP_ID)
        system.token_value = beta.signup_link_data(system.settings, record, system.now[0])['url'].split('token=')[1]
    system.token['scope'] = 'user:email'
    def provider(request):
        url = str(request.url)
        if url == 'https://github.com/login/oauth/access_token':
            value = system.token
        else:
            assert request.headers['authorization'] == 'Bearer '+ACCESS
            assert url == 'https://api.github.com/user', 'Signup must not request GitHub email access.'
            value = system.profile
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(value).encode()))
    system.response_override = provider
    yield system


def start(system, token=None, *, email='primary@example.invalid', email_first=True):
    actor = Actor(system.app)
    body = {'flow_id':str(uuid4()), 'binding':secrets.token_urlsafe(32)}
    response = actor.post('/api/auth/registration/start', {**body,'method':'email' if email_first else 'github',
        **({'email': email} if email_first else {}), 'admission_token':token or system.token_value})
    assert response.status_code == 200, response.text
    assert response.json()['state'] == ('verify' if email_first else 'github')
    if email_first:
        assert actor.post('/api/auth/github/start', {'mode':'signup', 'registration':body}).status_code == 409
        verified = actor.post('/api/auth/registration/verify', {**body, 'code': code(system.app, body)})
        assert verified.status_code == 200, verified.text
    return actor, body, authorize(actor, body)


def authorize(actor, body):
    response = actor.post('/api/auth/github/start', {'mode':'signup', 'registration':body,'return_route':'#home'})
    assert response.status_code == 200, response.text
    query = parse_qs(urlsplit(response.json()['authorization_url']).query)
    assert not query.get('scope') and query['code_challenge_method'] == ['S256']
    return query


def finish(system, actor, body, query):
    assert status(callback(system, actor, query)) == 'finish-signup'
    pending = actor.client.get('/api/auth/github/pending').json()
    assert pending['registration_flow'] == body['flow_id']
    result = actor.post('/api/auth/registration/status', body)
    assert result.status_code == 200, result.text
    return result.json()


def test_verified_github_identity_creates_nothing_until_final_join(signup):
    system = signup
    actor, body, query = start(system)
    result = finish(system, actor, body, query)
    assert result['state'] == 'details' and result['email'] == 'primary@example.invalid'
    assert result['suggested_handle'] == 'github_person'
    for model in (User, github.GitHubIdentity, beta.VerifiedMailbox, beta.BetaInvitation):
        assert count(system.app, model) == 0
    assert count(system.app, reg.RegistrationMail) == 0  # Consumed code delivery is removed after proof.
    response = complete(actor, body, handle='chosen_handle', password=None)[1]
    assert response.status_code == 200, response.text
    user = response.json()['user']
    with system.db.transaction() as session:
        assert session.get(User, user['id']).password_hash is None
        assert session.get(github.GitHubIdentity, '123456').user_id == user['id']
        assert session.get(beta.VerifiedMailbox, user['id']).email == 'primary@example.invalid'


@pytest.mark.parametrize('stage', ['start', 'callback', 'join'])
@pytest.mark.parametrize('closure', ['expired', 'revoked'])
def test_verified_github_email_cannot_bypass_closed_public_signup(signup, stage, closure):
    system = signup
    if stage != 'start':
        actor, body, query = start(system)
        if stage == 'join':
            assert finish(system, actor, body, query)['state'] == 'details'
    with system.db.transaction(write=True) as session:
        link = session.get(beta.BetaSignupLink, beta.PUBLIC_SIGNUP_ID)
        if closure == 'expired':
            link.expires_at = system.now[0] - 1
        else:
            link.revoked_at = system.now[0]
    if stage == 'start':
        actor = Actor(system.app)
        result = actor.post('/api/auth/registration/start', {'flow_id': str(uuid4()),
            'binding': secrets.token_urlsafe(32), 'method': 'github', 'admission_token': system.token_value})
        assert result.status_code == 403
    elif stage == 'callback':
        result = callback(system, actor, query)
        assert result.status_code == 403 or result.status_code == 303 and status(result) != 'finish-signup'
        assert complete(actor, body, password=None)[1].status_code != 200
    else:
        assert complete(actor, body, password=None)[1].status_code == 403
    for model in (User, github.GitHubIdentity, beta.VerifiedMailbox, beta.BetaMembership):
        assert count(system.app, model) == 0


def test_closed_public_signup_still_accepts_a_valid_personal_github_invitation(signup):
    system = signup
    with system.db.transaction(write=True) as session:
        session.get(beta.BetaSignupLink, beta.PUBLIC_SIGNUP_ID).expires_at = system.now[0] - 1
        _, url = beta.create_invitation(session, system.settings, 'primary@example.invalid', system.now[0])
    actor, body, query = start(system, url.split('token=')[1])
    assert finish(system, actor, body, query)['state'] == 'details'
    result = complete(actor, body, password=None)[1]
    assert result.status_code == 200 and result.json()['access']['allowed'] is True


def test_an_old_github_first_form_still_requires_a_crucible_code(signup):
    system=signup
    actor, body, query=start(system,email_first=False)
    assert finish(system, actor, body, query)['state']=='email'
    assert complete(actor, body, password=None)[1].status_code==409
    request={**body,'email':'fallback@example.invalid','request_id':str(uuid4())}
    assert actor.post('/api/auth/registration/email',request).json()['state']=='verify'
    assert actor.post('/api/auth/registration/email',request).json()['state']=='verify'
    changed=actor.post('/api/auth/registration/email',{**request,'email':'different@example.invalid'})
    assert changed.status_code==409 and 'another email' in changed.json()['detail']
    assert actor.post('/api/auth/registration/verify',{**body,'code':code(system.app,body)}).json()['state']=='details'
    assert complete(actor,body,password=None)[1].status_code==200


def test_personal_invitation_verifies_its_exact_mailbox_before_connecting_github(signup):
    system=signup
    with system.db.transaction(write=True) as session:
        _,url=beta.create_invitation(session,system.settings,'invited@example.invalid',system.now[0])
    token=url.split('token=')[1]
    wrong=Actor(system.app).post('/api/auth/registration/start', {'flow_id':str(uuid4()),
        'binding':secrets.token_urlsafe(32),'admission_token':token,'email':'primary@example.invalid'})
    assert wrong.status_code==400 and count(system.app,User)==0
    actor,body,query=start(system,token,email='invited@example.invalid')
    result=finish(system,actor,body,query)
    assert result['state']=='details' and result['email']=='invited@example.invalid'
    assert complete(actor,body,password=None)[1].status_code==200


def test_old_provider_verified_flow_must_prove_its_mailbox_with_crucible(signup):
    system=signup
    actor,body,query=start(system,email_first=False)
    assert finish(system,actor,body,query)['state']=='email'
    # State written by the previous deployment after trusting GitHub's flag.
    with system.db.transaction(write=True) as session:
        flow=session.get(reg.RegistrationFlow,body['flow_id'])
        values=reg.unseal(system.settings,flow);values['email']='primary@example.invalid'
        flow.state,flow.verified_at='details',system.now[0]
        flow.encrypted=reg.seal(system.settings,flow.id,'flow',values)
    assert actor.post('/api/auth/registration/status',body).json()['state']=='email'
    assert complete(actor,body,password=None)[1].status_code==409
    request={**body,'email':'primary@example.invalid','request_id':str(uuid4())}
    assert actor.post('/api/auth/registration/email',request).json()['state']=='verify'
    assert actor.post('/api/auth/registration/verify',{**body,'code':code(system.app,body)}).json()['state']=='details'
    assert complete(actor,body,password=None)[1].status_code==200


def test_upgrade_reissues_consumed_fallback_code_without_blocking_later_mail(signup, monkeypatch):
    from crucible import registration_mail
    system = signup
    actor, body, query = start(system, email_first=False)
    assert finish(system, actor, body, query)['state'] == 'email'
    request = {**body, 'email': 'fallback@example.invalid', 'request_id': str(uuid4())}
    assert actor.post('/api/auth/registration/email', request).status_code == 200
    consumed = code(system.app, body)
    assert actor.post('/api/auth/registration/verify', {**body, 'code': consumed}).status_code == 200
    # The previous release consumed the fallback code but did not record its
    # provenance. Its unexpired timestamp must not stand in for a usable code.
    with system.db.transaction(write=True) as session:
        flow = session.get(reg.RegistrationFlow, body['flow_id'])
        values = reg.unseal(system.settings, flow)
        values.pop('email_proof')
        flow.encrypted = reg.seal(system.settings, flow.id, 'flow', values)
        assert 'code' not in values and flow.code_mac is None
        assert flow.code_expires_at > system.now[0]
        generation = flow.generation
    assert actor.post('/api/auth/registration/status', body).json()['state'] == 'email'
    request['request_id'] = str(uuid4())
    assert actor.post('/api/auth/registration/email', request).json()['state'] == 'verify'
    assert actor.post('/api/auth/registration/email', request).json()['state'] == 'verify'
    with system.db.transaction() as session:
        flow = session.get(reg.RegistrationFlow, body['flow_id'])
        fresh = reg.unseal(system.settings, flow)['code']
        assert flow.generation == generation + 1 and flow.code_mac
    assert count(system.app, reg.RegistrationMail) == 1
    system.now[0] += 1
    later = Actor(system.app)
    later_body = {'flow_id': str(uuid4()), 'binding': secrets.token_urlsafe(32)}
    assert later.post('/api/auth/registration/start', {**later_body,
        'email': 'later@example.invalid', 'admission_token': system.token_value}).status_code == 200
    deliveries = []
    monkeypatch.setattr(registration_mail, 'deliver',
        lambda settings, recipient, code, reference, expires: deliveries.append((recipient, code)))
    assert reg.dispatch_one(system.db, system.settings, lambda: system.now[0])
    assert reg.dispatch_one(system.db, system.settings, lambda: system.now[0])
    assert not reg.dispatch_one(system.db, system.settings, lambda: system.now[0])
    assert [email for email, _ in deliveries] == ['fallback@example.invalid', 'later@example.invalid']
    assert deliveries[0][1] == fresh
    assert actor.post('/api/auth/registration/verify', {**body, 'code': fresh}).json()['state'] == 'details'
    assert later.post('/api/auth/registration/verify', {**later_body, 'code': deliveries[1][1]}).json()['state'] == 'details'
    assert complete(actor, body, password=None)[1].status_code == 200


def test_github_callback_during_password_hash_rejects_stale_join(signup, monkeypatch):
    from types import SimpleNamespace
    system = signup
    actor, body, query = start(system)
    hash_password = reg.passwords.hash

    def callback_during_hash(password):
        encoded = hash_password(password)
        result = finish(system, actor, body, query)
        assert result['state'] == 'details' and result['method'] == 'github'
        return encoded

    monkeypatch.setattr(reg, 'passwords', SimpleNamespace(hash=callback_during_hash))
    response = complete(actor, body)[1]
    assert response.status_code == 422, response.text
    for model in (User, github.GitHubIdentity, beta.VerifiedMailbox, beta.BetaMembership, beta.BetaInvitation):
        assert count(system.app, model) == 0
    assert actor.client.get('/api/session').json()['user'] is None
    joined = complete(actor, body, password=None)[1]
    assert joined.status_code == 200, joined.text
    with system.db.transaction() as session:
        user = session.get(User, joined.json()['user']['id'])
        assert user.password_hash is None
        assert session.get(github.GitHubIdentity, '123456').user_id == user.id


def test_existing_verified_email_never_links_an_unrelated_github_account(signup):
    system=signup
    identifier=local_user(system)
    with system.db.transaction(write=True) as session:
        session.add(beta.VerifiedMailbox(user_id=identifier,email='primary@example.invalid',verified_at=system.now[0]))
    actor,body,query=start(system)
    assert finish(system,actor,body,query)['state']=='existing_account'
    assert complete(actor,body,password=None)[1].status_code==409
    assert count(system.app,User)==1 and count(system.app,github.GitHubIdentity)==0


def test_existing_numeric_github_identity_signs_in_without_a_duplicate(signup):
    system=signup
    identifier=local_user(system,linked_id='123456')
    system.profile['login']='renamed-person'
    actor,body,query=start(system)
    result=callback(system,actor,query)
    assert result.status_code==303 and result.headers['location']=='/#home'
    assert actor.client.get('/api/session').json()['user']['id']==identifier
    assert count(system.app,User)==1 and count(system.app,beta.BetaInvitation)==0
    with system.db.transaction() as session:
        assert session.get(reg.RegistrationFlow,body['flow_id']).state=='cancelled'


def test_denied_provider_can_restart_without_creating_accounts_or_stale_associations(signup):
    system=signup
    actor,body,query=start(system)
    assert status(callback(system,actor,query,error='access_denied'))=='denied'
    second=authorize(actor,body)
    assert second['state']!=query['state']
    assert count(system.app,reg.RegistrationOAuth)==1
    assert finish(system,actor,body,second)['state']=='details'
    assert count(system.app,User)==0


@pytest.mark.parametrize('start_staged', [False, True])
def test_github_signup_survives_routing_between_activation_phases(signup, start_staged):
    """OAuth starts and returns on either replica during form activation."""
    from fastapi.testclient import TestClient
    system = signup
    staged = create_app(replace(system.settings, registration_flow_enabled=False,
        registration_rollout_compatibility=True), clock=lambda:system.now[0])
    activating = create_app(replace(system.settings, registration_rollout_compatibility=True),
        clock=lambda:system.now[0])
    actor = Actor(activating)

    def route(app):
        client = TestClient(app)
        client.cookies.update(actor.client.cookies)
        actor.client.close()
        actor.client = client

    try:
        assert actor.client.get('/api/session').json()['auth']['registration_flow'] is True
        body = {'flow_id':str(uuid4()), 'binding':secrets.token_urlsafe(32)}
        response = actor.post('/api/auth/registration/start', {**body, 'email':'primary@example.invalid',
            'admission_token':system.token_value})
        assert response.status_code == 200 and response.json()['state'] == 'verify'
        assert actor.post('/api/auth/registration/verify',{**body,'code':code(system.app,body)}).json()['state']=='details'
        route(staged if start_staged else activating)
        assert actor.client.get('/api/session').json()['auth']['registration_flow'] is not start_staged
        query = authorize(actor, body)
        route(activating if start_staged else staged)
        assert finish(system, actor, body, query)['state'] == 'details'
        assert count(system.app, User) == count(system.app, github.GitHubIdentity) == 0
        route(staged)
        request, joined = complete(actor, body, handle='rolling_github', password=None)
        assert joined.status_code == 200 and joined.json()['access']['allowed']
        route(system.app)
        actor.csrf = actor.client.get('/api/session').json()['csrf_token']
        replay = actor.post('/api/auth/registration/complete', request)
        assert replay.status_code == 200 and replay.json()['user'] == joined.json()['user']
        assert count(system.app, User) == count(system.app, beta.BetaMembership) == 1
        assert count(system.app, github.GitHubIdentity) == count(system.app, beta.VerifiedMailbox) == 1
    finally:
        actor.client.close()
        staged.state.db.engine.dispose()
        activating.state.db.engine.dispose()


@pytest.mark.parametrize('advertise', [False, True])
def test_legacy_github_signup_only_completes_during_explicit_compatibility(signup, advertise):
    from fastapi.testclient import TestClient
    from test_github_auth import invitation, start as legacy_start
    system = signup
    temporary = create_app(replace(system.settings, registration_flow_enabled=advertise,
        registration_rollout_compatibility=True), clock=lambda:system.now[0])
    actor = Actor(temporary)
    try:
        _, token = invitation(system)
        query = legacy_start(system, actor, invitation_token=token)
        assert status(callback(system, actor, query)) == 'choose-handle'
        # Final mode refuses the stale protocol without consuming its proof.
        final = TestClient(system.app)
        final.cookies.update(actor.client.cookies)
        with final:
            rejected = final.post('/api/auth/github/complete', json={'handle':'legacy_github'},
                headers={'Origin':'http://testserver', 'X-CSRF-Token':actor.csrf})
            assert rejected.status_code == 409
        assert count(system.app, User) == 0
        response = actor.post('/api/auth/github/complete', {'handle':'legacy_github'})
        assert response.status_code == 200, response.text
        assert response.json()['access']['allowed'] is False
        assert count(system.app, beta.VerifiedMailbox) == 0
        assert count(system.app, User) == count(system.app, github.GitHubIdentity) == 1
    finally:
        actor.client.close()
        temporary.state.db.engine.dispose()


def test_disabled_new_github_signup_still_refuses_a_staged_flow(signup):
    from fastapi.testclient import TestClient
    system = signup
    actor, body, _ = start(system)
    disabled = create_app(replace(system.settings, registration_flow_enabled=False),
        clock=lambda:system.now[0])
    client = TestClient(disabled)
    client.cookies.update(actor.client.cookies)
    actor.client.close()
    actor.client = client
    try:
        response = actor.post('/api/auth/github/start', {'mode':'signup', 'registration':body})
        assert response.status_code == 409
        assert count(system.app, User) == 0
    finally:
        actor.client.close()
        disabled.state.db.engine.dispose()
