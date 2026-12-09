"""Real account deletion boundaries: replay, retention and fresh identities."""
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from crucible import account_deletion as deletion, beta_access as beta, notebook, registration
from crucible.account_identity import display_handle
from crucible.db import LoginSession, User
from crucible.machine_auth import MachineToken
from crucible.security import token_hash
from test_api import Actor
from test_registration_flow import signup_app, verified, complete, count, PASSWORD
from test_notebook import create, content, revise, request_publication, approve


def joined(app, handle='participant', email='person@example.invalid'):
    actor, flow, _ = verified(app, email=email)
    request, response = complete(actor, flow, handle=handle)
    assert response.status_code == 200, response.text
    actor.csrf = response.json()['csrf_token']
    actor.user = response.json()['user']
    actor.flow, actor.join_request = flow, request
    return actor


def body(actor, **extra):
    return {'request_id': str(uuid4()), 'expected_handle': actor.user['handle'], **extra}


def remove(actor, payload=None):
    return actor.post('/api/auth/account/delete', payload or body(actor))


def admin(app):
    actor = joined(app, 'administrator', 'administrator@example.invalid')
    # Synthetic role configuration, held by the same real route closures.
    object.__setattr__(app.state.settings, 'access_admin_ids', (actor.user['id'],))
    return actor


def test_unused_deletion_frees_email_and_handle_without_reusing_identity(signup_app):
    app = signup_app
    actor = joined(app)
    old = actor.user['id']
    raw = actor.client.cookies.get(app.state.settings.cookie_name)
    payload = body(actor)
    result = remove(actor, payload)
    assert result.status_code == 200, result.text
    assert result.json() == {'deleted': True, 'retention': 'removed', 'receipt_id': payload['request_id']}
    assert 'set-cookie' not in result.headers  # exact lost-reply retry retains only a revoked opaque credential
    assert count(app, User) == count(app, beta.VerifiedMailbox) == count(app, registration.RegistrationFlow) == 0
    with app.state.db.transaction() as session:
        assert session.get(LoginSession, token_hash(raw)) is None
        old_invitation = session.scalar(select(beta.BetaInvitation))
        assert old_invitation.revoked_at == app.test_now[0]
        old_invitation_hash = old_invitation.token_hash
    assert actor.client.get('/api/methods').status_code == 401
    assert actor.post('/api/auth/registration/complete', actor.join_request).status_code in (404, 409)
    fresh = joined(app)
    assert fresh.user['id'] != old
    assert fresh.client.get('/api/methods').json()['methods'] == []
    assert count(app, beta.BetaMembership) == 1
    with app.state.db.transaction() as session:
        assert session.scalar(select(beta.BetaInvitation).where(beta.BetaInvitation.redeemed_by == fresh.user['id'])).token_hash != old_invitation_hash


def test_exact_lost_response_replay_cannot_be_changed_or_used_as_auth(signup_app):
    app = signup_app
    actor = joined(app)
    payload = body(actor)
    result = remove(actor, payload)
    assert result.status_code == 200, result.text
    assert remove(actor, payload).json() == result.json()
    assert remove(actor, {**payload, 'expected_handle': 'someone_else'}).status_code == 409
    assert remove(Actor(app), payload).status_code == 409
    assert actor.post('/api/notebook/notes', {'content': content(), 'idempotency_key': str(uuid4())}).status_code == 401
    assert actor.client.get('/api/session').json()['user'] is None
    assert count(app, User) == 0


def test_browser_csrf_recent_auth_and_expected_account_are_required(signup_app):
    app = signup_app
    actor = joined(app)
    payload = body(actor)
    assert actor.client.post('/api/auth/account/delete', json=payload).status_code == 403
    assert actor.client.post('/api/auth/account/delete', json=payload, headers={
        'Origin': 'http://testserver', 'X-CSRF-Token': actor.csrf, 'Authorization': 'Bearer fake'}).status_code in (401, 403)
    assert remove(actor, {**payload, 'expected_handle': 'wrong_person'}).status_code == 409
    app.test_now[0] += deletion.RECENT_SECONDS + 1
    denied = remove(actor, payload)
    assert denied.status_code == 409 and 'sign in again' in denied.json()['detail']
    assert count(app, User) == 1
    login = actor.post('/api/auth/login', {'handle': 'person@example.invalid', 'password': PASSWORD})
    assert login.status_code == 200, login.text
    actor.csrf = login.json()['csrf_token']
    assert remove(actor, payload).status_code == 200


