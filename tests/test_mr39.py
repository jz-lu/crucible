"""Exercise the revision 4 byte contract and the local challenge service."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from crucible import generation_policy, mr39, mr39_core as kem, registry, scoring
from crucible.app import create_app, generation_admission
from crucible.config import Settings, approved_beta_releases
from test_api import Actor
from test_standard_challenges import submit


def tape(label):
    counter = 0

    def randbits(bits):
        nonlocal counter
        block = hashlib.shake_256(b'CRUCIBLE-MR-TEST-v1\0' + label.encode() + counter.to_bytes(8, 'little'))
        counter += 1
        return int.from_bytes(block.digest((bits+7)//8), 'little') % (1 << bits)
    return randbits


def test_reviewed_transcript_and_dimensions():
    digest = hashlib.sha256()
    for cfg in map(kem.Configuration, kem.DIMENSIONS):
        manifest = mr39.get_manifest(mr39.profile_for_size(cfg.m))
        for i in range(2):
            draw = tape(f'MR39-ladder-v1/{cfg.m}/{i}')
            pk, sk = kem.keygen(cfg.m, draw)
            for _ in range(2):
                ct, key = kem.encapsulate(pk, draw)
                assert kem.decapsulate(sk, ct) == key
                for record in (pk, sk, ct, key):
                    digest.update(record)
                fields = ('public_key_bytes', 'private_key_bytes', 'ciphertext_bytes', 'shared_secret_bytes')
                assert [len(x) for x in (pk, sk, ct, key)] == [manifest['encoding'][f] for f in fields]
        assert not scoring.manifest_eligible(manifest)
    assert digest.hexdigest() == '5cf5170fbdf6b5d83593265d2722cd4670639566f3144a867e5512a3582b72e8'


@pytest.mark.parametrize('m', kem.DIMENSIONS)
def test_invalid_records_and_bounded_sampler_do_not_produce_keys(m):
    cfg = kem.Configuration(m)
    draw = tape(f'codec/{m}')
    pk, sk = kem.keygen(m, draw)
    ct, _ = kem.encapsulate(pk, draw)

    def no_random(_):
        pytest.fail('malformed public key reached sampler')

    for record, bits, call in (
        (pk, 39*cfg.h, lambda v: kem.encapsulate(v, no_random)),
        (sk, 39*cfg.k, lambda v: kem.decapsulate(v, ct)),
        (ct, 39*(cfg.k+39), lambda v: kem.decapsulate(sk, v)),
    ):
        invalid = [record[:-1], record+b'\0', b'FAIL'+record[4:]]
        for wire_id in (1081, 1, 0, 2 if m != 81 else 1009):
            invalid.append(record[:4]+wire_id.to_bytes(4, 'little')+record[8:])
        if bits % 8:
            invalid.append(record[:-1]+bytes([record[-1] | (1 << (bits%8))]))
        for value in invalid:
            with pytest.raises(ValueError):
                call(value)
    draws = []
    def zero(bits):
        draws.append(bits)
        return 0
    with pytest.raises(kem.SamplingAbort) as abort:
        kem.keygen(m, zero)
    assert draws == [256] + [m]*cfg.attempts
    assert generation_policy.failure_outcome(mr39, abort.value) == 'generation_abort'
    draws.clear()
    with pytest.raises(kem.SamplingAbort):
        kem.encapsulate(pk, zero)
    assert draws == [m]*cfg.attempts


def test_local_issuance_download_submission_and_reuse(tmp_path, monkeypatch):
    # Exercise the real registered release without requiring unrelated native binaries.
    adapter = registry.adapter_for('mr39')
    assert adapter is mr39
    monkeypatch.setattr(registry, 'ADAPTERS', {('mr39', mr39.SCHEME_VERSION): adapter})
    monkeypatch.setattr(registry, 'CURRENT', {'mr39': mr39.SCHEME_VERSION})
    settings = Settings(f"sqlite:///{tmp_path / 'mr39.db'}", b'm'*32, rate_limits=False, origins=('http://testserver',))
    app = create_app(settings, initialize=True, clock=lambda: 3600600.0)
    actor = Actor(app)
    issued = []
    generate = mr39.generate
    def observe(profile_id):
        result = generate(profile_id)
        issued.append(result.target)
        return result
    monkeypatch.setattr(mr39, 'generate', observe)
    try:
        actor.register('mr39_tester')
        descriptor = actor.client.get('/api/schemes', params={'projection': 'release', 'scheme_id': 'mr39', 'version': mr39.SCHEME_VERSION})
        assert descriptor.status_code == 200, descriptor.text
        stages = descriptor.json()['scheme']['default_progression']['stages']
        assert descriptor.json()['scheme']['name'] == 'MinRank (MR39)'
        assert [stage['profile_id'] for stage in stages] == [f'mr39-m{m}' for m in kem.DIMENSIONS]
        index = actor.client.get('/api/schemes?projection=map').json()['schemes']
        assert index == [{'id': 'mr39', 'version': mr39.SCHEME_VERSION}]
        query = {'scheme_id': 'mr39', 'version': mr39.SCHEME_VERSION}
        sheet = actor.client.get('/api/protocol/assumptions', params=query).json()['sheet']
        assert {claim['id'] for claim in sheet['claims']} == {'shared-support', 'seed-expansion', 'rank-bound'}
        assert all(claim['sources'][0]['url'] == mr39.NOTE_URL for claim in sheet['claims'])
        spec = actor.client.get('/api/protocol/spec', params=query)
        assert spec.status_code == 200, spec.text
        body = {'scheme_id': 'mr39', 'instance_size': 9}
        response = actor.post('/api/challenges', body)
        assert response.status_code == 200, response.text
        challenge = response.json()['challenge']
        assert challenge['profile_id'] == 'mr39-m9'
        package = actor.client.get(challenge['download_url']).json()
        assert issued[0].hex() not in json.dumps(package)
        public = package['challenge']['public']
        assert bytes.fromhex(public['public_key']).startswith(b'MRPK')
        assert bytes.fromhex(public['ciphertext']).startswith(b'MRCT')
        assert {'private_key', 'target', 'shared_secret'}.isdisjoint(public)
        assert package['scheme_manifest'] == mr39.get_manifest('mr39-m9')
        assert actor.post('/api/challenges', dict(scheme_id='mr39', profile_id='mr39-m9')).json()['challenge']['id'] == challenge['id']
        assert len(issued) == 1
        assert submit(actor, challenge, issued[0], actor.method()).json()['submission']['status'] == 'correct'
        assert actor.post('/api/challenges', dict(scheme_id='mr39', instance_size=10)).status_code == 404
        hosted = SimpleNamespace(production=True, access_mode='beta', beta_releases=approved_beta_releases())
        assert generation_admission(hosted, package['scheme_manifest'], current_version=mr39.SCHEME_VERSION)['admitted'] is False
    finally:
        actor.client.close()
        app.state.db.engine.dispose()
