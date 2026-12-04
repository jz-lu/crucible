"""Applicants prove mailbox ownership; reviewer decisions issue, never grant, access."""
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from pathlib import Path
import re
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import func, select

from crucible import beta_access as beta, join_requests as joins
from crucible.db import User
from crucible.mail_delivery import DeliveryUnavailable
from test_beta_invitations import beta_system, start, redeem


@pytest.fixture
def system(beta_system):
    s=beta_system
    s.settings.reviewer_ids=(s.users['alice'],);s.settings.access_admin_ids+=(s.users['alice'],)
    s.settings.join_request_notify_emails=('support@crucible.fail',)
    with s.db.transaction(write=True) as session:
        beta.set_membership(session,s.users['alice'],'active',s.now[0])
        session.add(beta.VerifiedMailbox(user_id=s.users['alice'],email='reviewer@example.org',verified_at=s.now[0]))
    def identity(request,session,mutation=False):
        if mutation and request.headers.get('x-csrf-token')!='fixture':
            raise HTTPException(403,'Invalid CSRF token.')
    def account(request,session,mutation=False):
        identity(request,session,mutation)
        user=session.get(User,request.headers.get('x-user',''))
        return beta.require_not_suspended(session,user,mutation=mutation)
    joins.register_routes(s.client.app,s.db,s.settings,lambda:s.now[0],identity,account,lambda *a,**kw:None)
    return s


def mail_texts(s):
    paths=sorted(Path(s.settings.mail_outbox_dir).glob('*.eml'),key=lambda path:(path.stat().st_mtime_ns,path.name))
    return [BytesParser(policy=policy.default).parsebytes(path.read_bytes()) for path in paths]


def submit(s,email='bob@example.org',**extra):
    payload={'request_id':str(uuid4()),'name':'Bob Researcher','email':email,'institution':'Example University','role':'Student',**extra}
    response=s.post('/api/access/join-requests',payload)
    assert response.status_code==200,response.text
    code=next(re.search(r'verification code is:\s*(\d{8})',mail.get_content()).group(1) for mail in reversed(mail_texts(s))
              if mail['To']==email and 'join request' in mail['Subject'])
    return payload,code,response


def verify(s,payload,code):
    return s.post('/api/access/join-requests/'+payload['request_id']+'/verify',{'code':code})


def queue(s,status='pending',who='alice'):
    return s.client.get('/api/access/join-requests?status='+status,headers={'x-user':s.users[who]})


def decide(s,payload,decision='approve',who='alice'):
    return s.post('/api/access/join-requests/'+payload['request_id']+'/decision',{'decision':decision},who)


def drain(s):
    for _ in range(20):
        if not joins.dispatch_one(s.db,s.settings,lambda:s.now[0]): return
    raise AssertionError('Notification drain did not finish')


def test_unverified_forms_are_private_and_send_only_a_mailbox_code(system):
    s=system
    payload,code,response=submit(s)
    assert response.json()['status']=='verification_requested'
    assert code not in response.text and payload['email'] not in response.text
    assert queue(s).json()['requests']==[]
    assert len(mail_texts(s))==1
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(joins.JoinNotification))==0
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation))==0
        assert session.get(beta.BetaMembership,s.users['bob']) is None
        assert session.scalar(select(func.count()).select_from(User))==3


def test_verified_request_notifies_support_and_active_verified_reviewers_once(system):
    s=system
    payload,code,_=submit(s)
    assert verify(s,payload,code).status_code==200
    assert verify(s,payload,code).status_code==200
    row=queue(s).json()['requests'][0]
    assert row['name']=='Bob Researcher' and row['institution']=='Example University' and row['role']=='Student'
    assert row['about']==''
    assert 'code_mac' not in str(row)
    drain(s)
    notifications=[mail for mail in mail_texts(s) if mail['Subject']=='New verified request to join Crucible']
    assert {mail['To'] for mail in notifications}=={'support@crucible.fail','reviewer@example.org'}
    assert all('#reviews?section=requests' in mail.get_content() for mail in notifications)
    assert queue(s).json()['requests'][0]['notifications']['sent']==2


def test_approval_issues_email_invite_and_only_normal_redemption_grants_access(system):
    s=system
    payload,code,_=submit(s);verify(s,payload,code)
    response=decide(s,payload)
    assert response.status_code==200,response.text
    assert decide(s,payload).json()['replayed'] is True
    assert decide(s,payload,'decline').status_code==409
    with s.db.transaction() as session:
        assert session.get(beta.BetaMembership,s.users['bob']) is None
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation))==1
    drain(s)
    mail=next(mail for mail in mail_texts(s) if mail['Subject']=="You're invited to Crucible")
    assert mail['To']=='bob@example.org' and 'UTC' in mail.get_content() and 'seven days' in mail.get_content()
    token=re.search(r'token=(cri_[A-Za-z0-9_-]{43})',mail.get_content()).group(1)
    _,code,_,_=start(s,token,'bob')
    assert redeem(s,token,code,'bob').status_code==200
    approved=queue(s,'approved').json()['requests'][0]
    assert approved['invitation_status']=='redeemed' and approved['joined_at']==s.now[0]


