"""No account before proof + final Join, including lost replies and failures."""
from dataclasses import replace
from pathlib import Path
import re
import secrets
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import beta_access as beta, registration as reg
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import LoginSession, User
from crucible.security import token_hash
from test_api import Actor

PASSWORD = "Synthetic local signup password"


@pytest.mark.parametrize('enabled,compatibility', [(True, False), (False, True), (True, True)])
def test_mail_delivery_is_not_queued_behind_registration_cleanup(monkeypatch, enabled, compatibility):
    import asyncio
    import threading
    from types import SimpleNamespace
    from fastapi import FastAPI
    from crucible import account_deletion

    cleanup_started, release_cleanup, delivered = (threading.Event() for _ in range(3))

    def cleanup(*args):
        cleanup_started.set()
        assert release_cleanup.wait(5), 'The test did not release cleanup.'

    def dispatch(*args):
        delivered.set()
        return False

    monkeypatch.setattr(reg, 'purge_expired', cleanup)
    monkeypatch.setattr(reg, 'dispatch_one', dispatch)
    monkeypatch.setattr(account_deletion, 'expire_legacy_registrations', lambda *args: 0)
    app = FastAPI()
    reg.install_worker(app, object(), SimpleNamespace(registration_flow_enabled=enabled,
        registration_rollout_compatibility=compatibility, mail_backend='local'), lambda: 0)

    async def exercise():
        async with app.router.lifespan_context(app):
            try:
                assert await asyncio.to_thread(cleanup_started.wait, 2)
                assert await asyncio.to_thread(delivered.wait, 2)
                assert not release_cleanup.is_set()
            finally:
                release_cleanup.set()
    asyncio.run(exercise())


@pytest.fixture
def signup_app(tmp_path, monkeypatch):
    app = make_signup_app(tmp_path, monkeypatch)
    yield app
    app.state.db.engine.dispose()


def make_signup_app(tmp_path, monkeypatch, *, database_url=None, initialize=True):
    # Auth-only tests use the maintained portable historical catalogue. Native
    # qualification belongs to release gates, not mailbox proof fixtures.
    from crucible import registry, kem, dh_v3, dh_v4
    monkeypatch.setattr(registry, 'ADAPTERS', {(adapter.SCHEME_ID,adapter.SCHEME_VERSION):adapter
        for adapter in (kem,dh_v3,dh_v4)})
    monkeypatch.setattr(registry, 'CURRENT', {dh_v4.SCHEME_ID:dh_v4.SCHEME_VERSION})
    now = [3_600_600.0]
    settings = Settings(database_url or f"sqlite:///{tmp_path / 'signup.db'}", b'r'*32,
        origins=("http://testserver",), access_mode="beta", rate_limits=False,
        mail_backend="local", mail_outbox_dir=str(tmp_path / "outbox"),
        mail_from="signup@example.invalid", registration_flow_enabled=True)
    app = create_app(settings, clock=lambda:now[0], initialize=initialize)
    with app.state.db.transaction(write=True) as session:
        link = beta.create_signup_link(session, settings, "Synthetic open signup", now[0], request_id=beta.PUBLIC_SIGNUP_ID)
        session.flush()
        app.test_token = beta.signup_link_data(settings, link, now[0])["url"].split("token=")[1]
    app.test_now = now
    return app


def count(app, model):
    with app.state.db.transaction() as session:
        return session.scalar(select(func.count()).select_from(model))


def start(app, actor=None, email="new@example.invalid", token=None):
    actor = actor or Actor(app)
    body = {"flow_id":str(uuid4()), "binding":secrets.token_urlsafe(32)}
    request = {**body,"email":email,"admission_token":token or app.test_token}
    response = actor.post('/api/auth/registration/start',request)
    assert response.status_code == 200, response.text
    return actor,body,request,response.json()


def code(app, body):
    # Retain the exact unexpired code across duplicate delivery/resend.
    while reg.dispatch_one(app.state.db, app.state.settings, lambda:app.test_now[0]):
        pass
    reference = body['flow_id'][:8]
    for path in Path(app.state.settings.mail_outbox_dir).glob('*.eml'):
        text=path.read_text()
        if reference in text:
            return re.search(r'code is: ([0-9]{8})',text).group(1)
    raise AssertionError('The local worker did not deliver this test code.')


