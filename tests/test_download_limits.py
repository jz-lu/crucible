"""Large-read overload must not retain buffers or grant access to private code."""
import asyncio
import io
import zipfile
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from crucible import beta_access, dh_v7, machine_auth, reference_resources, registry
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import RateBucket, User
from crucible.download_limits import LargeReadAdmission, is_large_read
from crucible.security import token_hash
from test_notebook import Actor

SOURCE = '/api/methods/00000000-0000-0000-0000-000000000000/source'
ARCHIVE = '/api/resource-publications/' + 'a' * 64 + '/download'


def scope(path=SOURCE, method='GET'):
    return {'type': 'http', 'path': path, 'method': method, 'scheme': 'http',
            'headers': [], 'query_string': b'', 'client': ('127.0.0.1', 1),
            'server': ('testserver', 80)}


@pytest.fixture
def system(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, 'ADAPTERS', {(dh_v7.SCHEME_ID, dh_v7.SCHEME_VERSION): dh_v7})
    monkeypatch.setattr(registry, 'CURRENT', {dh_v7.SCHEME_ID: dh_v7.SCHEME_VERSION})
    now = [3600000.0]
    settings = Settings(f'sqlite:///{tmp_path / "downloads.db"}', b'd' * 32,
                        origins=('http://testserver',), access_mode='beta', rate_limits=True)
    app = create_app(settings, clock=lambda: now[0], initialize=True)
    ids = [str(uuid4()) for _ in range(4)]
    with app.state.db.transaction(write=True) as session:
        for i, identifier in enumerate(ids):
            session.add(User(id=identifier, handle='download_fixture_' + str(i),
                             password_hash=None, created_at=now[0]))
        session.flush()
        for identifier in ids:
            beta_access.set_membership(session, identifier, 'active', now[0])
    actors = [Actor(app, identifier) for identifier in ids]
    try:
        yield app, actors, now
    finally:
        for actor in actors:
            actor.client.close()
        app.state.db.engine.dispose()


def test_only_retained_body_reads_use_the_large_read_admission():
    for path in (SOURCE, SOURCE + '/download', ARCHIVE):
        assert is_large_read(scope(path)) and is_large_read(scope(path, 'HEAD'))
        assert not is_large_read(scope(path, 'POST'))
    for path in ('/api/session', '/api/notebook/notes', '/api/schemes',
                 '/api/schemes/rsa-kem/resources', '/api/me/source-usage', SOURCE + '/extra',
                 '/api/resource-publications/desired-state'):
        assert not is_large_read(scope(path))


def test_slots_cover_slow_response_send_and_release_on_cancellation_and_failure():
    async def run():
        admission = LargeReadAdmission(lambda *a, **kw: None)
        started = {key: asyncio.Event() for key in ('one', 'two')}
        release = asyncio.Event()
        async def receive():
            return {'type': 'http.disconnect'}
        async def send(message):
            pass
        async def transfer(current, receive, send):
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': b'body'})
        def slow_send(key):
            async def hold(message):
                if message['type'] == 'http.response.body':
                    started[key].set()
                    await release.wait()
            return hold
        async def rejected(account):
            sent = []
            async def capture(message):
                sent.append(message)
            await admission(transfer, scope(), receive, capture, account)
            assert sent[0]['status'] == 503 and b'retry-after' in dict(sent[0]['headers'])
        one = asyncio.create_task(admission(transfer, scope(), receive, slow_send('one'), 'one'))
        await asyncio.wait_for(started['one'].wait(), 2)
        await rejected('one')  # Same person, different credential would share this slot.
        two = asyncio.create_task(admission(transfer, scope(ARCHIVE), receive, slow_send('two'), 'two'))
        await asyncio.wait_for(started['two'].wait(), 2)
        await rejected('three')
        one.cancel()
        with pytest.raises(asyncio.CancelledError):
            await one
        # Cancellation immediately frees capacity even while another transfer lives.
        await admission(transfer, scope(), receive, send, 'three')
        release.set()
        await two
        async def broken(*args):
            raise RuntimeError('synthetic downstream failure')
        with pytest.raises(RuntimeError):
            await admission(broken, scope(), receive, send, 'one')
        await admission(transfer, scope(), receive, send, 'one')
    asyncio.run(run())