def test_decline_notifies_applicant_without_invitation_or_access(system):
    s=system
    payload,code,_=submit(s);verify(s,payload,code)
    assert decide(s,payload,'decline').status_code==200
    drain(s)
    assert any(mail['To']=='bob@example.org' and mail['Subject']=='Your Crucible beta request' for mail in mail_texts(s))
    assert queue(s).json()['requests']==[]
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation))==0
        assert session.get(beta.BetaMembership,s.users['bob']) is None


def test_duplicate_verified_email_does_not_replace_form_or_spam_reviewers(system):
    s=system
    payload,code,_=submit(s);verify(s,payload,code)
    other,code,_=submit(s,name='Changed untrusted name');verify(s,other,code)
    assert len(queue(s).json()['requests'])==1
    assert queue(s).json()['requests'][0]['name']=='Bob Researcher'
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(joins.JoinNotification))==2


def test_expired_codes_and_guess_limit_never_create_queue_entries(system):
    s=system
    payload,code,_=submit(s)
    wrong='00000000' if code!='00000000' else '00000001'
    for _ in range(10): assert verify(s,payload,wrong).status_code==403
    assert verify(s,payload,code).status_code==403
    assert queue(s).json()['requests']==[]
    with s.db.transaction() as session:
        assert session.get(joins.JoinRequest,payload['request_id']).failed_attempts==11


def test_permissions_csrf_and_unverified_decision_boundary(system):
    s=system
    payload,code,_=submit(s)
    assert queue(s,who='bob').status_code==403
    assert decide(s,payload,who='bob').status_code==403
    assert decide(s,payload).status_code==409
    assert s.client.post('/api/access/join-requests/'+payload['request_id']+'/verify',json={'code':code}).status_code==403


def test_delivery_failure_retries_are_visible_and_can_be_requeued(system,monkeypatch):
    s=system
    payload,code,_=submit(s);verify(s,payload,code)
    original=joins.send_join_notification
    monkeypatch.setattr(joins,'send_join_notification',lambda *a:(_ for _ in ()).throw(DeliveryUnavailable('fixture')))
    for _ in range(3):
        drain(s);s.now[0]+=200
    assert queue(s).json()['requests'][0]['notifications']['failed']==2
    monkeypatch.setattr(joins,'send_join_notification',original)
    retry=s.post('/api/access/join-requests/'+payload['request_id']+'/retry-notifications',{})
    assert retry.status_code==200
    drain(s)
    assert queue(s).json()['requests'][0]['notifications']['failed']==0


def test_competing_reviewer_decisions_create_one_terminal_outcome(system):
    s=system
    s.settings.reviewer_ids+=(s.users['admin'],)
    payload,code,_=submit(s);verify(s,payload,code)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda item:decide(s,payload,item[0],item[1]),[('approve','alice'),('decline','admin')]))
    assert sorted(result.status_code for result in results)==[200,409]
    with s.db.transaction() as session:
        row=session.get(joins.JoinRequest,payload['request_id'])
        count=session.scalar(select(func.count()).select_from(beta.BetaInvitation))
        assert count==(1 if row.status=='approved' else 0)


def test_revoked_reviewer_does_not_receive_queued_private_applicant_details(system):
    s=system
    payload,code,_=submit(s);verify(s,payload,code)
    with s.db.transaction(write=True) as session:
        beta.set_membership(session,s.users['alice'],'revoked',s.now[0])
    drain(s)
    notifications=[mail for mail in mail_texts(s) if mail['Subject']=='New verified request to join Crucible']
    assert [mail['To'] for mail in notifications]==['support@crucible.fail']


def test_duplicate_pending_explains_wait_without_overwriting_or_notifying_again(system):
    s=system;first,code,_=submit(s);verify(s,first,code)
    second,code,receipt=submit(s,name='Different draft')
    assert receipt.json()['status']=='verification_requested'
    assert 'pending' not in receipt.json()['message']
    result=verify(s,second,code).json()
    assert result['status']=='already_pending' and result['next_action']=='wait'
    assert 'already pending' in result['message'] and 'No duplicate' in result['message']
    assert queue(s).json()['requests'][0]['name']=='Bob Researcher'
    with s.db.transaction() as session:assert session.scalar(select(func.count()).select_from(joins.JoinNotification))==2


