"""A reversible pause preserves old results. Explicit retirement hides them."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from crucible import beta_access, challenge_safety, registry
from crucible.app import create_app, generation_admission
from crucible.config import Settings
from crucible.db import Challenge, Submission, User
from crucible.machine_auth import MachineToken
from crucible.security import token_hash
from scripts.solve_teaching_frontier import recover
from test_note_presentations import Actor, ORIGIN

RETIRED = {'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'ml-kem', 'sntrup'}
PAUSED = {'frodokem', 'hqc', 'classic-mceliece'}
LOCKED = RETIRED | PAUSED
PORTABLE = {'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'ml-kem', 'frodokem'}


@pytest.mark.parametrize('production', [False, True])
def test_eight_families_locked_but_only_five_retired_including_archived_releases(production):
    assert challenge_safety.retired_schemes() == RETIRED
    assert challenge_safety.PAUSED_SCHEMES == PAUSED
    assert challenge_safety.LOCKED_SCHEMES == LOCKED
    for family in LOCKED:
        for version in ('current', 'archived'):
            settings = SimpleNamespace(production=production, access_mode='beta', beta_releases=(family+'@'+version,))
            manifest = {'scheme_id': family, 'version': version, 'educational': True}
            before = deepcopy(manifest)
            assert generation_admission(settings, manifest, current_version='current') == {
                'admitted': False, 'reason': 'deployed_scheme',
                **({'history_retained': True} if family in PAUSED else {})}
            assert manifest == before
    for family in ('mr39', 'csidh-kem'):
        assert not challenge_safety.locked(family)
        settings = SimpleNamespace(production=production, access_mode='beta', beta_releases=(family+'@current',))
        assert generation_admission(settings, {'scheme_id': family, 'version': 'current', 'educational': True},
                                    current_version='current') == {'admitted': True, 'reason': None}


@pytest.fixture
def safety_app(tmp_path, monkeypatch):
    # Actual portable adapters; never override the real participation policy.
    # NTRU's identical family-wide predicate is checked above without claiming
    # that this fixture qualifies its native build.
    current = {key: value for key, value in registry.CURRENT.items() if key in PORTABLE}
    monkeypatch.setattr(registry, 'CURRENT', current)
    monkeypatch.setattr(registry, 'ADAPTERS', {key: value for key, value in registry.ADAPTERS.items()
                       if key[0] in {'rsa-kem', 'teaching-dh-kem'} or current.get(key[0]) == key[1]})
    now = [3600600.0]
    settings = Settings(f"sqlite:///{tmp_path / 'safety.db'}", b'p'*32, production=True,
                        access_mode='beta', origins=(ORIGIN,), rate_limits=False,
                        beta_releases=tuple(f'{key}@{value}' for key, value in current.items()))
    app = create_app(settings, clock=lambda: now[0], initialize=True)
    identifier, raw = str(uuid4()), 'cru_' + 's'*43
    with app.state.db.transaction(write=True) as session:
        session.add(User(id=identifier, handle='policy-fixture', password_hash='unused', created_at=now[0]))
        session.flush()
        beta_access.set_membership(session, identifier, 'active', now[0])
        session.add(MachineToken(id=str(uuid4()), user_id=identifier, token_hash=token_hash(raw),
                    label='Synthetic policy test', scopes=['challenges:read', 'challenges:write', 'submissions:write'],
                    created_at=now[0], expires_at=now[0]+3600))
    actor = Actor(app, identifier)
    agent = TestClient(app, base_url=ORIGIN, headers={'Authorization': 'Bearer '+raw})
    try:
        yield app, actor, agent, now
    finally:
        actor.client.close()
        agent.close()
        app.state.db.engine.dispose()


def selection(family):
    manifest = registry.presentation_manifests(registry.adapter_for(family))[0]
    return {'scheme_id': family, 'scheme_version': manifest['version'], 'profile_id': manifest['id']}


def test_catalogue_retains_locked_definitions_and_both_clients_cannot_issue(safety_app, monkeypatch):
    app, actor, agent, _ = safety_app
    for projection in ({}, {'projection': 'navigation'}):
        response = actor.client.get('/api/schemes', params=projection)
        assert response.status_code == 200, response.text
        entries = {entry['id']: entry for entry in response.json()['schemes']}
        assert entries.keys() == PORTABLE
        for family, row in entries.items():
            assert row['profiles']
            assert row['generation_admission']['admitted'] is False
    for family in LOCKED & PORTABLE:
        adapter = registry.adapter_for(family)
        monkeypatch.setattr(adapter, 'generate', lambda *_: pytest.fail('Locked generator ran'))
        selected = selection(family)
        observation = actor.client.get('/api/challenges', params=selected)
        assert observation.status_code == 200, observation.text
        assert observation.json()['generation_admission'] == challenge_safety.admission(family)
        for response in (actor.post('/api/challenges', selected), agent.post('/api/challenges', json=selected)):
            assert response.status_code == 403
            assert response.json()['detail'] == challenge_safety.message(family)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Challenge)) == 0
    assert app.state.generation_limiter.snapshot()['inflight'] == 0


def historical_attempt(actor, monkeypatch, *, record=False, source=None):
    # Simulate an instance issued before this policy; restore policy immediately.
    with monkeypatch.context() as before_policy:
        before_policy.setattr(challenge_safety, 'LOCKED_SCHEMES', frozenset())
        response = actor.post('/api/challenges', selection('teaching-dh-kem'))
        assert response.status_code == 200, response.text
        challenge = response.json()['challenge']
        method = actor.post('/api/methods', {'name': 'Synthetic history', 'pseudocode': 'Recover the scalar and apply the exact KDF.'})
        assert method.status_code == 200, method.text
        if source is not None:
            uploaded = actor.post('/api/methods/'+method.json()['method']['id']+'/source', source)
            assert uploaded.status_code == 200, uploaded.text
        answer = {'candidate': recover(challenge['public']), 'method_id': method.json()['method']['id'],
                  'idempotency_key': str(uuid4()), 'compute': {'hardware': 'Synthetic test CPU', 'workers': 1,
                  'wall_seconds': 0.1, 'precomputation': 'None', 'peak_memory': 'Not measured', 'notes': 'Fixture'}}
        receipt = actor.post(f'/api/challenges/{challenge["id"]}/submit', answer) if record else None
        if receipt is not None:
            assert receipt.status_code == 200, receipt.text
    return challenge, answer, receipt


def test_retired_attempts_are_hidden_before_cleanup_and_cannot_accept_answers(safety_app, monkeypatch):
    app, actor, agent, _ = safety_app
    old, answer, _ = historical_attempt(actor, monkeypatch)
    assert actor.client.get(old['download_url']).status_code == 404
    observation = actor.client.get('/api/challenges', params=selection('teaching-dh-kem')).json()
    assert observation['challenge'] is None and observation['round_started'] is False
    for response in (actor.post(f'/api/challenges/{old["id"]}/submit', answer),
                     agent.post(f'/api/challenges/{old["id"]}/submit', json=answer)):
        assert response.status_code == 404
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Submission)) == 0


def test_retired_receipts_leave_activity_points_and_reproduction(safety_app, monkeypatch):
    _, actor, _, _ = safety_app
    old, answer, original = historical_attempt(actor, monkeypatch, record=True)
    identifier = original.json()['submission']['id']
    assert actor.post(f'/api/challenges/{old["id"]}/submit', answer).status_code == 404
    assert actor.client.get('/api/submissions/'+identifier).status_code == 404
    assert actor.client.get('/api/submissions/'+identifier+'/reproduction').status_code == 404
    assert actor.client.get('/api/me/submissions').json()['submissions'] == []
    assert actor.client.get('/api/me/points').json()['account_points']['points'] == 0
    selected = selection('teaching-dh-kem')
    assert actor.client.get('/api/leaderboard', params=selected).status_code == 403
    rows = actor.client.get('/api/schemes').json()['schemes']
    row = next(row for row in rows if row['id'] == 'teaching-dh-kem')
    assert row['participant_count'] is None and row['largest_recovered_profile_id'] is None
    assert row['recovered_profile_ids'] == [] and row['recovery_summary'] == {}
    index = actor.client.get('/api/schemes?projection=map').json()['schemes']
    assert next(row for row in index if row['id'] == 'teaching-dh-kem')['generation_admission']['reason'] == 'deployed_scheme'


def test_pause_blocks_work_but_keeps_preexisting_frodo_solve_and_credit(safety_app, monkeypatch):
    app, actor, _, now = safety_app
    selected = selection('frodokem')
    with monkeypatch.context() as previous:
        previous.setattr(challenge_safety, 'LOCKED_SCHEMES', frozenset(RETIRED))
        response = actor.post('/api/challenges', selected)
        assert response.status_code == 200, response.text
        instance = response.json()['challenge']
        assert instance['profile_id'] == 'frodo-lwe-v3-tier-1'
        package = actor.client.get(instance['download_url']).json()
        assert package['challenge']['public']['parameters']['n'] == 8
        assert package['scheme_manifest'] == registry.manifest_for(
            selected['profile_id'], 'frodokem', selected['scheme_version'])
        method = actor.post('/api/methods', {'name': 'Fixture history', 'pseudocode': 'Recorded before pause.'})
        identifier = str(uuid4())
        with app.state.db.transaction(write=True) as session:
            old = session.get(Challenge, instance['id'])
            session.add(Submission(id=identifier, challenge_id=old.id, user_id=old.user_id,
                method_id=method.json()['method']['id'], profile_id=old.profile_id, scheme_version=old.scheme_version,
                round_id=old.round_id, idempotency_key=str(uuid4()), payload_mac='0' * 64, correct=True,
                received_at=old.issued_at + 1, elapsed_seconds=1, compute={}))
        now[0] += 2
        earned = actor.client.get('/api/me/points').json()['account_points']['points']
        assert earned > 0
    assert actor.client.get('/api/me/points').json()['account_points']['points'] == earned
    assert actor.client.get('/api/me/submissions').json()['submissions'][0]['id'] == identifier
    assert actor.client.get('/api/submissions/' + identifier).status_code == 200
    assert actor.client.get('/api/leaderboard', params=selected).status_code == 200
    assert actor.client.get(instance['download_url']).status_code == 404
    assert actor.client.get('/api/challenges', params=selected).json()['challenge'] is None
    assert actor.post('/api/challenges', selected).status_code == 403
    data = actor.client.get('/api/schemes').json()
    entry = next(item for item in data['schemes'] if item['id'] == 'frodokem')
    assert entry['recovered_profile_ids'] == [selected['profile_id']]
    assert entry['generation_admission']['history_retained'] is True
    assert all(item['id'] != 'frodokem' for item in data['recovery_scoring']['enrolled_releases'])
    from scripts.retire_locked_challenges import FAMILIES
    assert not FAMILIES & PAUSED
