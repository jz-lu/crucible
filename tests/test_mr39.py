"""Exercise the revision 4 byte contract and the local challenge service."""
import hashlib
import json
from types import SimpleNamespace
from dataclasses import replace
from pathlib import Path
from fastapi.testclient import TestClient
from crucible import beta_access, notebook
from crucible.config import HOSTED_NOTE_PRESENTATIONS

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
        assert scoring.manifest_eligible(manifest)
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


@pytest.mark.parametrize("hosted", [False, True])
@pytest.mark.parametrize("size", [9, 81])
def test_issuance_download_submission_and_reuse(tmp_path, monkeypatch, hosted, size):
    # Exercise the real registered release without requiring unrelated native binaries.
    adapter = registry.adapter_for('mr39')
    assert adapter is mr39
    monkeypatch.setattr(registry, 'ADAPTERS', {('mr39', mr39.SCHEME_VERSION): adapter})
    monkeypatch.setattr(registry, 'CURRENT', {'mr39': mr39.SCHEME_VERSION})
    settings = Settings(f"sqlite:///{tmp_path / 'mr39.db'}", b'm'*32, rate_limits=False, origins=('http://testserver',),
        note_presentation_bindings_path=str(HOSTED_NOTE_PRESENTATIONS))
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
        user = actor.register('mr39_tester')
        if hosted:
            raw = actor.client.cookies[settings.cookie_name]
            with app.state.db.transaction(write=True) as session:
                beta_access.set_membership(session, user['id'], 'active', 3600600.0)
            actor.client.close()
            app.state.db.engine.dispose()
            settings = replace(settings, production=True, access_mode='beta',
                               beta_releases=approved_beta_releases())
            app = create_app(settings, clock=lambda: 3600600.0)
            actor.client = TestClient(app, base_url='https://testserver')
            actor.client.cookies.set(settings.cookie_name, raw)
            actor.csrf = actor.client.get('/api/session').json()['csrf_token']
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
        presentation = actor.client.get('/api/protocol/note-justifications', params=query)
        assert presentation.status_code == 200, presentation.text
        packet = presentation.json()
        assert packet['note']['id'] == 'curated:research-mr39'
        assert packet['note']['revision'] == 5
        assert packet['graph_models'] == {}
        for role in ('security', 'correctness'):
            argument = packet['scheme_arguments'][role]
            assert argument['origin'] == 'canonical'
            assert all(use['stages'] == list(range(1, 11)) for use in argument['dependencies'])
        body = {'scheme_id': 'mr39', 'instance_size': size}
        response = actor.post('/api/challenges', body)
        assert response.status_code == 200, response.text
        challenge = response.json()['challenge']
        assert challenge['profile_id'] == f'mr39-m{size}'
        package = actor.client.get(challenge['download_url']).json()
        assert issued[0].hex() not in json.dumps(package)
        public = package['challenge']['public']
        assert bytes.fromhex(public['public_key']).startswith(b'MRPK')
        assert bytes.fromhex(public['ciphertext']).startswith(b'MRCT')
        assert {'private_key', 'target', 'shared_secret'}.isdisjoint(public)
        assert package['scheme_manifest'] == mr39.get_manifest(f'mr39-m{size}')
        assert actor.post('/api/challenges', dict(scheme_id='mr39', profile_id=f'mr39-m{size}')).json()['challenge']['id'] == challenge['id']
        assert len(issued) == 1
        assert submit(actor, challenge, issued[0], actor.method()).json()['submission']['status'] == 'correct'
        assert actor.client.get('/api/people/mr39_tester').json()['person']['points'] == 100
        assert actor.post('/api/challenges', dict(scheme_id='mr39', instance_size=10)).status_code == 404
        policy = SimpleNamespace(production=True, access_mode='beta', beta_releases=approved_beta_releases())
        assert generation_admission(policy, package['scheme_manifest'], current_version=mr39.SCHEME_VERSION)['admitted'] is True
        policy.beta_releases = ()
        assert not generation_admission(policy, package['scheme_manifest'], current_version=mr39.SCHEME_VERSION)['admitted']
    finally:
        actor.client.close()
        app.state.db.engine.dispose()


def test_minrank_enrollment_accepts_only_exact_frozen_dimension_pairs():
    sizes = (9, 11, 14, 18, 23, 30, 39, 50, 64, 81)
    for size in range(1, 83):
        assert scoring.eligible_record('mr39', mr39.SCHEME_VERSION, f'mr39-m{size}', size) == (size in sizes)
    for value in (True, 9.0, '9', None):
        assert not scoring.eligible_record('mr39', mr39.SCHEME_VERSION, 'mr39-m9', value)
    assert not scoring.eligible_record('mr39', mr39.SCHEME_VERSION, 'mr39-m9', 11)
    assert not scoring.eligible_record('mr39', 'future', 'mr39-m9', 9)


