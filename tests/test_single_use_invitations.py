"""Real invitation transactions, private batch exports and reviewer permissions."""
import csv
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import func, select

from crucible import beta_access as beta
from crucible import invitations
from crucible.mail_delivery import DeliveryUnavailable
from scripts import invitation_links as batches
from test_beta_invitations import beta_system, start, redeem
from test_beta_signup_links import claim


def single(system):
    with system.db.transaction(write=True) as session:
        row = beta.create_signup_link(session, system.settings, "One person", system.now[0], single_use=True)
        session.flush()
        beta.assign_signup_link(session,system.settings,row.id,'alice@example.org',system.now[0],actor_id=system.users['admin'])
        return row.id, beta.signup_link_data(system.settings, row, system.now[0])["url"].split("token=")[1]


def test_unassigned_link_is_consumed_only_by_successful_verified_admission(beta_system):
    s = beta_system
    identifier, token = single(s)
    assert s.post('/api/access/signup-links/inspect', {'token': token}).json()['single_use'] is True
    alice = claim(s, token, 'alice@example.org')
    assert s.post('/api/access/signup-links/invitations',{'token':token,'email':'bob@example.org'}).status_code == 403
    _, code_a, _, _ = start(s, alice)
    with s.db.transaction() as session:
        row = session.get(beta.BetaSignupLink, identifier)
        assert row.redeemed_at is None and beta.signup_link_status(row, s.now[0]) == 'available'
    assert redeem(s, alice, code_a).status_code == 200
    assert redeem(s, alice, code_a).json()['replayed'] is True
    assert redeem(s, alice, code_a, 'bob').status_code == 403
    assert s.post('/api/access/signup-links/inspect', {'token': token}).json()['detail']['code'] == 'invitation_redeemed'
    assert s.post('/api/access/signup-links/invitations', {'token': token, 'email':'later@example.org'}).status_code == 403
    assert s.post('/api/access/invitations/verify/start', {'token': alice}, 'bob').status_code == 403
    with s.db.transaction() as session:
        row = session.get(beta.BetaSignupLink, identifier)
        assert row.redeemed_by == s.users['alice'] and row.redeemed_at == s.now[0]
        assert session.get(beta.BetaMembership, s.users['bob']) is None


def test_failed_code_or_mailbox_conflict_does_not_consume_link(beta_system):
    s = beta_system
    identifier, token = single(s)
    child = claim(s, token, 'alice@example.org')
    _, code, _, _ = start(s, child)
    wrong = '00000000' if code != '00000000' else '00000001'
    assert redeem(s, child, wrong).status_code == 403
    with s.db.transaction(write=True) as session:
        session.add(beta.VerifiedMailbox(user_id=s.users['bob'], email='alice@example.org', verified_at=s.now[0]))
    assert redeem(s, child, code).status_code == 409
    with s.db.transaction() as session:
        assert session.get(beta.BetaSignupLink, identifier).redeemed_at is None


def test_private_hundred_link_batch_activation_retry_and_origin_guard(beta_system, tmp_path):
    s = beta_system
    path = tmp_path / 'launch'
    result = batches.prepare(path, 100, 'https://crucible.fail', 'Launch')
    manifest = batches.read_manifest(path / 'manifest.json')
    rows = list(csv.DictReader((path / 'links.csv').open()))
    assert len(rows) == 100 and len({row['url'] for row in rows}) == 100
    assert all(not row['assigned_to'] for row in rows)
    assert path.stat().st_mode & 0o777 == 0o700
    assert all(file.stat().st_mode & 0o777 == 0o600 for file in path.iterdir())
    assert 'crs_' not in json.dumps(result)
    with pytest.raises(FileExistsError):
        batches.prepare(path, 100, 'https://crucible.fail', 'Launch')
    with pytest.raises(ValueError, match='origin'):
        with s.db.transaction(write=True) as session:
            batches.activate(session, s.settings, manifest, s.now[0])
    s.settings.origins = ('https://crucible.fail',)
    for expected in ['registered', 'already_registered']:
        with s.db.transaction(write=True) as session:
            assert batches.activate(session, s.settings, manifest, s.now[0])['status'] == expected
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(beta.BetaSignupLink)) == 100
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation)) == 0
        assert all(row.expires_at is None for row in session.scalars(select(beta.BetaSignupLink)))
    changed = {**manifest, 'links': manifest['links'][:-1]}
    with pytest.raises(ValueError, match='different entries'):
        with s.db.transaction(write=True) as session:
            batches.activate(session, s.settings, changed, s.now[0])
    with pytest.raises(HTTPException):
        with s.db.transaction(write=True) as session:
            batches.activate(session, s.settings, {**manifest,'label':'Different label'}, s.now[0])
    assert not Path(s.settings.mail_outbox_dir).exists()