def verified(app, **kwargs):
    actor,body,request,result=start(app,**kwargs)
    response=actor.post('/api/auth/registration/verify',{**body,'code':code(app,body)})
    assert response.status_code==200,response.text
    return actor,body,response.json()


def complete(actor,body,handle="new_person",password=PASSWORD):
    request={**body,'request_id':str(uuid4()),'handle':handle,'password':password}
    return request,actor.post('/api/auth/registration/complete',request)


def test_signup_survives_routing_between_activation_phases(signup_app):
    """One browser's flow crosses replicas with different advertised forms."""
    from fastapi.testclient import TestClient
    app = signup_app
    staged = create_app(replace(app.state.settings, registration_flow_enabled=False,
        registration_rollout_compatibility=True), clock=lambda:app.test_now[0], initialize=False)
    activating = create_app(replace(app.state.settings, registration_rollout_compatibility=True),
        clock=lambda:app.test_now[0], initialize=False)
    staged.test_now = activating.test_now = app.test_now
    staged.test_token = activating.test_token = app.test_token
    actor = Actor(activating)

    def route(destination):
        client = TestClient(destination)
        client.cookies.update(actor.client.cookies)
        actor.client.close()
        actor.client = client

    try:
        assert actor.client.get('/api/session').json()['auth']['registration_flow'] is True
        route(staged)
        assert actor.client.get('/api/session').json()['auth']['registration_flow'] is False
        _, flow, request, first = start(staged, actor=actor)
        assert first['state'] == 'verify' and count(app, User) == 0
        route(activating)
        assert actor.post('/api/auth/registration/start', request).json() == first
        email_code = code(staged, flow)
        result = actor.post('/api/auth/registration/verify', {**flow, 'code':email_code})
        assert result.status_code == 200 and result.json()['state'] == 'details'
        route(staged)
        request, completed = complete(actor, flow)
        assert completed.status_code == 200 and completed.json()['access']['allowed']
        # The normal final mode also understands flows/sessions created during
        # staging. A lost successful reply can be retried without another user.
        route(app)
        actor.csrf = actor.client.get('/api/session').json()['csrf_token']
        replay = actor.post('/api/auth/registration/complete', request)
        assert replay.status_code == 200 and replay.json()['user'] == completed.json()['user']
        assert count(app, User) == count(app, beta.BetaMembership) == 1
    finally:
        actor.client.close()
        staged.state.db.engine.dispose()
        activating.state.db.engine.dispose()


@pytest.mark.parametrize('advertise', [False, True])
def test_old_signup_form_remains_valid_only_during_explicit_compatibility(signup_app, advertise):
    app = signup_app
    temporary = create_app(replace(app.state.settings, registration_flow_enabled=advertise,
        registration_rollout_compatibility=True), clock=lambda:app.test_now[0], initialize=False)
    try:
        with app.state.db.transaction(write=True) as session:
            _, url = beta.create_invitation(session, app.state.settings, 'legacy@example.invalid', app.test_now[0])
        actor = Actor(temporary)
        response = actor.post('/api/auth/register', {'handle':'legacy_join', 'password':PASSWORD,
            'invitation_token':url.split('token=',1)[1]})
        assert response.status_code == 200 and response.json()['access']['allowed'] is False
        assert count(app, beta.VerifiedMailbox) == 0  # Mailbox proof is still required.
        actor.client.close()
        final = Actor(app)
        assert final.post('/api/auth/register', {'handle':'another', 'password':PASSWORD,
            'invitation_token':url.split('token=',1)[1]}).status_code == 409
        final.client.close()
    finally:
        temporary.state.db.engine.dispose()


def test_disabled_registration_is_not_enabled_by_default(signup_app):
    app = signup_app
    disabled = create_app(replace(app.state.settings, registration_flow_enabled=False),
        clock=lambda:app.test_now[0], initialize=False)
    actor = Actor(disabled)
    try:
        assert actor.client.get('/api/session').json()['auth']['registration_flow'] is False
        assert actor.post('/api/auth/registration/start', {'flow_id':str(uuid4()),
            'binding':secrets.token_urlsafe(32), 'email':'disabled@example.invalid',
            'admission_token':app.test_token}).status_code == 404
        assert count(app, reg.RegistrationFlow) == 0
    finally:
        actor.client.close()
        disabled.state.db.engine.dispose()


