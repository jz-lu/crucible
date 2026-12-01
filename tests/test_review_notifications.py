from dataclasses import replace
from email import policy
from email.parser import BytesParser

from alembic import command
from sqlalchemy import MetaData, inspect, select, text
import pytest

from crucible import beta_access, mail_delivery
from crucible.db import Database
from crucible.review_notifications import ReviewAlert, deliver_one, enqueue
from test_bounties import system, create, request, post, body
from test_researcher_profiles_migration import migration_config, seed_original, snapshot


def test_bounty_alert_is_transactional_scoped_and_replay_safe(system):
    app, owner, reviewer, solver, supporter, reviewer2, now = system
    draft = create(owner)
    assert reviewer.client.get('/api/reviewer/alerts').json()['unread'] == 0
    payload = body(draft, terms_sha256=draft['bounty']['terms_sha256'],
                   policy_id=draft['policy']['id'], confirm_cost_units=1)
    path = '/api/bounties/'+draft['bounty']['id']+'/admission-requests'
    post(owner, path, payload)
    post(owner, path, payload)
    alerts = reviewer.client.get('/api/reviewer/alerts').json()
    assert alerts['unread'] == 1 and alerts['alerts'][0]['label'] == 'Bounty proposal'
    assert owner.client.get('/api/reviewer/alerts').status_code == 403
    assert solver.client.get('/api/reviewer/alerts').status_code == 403
    own_id = alerts['alerts'][0]['id']
    other_id = reviewer2.client.get('/api/reviewer/alerts').json()['alerts'][0]['id']
    post(reviewer, '/api/reviewer/alerts/read', {'ids':[own_id, other_id]})
    assert reviewer.client.get('/api/reviewer/alerts').json()['unread'] == 0
    assert reviewer2.client.get('/api/reviewer/alerts').json()['unread'] == 1
    # A rejected mutation cannot leave an alert behind.
    draft2 = create(owner)
    post(owner, '/api/bounties/'+draft2['bounty']['id']+'/admission-requests',
         body(draft2, terms_sha256=draft2['bounty']['terms_sha256'],
              policy_id=draft2['policy']['id'], confirm_cost_units=99), code=409)
    assert len(reviewer.client.get('/api/reviewer/alerts').json()['alerts']) == 1


def test_email_retries_without_duplicates_and_uses_verified_mailbox(system, tmp_path, monkeypatch):
    app, owner, reviewer, *rest = system
    now = rest[-1][0]
    request(owner, create(owner))
    recipient = app.state.settings.reviewer_ids[0]
    with app.state.db.transaction(write=True) as session:
        session.add(beta_access.VerifiedMailbox(user_id=recipient, email='reviewer@example.invalid', verified_at=now))
    settings = replace(app.state.settings, mail_backend='local', mail_outbox_dir=str(tmp_path/'mail'),
                       mail_from='Crucible test <test@example.invalid>')
    original = mail_delivery._deliver
    def unavailable(*args):
        raise mail_delivery.DeliveryUnavailable('Synthetic failure')
    monkeypatch.setattr(mail_delivery, '_deliver', unavailable)
    while deliver_one(app.state.db, settings, now):
        pass
    assert not list((tmp_path/'mail').glob('*'))
    monkeypatch.setattr(mail_delivery, '_deliver', original)
    while deliver_one(app.state.db, settings, now+120):
        pass
    files = list((tmp_path/'mail').glob('*.eml'))
    assert len(files) == 1
    message = BytesParser(policy=policy.default).parsebytes(files[0].read_bytes())
    assert message['To'] == 'reviewer@example.invalid'
    assert '#reviews?section=bounties' in message.get_content()
    assert 'Reproduce a bounded experiment' not in message.get_content()
    assert not deliver_one(app.state.db, settings, now+121)
    with app.state.db.transaction() as session:
        delivered = session.scalars(select(ReviewAlert).where(ReviewAlert.emailed_at.is_not(None))).all()
        assert len(delivered) == 1 and delivered[0].attempts == 2


def test_own_submissions_and_rolled_back_work_do_not_notify(system):
    app, owner, reviewer, *rest = system
    settings = replace(app.state.settings, reviewer_ids=(reviewer.identifier,))
    with app.state.db.transaction(write=True) as session:
        enqueue(session, settings, kind='scheme', event_key='self', route='#reviews?section=proposals',
                author_id=reviewer.identifier, now=1)
    with pytest.raises(RuntimeError):
        with app.state.db.transaction(write=True) as session:
            enqueue(session, settings, kind='scheme', event_key='rollback', route='#reviews?section=proposals',
                    author_id=owner.identifier, now=1)
            raise RuntimeError('Synthetic rollback')
    with app.state.db.transaction() as session:
        assert not session.scalars(select(ReviewAlert)).all()


def test_alert_migration_preserves_history_and_matches_models(tmp_path, monkeypatch):
    url = 'sqlite:///'+str(tmp_path/'alerts.db')
    config = migration_config(url,tmp_path,monkeypatch)
    command.upgrade(config,'0038')
    db = Database(url)
    original = MetaData(); original.reflect(db.engine)
    original.remove(original.tables['alembic_version'])
    with db.engine.begin() as connection:
        seed_original(connection,original)
        before = snapshot(connection,original)
    command.upgrade(config,'head'); command.check(config)
    assert 'review_alerts' in inspect(db.engine).get_table_names()
    with db.engine.connect() as connection:
        assert snapshot(connection,original) == before
        assert not connection.execute(text('PRAGMA foreign_key_check')).all()
    command.downgrade(config,'0038'); db.engine.dispose()