def test_preexisting_session_without_auth_time_is_not_recent(signup_app):
    actor = joined(signup_app)
    raw = actor.client.cookies.get(signup_app.state.settings.cookie_name)
    with signup_app.state.db.transaction(write=True) as session:
        session.get(LoginSession, token_hash(raw)).authenticated_at = None
    assert actor.client.get('/api/session').json()['user'] == actor.user
    assert remove(actor).status_code == 409


def test_published_history_survives_without_old_profile_or_new_account_access(signup_app):
    app = signup_app
    reviewer, author = admin(app), joined(app)
    saved = create(author, content(title='Retained public result'))
    request_publication(author, saved)
    approve(reviewer, saved)
    pin = (saved['id'], saved['revision'], saved['content_sha256'])
    private = create(author, content(title='Private unsent text', body='secret unsent text'))
    result = remove(author)
    assert result.status_code == 200, result.text
    assert result.json()['retention'] == 'history_retained'
    with app.state.db.transaction() as session:
        retained = session.get(User, author.user['id'])
        assert display_handle(retained.handle) == 'Deleted account' and retained.password_hash is None
        assert session.get(notebook.NotebookNote, private['id']).latest_revision == 0
        assert session.scalar(select(func.count()).select_from(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == private['id'])) == 0
        assert session.scalar(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == pin[0])).content_sha256 == pin[2]
    public = reviewer.client.get('/api/notebook/notes/' + pin[0]).json()['note']
    assert public['owner']['handle'] == 'Deleted account'
    assert public['content_sha256'] == pin[2]
    assert reviewer.client.get('/api/people/participant').status_code == 404
    assert all(row['handle'] != 'Deleted account' for row in reviewer.client.get('/api/people').json()['people'])
    assert author.user['id'] not in [row['id'] for row in reviewer.client.get('/api/access/accounts?status=all').json()['accounts']]
    fresh = joined(app)
    assert fresh.user['id'] != author.user['id']
    assert fresh.client.get('/api/notebook/notes/' + private['id']).status_code == 404
    assert fresh.post('/api/notebook/notes/' + pin[0] + '/revisions', {
        'expected_revision': pin[1], 'content_sha256': pin[2], 'content': content(),
        'idempotency_key': str(uuid4())}).status_code in (403, 404)


def test_unpublished_submitted_note_is_erased_and_cannot_be_reviewed(signup_app):
    app = signup_app
    reviewer, author = admin(app), joined(app)
    submitted = request_publication(author, create(author, content(title='Submitted for review')))
    result = remove(author)
    assert result.status_code == 200, result.text
    assert reviewer.client.get('/api/notebook/notes/' + submitted['id']).status_code == 404
    with app.state.db.transaction() as session:
        row = session.scalar(select(notebook.NotebookRevision).where(notebook.NotebookRevision.note_id == submitted['id']))
        assert row.content == {} and row.storage_bytes == 0
        publication = session.scalar(select(notebook.NotebookPublication).where(notebook.NotebookPublication.revision_id == row.id))
        assert publication.decision == 'cancelled' and publication.reason is None
    fresh = joined(app)
    assert fresh.client.get('/api/notebook/notes/' + submitted['id']).status_code == 404