def test_rate_rejection_releases_slot_and_preserves_retry_headers():
    async def run():
        attempts = [0]
        def throttle(*args, **kwargs):
            attempts[0] += 1
            if attempts[0] == 1:
                raise HTTPException(429, 'Try later.', headers={'Retry-After': '17'})
        admission = LargeReadAdmission(throttle)
        sent = []
        async def receive(): return {'type': 'http.disconnect'}
        async def send(message): sent.append(message)
        async def app(*args): pass
        await admission(app, scope(), receive, send, 'member')
        assert sent[0]['status'] == 429
        assert dict(sent[0]['headers'])[b'retry-after'] == b'17'
        await admission(app, scope(), receive, send, 'member')
        assert attempts[0] == 3
    asyncio.run(run())


def token_for(app, identifier):
    raw = 'cru_' + 'a' * 43
    with app.state.db.transaction(write=True) as session:
        session.add(machine_auth.MachineToken(id=str(uuid4()), user_id=identifier,
            token_hash=token_hash(raw), label='Synthetic download credential',
            scopes=list(machine_auth.DEFAULT_SCOPES), created_at=app.state.clock(),
            expires_at=app.state.clock() + 3600))
    return {'Authorization': 'Bearer ' + raw}


def test_browser_and_agent_share_budget_and_revocation_still_precedes_download(system):
    app, actors, now = system
    owner, other, *_ = actors
    headers = token_for(app, owner.identifier)
    for i in range(20):
        response = owner.client.get(SOURCE + ('/download' if i % 2 else ''),
                                    headers=headers if i % 2 else {})
        assert response.status_code == 404, response.text
    denied = owner.client.get(ARCHIVE)
    assert denied.status_code == 429 and denied.headers['retry-after'] == '60'
    assert other.client.get(SOURCE).status_code == 404
    assert owner.client.get('/api/notebook/notes').status_code == 200
    now[0] += 60
    assert owner.client.get(SOURCE, headers=headers).status_code == 404
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session, owner.identifier, 'revoked', now[0])
    assert owner.client.get(SOURCE).status_code in (401, 403)
    assert owner.client.get(SOURCE, headers=headers).status_code == 401


def test_global_rate_survives_application_restart_and_anonymous_access_creates_no_buckets(system):
    app, actors, now = system
    with TestClient(app) as anonymous:
        assert anonymous.get(SOURCE).status_code == 401
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(RateBucket)) == 0
    for actor in actors[:3]:
        for _ in range(20):
            assert actor.client.get(SOURCE).status_code == 404
    second = create_app(app.state.settings, clock=lambda: now[0])
    reader = Actor(second, actors[3].identifier)
    try:
        assert reader.client.get(ARCHIVE).status_code == 429
        assert reader.client.get('/api/notebook/notes').status_code == 200
        now[0] += 60
        assert reader.client.get(SOURCE).status_code == 404
    finally:
        reader.client.close()
        second.state.db.engine.dispose()


def test_body_identity_and_private_visibility_are_unchanged(system, tmp_path, monkeypatch):
    app, actors, _ = system
    owner, other, *_ = actors
    method = owner.post('/api/methods', {'name': 'Inert source', 'pseudocode': 'Do nothing.'}).json()['method']
    url = '/api/methods/' + method['id'] + '/source'
    payload = {'format': 'crucible-source-v1', 'files': [{'path': 'solve.py', 'content': '# Stored, never run\n'}]}
    receipt = owner.post(url, payload)
    assert receipt.status_code == 200, receipt.text
    descriptor = receipt.json()['source']
    assert owner.client.get(url).json() == payload
    assert other.client.get(url).status_code == 404
    response = owner.client.get(url + '/download')
    assert response.headers['x-source-sha256'] == descriptor['sha256']
    assert response.headers['cache-control'] == 'no-store'
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read('solve.py').decode() == payload['files'][0]['content']
    # Exercise the report FileResponse through the same admission without
    # importing a native report or modifying any production evidence.
    path = tmp_path / 'synthetic.zip'
    path.write_bytes(response.content)
    monkeypatch.setattr(reference_resources, 'archive', lambda identifier: path)
    assert owner.client.get(ARCHIVE).content == response.content


def test_saturated_downloads_do_not_admit_other_bodies_or_block_normal_browsing(system):
    app, actors, _ = system
    owner, other, reader, *_ = actors
    slots = app.state.large_reads.limiter
    with slots.slot('account:' + owner.identifier):
        assert owner.client.get(SOURCE).status_code == 503
        assert other.client.get(SOURCE).status_code == 404
        with slots.slot('account:' + other.identifier):
            for path in (SOURCE, SOURCE + '/download', ARCHIVE):
                assert reader.client.get(path).status_code == 503
            assert reader.client.get('/api/notebook/notes').status_code == 200
            assert reader.client.get('/health').status_code == 200
    assert reader.client.get(SOURCE).status_code == 404
