"""Private reviewer notes, revocation, protected accounts and exact retries."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import func,select

from crucible import account_moderation as moderation,beta_access as beta
from crucible.db import LoginSession,User
from crucible.machine_auth import MachineToken
from crucible.security import token_hash
from test_beta_invitations import beta_system


@pytest.fixture
def system(beta_system):
    s=beta_system;s.settings.reviewer_ids=(s.users['alice'],);s.settings.access_admin_ids+=(s.users['alice'],);s.before_write=None
    with s.db.transaction(write=True) as session:
        for who in ('alice','bob'):beta.set_membership(session,s.users[who],'active',s.now[0])
    def account(request,session,mutation=False):
        if mutation and request.headers.get('x-csrf-token')!='fixture':raise HTTPException(403,'CSRF')
        return beta.require_not_suspended(session,session.get(User,request.headers.get('x-user','')),mutation=mutation)
    def throttle(*args,**kwargs):
        if s.before_write:s.before_write()
    moderation.register_routes(s.client.app,s.db,s.settings,lambda:s.now[0],account,throttle)
    return s


def get(s,path='/api/access/accounts',who='alice'):
    return s.client.get(path,headers={'x-user':s.users[who]})


def act(s,action,note='',who='alice',target='bob',request_id=None):
    return s.post('/api/access/accounts/'+s.users[target]+'/moderation',
        {'request_id':request_id or str(uuid4()),'action':action,'note':note},who)


def test_flags_are_private_and_keep_append_only_history(system):
    s=system
    identifier=str(uuid4());response=act(s,'flag','Review this account <script>literal</script>',request_id=identifier)
    assert response.status_code==200,response.text
    assert response.json()['account']['flagged'] is True
    assert act(s,'flag','Review this account <script>literal</script>',request_id=identifier).json()['replayed'] is True
    assert act(s,'flag','Different terms',request_id=identifier).status_code==409
    assert get(s,who='bob').status_code==403
    assert get(s,'/api/access/accounts/'+s.users['bob'],who='bob').status_code==403
    flagged=get(s,'/api/access/accounts?status=flagged').json()['accounts']
    assert len(flagged)==1 and flagged[0]['flagged_by']=='alice'
    assert flagged[0]['suspended'] is False
    assert act(s,'flag','Updated note').status_code==200
    assert get(s,'/api/access/accounts?status=flagged').json()['accounts'][0]['flag_note']=='Updated note'
    assert act(s,'clear_flag','Resolved').status_code==200
    assert get(s,'/api/access/accounts?status=flagged').json()['accounts']==[]
    history=get(s,'/api/access/accounts/'+s.users['bob']).json()['history']
    assert [row['action'] for row in history]==['clear_flag','flag','flag']
    assert history[-1]['note']=='Review this account <script>literal</script>'


def test_suspension_revokes_existing_sessions_and_tokens_restore_does_not_regrant(system):
    s=system;token_id=str(uuid4())
    with s.db.transaction(write=True) as session:
        session.add(LoginSession(token_hash=token_hash('bob-session'),user_id=s.users['bob'],expires_at=s.now[0]+86400))
        session.add(MachineToken(id=token_id,user_id=s.users['bob'],token_hash=token_hash('bob-agent'),label='Fixture',
            scopes=['challenges:read'],created_at=s.now[0],expires_at=s.now[0]+86400))
    identifier=str(uuid4())
    suspended=act(s,'suspend','Repeated abuse',request_id=identifier)
    assert suspended.status_code==200,suspended.text
    assert suspended.json()['account']['suspended'] is True
    assert act(s,'suspend','Repeated abuse',request_id=identifier).json()['replayed'] is True
    assert get(s,'/api/access/accounts?status=suspended').json()['accounts'][0]['handle']=='bob'
    with s.db.transaction() as session:
        assert session.get(LoginSession,token_hash('bob-session')) is None
        assert session.get(MachineToken,token_id).revoked_at==s.now[0]
        with pytest.raises(HTTPException):beta.require_access(session,s.settings,session.get(User,s.users['bob']),s.now[0])
    with s.db.transaction(write=True) as session:beta.set_membership(session,s.users['bob'],'revoked',s.now[0])
    restored=act(s,'restore','Reviewed and restored')
    assert restored.status_code==200
    assert restored.json()['account']['suspended'] is False and restored.json()['account']['membership']=='revoked'
    with s.db.transaction() as session:
        assert session.get(MachineToken,token_id).revoked_at is not None
        assert session.scalar(select(func.count()).select_from(LoginSession).where(LoginSession.user_id==s.users['bob']))==0


def test_regular_accounts_self_actions_and_privileged_suspension_are_denied(system):
    s=system
    assert act(s,'flag','Not a reviewer',who='bob',target='alice').status_code==403
    assert act(s,'suspend','Self',target='alice').status_code==409
    assert act(s,'suspend','Protected',target='admin').status_code==403
    assert act(s,'flag','Concern about reviewer conduct',target='admin').status_code==200
    assert s.client.post('/api/access/accounts/'+s.users['bob']+'/moderation',json={'request_id':str(uuid4()),'action':'flag','note':'Missing CSRF'},headers={'x-user':s.users['alice']}).status_code==403


def test_authority_is_rechecked_after_locking(system):
    s=system
    def revoke():
        with s.db.transaction(write=True) as session:beta.set_membership(session,s.users['alice'],'revoked',s.now[0])
    s.before_write=revoke
    assert act(s,'flag','Authority changed').status_code==403
    with s.db.transaction() as session:assert session.scalar(select(func.count()).select_from(moderation.AccountModerationEvent))==0


def test_search_pagination_and_reciprocal_reviewer_flags(system):
    s=system;s.settings.access_admin_ids+=(s.users['bob'],)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda pair:act(s,'flag','Private concern',who=pair[0],target=pair[1]),[('alice','bob'),('bob','alice')]))
    assert all(result.status_code==200 for result in results)
    assert len(get(s,'/api/access/accounts?status=flagged').json()['accounts'])==2
    assert [row['handle'] for row in get(s,'/api/access/accounts?q=bob').json()['accounts']]==['bob']
    first=get(s,'/api/access/accounts?limit=1').json()
    assert first['next_offset']==1 and len(first['accounts'])==1
    assert get(s,'/api/access/accounts?q=%').json()['accounts']==[]


def test_review_only_account_cannot_read_private_flags_or_moderate(system):
    s=system;s.settings.access_admin_ids=tuple(value for value in s.settings.access_admin_ids if value!=s.users['alice'])
    assert get(s).status_code==403
    assert get(s,'/api/access/accounts/'+s.users['bob']).status_code==403
    assert act(s,'flag','Not an admin').status_code==403


def test_admin_inherits_reviewer_role_without_separate_grant(system):
    from crucible import app,protocol_proposals
    s=system
    assert s.users['admin'] not in s.settings.reviewer_ids
    with s.db.transaction() as session:assert protocol_proposals.is_reviewer(s.settings,session.get(User,s.users['admin']))
    rows=get(s).json()['accounts'];admin=next(row for row in rows if row['handle']=='admin')
    assert admin['admin'] and admin['reviewer']


def test_account_list_defaults_to_ten_and_counts_the_current_filter(system):
    s=system
    with s.db.transaction(write=True) as session:
        for i in range(12):session.add(User(id=str(uuid4()),handle=f'paged_{i:02d}',password_hash='synthetic',created_at=4_000_000))
    first=get(s).json();second=get(s,'/api/access/accounts?offset=10').json()
    assert first['total']==second['total']==15
    assert len(first['accounts'])==10 and first['next_offset']==10
    assert len(second['accounts'])==5 and second['next_offset'] is None
    assert not {row['id'] for row in first['accounts']} & {row['id'] for row in second['accounts']}
    filtered=get(s,'/api/access/accounts?q=paged').json()
    assert filtered['total']==12 and len(filtered['accounts'])==10 and filtered['next_offset']==10


def test_simple_flags_need_no_note_and_revoked_accounts_remain_searchable(system):
    s=system
    assert act(s,'flag').status_code==200
    assert act(s,'suspend').status_code==422
    with s.db.transaction(write=True) as session:beta.set_membership(session,s.users['bob'],'revoked',s.now[0])
    assert 'bob' not in [r['handle'] for r in get(s,'/api/access/accounts?status=current').json()['accounts']]
    assert [r['handle'] for r in get(s,'/api/access/accounts?status=revoked').json()['accounts']]==['bob']
    retained=get(s,'/api/access/accounts/'+s.users['bob']).json()
    assert retained['account']['membership']=='revoked' and retained['account']['flagged']
    assert retained['history'][0]['action']=='flag'
