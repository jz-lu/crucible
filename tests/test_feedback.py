"""Feedback uses real browser authorization and only a disposable mail outbox."""
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

from crucible import beta_access, dh_v7, feedback, mail_delivery, registry
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import User
from crucible.security import passwords
from test_api import Actor


@pytest.fixture
def system(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, 'ADAPTERS', {(dh_v7.SCHEME_ID, dh_v7.SCHEME_VERSION): dh_v7})
    monkeypatch.setattr(registry, 'CURRENT', {dh_v7.SCHEME_ID: dh_v7.SCHEME_VERSION})
    settings = Settings(f"sqlite:///{tmp_path / 'feedback.db'}", b'f' * 32,
        origins=('http://testserver',), access_mode='beta', rate_limits=True,
        mail_backend='local', mail_outbox_dir=str(tmp_path / 'mail'), mail_from='beta@example.org')
    now = [3600600.0]
    app = create_app(settings, clock=lambda: now[0], initialize=True)
    identifier = str(uuid4())
    with app.state.db.transaction(write=True) as session:
        session.add(User(id=identifier, handle='reporter', created_at=now[0],
                         password_hash=passwords.hash('correct horse battery staple')))
        session.flush()
        beta_access.set_membership(session, identifier, 'active', now[0])
        session.add(beta_access.VerifiedMailbox(user_id=identifier, email='verified@example.org', verified_at=now[0]))
    member, visitor = Actor(app), Actor(app)
    result = member.post('/api/auth/login', {'handle':'reporter', 'password':'correct horse battery staple'})
    assert result.status_code == 200
    member.csrf = result.json()['csrf_token']
    yield app, member, visitor, identifier, settings, now
    member.client.close(); visitor.client.close(); app.state.db.engine.dispose()


def outbox(system):
    return list(Path(system[4].mail_outbox_dir).glob('*.eml'))


def test_fixed_recipient_verified_reply_and_plaintext_body(system):
    message = 'The note button overlaps.\nBcc: attacker@example.org\n<script>inert</script>'
    response = system[1].post('/api/feedback', {'message':message})
    assert response.status_code == 200 and response.json() == {'status':'sent'}
    files = outbox(system)
    assert len(files) == 1 and files[0].stat().st_mode & 0o777 == 0o600
    mail = BytesParser(policy=policy.default).parsebytes(files[0].read_bytes())
    assert mail['To'] == 'support@crucible.fail' and mail['Reply-To'] == 'verified@example.org'
    assert mail['From'] == 'beta@example.org' and mail['Bcc'] is None
    assert mail.get_content_type() == 'text/plain'
    assert message in mail.get_content() and 'reporter' in mail.get_content()
    assert 'verified@example.org' not in response.text


def test_unverified_address_is_never_invented(system):
    with system[0].state.db.transaction(write=True) as session:
        session.delete(session.get(beta_access.VerifiedMailbox, system[3]))
    assert system[1].post('/api/feedback', {'message':'A helpful suggestion'}).status_code == 200
    mail = BytesParser(policy=policy.default).parsebytes(outbox(system)[0].read_bytes())
    assert mail['Reply-To'] is None


@pytest.mark.parametrize('body', [{}, {'message':'  '}, {'message':'x'*8001},
    {'message':'hello','recipient':'attacker@example.org'}, {'message':'hello','reply_to':'attacker@example.org'}])
def test_invalid_and_relay_inputs_do_not_send(system, body):
    response = system[1].post('/api/feedback', body)
    assert response.status_code == 422 and 'attacker@example.org' not in response.text
    assert not outbox(system)


def test_browser_csrf_origin_membership_and_agent_boundaries(system):
    app, member, visitor, identifier, _, now = system
    assert visitor.post('/api/feedback', {'message':'not signed in'}).status_code == 401
    for headers in ({}, {'Origin':'https://elsewhere.example','X-CSRF-Token':member.csrf}):
        assert member.client.post('/api/feedback', json={'message':'denied'}, headers=headers).status_code == 403
    start = member.client.post('/api/agent/connect/start', json={'label':'Feedback boundary'}).json()
    assert member.post('/api/agent/connect/'+start['user_code']+'/approve', {}).status_code == 200
    token = member.client.post('/api/agent/connect/poll', json={'device_code':start['device_code']}).json()['access_token']
    response = member.client.post('/api/feedback', json={'message':'agent denied'}, headers={'Authorization':'Bearer '+token})
    assert response.status_code == 403
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session, identifier, 'revoked', now[0])
    assert member.post('/api/feedback', {'message':'revoked'}).status_code in (401,403)
    assert not outbox(system)


def test_rate_limit_and_recovery_window(system, monkeypatch):
    sent = []
    monkeypatch.setattr(mail_delivery, 'send_feedback', lambda *args:sent.append(args))
    for _ in range(5):
        assert system[1].post('/api/feedback', {'message':'bounded'}).status_code == 200
    response = system[1].post('/api/feedback', {'message':'too many'})
    assert response.status_code == 429 and int(response.headers['retry-after']) > 0 and len(sent) == 5
    system[5][0] += 3600
    assert system[1].post('/api/feedback', {'message':'later'}).status_code == 200


def test_mail_failure_is_not_acknowledged_or_echoed(system, monkeypatch):
    def fail(*args):
        raise mail_delivery.DeliveryUnavailable('private SMTP credential diagnostic')
    monkeypatch.setattr(mail_delivery, 'send_feedback', fail)
    result = system[1].post('/api/feedback', {'message':'private feedback text'})
    assert result.status_code == 503 and "couldn't confirm" in result.json()['detail']
    assert 'private' not in result.text and not outbox(system)
    assert system[0].state.feedback_limiter.snapshot()['inflight'] == 0


def test_slow_mail_holds_no_database_transaction_and_rejects_duplicate_work(system, monkeypatch):
    app, member, _, identifier, _, now = system
    started, release = Event(), Event()
    def slow(*args):
        started.set()
        assert release.wait(5)
    monkeypatch.setattr(mail_delivery, 'send_feedback', slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(member.post, '/api/feedback', {'message':'first'})
        try:
            assert started.wait(5)
            with app.state.db.transaction(write=True) as session:
                user = session.get(User, identifier)
                user.created_at = now[0]+1
            assert member.post('/api/feedback', {'message':'second'}).status_code == 429
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
    assert app.state.feedback_limiter.snapshot()['inflight'] == 0