@pytest.mark.parametrize('mode', ['self', 'admin'])
def test_references_never_prevent_private_note_erasure(signup_app, mode, monkeypatch):
    from test_notebook_graph import graph, reference
    app = signup_app
    reviewer, author = admin(app), joined(app)
    private = create(author, content(title='Private premise', body='ERASE_PRIVATE_PREMISE'))
    # Seed history authored before the public-target rule. The real validator
    # is restored before deletion; new private links are tested separately.
    from crucible import notebook_link_policy
    with monkeypatch.context() as legacy:
        legacy.setattr(notebook_link_policy, 'validate', lambda *a, **k: None)
        legacy.setattr(notebook_link_policy, 'require_published', lambda *a, **k: None)
        linked = create(author, content(title='Private follow-up', body='ERASE_PRIVATE_FOLLOWUP',
                                        references=[reference(private)]))
        public = create(author, content(title='Published account', references=[reference(private)]))
        request_publication(author, public)
        approve(reviewer, public)
    result = (remove(author) if mode == 'self' else reviewer.post(
        '/api/access/accounts/' + author.user['id'] + '/delete', body(author)))
    assert result.status_code == 200, result.text
    with app.state.db.transaction() as session:
        for note in (private, linked):
            assert session.get(notebook.NotebookNote, note['id']).latest_revision == 0
            assert session.scalars(select(notebook.NotebookRevision).where(
                notebook.NotebookRevision.note_id == note['id'])).all() == []
    for note in (private, linked):
        assert reviewer.client.get('/api/notebook/notes/' + note['id']).status_code == 404
    retained = reviewer.client.get('/api/notebook/notes/' + public['id']).json()['note']
    assert retained['content_sha256'] == public['content_sha256']
    assert retained['owner']['handle'] == 'Deleted account'
    assert graph(reviewer, public).json()['links'] == []


def test_private_revisions_are_erased_without_changing_published_revisions(signup_app):
    app = signup_app
    reviewer, author = admin(app), joined(app)
    public = create(author, content(title='Published result', body='Retain this published result.'))
    request_publication(author, public)
    approve(reviewer, public)
    private = revise(author, public, content(title='Private next draft', body='ERASE_PRIVATE_NEXT_DRAFT'))
    result = remove(author)
    assert result.status_code == 200, result.text
    with app.state.db.transaction() as session:
        rows = session.scalars(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == public['id'])).all()
        assert [(row.revision, row.content_sha256) for row in rows] == [
            (public['revision'], public['content_sha256'])]
    retained = reviewer.client.get('/api/notebook/notes/' + public['id']).json()['note']
    assert retained['content_sha256'] == public['content_sha256']
    assert reviewer.client.get('/api/notebook/notes/' + private['id'] +
                               '?revision=' + str(private['revision'])).status_code == 404


def test_deletion_erases_private_frozen_copies_but_preserves_packet_commitment(signup_app):
    from crucible import research_reviews as reviews
    from test_research_reviews import submit, decision
    author, reviewer = joined(signup_app), admin(signup_app)
    public = create(author)
    request_publication(author,public);approve(reviewer,public)
    public_packet = submit(author,public)
    private = revise(author,public,content(title='ERASE_PRIVATE_COPY',body='Unpublished evidence text'))
    packet = submit(author,private)
    result = remove(author)
    assert result.status_code == 200, result.text
    with signup_app.state.db.transaction() as session:
        record = session.get(reviews.ResearchRequest,packet['id'])
        assert record.sources[0]['content'] == {}
        assert record.sources[0]['content_erased'] is True
        assert reviews.packet_hash(record) == packet['packet_sha256']
        retained = session.get(reviews.ResearchRequest,public_packet['id'])
        assert retained.sources == public_packet['sources']
        assert reviews.packet_hash(retained) == public_packet['packet_sha256']
    queue = reviewer.client.get('/api/notebook/research-requests?review=true').json()['requests']
    assert public_packet['id'] in {record['id'] for record in queue}
    assert packet['id'] not in {record['id'] for record in queue}
    read = reviewer.client.get('/api/notebook/research-requests/'+packet['id'])
    assert read.status_code == 200, read.text
    assert read.json()['request']['sources'] == []
    assert 'ERASE_PRIVATE_COPY' not in read.text
    denied = reviewer.post('/api/notebook/research-requests/'+packet['id']+'/assessments',decision(packet))
    assert denied.status_code == 409, denied.text


