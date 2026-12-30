"""Local CSIDH release, profile routing and honest challenge lifecycle."""
from copy import deepcopy
import hashlib
import json
import math
from types import SimpleNamespace

import pytest

from crucible import csidh, generation_policy, registry, scoring
from crucible.app import create_app, generation_admission
from crucible.config import HOSTED_NOTE_PRESENTATIONS, Settings, approved_beta_releases
from crucible.pq_native import Unavailable
from scripts.build_csidh_worker import build
from test_api import Actor
from test_standard_challenges import submit


@pytest.fixture(scope='module')
def worker(tmp_path_factory):
    path = tmp_path_factory.mktemp('csidh-worker')
    build(path)
    return path


@pytest.fixture
def native(worker, monkeypatch):
    monkeypatch.setattr(csidh, 'BUILD', worker)


def test_release_domain_and_exact_frozen_enrollment():
    assert registry.adapter_for('csidh-kem') is csidh
    profiles = csidh.manifests()
    assert len(profiles) == 64
    policy = SimpleNamespace(production=True, access_mode='beta', beta_releases=approved_beta_releases())
    for n, m in enumerate(profiles, 11):
        assert m['id'] == csidh.profile_for_size(n) == f'csidh-n{n}'
        assert m['instance_size'] == n and scoring.manifest_eligible(m)
        assert not scoring.eligible_record('csidh-kem', csidh.SCHEME_VERSION, m['id'], n+1)
        assert not m['record_inheritance']
        assert generation_admission(policy, m, current_version=csidh.SCHEME_VERSION) == {
            'admitted': True, 'reason': None}
        restricted = SimpleNamespace(production=True, access_mode='beta',
                                     beta_releases=('qfesta-kem@qfesta-split-v1',))
        assert generation_admission(restricted, m, current_version=csidh.SCHEME_VERSION) == {
            'admitted': False, 'reason': 'release_not_admitted'}
        p = int(m['parameters']['p'], 16)
        primes = m['parameters']['primes']
        assert len(primes) == n and sorted(set(primes)) == primes
        assert p == 4*math.prod(primes)-1
        width = (p.bit_length()+7)//8
        assert m['encoding']['public_key_bytes'] == m['encoding']['ciphertext_bytes'] == width
        assert m['encoding']['private_key_bytes'] == n+width
        assert m['encoding']['shared_secret_bytes'] == 32
        expected = {'format': 'crucible-configuration-v1', 'scheme': 'csidh-kem', 'release': 'csidh-action-v1',
                    'specification': csidh.artifact_manifest()['specification_sha256'],
                    'parameters': {'n': n}}
        assert m['parameters']['configuration_id'] == hashlib.sha256(json.dumps(
            expected, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    for n in (10, 75, 11.0, '12', None, True):
        with pytest.raises(ValueError):
            csidh.profile_for_size(n)
    for alias in ('csidh-n011', 'csidh-n10', 'csidh-n75', 'csidh-n11 ', 11, None, []):
        with pytest.raises(ValueError):
            csidh.get_manifest(alias)


def test_isolated_worker_covers_every_level(native):
    for m in csidh.manifests():
        result = csidh.generate(m['profile_id'])
        assert result.diagnostics['shared_secret_matches'] is True
        assert len(result.target) == 32
        assert result.target.hex() not in json.dumps(result.public)
        assert result.public['parameters'] == m['parameters']
        assert len(bytes.fromhex(result.public['public_key'])) == m['encoding']['public_key_bytes']
        assert len(bytes.fromhex(result.public['ciphertext'])) == m['encoding']['ciphertext_bytes']
        assert {'private_key', 'shared_secret', 'target', 'secret_vector'}.isdisjoint(result.public)


def test_worker_and_response_checks(native, tmp_path, monkeypatch):
    from crucible import pq_native
    m = csidh.get_manifest('csidh-n11')
    frame = pq_native._execute(csidh.BUILD / 'worker', '1106')
    p = int(m['parameters']['p'], 16)
    assert len(frame) == 51
    for raw in (b'', frame[:-1], frame+b'x', b'CSK2'+frame[4:], frame[:4]+b'\x0c'+frame[5:],
                frame[:6]+b'\x02'+frame[7:], frame[:7]+p.to_bytes(6, 'little')+frame[13:],
                frame[:13]+(p-2).to_bytes(6, 'little')+frame[19:]):
        monkeypatch.setattr(pq_native, '_execute', lambda *a, **kw: raw)
        with pytest.raises(Unavailable) as e:
            csidh.generate('csidh-n11')
        assert generation_policy.failure_outcome(csidh, e.value) == 'implementation_fault'
    monkeypatch.setattr(pq_native, '_execute', lambda *a, **kw: frame[:6]+b'\x00'+frame[7:])
    assert csidh.generate('csidh-n11').diagnostics['shared_secret_matches'] is False
    receipt = json.loads((csidh.BUILD / 'receipt.json').read_text())
    monkeypatch.setattr(csidh, 'BUILD', tmp_path)
    with pytest.raises(Unavailable):
        csidh.generate('csidh-n11')
    (tmp_path / 'worker').write_bytes(b'wrong executable')
    (tmp_path / 'receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(Unavailable):
        csidh.generate('csidh-n11')
    stale = deepcopy(receipt)
    stale['sources']['csidh_adapter.c'] = '0'*64
    stale['worker_sha256'] = hashlib.sha256(b'wrong executable').hexdigest()
    (tmp_path / 'receipt.json').write_text(json.dumps(stale))
    with pytest.raises(Unavailable):
        csidh.generate('csidh-n11')


def test_local_site_issuance_download_reuse_and_points(native, tmp_path, monkeypatch):
    version = csidh.SCHEME_VERSION
    monkeypatch.setattr(registry, 'ADAPTERS', {('csidh-kem', version): csidh})
    monkeypatch.setattr(registry, 'CURRENT', {'csidh-kem': version})
    settings = Settings(f"sqlite:///{tmp_path / 'site.db'}", b'm'*32, rate_limits=False,
                        origins=('http://testserver',), note_presentation_bindings_path=str(HOSTED_NOTE_PRESENTATIONS))
    now = [3600600.0]
    app = create_app(settings, initialize=True, clock=lambda: now[0])
    actor = Actor(app)
    targets = []
    generate = csidh.generate

    def observe(profile_id):
        result = generate(profile_id)
        targets.append(result.target)
        return result

    monkeypatch.setattr(csidh, 'generate', observe)
    try:
        actor.register('csidh_tester')
        query = {'scheme_id': 'csidh-kem', 'version': version}
        full = actor.client.get('/api/schemes', params={**query, 'projection': 'release'})
        assert full.status_code == 200
        scheme = full.json()['scheme']
        assert scheme['generation_admission']['admitted']
        assert [s['profile_id'] for s in scheme['default_progression']['stages']] == [
            f'csidh-n{n}' for n in range(11, 75)]
        for part in ('spec', 'assumptions', 'source', 'artifacts', 'note-justifications'):
            res = actor.client.get('/api/protocol/'+part, params=query)
            assert res.status_code == 200, (part, res.text[:320])
        packet = res.json()
        assert packet['note']['id'] == 'curated:research-csidh-kem' and packet['note']['revision'] == 6
        assert list(packet['graph_models']) == ['csidh-classical-envelope-bit-ram-v1']
        assert len(packet['attack_comparison']['estimates']) == 64
        for role in ('security', 'correctness'):
            argument = packet['scheme_arguments'][role]
            assert argument['origin'] == 'canonical'
            assert all(item['stages'] == list(range(1, 65)) for item in argument['dependencies'])
        sources = csidh.artifact_manifest()['files']
        assert 'scripts/csidh/csidh_adapter.c' in sources
        assert 'scripts/csidh/worker.c' in sources
        for path, sha in sources.items():
            res = actor.client.get('/api/protocol/artifact-source', params={**query, 'path': path})
            assert res.status_code == 200
            assert hashlib.sha256(res.content).hexdigest() == sha == res.headers['X-Content-SHA256']
        method = actor.method('Local exchange verification')
        for index, size in enumerate((11, 12, 74), 1):
            # Distinct timestamps put sequential frontier advances in their
            # real order. Equal timestamps use the submission UUID as tie-breaker.
            now[0] += 5
            response = actor.post('/api/challenges', {'scheme_id': 'csidh-kem', 'instance_size': size})
            assert response.status_code == 200, response.text[:400]
            challenge = response.json()['challenge']
            package = actor.client.get(challenge['download_url']).json()
            assert targets[-1].hex() not in json.dumps(package)
            assert package['scheme_manifest'] == csidh.get_manifest(f'csidh-n{size}')
            assert package['challenge']['public']['parameters']['n'] == size
            same = actor.post('/api/challenges', {'scheme_id': 'csidh-kem', 'profile_id': f'csidh-n{size}'})
            assert same.json()['challenge']['id'] == challenge['id']
            assert len(targets) == index
            answer = submit(actor, challenge, targets[-1], method)
            assert answer.json()['submission']['status'] == 'correct'
            assert actor.client.get('/api/people/csidh_tester').json()['person']['points'] == index*100
        for size in (10, 75):
            assert actor.post('/api/challenges', {'scheme_id': 'csidh-kem', 'instance_size': size}).status_code == 404
    finally:
        actor.client.close()
        app.state.db.engine.dispose()


def test_resource_publication_matches_every_reviewed_identity():
    from crucible import resource_publications as rp
    profiles = [{
        'profile_id': row['id'],
        'configuration': row['parameters']['configuration_id'],
        'protocol_sha256': rp.digest({k: row[k] for k in rp.PROFILE_FIELDS}),
    } for row in csidh.manifests()]
    binding = {
        'scheme_id': csidh.SCHEME_ID, 'scheme': csidh.SCHEME_ID,
        'release': csidh.SCHEME_VERSION, 'version': csidh.SCHEME_VERSION,
        'definition_sha256': 'f3868eed2039b90b36d4f66be24b70079ed174cc2b32f64461ad3e9a5fe2376e',
        'specification_sha256': csidh.artifact_manifest()['specification_sha256'],
        'implementation': {'id': 'native-v1',
                           'sha256': csidh.artifact_manifest()['schemes_implementation_sha256']},
        'profiles': profiles,
    }
    assert rp.validate_binding(binding) == binding
    for change in (lambda b: b['profiles'].reverse(),
                   lambda b: b['profiles'][9].update(configuration='3'*64),
                   lambda b: b['implementation'].update(id='native-test'),
                   lambda b: b['implementation'].update(sha256='0'*64),
                   lambda b: b.update(definition_sha256='0'*64)):
        wrong = deepcopy(binding)
        change(wrong)
        with pytest.raises(ValueError, match='reviewed release binding'):
            rp.validate_binding(wrong)


def test_candidate_inputs_have_fixed_paths_and_dependency_hashes(tmp_path, monkeypatch):
    from scripts import build_csidh_worker as w
    monkeypatch.setattr(w.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(w.platform, 'machine', lambda: 'x86_64')
    receipt = tmp_path / 'artifact.json'
    includes = [tmp_path / 'build/include', tmp_path / 'source/openssl-3.6.3/include']
    for p in includes:
        p.mkdir(parents=True)
    static = tmp_path / 'build/libcrypto.a'
    static.write_bytes(b'inert dependency fixture')
    record = dict(format='crucible-dependency-build-v1', builder_sha256=w.BUILDER,
                  source_archive_sha256=w.ARCHIVE, source_version=w.OPENSSL,
                  library=str(static), library_sha256=w.digest(static), includes=list(map(str, includes)))
    receipt.write_text(json.dumps(record))
    version, flags, dependency = w._openssl(receipt)
    assert version == w.OPENSSL and dependency['machine'] == 'x86_64'
    assert str(static) in flags and '-lcrypto' not in flags
    for key, value in [('builder_sha256', '1'*64), ('source_version', '3.5.2'),
                       ('library_sha256', '4'*64), ('includes', list(reversed(record['includes']))),
                       ('library', str(tmp_path/'elsewhere.a')), ('source_archive_sha256', '0'*64)]:
        receipt.write_text(json.dumps({**record, key: value}))
        with pytest.raises(RuntimeError, match='pinned Linux'):
            w._openssl(receipt)
    receipt.write_text(json.dumps(record))
    static.write_bytes(b'changed')
    with pytest.raises(RuntimeError, match='pinned Linux'):
        w._openssl(receipt)