@pytest.fixture
def reviewer(beta_system):
    s = beta_system
    s.settings.reviewer_ids = (s.users['alice'],);s.settings.access_admin_ids+=(s.users['alice'],)
    with s.db.transaction(write=True) as session:
        beta.set_membership(session, s.users['alice'], 'active', s.now[0])
        beta.set_membership(session, s.users['bob'], 'active', s.now[0])
    return s


def send(s, email='recipient@example.org', request_id=None, who='alice'):
    return s.post('/api/access/invitations/send', {'email':email, 'request_id':request_id or str(uuid4())}, who)


def mails(s):
    return [BytesParser(policy=policy.default).parsebytes(file.read_bytes()) for file in Path(s.settings.mail_outbox_dir).glob('*.eml')]


def listing(s, who='alice'):
    return s.client.get('/api/access/invitations', headers={'x-user':s.users[who]})


@pytest.mark.parametrize('prepared', [False, True])
def test_reviewer_email_is_idempotent_and_listing_has_no_token(reviewer, prepared):
    s = reviewer
    if prepared:
        with s.db.transaction(write=True) as session:beta.create_signup_link(session,s.settings,'Prepared pool',s.now[0],single_use=True)
    request_id = str(uuid4())
    sent = send(s, request_id=request_id)
    assert sent.status_code == 200, sent.text
    assert sent.json()['invitation']['delivery']['status'] == 'sent'
    assert send(s, request_id=request_id).json() == sent.json()
    assert len(mails(s)) == 1
    mail = mails(s)[0]
    assert mail['To'] == 'recipient@example.org'
    assert mail.get_content().startswith('You have been invited to join Crucible')
    assert 'alice' not in mail.get_content()
    assert '#join?token=cri_' in mail.get_content()
    listed = listing(s)
    assert listed.status_code == 200 and len(listed.json()['invitations']) == 1
    assert not any(value in listed.text for value in ('cri_', 'token_hash', 'code_mac'))
    assert send(s, email='different@example.org', request_id=request_id).status_code == 409
    assert len(mails(s)) == 1


def test_participants_cannot_invite_and_reviewers_cannot_read_or_revoke_others(reviewer):
    s = reviewer
    assert send(s, who='bob').status_code == 403
    assert listing(s, 'bob').status_code == 403
    row = send(s).json()['invitation']
    s.settings.reviewer_ids += (s.users['bob'],)
    assert listing(s, 'bob').status_code == 403
    assert s.post('/api/access/invitations/' + row['id'] + '/revoke', {}, 'bob').status_code == 403
    assert s.post('/api/access/invitations/' + row['id'] + '/resend', {'request_id':str(uuid4())}, 'bob').status_code == 403
    assert len(listing(s, 'admin').json()['invitations']) == 1
    assert s.post('/api/access/invitations/' + row['id'] + '/revoke', {}, 'alice').status_code == 200
    assert listing(s).json()['invitations'][0]['status'] == 'revoked'


@pytest.mark.parametrize('prepared', [False, True])
def test_email_failure_is_recorded_and_explicit_resend_reuses_invitation(reviewer, monkeypatch, prepared):
    s = reviewer
    if prepared:
        with s.db.transaction(write=True) as session:beta.create_signup_link(session,s.settings,'Prepared pool',s.now[0],single_use=True)
    original = invitations.send_invitation
    monkeypatch.setattr(invitations, 'send_invitation', lambda *args: (_ for _ in ()).throw(DeliveryUnavailable('fixture')))
    request_id = str(uuid4())
    failed = send(s, request_id=request_id).json()['invitation']
    assert failed['delivery']['status'] == 'failed' and not mails(s)
    monkeypatch.setattr(invitations, 'send_invitation', original)
    assert send(s, request_id=request_id).json()['invitation']['delivery']['status'] == 'failed'
    assert not mails(s)
    resend_id = str(uuid4())
    url = '/api/access/invitations/' + failed['id'] + '/resend'
    assert s.post(url, {'request_id':resend_id}).status_code == 429
    s.now[0] += 60
    assert s.post(url, {'request_id':resend_id}).json()['invitation']['delivery']['status'] == 'sent'
    assert s.post(url, {'request_id':resend_id}).status_code == 200
    assert len(mails(s)) == 1
    with s.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(beta.BetaInvitation)) == 1