@pytest.mark.parametrize('stored_revision', ['absent', 'hollow', 'present'])
def test_account_deletion_after_0044_upgrade_erases_legacy_deleted_note_copies(tmp_path, monkeypatch, stored_revision):
    from alembic import command
    from sqlalchemy import MetaData, text
    from crucible.db import Database
    from crucible import research_reviews as reviews
    from test_registration_flow import make_signup_app
    from test_researcher_profiles_migration import migration_config, seed_original

    url = f"sqlite:///{tmp_path / 'legacy-private-copies.db'}"
    config = migration_config(url,tmp_path,monkeypatch)
    command.upgrade(config,'0044')
    db = Database(url)
    metadata = MetaData();metadata.reflect(bind=db.engine)
    secret = content(title='Legacy private evidence',body='ERASE_LEGACY_PRIVATE_COPY')
    digest = notebook._hash(secret)
    packet_id = str(uuid4())
    try:
        with db.engine.begin() as connection:
            ids,password = seed_original(connection,metadata)
            note = metadata.tables['notebook_notes']
            revision = metadata.tables['notebook_revisions']
            deletion_row = metadata.tables['notebook_deletions']
            connection.execute(note.update().where(note.c.id==ids['note']).values(latest_revision=0))
            connection.execute(deletion_row.update().where(deletion_row.c.id==ids['deletion']).values(content_sha256=digest))
            # The 0044 permanent-delete path retained frozen review evidence.
            # Its original revision could be deleted, or retained as an audit shell.
            if stored_revision=='absent':
                connection.execute(revision.delete().where(revision.c.id==ids['revision']))
            else:
                connection.execute(revision.update().where(revision.c.id==ids['revision']).values(
                    content=secret if stored_revision=='present' else {},content_sha256=digest))
            connection.execute(metadata.tables['research_review_requests'].insert().values(
                id=packet_id,author_id=ids['user'],created_at=3_600_600.0,purpose='source_check',
                title='Legacy source check',question='Check this unpublished source.',
                sources=[{'note_id':ids['note'],'revision':1,'content_sha256':digest,
                          'content':secret,'author_id':ids['user'],'origin':'account-note'}],
                idempotency_key=str(uuid4()),request_sha256='a'*64))
            assert connection.scalar(text('SELECT version_num FROM alembic_version'))=='0044'
        with db.transaction() as session:
            commitment = reviews.packet_hash(session.get(reviews.ResearchRequest,packet_id))
        command.upgrade(config,'head')
        app = make_signup_app(tmp_path,monkeypatch,database_url=url,initialize=False)
        try:
            author = Actor(app)
            response = author.post('/api/auth/login',{'handle':'researcher','password':password})
            assert response.status_code==200,response.text
            author.csrf=response.json()['csrf_token'];author.user=response.json()['user']
            result=remove(author)
            assert result.status_code==200,result.text
            with app.state.db.transaction() as session:
                packet=session.get(reviews.ResearchRequest,packet_id)
                assert packet.sources[0]['content']=={}
                assert packet.sources[0]['content_erased'] is True
                assert reviews.packet_hash(packet)==commitment
                tombstone=session.get(notebook.NotebookNote,ids['note'])
                assert tombstone.latest_revision==0 and tombstone.source_metadata is None
                assert all(not row.content for row in session.scalars(select(notebook.NotebookRevision)
                    .where(notebook.NotebookRevision.note_id==ids['note'])))
        finally:
            app.state.db.engine.dispose()
    finally:
        db.engine.dispose()


