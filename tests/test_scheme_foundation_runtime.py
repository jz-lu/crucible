"""Foundation links against qualified native workers, required by the release gate.

These tests publish synthetic notes only in disposable local databases. Source CI
runs the separate portable foundation suite; it does not fabricate native pins.
"""
from copy import deepcopy
import json

import pytest

from crucible import code_hqc_v3 as hqc, code_mceliece as mceliece
from crucible import ntru_frontier as ntru, ntru_natural, registry
from test_note_sections import local_system, publish, binding_url
from test_notebook import create
from test_scheme_foundations import read


@pytest.fixture(params=[ntru, ntru_natural], ids=['historical-ntru', 'natural-ntru'])
def ntru_system(request, tmp_path, monkeypatch):
    adapter = request.param
    monkeypatch.setattr(registry, 'ADAPTERS', {(adapter.SCHEME_ID, adapter.SCHEME_VERSION): adapter})
    monkeypatch.setattr(registry, 'CURRENT', {adapter.SCHEME_ID: adapter.SCHEME_VERSION})
    for system in local_system.__wrapped__(tmp_path):
        yield adapter, system


@pytest.fixture(params=[hqc, mceliece], ids=['hqc', 'mceliece'])
def code_system(request, tmp_path, monkeypatch):
    adapter = request.param
    monkeypatch.setattr(registry, 'ADAPTERS', {(adapter.SCHEME_ID, adapter.SCHEME_VERSION): adapter})
    monkeypatch.setattr(registry, 'CURRENT', {adapter.SCHEME_ID: adapter.SCHEME_VERSION})
    for system in local_system.__wrapped__(tmp_path):
        yield adapter, system


def test_ntru_foundation_has_unconditional_agreement_and_readable_security(ntru_system):
    adapter, (_, owner, reviewer, reader, path) = ntru_system
    content = read('docs/examples/' + ('ntru-natural-note.json' if adapter is ntru_natural else 'ntru-note.json'))
    note = create(owner, content)
    publish(owner, reviewer, note)
    row = deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases']
                        if (r['scheme_id'], r['version']) == (adapter.SCHEME_ID, adapter.SCHEME_VERSION)))
    row['note'] = {key: note[key] for key in ('id', 'revision', 'content_sha256')}
    path.write_text(json.dumps({'format': 'crucible-local-note-bindings-v1', 'releases': [row]}))
    response = reader.client.get(binding_url(adapter.SCHEME_ID))
    assert response.status_code == 200, response.text
    packet = response.json()
    assert packet['scheme_arguments']['correctness']['status'] == 'unconditional'
    assert packet['scheme_arguments']['correctness']['dependencies'] == []
    security = packet['scheme_arguments']['security']
    assert security['status'] == 'conditional'
    assert {use['statement']['id'] for use in security['dependencies']} == {
        'ntru-exact-core-one-wayness', 'ntru-domain-separated-hash-model'}
    assert all(use['configuration_ids'] == [adapter.profile_for_size(i) for i in range(1, len(adapter.PROFILES)+1)]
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