@pytest.mark.parametrize('prepared', [False, True])
def test_joined_means_verified_admission_and_is_visible_to_inviter(reviewer, prepared):
    s = reviewer
    if prepared:
        with s.db.transaction(write=True) as session:beta.create_signup_link(session,s.settings,'Prepared pool',s.now[0],single_use=True)
    import re
    row = send(s, email='bob@example.org').json()['invitation']
    token = re.search(r'token=(cri_[A-Za-z0-9_-]{43})', mails(s)[0].get_content()).group(1)
    assert listing(s).json()['invitations'][0]['joined_at'] is None
    _, code, _, _ = start(s, token, 'bob')
    assert redeem(s, token, code, 'bob').status_code == 200
    result = listing(s).json()['invitations'][0]
    assert result['id'] == row['id'] and result['joined_handle'] == 'bob' and result['joined_at'] == s.now[0]
    assert s.users['bob'] not in s.settings.reviewer_ids


def test_role_revocation_and_csrf_are_rechecked(reviewer):
    s = reviewer
    assert s.client.post('/api/access/invitations/send', json={'email':'x@example.org','request_id':str(uuid4())},
                         headers={'x-user':s.users['alice']}).status_code == 403
    with s.db.transaction(write=True) as session:
        beta.set_membership(session, s.users['alice'], 'revoked', s.now[0])
    assert send(s).status_code == 403 and listing(s).status_code == 403
    assert not mails(s)


def test_assignment_starts_seven_days_sends_exact_deadline_and_renews_same_link(reviewer):
    s = reviewer
    with s.db.transaction(write=True) as session:
        row = beta.create_signup_link(session,s.settings,'Prepared link',s.now[0],single_use=True)
        session.flush()
        identifier, raw = row.id,beta.signup_link_data(s.settings,row,s.now[0])['url'].split('token=')[1]
    assert s.post('/api/access/signup-links/inspect',{'token':raw}).status_code == 403
    s.now[0] += 30*86400
    assigned_at=s.now[0]
    path='/api/access/invitation-links/'+identifier+'/assign'
    assigned=s.post(path,{'email':'recipient@example.org'}).json()['invitation']
    assert assigned['expires_at'] == assigned_at+7*86400
    assert len(mails(s)) == 1 and 'UTC' in mails(s)[0].get_content() and 'seven days' in mails(s)[0].get_content()
    from datetime import datetime,timezone
    assert datetime.fromtimestamp(assigned['expires_at'],timezone.utc).strftime('%d %B %Y at %H:%M UTC') in mails(s)[0].get_content()
    s.now[0] += 60
    assert s.post(path,{'email':'recipient@example.org'}).json()['invitation']['expires_at'] == assigned['expires_at']
    assert len(mails(s)) == 1
    assert s.post(path,{'email':'other@example.org'}).status_code == 409
    s.now[0]=assigned['expires_at']+1
    assert s.post('/api/access/signup-links/inspect',{'token':raw}).status_code == 403
    renewal='/api/access/invitations/'+assigned['id']+'/renew'
    payload={'request_id':str(uuid4())}
    renewed=s.post(renewal,payload)
    assert renewed.status_code == 200,renewed.text
    assert renewed.json()['invitation']['expires_at'] == s.now[0]+7*86400
    assert s.post(renewal,payload).json()['replayed'] is True
    assert len(mails(s)) == 2
    assert s.post('/api/access/signup-links/inspect',{'token':raw}).status_code == 200
    with s.db.transaction() as session:
        row=session.get(beta.BetaSignupLink,identifier)
        assert row.assigned_email == 'recipient@example.org' and row.assigned_at == assigned_at