def test_withdrawn_publication_remains_history_while_new_private_revision_is_erased(signup_app):
    from test_notebook_moderation import withdraw
    author, reviewer = joined(signup_app), admin(signup_app)
    reader = joined(signup_app, 'reader', 'reader@example.invalid')
    public = create(author, content(body='Formerly published audit evidence.'))
    request_publication(author, public); approve(reviewer, public)
    private = revise(author, public, content(body='ERASE_NEVER_PUBLISHED'))
    response = withdraw(reviewer, public)
    assert response.status_code == 200, response.text
    assert remove(author).status_code == 200
    with signup_app.state.db.transaction() as session:
        rows = session.scalars(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == public['id'])).all()
        assert [(row.revision, row.content_sha256) for row in rows] == [
            (public['revision'], public['content_sha256'])]
        assert rows[0].content['body'] == 'Formerly published audit evidence.'
    # Account deletion must not undo the moderation withdrawal.
    assert reader.client.get('/api/notebook/notes/' + public['id']).status_code == 410


def test_legacy_private_scheme_copies_are_erased_with_the_note(signup_app):
    from crucible import protocol_proposals as proposals
    from published_note_fixtures import legacy_scheme_fixture
    from test_proposal_notes import scheme_content
    author, reviewer = joined(signup_app), admin(signup_app)
    private = create(author, scheme_content())
    proposal = legacy_scheme_fixture(author, private)
    public = create(author, scheme_content())
    request_publication(author, public); approve(reviewer, public)
    public_proposal = legacy_scheme_fixture(author, public)
    assert remove(author).status_code == 200
    with signup_app.state.db.transaction() as session:
        record = session.get(proposals.ProtocolProposal, proposal['id'])
        frozen = session.scalar(select(proposals.ProtocolProposalRevision).where(
            proposals.ProtocolProposalRevision.proposal_id == proposal['id']))
        assert record.specification == frozen.specification == {}
        assert record.content_sha256 == frozen.content_sha256 == proposal['content_sha256']
        shell = session.scalar(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == private['id']))
        assert shell.content == {} and shell.content_sha256 == private['content_sha256']
        retained = session.get(proposals.ProtocolProposal, public_proposal['id'])
        assert retained.specification == public_proposal['specification']
    assert reviewer.client.get('/api/protocol/proposals/' + proposal['id']).status_code == 404


def test_late_automatic_screening_cannot_restore_deleted_private_content(signup_app):
    from types import SimpleNamespace
    from crucible import publication_screening_worker as worker
    from crucible.publication_screening_models import ScreeningJob, AutomaticPublication
    from test_publication_screening_integration import SyntheticProvider, request, configure
    app = signup_app
    author = joined(app)
    object.__setattr__(app.state.settings, 'publication_screening_mode', 'automatic')
    system = SimpleNamespace(app=app, now=app.test_now)
    configure(system)
    note = create(author,content(title='Private screening draft',body='ERASE_LATE_SCREENING'))
    assert request(author,note).status_code == 200
    def delete_during_provider_call():
        removed = remove(author)
        assert removed.status_code == 200, removed.text
    worker.run_once(app.state.db,app.state.settings,SyntheticProvider(callback=delete_during_provider_call),clock=app.state.clock)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(AutomaticPublication)) == 0
        assert session.get(notebook.NotebookNote,note['id']).latest_revision == 0
        assert all(row.content == {} for row in session.scalars(select(notebook.NotebookRevision)))
        assert session.scalar(select(ScreeningJob)).status == 'cancelled'


def test_admin_can_remove_unused_or_suspended_accounts_but_not_self_or_configured_roles(signup_app):
    app = signup_app
    reviewer, target, other = admin(app), joined(app), joined(app, 'other', 'other@example.invalid')
    endpoint = '/api/access/accounts/' + target.user['id'] + '/delete'
    payload = body(target)
    assert other.post(endpoint, payload).status_code == 403
    assert remove(reviewer).status_code == 403
    assert reviewer.post('/api/access/accounts/' + reviewer.user['id'] + '/delete', body(reviewer)).status_code == 403
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session, target.user['id'], True, app.test_now[0], reason='Synthetic fixture')
    result = reviewer.post(endpoint, payload)
    assert result.status_code == 200, result.text
    assert reviewer.post(endpoint, payload).json() == result.json()
    assert reviewer.post(endpoint, {**payload, 'expected_handle': 'different'}).status_code == 409
    assert target.client.get('/api/methods').status_code == 401


