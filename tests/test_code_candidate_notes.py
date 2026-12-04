"""Exact candidate arguments resolve without changing current or historical science."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest
from crucible import code_hqc_v4, code_mceliece_v2, registry
from scripts.package_scheme_foundations import contents, pin
from test_note_sections import local_system, publish, binding_url
from test_notebook import create

ROOT=Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((ROOT/path).read_text())


@pytest.fixture(params=[code_hqc_v4, code_mceliece_v2], ids=['hqc67','mceliece63'])
def candidate_system(request,tmp_path,monkeypatch):
    adapter=request.param
    monkeypatch.setattr(registry,'ADAPTERS',{(adapter.SCHEME_ID,adapter.SCHEME_VERSION):adapter})
    monkeypatch.setattr(registry,'CURRENT',{adapter.SCHEME_ID:adapter.SCHEME_VERSION})
    for system in local_system.__wrapped__(tmp_path):
        yield adapter, system


def test_candidate_bound_arguments_resolve_exact_configuration_coverage(candidate_system):
    adapter,(_,owner,reviewer,reader,path)=candidate_system
    name='hqc-natural' if adapter is code_hqc_v4 else 'classic-mceliece-rate'
    content=read(f'docs/examples/{name}-note.json')
    note=create(owner,content); publish(owner,reviewer,note)
    row=deepcopy(next(r for r in read('crucible/data/scheme_note_bindings.json')['releases']
                     if (r['scheme_id'],r['version'])==(adapter.SCHEME_ID,adapter.SCHEME_VERSION)))
    row['note']={k:note[k] for k in ('id','revision','content_sha256')}
    path.write_text(json.dumps({'format':'crucible-local-note-bindings-v1','releases':[row]}))
    response=reader.client.get(binding_url(adapter.SCHEME_ID))
    assert response.status_code==200,response.text
    packet=response.json()
    assert packet['graph_models']=={}
    all_ids=[m['profile_id'] for m in adapter.manifests()]
    for use in packet['scheme_arguments']['security']['dependencies']:
        assert use['configuration_ids']==all_ids
    correctness=packet['scheme_arguments']['correctness']
    if adapter is code_hqc_v4:
        coverage={d['statement']['id']:d['configuration_ids'] for d in correctness['dependencies']}
        assert coverage=={'noise-model-transfer':all_ids[10:66],
                         'seed-expansion-transfer':all_ids[10:],
                         'endpoint-model2-transfer':all_ids[66:]}
        assert correctness['status']=='conditional'
    else:
        assert correctness['status']=='unconditional'
        assert correctness['dependencies']==[]
    for role in ('security','correctness'):
        link=packet['scheme_arguments'][role]['reasoning_source']
        assert (link['id'],link['revision'],link['content_sha256'],link['note_section'])==(
            note['id'],note['revision'],note['content_sha256'],role)


def test_code_maps_adopt_exact_new_notes_and_preserve_old_release_bindings():
    workspace=read('web/map/notes.json')
    catalogue=read('web/map/catalogue.json')
    bindings=read('crucible/data/scheme_note_bindings.json')['releases']
    for scheme,old_version,new_version in [('hqc','modeled-research-v3','staged-v51-research-v4'),
                                           ('classic-mceliece','length-research-v1','rate-research-v2')]:
        note=next(n for n in workspace['notes'] if n['id']=='research-'+scheme)
        old=next(r for r in bindings if (r['scheme_id'],r['version'])==(scheme,old_version))
        new=next(r for r in bindings if (r['scheme_id'],r['version'])==(scheme,new_version))
        assert old['note']==pin(note,note['revisions'][1])
        assert new['note']==pin(note,note['revisions'][2])
        expected_revision = 3
        expected_pin = new['note']
        assert registry.CURRENT[scheme]==new_version
        assert next(s for s in catalogue['schemes'] if s['id']==scheme)['note_ref']=={
            'note_id':note['id'],'revision':expected_revision,'content_sha256':expected_pin['content_sha256']}
        for artifact in contents(note['revisions'][2])['artifacts']:
            assert hashlib.sha256((ROOT/artifact['path']).read_bytes()).hexdigest()==artifact['sha256']
