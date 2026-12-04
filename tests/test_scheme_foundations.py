"""Authored foundations use ordinary notes and preserve exact existing evidence."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from crucible import ec_compressed as ec, lattice_frodo_v3 as frodo, lattice_module_v4 as mlkem, ntru_frontier as ntru, notebook, registry
from crucible import code_hqc_v3 as hqc, code_mceliece as mceliece
from scripts import package_scheme_foundations as builder
from scripts.check_frodo_note import build as check_frodo, domains, require_disjoint_domains
from scripts.check_ec_note import build as check_ec
from scripts.check_mlkem_note import build as check_mlkem, require_separate_g_inputs
from scripts.check_ntru_note import build as check_ntru, certify as certify_ntru
from test_note_sections import local_system, publish, binding_url
from test_notebook import create

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT/name).read_text())


@pytest.fixture
def frodo_system(tmp_path, monkeypatch):
    # This API test exercises the actual Python Frodo adapter. Unrelated native
    # families need their own qualified runtime and are not fabricated here.
    monkeypatch.setattr(registry, 'ADAPTERS', {(frodo.SCHEME_ID, frodo.SCHEME_VERSION): frodo})
    monkeypatch.setattr(registry, 'CURRENT', {frodo.SCHEME_ID: frodo.SCHEME_VERSION})
    yield from local_system.__wrapped__(tmp_path)


@pytest.fixture
def ec_system(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, 'ADAPTERS', {(ec.SCHEME_ID, ec.SCHEME_VERSION): ec})
    monkeypatch.setattr(registry, 'CURRENT', {ec.SCHEME_ID: ec.SCHEME_VERSION})
    yield from local_system.__wrapped__(tmp_path)


@pytest.fixture
def mlkem_system(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, 'ADAPTERS', {(mlkem.SCHEME_ID, mlkem.SCHEME_VERSION): mlkem})
    monkeypatch.setattr(registry, 'CURRENT', {mlkem.SCHEME_ID: mlkem.SCHEME_VERSION})
    yield from local_system.__wrapped__(tmp_path)


@pytest.fixture
def ntru_system(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, 'ADAPTERS', {(ntru.SCHEME_ID, ntru.SCHEME_VERSION): ntru})
    monkeypatch.setattr(registry, 'CURRENT', {ntru.SCHEME_ID: ntru.SCHEME_VERSION})
    yield from local_system.__wrapped__(tmp_path)


@pytest.fixture(params=[hqc, mceliece], ids=['hqc', 'mceliece'])
def code_system(request, tmp_path, monkeypatch):
    adapter = request.param
    monkeypatch.setattr(registry, 'ADAPTERS', {(adapter.SCHEME_ID, adapter.SCHEME_VERSION): adapter})
    monkeypatch.setattr(registry, 'CURRENT', {adapter.SCHEME_ID: adapter.SCHEME_VERSION})
    for system in local_system.__wrapped__(tmp_path):
        yield adapter, system


def ingredients():
    inputs = read('docs/scheme-foundations-20261203.json')
    return (read('web/map/notes.json'), read('web/map/catalogue.json'),
            read('crucible/data/scheme_note_bindings.json'), inputs,
            {row['id']: read(row['path']) for row in inputs['notes']})


def test_foundation_package_is_reproducible_and_preserves_every_revision():
    workspace, catalogue, bindings, inputs, authored = ingredients()
    before = deepcopy((workspace, catalogue, bindings))
    result = builder.package(workspace, catalogue, bindings, inputs, authored)
    assert (workspace, catalogue, bindings) == before
    assert result == before
    for name, text in builder.plan().items():
        assert (ROOT/name).read_text() == text, name
    for row in inputs['notes']:
        note = next(n for n in workspace['notes'] if n['id'] == row['id'])
        assert builder.contents(note['revisions'][-1]) == authored[row['id']]
        assert row['id'] not in workspace['extensions']['editorial_selection']['archived']
        scheme = next(s for s in catalogue['schemes'] if s['id'] == row['scheme_id'])
        release = next(r for r in bindings['releases'] if r['scheme_id'] == row['scheme_id'] and r['version'] == row['version'])
        expected = builder.pin(note, note['revisions'][-1])
        assert release['note'] == expected
        assert scheme['note_ref'] == {'note_id': row['id'], 'revision': expected['revision'], 'content_sha256': expected['content_sha256']}


def test_established_foundations_reach_map_without_duplicating_or_rewriting_notes():
    workspace, catalogue, bindings, inputs, _ = ingredients()
    for row in inputs['existing_foundations']:
        note = next(n for n in workspace['notes'] if 'curated:' + n['id'] == row['source']['id'])
        original = next(r for r in note['revisions'] if r['revision'] == row['source']['revision'])
        assert builder.pin(note, original) == row['source']
        expected = deepcopy(builder.contents(original))
        expected['extensions']['research_note'].update(role='scheme-description', scheme_ids=[row['scheme_id']])
        assert builder.contents(note['revisions'][-1]) == expected
        adopted = builder.pin(note, note['revisions'][-1])
        scheme = next(s for s in catalogue['schemes'] if s['id'] == row['scheme_id'])
        assert scheme['note_ref'] == {'note_id': note['id'], 'revision': adopted['revision'], 'content_sha256': adopted['content_sha256']}
        release = next(r for r in bindings['releases'] if (r['scheme_id'], r['version']) == (row['scheme_id'], row['version']))
        assert release['note'] == adopted


def test_existing_foundation_adoption_refuses_a_newer_authored_revision():
    w, c, b, inputs, authored = ingredients()
    identifier = inputs['existing_foundations'][0]['source']['id']
    note = next(n for n in w['notes'] if 'curated:' + n['id'] == identifier)
    newer = deepcopy(note['revisions'][-1])
    newer['revision'] += 1
    newer['body'] += '\nAn independent scientific revision.'
    note['revisions'].append(newer)
    before = deepcopy((w, c, b))
    with pytest.raises(ValueError, match='newer existing foundation'):
        builder.package(w, c, b, inputs, authored)
    assert (w, c, b) == before


@pytest.mark.parametrize('conflict', ['source', 'adoption', 'map', 'ownership'])
def test_foundation_package_refuses_to_overwrite_independent_changes(conflict):
    w, c, b, inputs, authored = ingredients()
    row = inputs['notes'][0]
    if conflict == 'source':
        note = next(n for n in w['notes'] if 'curated:' + n['id'] == row['replaces']['id'])
        note['revisions'][row['replaces']['revision']-1]['body'] += '\nAltered historical proof.'
    elif conflict == 'adoption':
        next(r for r in b['releases'] if r['scheme_id'] == row['scheme_id'])['note']['content_sha256'] = '0'*64
    elif conflict == 'map':
        next(s for s in c['schemes'] if s['id'] == row['scheme_id'])['note_ref']['content_sha256'] = '0'*64
    else:
        next(n for n in w['notes'] if n['id'] == row['id'])['revisions'][0]['extensions']['foundation']['generator'] = 'another-author'
    before = deepcopy((w, c, b))
    with pytest.raises(ValueError):
        builder.package(w, c, b, inputs, authored)
    assert (w, c, b) == before


def test_frodo_noise_domain_argument_detects_a_reused_prefix():
    for n in range(8, 641, 8):
        require_disjoint_domains(domains(n))
    damaged = domains(640)
    damaged['encapsulation-noise'] = damaged['key-noise']
    with pytest.raises(ValueError, match='Overlapping'):
        require_disjoint_domains(damaged)


def test_frodo_note_evidence_reproduces_exactly():
    assert check_frodo() == read('docs/evidence/frodo-note-20261203.json')


def test_ec_note_evidence_reproduces_exactly():
    assert check_ec() == read('docs/evidence/ec-note-20261203.json')


def test_mlkem_note_evidence_reproduces_and_detects_overlapping_hash_inputs(monkeypatch):
    assert check_mlkem() == read('docs/evidence/mlkem-note-20261203.json')
    from crucible import module_compressed_v4_core as core
    # At n=8 both messages would have 33 bytes without their role prefixes.
    monkeypatch.setattr(core, 'domain', lambda *_: b'')
    with pytest.raises(ValueError, match='reuse a G input'):
        require_separate_g_inputs(core.Parameters(8, 2, 3))


def test_frodo_foundation_publishes_and_resolves_through_normal_note_api(frodo_system):
    _, owner, reviewer, reader, path = frodo_system
    content = read('docs/examples/frodokem-note.json')
    note = create(owner, content)
    publish(owner, reviewer, note)
    row = deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases'] if r['scheme_id'] == 'frodokem'))
    row['note'] = {key: note[key] for key in ('id', 'revision', 'content_sha256')}
    path.write_text(json.dumps({'format': 'crucible-local-note-bindings-v1', 'releases': [row]}))
    response = reader.client.get(binding_url('frodokem'))
    assert response.status_code == 200, response.text
    packet = response.json()
    assert packet['note'] == row['note']
    assert set(packet['graph_models']) == {'frodo-lwe-anchor-core-svp-v3'}
    correctness = packet['scheme_arguments']['correctness']
    assert correctness['status'] == 'conditional'
    use, = correctness['dependencies']
    assert use['statement']['id'] == 'frodo-shake-correctness-model'
    assert use['configuration_ids'] == [f'frodo-lwe-v3-tier-{i}' for i in range(2, 81)]
    for role in ('security', 'correctness'):
        link = packet['scheme_arguments'][role]['reasoning_source']
        assert link['id'] == note['id'] and link['content_sha256'] == note['content_sha256']
        assert link['note_section'] == role
    read_back = reader.client.get(f"/api/notebook/notes/{note['id']}?revision={note['revision']}&sha256={note['content_sha256']}")
    assert read_back.status_code == 200
    assert read_back.json()['note']['revisions'][0]['content'] == content


def test_ec_foundation_resolves_readable_premises_and_retained_attack_accounts(ec_system):
    _, owner, reviewer, reader, path = ec_system
    content = read('docs/examples/elliptic-curve-dh-note.json')
    note = create(owner, content)
    publish(owner, reviewer, note)
    row = deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases']
                        if r['scheme_id'] == ec.SCHEME_ID and r['version'] == ec.SCHEME_VERSION))
    row['note'] = {key: note[key] for key in ('id', 'revision', 'content_sha256')}
    path.write_text(json.dumps({'format': 'crucible-local-note-bindings-v1', 'releases': [row]}))
    response = reader.client.get(binding_url(ec.SCHEME_ID))
    assert response.status_code == 200, response.text
    packet = response.json()
    assert packet['scheme_arguments']['correctness']['status'] == 'unconditional'
    assert packet['scheme_arguments']['correctness']['dependencies'] == []
    dependencies = packet['scheme_arguments']['security']['dependencies']
    assert {use['statement']['id'] for use in dependencies} == {'ec-registered-cdh-budget', 'ec-sha256-passive-transfer'}
    assert all(use['configuration_ids'] == [f'ec-compressed-v2-tier-{i}' for i in range(1, 51)] for use in dependencies)
    assert set(packet['graph_models']) == {'ec-generic-rho-v1', 'shor-polynomial-quantum-v1', 'ram-curve-bsgs-v1'}
    for role in ('security', 'correctness'):
        link = packet['scheme_arguments'][role]['reasoning_source']
        assert link['id'] == note['id'] and link['content_sha256'] == note['content_sha256']
        assert link['note_section'] == role
    read_back = reader.client.get(f"/api/notebook/notes/{note['id']}?revision={note['revision']}&sha256={note['content_sha256']}")
    assert read_back.status_code == 200
    assert read_back.json()['note']['revisions'][0]['content'] == content


def test_mlkem_foundation_publishes_with_exact_model_coverage_and_readable_arguments(mlkem_system):
    _, owner, reviewer, reader, path = mlkem_system
    content = read('docs/examples/mlkem-note.json')
    note = create(owner, content)
    publish(owner, reviewer, note)
    row = deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases']
                        if r['scheme_id'] == mlkem.SCHEME_ID and r['version'] == mlkem.SCHEME_VERSION))
    row['note'] = {key: note[key] for key in ('id', 'revision', 'content_sha256')}
    path.write_text(json.dumps({'format': 'crucible-local-note-bindings-v1', 'releases': [row]}))
    response = reader.client.get(binding_url(mlkem.SCHEME_ID))
    assert response.status_code == 200, response.text
    packet = response.json()
    correctness = packet['scheme_arguments']['correctness']
    uses = {use['statement']['id']: use for use in correctness['dependencies']}
    assert uses['module-independent-expansion']['configuration_ids'] == [f'module-lwe-v4-tier-{i}' for i in range(3, 7)]
    assert uses['module-independent-compression']['configuration_ids'] == [f'module-lwe-v4-tier-{i}' for i in range(5, 7)]
    assert 'Hash expansion' == uses['module-independent-expansion']['statement']['title']
    assert '2^{-256}' in uses['module-independent-expansion']['statement']['definition']
    assert 'kyber2021-primal-core-svp-quantum' not in packet['graph_models']
    for role in ('security', 'correctness'):
        link = packet['scheme_arguments'][role]['reasoning_source']
        assert link['id'] == note['id'] and link['content_sha256'] == note['content_sha256']
        assert link['note_section'] == role
    read_back = reader.client.get(f"/api/notebook/notes/{note['id']}?revision={note['revision']}&sha256={note['content_sha256']}")
    assert read_back.status_code == 200
    assert read_back.json()['note']['revisions'][0]['content'] == content


def test_ntru_exact_certificates_reproduce_and_reject_a_reducible_ring():
    evidence = check_ntru()
    assert evidence == read('docs/evidence/ntru-note-20261203.json')
    assert len(evidence['profiles']) == 27
    assert evidence['tiny_ring_roundtrips']['count'] == 130
    assert all(row['centered_lift_margin'] >= 0 for row in evidence['profiles'])
    # X^5-X-1 has root 2 modulo 29, so this prime pair must not certify.
    assert (2**5-2-1) % 29 == 0
    with pytest.raises(AssertionError):
        certify_ntru(5, 29)


def test_ntru_foundation_has_unconditional_agreement_and_readable_security(ntru_system):
    _, owner, reviewer, reader, path = ntru_system
    content = read('docs/examples/ntru-note.json')
    note = create(owner, content)
    publish(owner, reviewer, note)
    row = deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases']
                        if (r['scheme_id'], r['version']) == (ntru.SCHEME_ID, ntru.SCHEME_VERSION)))
    row['note'] = {key: note[key] for key in ('id', 'revision', 'content_sha256')}
    path.write_text(json.dumps({'format': 'crucible-local-note-bindings-v1', 'releases': [row]}))
    response = reader.client.get(binding_url(ntru.SCHEME_ID))
    assert response.status_code == 200, response.text
    packet = response.json()
    assert packet['scheme_arguments']['correctness']['status'] == 'unconditional'
    assert packet['scheme_arguments']['correctness']['dependencies'] == []
    security = packet['scheme_arguments']['security']
    assert security['status'] == 'conditional'
    assert {use['statement']['id'] for use in security['dependencies']} == {
        'ntru-exact-core-one-wayness', 'ntru-domain-separated-hash-model'}
    assert all(use['configuration_ids'] == [f'sntrup-v3-tier-{i}' for i in range(1, 28)]
               for use in security['dependencies'])
    for role in ('security', 'correctness'):
        link = packet['scheme_arguments'][role]['reasoning_source']
        assert (link['id'], link['content_sha256'], link['note_section']) == (
            note['id'], note['content_sha256'], role)
    read_back = reader.client.get(f"/api/notebook/notes/{note['id']}?revision={note['revision']}&sha256={note['content_sha256']}")
    assert read_back.status_code == 200
    assert read_back.json()['note']['revisions'][0]['content'] == content


def test_code_foundation_preserves_proof_scope_and_resolves_in_normal_reader(code_system):
    adapter, (_, owner, reviewer, reader, path) = code_system
    content = read('docs/examples/' + ('hqc' if adapter is hqc else 'classic-mceliece') + '-note.json')
    note = create(owner, content)
    publish(owner, reviewer, note)
    row = deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases']
                        if (r['scheme_id'], r['version']) == (adapter.SCHEME_ID, adapter.SCHEME_VERSION)))
    row['note'] = {key: note[key] for key in ('id', 'revision', 'content_sha256')}
    path.write_text(json.dumps({'format': 'crucible-local-note-bindings-v1', 'releases': [row]}))
    response = reader.client.get(binding_url(adapter.SCHEME_ID))
    assert response.status_code == 200, response.text
    packet = response.json()
    correctness = packet['scheme_arguments']['correctness']
    if adapter is hqc:
        assert correctness['status'] == 'conditional'
        assert {u['statement']['id'] for u in correctness['dependencies']} == {
            'hqc-finite-expansion-transfer', 'hqc-decoder-tail-domination'}
        for use in correctness['dependencies']:
            assert use['configuration_ids'] == [f'hqc-modeled-research-v3-tier-{i}' for i in range(5, 67)]
    else:
        assert correctness['status'] == 'unconditional'
        assert correctness['dependencies'] == []
    assert packet['scheme_arguments']['security']['status'] == 'conditional'
    for role in ('security', 'correctness'):
        link = packet['scheme_arguments'][role]['reasoning_source']
        assert (link['id'], link['content_sha256'], link['note_section']) == (
            note['id'], note['content_sha256'], role)
    read_back = reader.client.get(f"/api/notebook/notes/{note['id']}?revision={note['revision']}&sha256={note['content_sha256']}")
    assert read_back.status_code == 200
    assert read_back.json()['note']['revisions'][0]['content'] == content