def test_no_account_or_recipient_invitation_until_atomic_join(signup_app):
    app=signup_app
    actor,body,request,result=start(app)
    assert result['state']=='verify' and result['delivery']=='queued'
    assert count(app,User)==count(app,beta.BetaInvitation)==count(app,beta.BetaMembership)==0
    assert actor.client.get('/api/session').json()['user'] is None
    assert actor.client.get('/api/leaderboard').status_code==401
    assert actor.post('/api/auth/register',{'handle':'early','password':PASSWORD,'invitation_token':'cri_'+'a'*43}).status_code==409
    pending=actor.post('/api/auth/registration/complete',{**body,'request_id':str(uuid4()),'handle':'early','password':PASSWORD})
    assert pending.status_code==409
    assert actor.post('/api/auth/registration/start',request).json()==result
    assert count(app,reg.RegistrationMail)==1
    email_code=code(app,body)
    with app.state.db.transaction() as session:
        flow=session.get(reg.RegistrationFlow,body['flow_id'])
        assert 'new@example.invalid' not in flow.encrypted and email_code not in flow.encrypted
    result=actor.post('/api/auth/registration/verify',{**body,'code':email_code})
    assert result.status_code==200 and result.json()['state']=='details'
    assert count(app,User)==0
    request,result=complete(actor,body)
    assert result.status_code==200,result.text
    assert result.json()['access']['allowed'] and result.json()['user']['handle']=='new_person'
    assert count(app,User)==count(app,beta.VerifiedMailbox)==count(app,beta.BetaMembership)==1
    assert count(app,beta.BetaInvitation)==1
    assert count(app,reg.RegistrationMail)==0
    assert all(not result.json()['capabilities'][key] for key in ('manage_beta_access','moderate_accounts','review_protocol_proposals'))


def test_refresh_resend_keeps_code_and_guess_budget(signup_app):
    app=signup_app
    actor,body,_,_=start(app)
    original=code(app,body)
    wrong='00000000' if original!='00000000' else '00000001'
    assert actor.post('/api/auth/registration/verify',{**body,'code':wrong}).status_code==400
    resend={**body,'request_id':str(uuid4())}
    assert actor.post('/api/auth/registration/resend',resend).status_code==429
    app.test_now[0]+=60
    first=actor.post('/api/auth/registration/resend',resend)
    assert first.status_code==200,first.text
    again=actor.post('/api/auth/registration/resend',resend)
    assert first.json()==again.json()
    assert code(app,body)==original
    with app.state.db.transaction() as session:
        flow=session.get(reg.RegistrationFlow,body['flow_id'])
        assert flow.generation==1 and flow.guesses==1
    assert actor.post('/api/auth/registration/verify',{**body,'code':original}).status_code==200


def test_expiry_cancel_and_automatic_cleanup_do_not_create_accounts(signup_app):
    app=signup_app
    actor,body,_,_=start(app)
    assert actor.post('/api/auth/registration/cancel',body).json()=={'state':'cancelled'}
    assert not reg.dispatch_one(app.state.db,app.state.settings,lambda:app.test_now[0])
    assert count(app,reg.RegistrationMail)==count(app,User)==0
    actor2,body2,_,_=start(app,email='other@example.invalid')
    app.test_now[0]+=reg.FLOW_SECONDS+reg.PURGE_GRACE+1
    assert actor2.post('/api/auth/registration/status',body2).json()['state']=='expired'
    reg.purge_expired(app.state.db,app.test_now[0])
    assert count(app,reg.RegistrationFlow)==count(app,reg.RegistrationMail)==count(app,User)==0


def test_another_browser_tab_or_agent_cannot_use_proof(signup_app):
    app=signup_app
    actor,body,_=verified(app)
    other=Actor(app)
    assert other.post('/api/auth/registration/status',body).status_code==409
    assert actor.post('/api/auth/registration/status',{**body,'binding':secrets.token_urlsafe(32)}).status_code==404
    assert actor.client.post('/api/auth/registration/status',json=body,headers={'Authorization':'Bearer fake'}).status_code==401
    assert actor.client.post('/api/auth/registration/status',json=body).status_code==403
    assert count(app,User)==0