@pytest.mark.parametrize('state',['used','revoked','locked'])
def test_renewal_does_not_restore_consumed_revoked_or_locked_invitations(reviewer,state):
    s=reviewer
    row=send(s).json()['invitation']
    with s.db.transaction(write=True) as session:
        invitation=session.get(beta.BetaInvitation,row['id'])
        if state=='used': invitation.redeemed_at,invitation.redeemed_by=s.now[0],s.users['bob']
        if state=='revoked': invitation.revoked_at=s.now[0]
        if state=='locked': invitation.failed_attempts=beta.MAX_CODE_FAILURES
    assert s.post('/api/access/invitations/'+row['id']+'/renew',{'request_id':str(uuid4())}).status_code == 409
    assert len(mails(s)) == 1


def test_revoking_assigned_invitation_also_closes_prepared_parent(reviewer):
    s=reviewer
    with s.db.transaction(write=True) as session:
        link=beta.create_signup_link(session,s.settings,'Pool',s.now[0],single_use=True);session.flush();identifier=link.id
        raw=beta.signup_link_data(s.settings,link,s.now[0])['url'].split('token=')[1]
    row=s.post('/api/access/invitation-links/'+identifier+'/assign',{'email':'recipient@example.org'}).json()['invitation']
    assert s.post('/api/access/invitations/'+row['id']+'/revoke',{}).status_code==200
    assert s.post('/api/access/signup-links/inspect',{'token':raw}).status_code==403
    with s.db.transaction() as session:
        assert beta.signup_link_status(session.get(beta.BetaSignupLink,identifier),s.now[0])=='revoked'
    assert listing(s).json()['invitations'][0]['status']=='revoked'


@pytest.mark.parametrize('prepared', [False, True])
def test_original_send_receipt_remains_retryable_after_renewal(reviewer, prepared):
    if prepared:
        with reviewer.db.transaction(write=True) as session:beta.create_signup_link(session,reviewer.settings,'Prepared pool',reviewer.now[0],single_use=True)
    s=reviewer;identifier=str(uuid4())
    row=send(s,request_id=identifier).json()['invitation'];s.now[0]+=86400
    renewed=s.post('/api/access/invitations/'+row['id']+'/renew',{'request_id':str(uuid4())})
    assert renewed.status_code==200
    retry=send(s,request_id=identifier)
    assert retry.status_code==200
    assert retry.json()['invitation']['expires_at']==renewed.json()['invitation']['expires_at']
    assert len(mails(s))==2


def test_send_automatically_assigns_available_pool_then_falls_back_to_fresh(reviewer):
    s=reviewer
    with s.db.transaction(write=True) as session:
        available=beta.create_signup_link(session,s.settings,'Available',s.now[0],single_use=True)
        revoked=beta.create_signup_link(session,s.settings,'Revoked',s.now[0],single_use=True);revoked.revoked_at=s.now[0]
        assigned=beta.create_signup_link(session,s.settings,'Assigned',s.now[0],single_use=True)
        beta.create_signup_link(session,s.settings,'Shared campaign',s.now[0])
        session.flush();identifier=available.id
        beta.assign_signup_link(session,s.settings,assigned.id,'other@example.org',s.now[0],actor_id=s.users['alice'])
    s.now[0]+=3600
    request_id=str(uuid4());first=send(s,request_id=request_id)
    assert first.status_code==200,first.text
    assert first.json()['invitation']['id']==request_id
    with s.db.transaction() as session:
        link=session.get(beta.BetaSignupLink,identifier)
        assert link.assigned_email=='recipient@example.org' and link.assigned_by==s.users['alice']
        assert link.assigned_at==s.now[0] and link.expires_at==s.now[0]+7*86400
        assert session.get(beta.BetaSignupInvitation,request_id).signup_link_id==identifier
    assert send(s,request_id=request_id).json()==first.json()
    second=send(s,email='fresh@example.org').json()['invitation']
    with s.db.transaction() as session:assert session.get(beta.BetaSignupInvitation,second['id']) is None
    assert len(mails(s))==2


def test_reviewer_without_admin_cannot_manage_invitations(reviewer):
    s=reviewer;s.settings.access_admin_ids=tuple(value for value in s.settings.access_admin_ids if value!=s.users['alice'])
    assert s.users['alice'] in s.settings.reviewer_ids
    assert send(s).status_code==403 and listing(s).status_code==403
    assert s.client.get('/api/access/invitation-links',headers={'x-user':s.users['alice']}).status_code==403
    assert not mails(s)