def test_minrank_companion_package_is_reproducible_and_retains_source_pin():
    from scripts.package_mr39_note import plan
    root = Path(__file__).resolve().parents[1]
    for name, value in plan(root).items():
        assert (root / name).read_text() == value
    note = json.loads((root / 'docs/examples/mr39-note.json').read_text())
    source = note['extensions']['foundation']['source_note']
    assert source == {'id': 'ef21a064-86f9-4105-873b-38e2dc921c2b', 'revision': 4,
        'content_sha256': '53453926a25edf75c1c28678487ff5a7b4d04c6f759ba789805c8dbc3df2e367'}
    assert note['references'][0]['url'] == mr39.NOTE_URL


def test_all_ten_native_resource_profiles_publish_without_a_site_rebuild(tmp_path, monkeypatch):
    """Invented measurements exercise the local graph pipeline, never publication."""
    from copy import deepcopy
    from crucible import reference_resources as ref, resource_publications as rp
    from test_resource_publications import (IDENTITY, NOW, activation_for, announce,
                                            archive, fixture_files)
    fixture = json.loads((Path(__file__).parent / 'fixtures/mr39-native-publication.json').read_text())
    binding, definition, implementation = (fixture[k] for k in ('binding', 'definition', 'implementation'))
    assert rp.validate_binding(binding) == binding
    assert [row['profile_id'] for row in binding['profiles']] == [f'mr39-m{m}' for m in kem.DIMENSIONS]
    assert rp.digest(definition) == binding['definition_sha256']
    assert rp.digest(implementation) == binding['implementation']['sha256']
    # Reuse deliberately fictional timing/memory values, with the actual native
    # declarations and exact website identities for every profile in the route.
    files, publication = fixture_files()
    template = files['resources.json']['configurations'][0]
    resources = []
    by_id = {row['id']: row for row in definition['configurations']}
    configurations = [by_id[row['configuration']] for row in binding['profiles']]
    for row in configurations:
        resource = deepcopy(template)
        resource.update(scheme='mr39', release=mr39.SCHEME_VERSION,
                        configuration=row['id'], parameters=row['parameters'], sizes_bytes=row['sizes'])
        for key in ('native_evidence', 'stack_evidence', 'memory_evidence'):
            for evidence in resource[key]:
                evidence['implementation'] = binding['implementation']
        resources.append(resource)
    plan = {'scheme': 'mr39', 'release': mr39.SCHEME_VERSION,
            'definition_sha256': rp.digest(definition), 'implementation': implementation,
            'configurations': configurations}
    plan['sha256'] = rp.digest(plan)
    files = {'plan.json': plan, 'declaration/definition.json': definition,
             'resources.json': {'configurations': resources},
             'workflow.json': {'plan_sha256': plan['sha256'], 'status': 'complete', 'outcomes': [
                 {'configuration': row['id'], **{kind: {'status': 'measured'}
                    for kind in ('native', 'rss', 'stack', 'massif')}} for row in configurations]}}
    publication.update(binding=binding, expected=activation_for(binding))
    raw = archive(files, publication)
    rp.validate_bundle(raw, IDENTITY)
    monkeypatch.setattr(registry, 'ADAPTERS', {('mr39', mr39.SCHEME_VERSION): mr39})
    monkeypatch.setattr(registry, 'CURRENT', {'mr39': mr39.SCHEME_VERSION})
    settings = Settings(f"sqlite:///{tmp_path / 'graphs.db'}", b'g'*32, rate_limits=False,
                        origins=('http://testserver',))
    app = create_app(settings, initialize=True, clock=lambda: NOW)
    try:
        client = TestClient(app)
        url = '/api/protocol/resources?scheme_id=mr39&version=' + mr39.SCHEME_VERSION
        # A fresh installation has the reviewed VM report. A later local
        # workflow should take precedence without changing that report.
        default = ref.default_id('mr39', mr39.SCHEME_VERSION)
        before = client.get(url).json()
        assert default and before['publication']['id'] == default
        assert before['publication']['measurement_status'] == 'same-machine'
        assert before['state'] == 'current' and not before['selected_historical']
        assert [row['configuration'] for row in before['resources']['configurations']] == [
            row['configuration'] for row in binding['profiles']]
        announce(app.state.db, binding=binding)
        receipt = rp.ingest(app.state.db, raw, IDENTITY, NOW)
        response = client.get(url).json()
        assert response['publication']['id'] == receipt['publication_id'] != default
        assert response['publication']['measurement_status'] == 'diagnostic'
        assert default in {row['id'] for row in response['historical']}
        archived = client.get(url + '&publication_id=' + default).json()
        assert archived['selected_historical'] and archived['publication']['id'] == default
        assert archived['resources'] == before['resources']
        rows = response['resources']['configurations']
        assert [row['configuration'] for row in rows] == [row['configuration'] for row in binding['profiles']]
        assert [row['parameters']['m'] for row in rows] == list(kem.DIMENSIONS)
        assert all('security' not in row and 'correctness' not in row for row in rows)
        client.close()
    finally:
        app.state.db.engine.dispose()