def test_lost_join_response_replays_exact_receipt_even_after_window_closes(signup_app):
    app=signup_app
    actor,body,_=verified(app)
    original_cookie=actor.client.cookies.get(app.state.settings.cookie_name)
    original_csrf=actor.csrf
    request,result=complete(actor,body)
    assert result.status_code==200,result.text
    user=result.json()['user']
    actor.client.cookies.clear()
    actor.client.cookies.set(app.state.settings.cookie_name,original_cookie,domain='testserver.local',path='/')
    actor.csrf=original_csrf
    with app.state.db.transaction(write=True) as session:
        beta.revoke_signup_link(session,beta.PUBLIC_SIGNUP_ID,app.test_now[0])
    retry=actor.post('/api/auth/registration/complete',request)
    assert retry.status_code==200,retry.text
    assert retry.json()['user']==user and count(app,User)==1
    actor.csrf=retry.json()['csrf_token']
    assert actor.post('/api/auth/registration/complete',{**request,'handle':'different'}).status_code==409
    actor.csrf=retry.json()['csrf_token']
    assert actor.post('/api/auth/logout',{}).status_code==200
    actor.client.cookies.clear()
    actor.client.cookies.set(app.state.settings.cookie_name,original_cookie,domain='testserver.local',path='/')
    actor.csrf=original_csrf
    assert actor.post('/api/auth/registration/complete',request).status_code==409


@pytest.mark.parametrize('action',['expire','revoke'])
def test_final_join_rechecks_admission_and_does_not_consume_failed_name(signup_app,action):
    app=signup_app
    actor,body,_=verified(app)
    with app.state.db.transaction(write=True) as session:
        link=session.get(beta.BetaSignupLink,beta.PUBLIC_SIGNUP_ID)
        if action=='expire':link.expires_at=app.test_now[0]
        else:link.revoked_at=app.test_now[0]
    request,result=complete(actor,body)
    assert result.status_code==403,result.text
    assert count(app,User)==count(app,beta.BetaInvitation)==count(app,beta.VerifiedMailbox)==0


def test_existing_mailbox_guidance_only_after_proof_and_no_duplicate(signup_app):
    app=signup_app
    first,body,_=verified(app)
    _,result=complete(first,body)
    user=result.json()['user']
    other,second,_,before=start(app)
    assert before['state']=='verify' and 'message' not in before
    response=other.post('/api/auth/registration/verify',{**second,'code':code(app,second)})
    assert response.json()['state']=='existing_account'
    assert 'sign in' in response.json()['message'].lower()
    _,response=complete(other,second,handle='duplicate')
    assert response.status_code==409 and count(app,User)==1
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session,user['id'],True,app.test_now[0])
    assert other.post('/api/auth/registration/status',second).json()['state']=='access_unavailable'


def test_username_collision_retains_proof_and_creates_nothing_partial(signup_app):
    app=signup_app
    first,body,_=verified(app)
    assert complete(first,body)[1].status_code==200
    other,second,_=verified(app,email='second@example.invalid')
    assert complete(other,second)[1].status_code==409
    assert count(app,User)==count(app,beta.BetaInvitation)==1
    result=complete(other,second,handle='available_name')[1]
    assert result.status_code==200,result.text
    assert count(app,User)==2


def test_mail_failure_is_truthful_bounded_and_keeps_proof_valid(signup_app,monkeypatch):
    app=signup_app
    actor,body,_,_=start(app)
    from crucible import registration_mail
    from crucible.mail_delivery import DeliveryUnavailable
    def fail(*args):raise DeliveryUnavailable('Synthetic transport failure')
    monkeypatch.setattr(registration_mail,'deliver',fail)
    for attempt in range(3):
        assert reg.dispatch_one(app.state.db,app.state.settings,lambda:app.test_now[0])
        app.test_now[0]+=30
    assert not reg.dispatch_one(app.state.db,app.state.settings,lambda:app.test_now[0])
    response=actor.post('/api/auth/registration/status',body).json()
    assert response['delivery']=='unconfirmed' and response['state']=='verify'
    assert count(app,User)==0
