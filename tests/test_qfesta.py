"""Disposable website exchanges and source pins for the QFESTA proposal."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from crucible import qfesta, registry, scoring, resource_publications
from crucible.app import create_app, generation_admission
from crucible.config import HOSTED_NOTE_PRESENTATIONS, Settings, approved_beta_releases
from crucible.pq_native import Unavailable
from scripts.build_qfesta_worker import build
from test_api import Actor
from test_standard_challenges import submit

SCALES = (10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 22, 24, 26, 28, 30, 32,
          36, 40, 44, 48, 52, 56, 60, 64, 72, 80, 88, 96, 104, 112, 120, 128)


@pytest.fixture(scope='module')
def worker(tmp_path_factory):
    path = tmp_path_factory.mktemp('qfesta-worker')
    receipt = build(path)
    assert receipt['checked'] == len(SCALES)
    return path


@pytest.fixture
def native(worker, monkeypatch):
    monkeypatch.setattr(qfesta, 'BUILD', worker)


def test_route_and_wire_sizes():
    assert registry.CURRENT['qfesta-kem'] == qfesta.SCHEME_VERSION == 'qfesta-split-v1'
    assert registry.adapter_for('qfesta-kem') is qfesta
    assert registry.adapter_for('qfesta-kem', qfesta.SCHEME_VERSION) is qfesta
    assert tuple(row['instance_size'] for row in qfesta.manifests()) == SCALES
    release = scoring.enrolled_release(qfesta.SCHEME_ID, qfesta.SCHEME_VERSION)
    assert release['profile_sizes'] == SCALES
    for size in range(1, 130):
        assert scoring.eligible_record(qfesta.SCHEME_ID, qfesta.SCHEME_VERSION,
                                       f'qfesta-t{size}', size) == (size in SCALES)
    assert 'qfesta-kem@qfesta-split-v1' in approved_beta_releases()
    for row in qfesta.manifests():
        params = row['parameters']
        setup = params['setup']
        e, b = setup['a'], setup['b1']
        p = int(setup['p'])
        assert e == 3*(2 + row['instance_size'])
        assert int(setup['D1'])*int(setup['D2']) + 3**(3*b) == 1 << e
        assert p == (3*setup['f'] << e) - 1
        assert p > 4*max(1 << e, int(setup['D1'])**2)
        assert 1 << (2*e) > 4*p
        f, s = (p.bit_length()+7)//8, (e+7)//8
        r = 2*f + 3*s
        assert row['encoding']['public_key_bytes'] == 8+r
        assert row['encoding']['private_key_bytes'] == 65+s+6*f+r
        assert row['encoding']['ciphertext_bytes'] == 8+2*r
        assert row['shared_secret_bytes'] == 49
        assert row['correctness']['failure_bound_exponent'] == 128
    for value in (True, 9, 19, 33, 65, 129, 10.0, '10'):
        with pytest.raises(ValueError):
            qfesta.profile_for_size(value)
    for alias in (None, {}, 'qfesta-t010', 'qfesta-t19', 'qfesta-t128 '):
        with pytest.raises(ValueError):
            qfesta.get_manifest(alias)


def test_website_and_resource_route_share_the_exact_profile_set():
    digest = resource_publications.digest
    closure = qfesta.artifact_manifest()
    release = qfesta.SCHEME_VERSION
    data = {'scheme': qfesta.SCHEME_ID, 'scheme_id': qfesta.SCHEME_ID,
            'version': release, 'release': release,
            'definition_sha256': '634c2a8cdb2c6005292b855be07e4dd929b086dfe2773e0fa993202f2084517b',
            'specification_sha256': closure['specification_sha256'],
            'implementation': {'id': 'native-v1', 'sha256': closure['schemes_implementation_sha256']},
            'profiles': []}
    hosted = SimpleNamespace(production=True, access_mode='beta', beta_releases=approved_beta_releases())
    for row in qfesta.manifests():
        data['profiles'].append({
            'configuration': row['parameters']['configuration_id'],
            'profile_id': row['profile_id'],
            'protocol_sha256': digest({k: row[k] for k in resource_publications.PROFILE_FIELDS})})
        assert generation_admission(hosted, row, current_version=release) == {
            'admitted': True, 'reason': None}
        restricted = SimpleNamespace(production=True, access_mode='beta',
                                     beta_releases=('csidh-kem@csidh-action-v1',))
        assert generation_admission(restricted, row, current_version=release) == {
            'admitted': False, 'reason': 'release_not_admitted'}
        assert scoring.manifest_eligible(row)
        assert not scoring.eligible_record('qfesta-kem', release, row['id'], row['instance_size'] + 1)
    assert digest(resource_publications.validate_binding(data)) == qfesta.RESOURCE_BINDING_SHA256
    data['profiles'][0]['configuration'] = '0' * 64
    with pytest.raises(ValueError, match='release binding'):
        resource_publications.validate_binding(data)


def test_all_fresh_exchanges(native):
    for row in qfesta.manifests():
        result = qfesta.generate(row['profile_id'])
        assert len(result.target) == 49
        assert result.diagnostics['shared_secret_matches'] and result.diagnostics['honest_trials'] == 1
        assert result.target.hex() not in json.dumps(result.public)
        assert result.public['parameters'] == row['parameters']
        for name in ('public_key', 'ciphertext'):
            assert len(bytes.fromhex(result.public[name])) == row['encoding'][name+'_bytes']
        assert {'private_key', 'shared_secret', 'target', 'message', 'alpha', 'fallback'}.isdisjoint(result.public)


def test_worker_receipt_and_mismatch_reporting(native, tmp_path, monkeypatch):
    from crucible import pq_native
    frame = pq_native._execute(qfesta.BUILD/'worker', '0100605', timeout=14)
    for raw in (frame[:-1], b'QFK2'+frame[4:], frame[:7]+b'\x02'+frame[8:],
                frame[:16]+b'\xff'*6+frame[22:]):
        monkeypatch.setattr(pq_native, '_execute', lambda *a, **kw: raw)
        with pytest.raises(Unavailable):
            qfesta.generate('qfesta-t10')
    monkeypatch.setattr(pq_native, '_execute', lambda *a, **kw: frame[:7]+b'\0'+frame[8:])
    assert not qfesta.generate('qfesta-t10').diagnostics['shared_secret_matches']
    receipt = json.loads((qfesta.BUILD/'receipt.json').read_bytes())
    monkeypatch.setattr(qfesta, 'BUILD', tmp_path)
    with pytest.raises(Unavailable):
        qfesta.generate('qfesta-t10')
    (tmp_path/'worker').write_bytes(b'fixture')
    receipt['worker_sha256'] = hashlib.sha256(b'fixture').hexdigest()
    receipt['sources']['qfesta_theta.h'] = '0'*64
    (tmp_path/'receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(Unavailable):
        qfesta.generate('qfesta-t10')


def test_local_site_issuance_download_reuse_and_points(native, tmp_path, monkeypatch):
    version = qfesta.SCHEME_VERSION
    monkeypatch.setattr(registry, 'ADAPTERS', {('qfesta-kem', version): qfesta})
    monkeypatch.setattr(registry, 'CURRENT', {'qfesta-kem': version})
    settings = Settings(f"sqlite:///{tmp_path / 'site.db'}", b'm'*32, rate_limits=False,
                        origins=('http://testserver',), note_presentation_bindings_path=str(HOSTED_NOTE_PRESENTATIONS))
    now = [3600600.0]
    app = create_app(settings, initialize=True, clock=lambda: now[0])
    actor = Actor(app)
    targets = []
    generate = qfesta.generate

    def observe(profile_id):
        result = generate(profile_id)
        targets.append(result.target)
        return result

    monkeypatch.setattr(qfesta, 'generate', observe)
    try:
        actor.register('qfesta_tester')
        query = {'scheme_id': 'qfesta-kem', 'version': version}
        full = actor.client.get('/api/schemes', params={**query, 'projection': 'release'})
        assert full.status_code == 200
        scheme = full.json()['scheme']
        assert scheme['generation_admission']['admitted']
        assert scheme['scoring_eligible'] and scheme['scoring_policy_id'] == scoring.POLICY_ID
        assert [s['profile_id'] for s in scheme['default_progression']['stages']] == [
            f'qfesta-t{n}' for n in SCALES]
        for part in ('spec', 'assumptions', 'source', 'artifacts', 'note-justifications'):
            res = actor.client.get('/api/protocol/'+part, params=query)
            assert res.status_code == 200, (part, res.text[:320])
        packet = res.json()
        assert packet['note']['id'] == 'curated:research-qfesta-i' and packet['note']['revision'] == 8
        assert list(packet['graph_models']) == ['qfesta-classical-mitm-bit-ram-v1']
        assert len(packet['attack_comparison']['estimates']) == 32
        for role in ('security', 'correctness'):
            argument = packet['scheme_arguments'][role]
            assert argument['origin'] == 'canonical'
            assert all(item['stages'] == list(range(1, 33)) for item in argument['dependencies'])
        sources = qfesta.artifact_manifest()['files']
        assert 'scripts/qfesta/qfesta_adapter.c' in sources
        assert 'scripts/qfesta/worker.c' in sources
        for path, sha in sources.items():
            res = actor.client.get('/api/protocol/artifact-source', params={**query, 'path': path})
            assert res.status_code == 200
            assert hashlib.sha256(res.content).hexdigest() == sha == res.headers['X-Content-SHA256']
        method = actor.method('Local exchange verification')
        for index, size in enumerate(SCALES, 1):
            now[0] += 5
            response = actor.post('/api/challenges', {'scheme_id': 'qfesta-kem', 'instance_size': size})
            assert response.status_code == 200, response.text[:400]
            challenge = response.json()['challenge']
            package = actor.client.get(challenge['download_url']).json()
            assert targets[-1].hex() not in json.dumps(package)
            assert package['scheme_manifest'] == qfesta.get_manifest(f'qfesta-t{size}')
            assert package['challenge']['public']['parameters']['scale'] == size
            same = actor.post('/api/challenges', {'scheme_id': 'qfesta-kem', 'profile_id': f'qfesta-t{size}'})
            assert same.json()['challenge']['id'] == challenge['id']
            assert len(targets) == index
            answer = submit(actor, challenge, targets[-1], method)
            assert answer.json()['submission']['status'] == 'correct'
            assert actor.client.get('/api/people/qfesta_tester').json()['person']['points'] == index * 100
        for size in (9, 19, 129):
            assert actor.post('/api/challenges', {'scheme_id': 'qfesta-kem', 'instance_size': size}).status_code == 404
    finally:
        actor.client.close()
        app.state.db.engine.dispose()
