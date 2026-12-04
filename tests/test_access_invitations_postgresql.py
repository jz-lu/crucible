"""New admission/decision races on the fixed, disposable PostgreSQL17 CI service."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

from alembic import command
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func,select,text

from crucible import beta_access as beta,invitations,join_requests as joins,account_moderation as moderation
from crucible.db import Database,User
from test_researcher_profiles_postgresql import postgres,assert_original_unchanged


@pytest.fixture
def access_pg(postgres,tmp_path):
    command.upgrade(postgres.config,'head');command.check(postgres.config);assert_original_unchanged(postgres)
    db=Database(postgres.runtime_url)
    users={name:str(uuid4()) for name in ('reviewer','second','recipient')}
    settings=SimpleNamespace(secret=b'z'*32,origins=('http://testserver',),access_mode='beta',access_admin_ids=(users['reviewer'],users['second']),
        reviewer_ids=(users['reviewer'],users['second']),mail_backend='local',mail_outbox_dir=str(tmp_path/'outbox'),
        mail_from='fixture@example.invalid',production=False,join_request_notify_emails=('support@example.invalid',))
    with db.transaction(write=True) as session:
        for name,identifier in users.items():session.add(User(id=identifier,handle='access_'+name,password_hash='fixture',created_at=4_000_000))
        session.flush()
        for name in ('reviewer','second'):beta.set_membership(session,users[name],'active',4_000_000)
    def identity(request,session,mutation=False):
        if mutation and request.headers.get('x-csrf-token')!='fixture':raise HTTPException(403,'CSRF')
    def account(request,session,mutation=False):
        identity(request,session,mutation)
        return beta.require_not_suspended(session,session.get(User,request.headers.get('x-user','')),mutation=mutation)
    app=FastAPI();clock=lambda:4_000_100.0;throttle=lambda *args,**kwargs:None
    beta.register_routes(app,db,settings,clock,account,throttle,identity=identity)
    invitations.register_routes(app,db,settings,clock,account,throttle)
    joins.register_routes(app,db,settings,clock,identity,account,throttle)
    moderation.register_routes(app,db,settings,clock,account,throttle)
    client=TestClient(app)
    def post(path,body,who='reviewer'):
        return client.post(path,json=body,headers={'x-user':users[who],'x-csrf-token':'fixture'})
    yield SimpleNamespace(db=db,settings=settings,post=post,client=client,users=users,fixture=postgres)
    client.close();db.engine.dispose()


def test_pg_two_reviewers_cannot_assign_same_link_to_different_emails(access_pg):
    s=access_pg
    with s.db.transaction(write=True) as session:
        link=beta.create_signup_link(session,s.settings,'Single-use pool',4_000_000,single_use=True);session.flush();identifier=link.id
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda item:s.post('/api/access/invitation-links/'+identifier+'/assign',{'email':item[0]},item[1]),
                              [('one@example.invalid','reviewer'),('two@example.invalid','second')]))
    assert sorted(result.status_code for result in results)==[200,409]
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(beta.BetaSignupInvitation))==1
        assert session.get(beta.BetaSignupLink,identifier).expires_at==4_000_100+7*86400


def test_pg_concurrent_verified_requests_for_same_email_enqueue_once(access_pg):
    s=access_pg;ids=[str(uuid4()),str(uuid4())]
    with s.db.transaction(write=True) as session:
        for identifier in ids:
            session.add(joins.JoinRequest(id=identifier,name='Synthetic',email='same@example.invalid',institution='',role='',
                created_at=4_000_000,status='unverified',code_mac=joins.code_mac(s.settings,identifier,'12345678'),code_expires_at=4_000_600,
                failed_attempts=0,send_count=1,last_send_key=identifier,last_sent_at=4_000_000))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda identifier:s.post('/api/access/join-requests/'+identifier+'/verify',{'code':'12345678'}),ids))
    assert all(result.status_code==200 for result in results)
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(joins.JoinRequest).where(joins.JoinRequest.status=='pending'))==1
        assert session.scalar(select(func.count()).select_from(joins.JoinNotification))==1


def test_pg_competing_decisions_preserve_one_outcome_and_runtime_mail_grants(access_pg):
    s=access_pg;identifier=str(uuid4())
    with s.db.transaction(write=True) as session:
        session.add(joins.JoinRequest(id=identifier,name='Synthetic',email='new@example.invalid',institution='',role='',
            created_at=4_000_000,status='pending',code_mac='a'*64,code_expires_at=4_000_600,failed_attempts=0,send_count=1,
            last_send_key=identifier,last_sent_at=4_000_000,verified_at=4_000_001))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda item:s.post('/api/access/join-requests/'+identifier+'/decision',{'decision':item[0]},item[1]),
                              [('approve','reviewer'),('decline','second')]))
    assert sorted(result.status_code for result in results)==[200,409]
    with s.db.transaction() as session:
        row=session.get(joins.JoinRequest,identifier)
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation))==(1 if row.status=='approved' else 0)
    for table in ('beta_invitation_deliveries','beta_invitation_renewals','beta_join_requests','beta_join_notifications','account_moderation_events'):
        with s.fixture.runtime_engine.connect() as connection:
            for privilege in ('SELECT','INSERT','UPDATE','DELETE'):
                assert connection.scalar(text('SELECT has_table_privilege(current_user,:table,:privilege)'),{'table':table,'privilege':privilege})
        with s.fixture.backup_engine.connect() as connection:
            assert connection.scalar(text('SELECT has_table_privilege(current_user,:table,\'SELECT\')'),{'table':table})


def test_pg_reciprocal_reviewer_flags_use_consistent_user_locks(access_pg):
    s=access_pg
    def flag(pair):
        who,target=pair
        return s.post('/api/access/accounts/'+s.users[target]+'/moderation',
            {'request_id':str(uuid4()),'action':'flag','note':'Private reviewer concern'},who)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(flag,[('reviewer','second'),('second','reviewer')]))
    assert all(result.status_code==200 for result in results)
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(moderation.AccountModerationEvent))==2


def test_pg_two_admin_sends_claim_different_prepared_links(access_pg):
    s=access_pg
    with s.db.transaction(write=True) as session:
        for label in ['Pool one','Pool two']:beta.create_signup_link(session,s.settings,label,4_000_000,single_use=True)
    def send(pair):
        who,email=pair
        return s.post('/api/access/invitations/send',{'request_id':str(uuid4()),'email':email},who)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(send,[('reviewer','one@example.invalid'),('second','two@example.invalid')]))
    assert all(result.status_code==200 for result in results)
    with s.db.transaction() as session:
        sources=session.scalars(select(beta.BetaSignupInvitation)).all()
        assert len(sources)==2 and len({row.signup_link_id for row in sources})==2
        assert session.scalar(select(func.count()).select_from(beta.BetaSignupLink).where(beta.BetaSignupLink.assigned_email.is_(None)))==0