@pytest.mark.parametrize('state,expected',[('available','already_invited'),('expired','invitation_expired'),('revoked','invitation_unavailable')])
def test_existing_invitation_gives_appropriate_next_step_only_after_verification(system,state,expected):
    s=system
    sent=s.post('/api/access/invitations/send',{'email':'bob@example.org','request_id':str(uuid4())}).json()['invitation']
    with s.db.transaction(write=True) as session:
        row=session.get(beta.BetaInvitation,sent['id'])
        if state=='expired':row.expires_at=s.now[0]-1
        if state=='revoked':row.revoked_at=s.now[0]
    payload,code,response=submit(s)
    assert response.json()['status']=='verification_requested' and 'invited' not in response.json()['message']
    result=verify(s,payload,code).json()
    assert result['status']==expected
    if state=='available':assert result['next_action']=='open_invitation' and result['invitation_url'].startswith('http://testserver/#join?token=cri_')
    else:assert result['next_action']=='contact_support' and 'invitation_url' not in result
    assert queue(s).json()['requests']==[]
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation))==1
        assert session.scalar(select(func.count()).select_from(joins.JoinNotification))==0


@pytest.mark.parametrize('state,expected',[('active','already_member'),('suspended','access_unavailable'),('revoked','access_unavailable')])
def test_existing_account_is_directed_to_signin_or_support(system,state,expected):
    s=system
    with s.db.transaction(write=True) as session:
        beta.set_membership(session,s.users['bob'],'revoked' if state=='revoked' else 'active',s.now[0])
        if state=='suspended':beta.set_suspension(session,s.users['bob'],True,s.now[0],reason='Internal reviewer-only detail')
        session.add(beta.VerifiedMailbox(user_id=s.users['bob'],email='bob@example.org',verified_at=s.now[0]))
    payload,code,_=submit(s);response=verify(s,payload,code)
    assert response.json()['status']==expected
    assert response.json()['next_action']==('sign_in' if state=='active' else 'contact_support')
    assert 'Internal reviewer-only detail' not in response.text
    assert queue(s).json()['requests']==[]


def test_declined_request_is_not_silently_resubmitted(system):
    s=system;payload,code,_=submit(s);verify(s,payload,code);decide(s,payload,'decline')
    duplicate,code,_=submit(s);result=verify(s,duplicate,code).json()
    assert result['status']=='declined' and result['next_action']=='contact_support'
    assert queue(s).json()['requests']==[] and len(queue(s,'declined').json()['requests'])==1


@pytest.mark.parametrize('field', ['institution', 'role'])
@pytest.mark.parametrize('value', [None, '', '   '])
def test_institution_and_role_are_required_before_sending_a_code(system, field, value):
    payload={'request_id':str(uuid4()),'name':'Researcher','email':'new@example.org',
             'institution':'Independent','role':'Researcher'}
    if value is None:
        del payload[field]
    else:
        payload[field]=value
    assert system.post('/api/access/join-requests',payload).status_code==422
    assert not mail_texts(system)


def test_review_only_account_cannot_decide_join_requests_or_receive_admin_notifications(system):
    s=system;s.settings.access_admin_ids=tuple(value for value in s.settings.access_admin_ids if value!=s.users['alice'])
    payload,code,_=submit(s);assert verify(s,payload,code).status_code==200
    assert queue(s).status_code==403 and decide(s,payload).status_code==403
    drain(s)
    notifications=[mail for mail in mail_texts(s) if mail['Subject']=='New verified request to join Crucible']
    assert {mail['To'] for mail in notifications}=={'support@crucible.fail'}


def test_optional_about_is_private_until_verified_and_kept_with_request(system):
    s=system;about='Independent researcher. I would like to compare KEM proposals.\n<script>Literal applicant text</script>'
    payload,code,_=submit(s,about=about)
    assert queue(s).json()['requests']==[]
    assert s.post('/api/access/join-requests',payload).status_code==200
    assert s.post('/api/access/join-requests',{**payload,'about':'Changed terms'}).status_code==409
    assert verify(s,payload,code).status_code==200
    assert queue(s).json()['requests'][0]['about']==about
    drain(s)
    notifications=[mail for mail in mail_texts(s) if mail['Subject']=='New verified request to join Crucible']
    assert len(notifications)==2 and all(about in mail.get_content() for mail in notifications)
    repeated,new_code,_=submit(s,about='A second application must not overwrite the first.')
    assert verify(s,repeated,new_code).json()['status']=='already_pending'
    assert queue(s).json()['requests'][0]['about']==about


def test_optional_about_is_bounded_before_email_is_sent(system):
    payload={'request_id':str(uuid4()),'name':'Researcher','email':'new@example.org',
             'institution':'Independent','role':'Researcher','about':'x'*2001}
    assert system.post('/api/access/join-requests',payload).status_code==422
    assert not mail_texts(system)