def test_connected_agents_are_revoked_and_unknown_work_keeps_disabled_identity(signup_app):
    app = signup_app
    actor = joined(app)
    from crucible.db import Method
    from crucible.machine_auth import DeviceConnection
    token_id, token = str(uuid4()), 'synthetic-old-agent-token'
    with app.state.db.transaction(write=True) as session:
        session.add(MachineToken(id=token_id, user_id=actor.user['id'], token_hash=token_hash(token),
            label='Fixture', scopes=['challenges:read'], created_at=app.test_now[0], expires_at=app.test_now[0] + 1000))
        session.flush()
        session.add(DeviceConnection(id=str(uuid4()), user_code='ABCD-ABCD', device_hash=token_hash('fixture-device'),
            label='Fixture', scopes=['challenges:read'], created_at=app.test_now[0], expires_at=app.test_now[0] + 1000,
            approved_user_id=actor.user['id'], approved_at=app.test_now[0], token_id=token_id))
    response = actor.post('/api/methods', {'name': 'Retained method', 'pseudocode': 'A public-input bounded test.'})
    assert response.status_code == 200, response.text
    result = remove(actor)
    assert result.status_code == 200, result.text
    assert result.json()['retention'] == 'history_retained'
    with app.state.db.transaction() as session:
        assert session.get(MachineToken, token_id) is None
        connection = session.scalar(select(DeviceConnection))
        assert connection.denied_at is not None and connection.approved_user_id is None and connection.token_id is None
        assert session.scalar(select(Method)).name == 'Retained method'
        with pytest.raises(HTTPException) as denied:
            beta.set_membership(session, actor.user['id'], 'active', app.test_now[0])
        assert denied.value.status_code == 404


def test_automatic_legacy_cleanup_only_expires_inactive_never_admitted_accounts(signup_app):
    app = signup_app
    now = app.test_now[0]
    cases = {name: str(uuid4()) for name in ('expired', 'recent', 'session', 'verified', 'admitted', 'suspended', 'history')}
    from crucible.db import Method
    with app.state.db.transaction(write=True) as session:
        session.add_all(User(id=uid, handle=name, created_at=now - (1 if name == 'recent' else 8 * 86400)) for name, uid in cases.items())
        session.flush()
        session.add(LoginSession(token_hash=token_hash('live-fixture'), user_id=cases['session'], expires_at=now + 60))
        session.add(beta.VerifiedMailbox(user_id=cases['verified'], email='verified@example.invalid', verified_at=now))
        beta.set_membership(session, cases['admitted'], 'active', now)
        beta.set_suspension(session, cases['suspended'], True, now)
        session.add(Method(id=str(uuid4()), user_id=cases['history'], name='Historical method', pseudocode='Retained work', created_at=now))
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 1
    with app.state.db.transaction() as session:
        assert session.get(User, cases['expired']) is None
        assert all(session.get(User, uid) is not None for name, uid in cases.items() if name != 'expired')
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 0


def test_cleanup_passes_retained_history_and_keeps_each_sweep_bounded(signup_app):
    from crucible.db import Method
    app, now = signup_app, signup_app.test_now[0]
    protected = [str(uuid4()) for _ in range(100)]
    unused = [str(uuid4()) for _ in range(101)]
    with app.state.db.transaction(write=True) as session:
        session.add_all(User(id=uid, handle='retained_' + str(index), created_at=now - 10 * 86400)
                        for index, uid in enumerate(protected))
        session.add_all(User(id=uid, handle='unused_' + str(index), created_at=now - 8 * 86400)
                        for index, uid in enumerate(unused))
        session.flush()
        session.add_all(Method(id=str(uuid4()), user_id=uid, name='Retained method',
                               pseudocode='Participant history', created_at=now) for uid in protected)
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 100
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 1
    assert deletion.expire_legacy_registrations(app.state.db, app.state.settings, now) == 0
    with app.state.db.transaction() as session:
        assert set(session.scalars(select(User.id))) == set(protected)
        assert session.scalar(select(func.count()).select_from(Method)) == 100
