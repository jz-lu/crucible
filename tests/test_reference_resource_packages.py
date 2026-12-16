"""Source-packaged reports must not erase history or override new workflow state."""
from copy import deepcopy
import json
import zipfile

import pytest
from crucible import reference_resources as ref, resource_publications as rp, resource_state as rs
from scripts import package_vm_resources as pack
from test_resource_publications import system, announce, fixture_files, archive, IDENTITY, NOW

URL='/api/protocol/resources?scheme_id=dhkem-x25519&version=1'


def test_exact_defaults_and_frozen_workflow_identity_invalidation():
    index=ref._index()
    assert len(index['entries'])==27
    assert sum(bool(r['default']) for r in index['entries'])==17
    dh=[r for r in index['entries'] if (r['scheme_id'],r['version'])==('teaching-dh-kem','7')]
    assert len(dh)==3
    assert next(r for r in dh if r['default'])['implementation']['id']=='reference-v1'
    for old in index['superseded_workflows']:
        args={'scheme':old['scheme_id'],'version':old['version'],'activation':{k:old[k] for k in ('activation_id','fingerprint','producer_sha256')},
              'current_id':old['publication_id'],'has_history':True,'retired':False}
        assert ref.prefer_default(**args)
        for field in ('activation_id','fingerprint','producer_sha256'):
            changed=deepcopy(args);changed['activation'][field]='0'*64
            assert not ref.prefer_default(**changed)
        assert not ref.prefer_default(**(args|{'current_id':'0'*64}))
        assert not ref.prefer_default(**(args|{'retired':True}))
    assert not ref.prefer_default('rsa-kem','5',activation=None,current_id=None,has_history=True,retired=True)


def test_candidate_parameter_swap_is_rejected_even_when_sizes_match():
    data=ref.document('hqc','staged-v51-research-v4')
    with zipfile.ZipFile(ref.archive(data['publication']['id'])) as z:
        batch=json.loads(z.read('report/batch.json'))
    binding=deepcopy(data['publication']['binding'])
    pack.verify_rows(binding,data['resources'],batch)
    a,b=binding['profiles'][:2]
    assert data['resources']['configurations'][0]['sizes_bytes']==data['resources']['configurations'][1]['sizes_bytes']
    a['configuration'],b['configuration']=b['configuration'],a['configuration']
    with pytest.raises(ValueError,match='exact website parameters'):
        pack.verify_rows(binding,data['resources'],batch)


def test_new_measurement_contract_does_not_relax_authenticated_upload_binding():
    data=ref.document('hqc','staged-v51-research-v4')
    with pytest.raises(ValueError,match='Invalid scheme binding'):
        rp.validate_binding(data['publication']['binding']|{'measurement':data['publication']['measurement']})


def test_packaged_default_keeps_workflow_history_and_yields_to_later_report(system,monkeypatch):
    app,client=system;db=app.state.db
    first=rp.ingest(db,archive(*fixture_files()),IDENTITY,NOW)
    expected=client.get(URL).json()['expected']
    index=deepcopy(ref._index())
    # Synthetic workflow state exercises precedence, not scientific provenance.
    index['superseded_workflows'].append({'scheme_id':'dhkem-x25519','version':'1',
        'publication_id':first['publication_id'],**{k:expected[k] for k in ('activation_id','fingerprint','producer_sha256')}})
    monkeypatch.setattr(ref,'_index',lambda:index)
    result=client.get(URL+'&projection=charts').json();package=ref.default_id('dhkem-x25519','1')
    assert result['publication']['id']==package and not result['selected_historical']
    assert result['expected']==expected
    assert first['publication_id'] in [r['id'] for r in result['historical']]
    old=client.get(URL+'&publication_id='+first['publication_id']).json()
    assert old['publication']['id']==first['publication_id'] and old['selected_historical']
    assert old['state']=='outdated'
    assert package in [r['id'] for r in old['historical']]
    next_identity=IDENTITY|{'run_id':'101'}
    later=rp.ingest(db,archive(*fixture_files(next_identity)),next_identity,NOW+1)
    result=client.get(URL).json()
    assert result['publication']['id']==later['publication_id'] and not result['selected_historical']
    assert package in [r['id'] for r in result['historical']]
    chosen=client.get(URL+'&publication_id='+package).json()
    assert chosen['publication']['id']==package and chosen['selected_historical']
    retired=IDENTITY|{'run_id':'102'}
    rs.ingest_control(db,{'format':'crucible-resource-desired-v1','source':retired,'bindings':[]},retired,NOW+2,rp.validate_binding)
    result=client.get(URL).json()
    assert result['state']=='retired' and result['publication'] is None
    assert package in [r['id'] for r in result['historical']]
    assert client.get(URL+'&publication_id='+package).json()['selected_historical']


def test_archived_runner_evidence_only_yields_to_identical_vm_bindings():
    rows = ref._frozen_workflows()
    assert len(rows) == 17
    paired = [value for value in rows.values() if value['reference_id']]
    assert len(paired) == 10
    comparison = ref._index()['comparison']
    overlaps = 0
    for (scheme, version), evidence in rows.items():
        selected = dict(scheme=scheme, version=version, activation=evidence,
                        current_id=evidence['publication_id'], has_history=True, retired=False)
        preferred = ref.default_id(scheme, version)
        fresh = preferred in comparison['report_ids']
        if fresh:
            overlaps += 1
            assert ref._entry(preferred)['binding_sha256'] == evidence['binding_sha256']
        assert ref.prefer_default(**selected) == bool(fresh or evidence['reference_id'])
        assert not ref.prefer_default(**(selected | {'retired': True}))
        for key in ('activation_id', 'fingerprint', 'producer_sha256'):
            assert not ref.prefer_default(**(selected | {'activation': {**evidence, key: '0' * 64}}))
        assert not ref.prefer_default(**(selected | {'current_id': 'f' * 64}))
        if evidence['reference_id']:
            entry = ref._entry(evidence['reference_id'])
            report = json.loads((ref.DIRECTORY / entry['document']).read_bytes())['publication']
            assert rp.digest(report['binding']) == evidence['binding_sha256']
            assert report['id'] == evidence['reference_id']
            if not fresh:
                assert report['id'] == preferred
            assert report['measurement_status'] == 'provisional'
            assert report['source']['machine_profile_sha256'] == '83e84f957d543794354751a8c2fb6f8329669efc0abee0e9e574bd97ef773ab8'
    assert overlaps == 7


def test_changed_measurement_binding_cannot_take_over_a_frozen_workflow(monkeypatch):
    frozen = deepcopy(ref._frozen_workflows())
    key = ('csidh-kem', 'csidh-action-v1')
    evidence = frozen[key]
    monkeypatch.setattr(ref, '_frozen_workflows', lambda: frozen)
    kwargs = dict(activation=evidence, current_id=evidence['publication_id'], has_history=True, retired=False)
    assert ref.prefer_default(*key, **kwargs)
    evidence['binding_sha256'] = 'f' * 64
    assert not ref.prefer_default(*key, **kwargs)


def test_production_environment_cannot_enable_legacy_writes(monkeypatch):
    from types import SimpleNamespace
    import asyncio
    monkeypatch.setenv("CRUCIBLE_RESOURCE_PUBLISHING", "true")
    gate = rp.ResourceIngestBoundary(None, None, SimpleNamespace(production=True), None)
    assert not gate.enabled
    calls = []
    async def send(event):
        calls.append(event)
    async def unexpected():
        raise AssertionError("Read a legacy publication body in production")
    for kind in (b"application/json", b"application/zip"):
        calls.clear()
        asyncio.run(gate({'type': 'http', 'method': 'POST', 'path': rp.resource_identity.UPLOAD_PATH,
                          'headers': [(b'content-type', kind)]}, unexpected, send))
        assert calls[0]["status"] == 404


def test_unreviewed_arrival_is_history_only_in_production(system, monkeypatch):
    from types import SimpleNamespace
    app, client = system
    saved = rp.ingest(app.state.db, archive(*fixture_files()), IDENTITY, NOW)
    approved = client.get(URL).json()
    identity = saved['publication_id']
    assert approved['publication']['measurement_status'] == "diagnostic"
    # Simulate the reader after production cutover with the legacy DB intact.
    monkeypatch.setattr(app.state, "settings", SimpleNamespace(**{**vars(app.state.settings), "production": True}))
    hidden = client.get(URL).json()
    assert hidden['state'] == 'outdated' and hidden['publication'] is None and hidden['resources'] is None
    assert identity in [row['id'] for row in hidden['historical']]
    explicit = client.get(URL + '&projection=charts&publication_id=' + identity).json()
    assert explicit['selected_historical'] and explicit['publication']['id'] == identity
    assert explicit['publication']['measurement_status'] == 'diagnostic'
    frozen = {**approved['expected'], "publication_id": identity, "reference_id": None,
              "binding_sha256": rp.digest(approved['publication']['binding'])}
    monkeypatch.setattr(ref, "_frozen_workflows", lambda: {("dhkem-x25519", "1"): frozen})
    assert client.get(URL).json()['publication']['id'] == identity
    frozen['binding_sha256'] = '0' * 64
    assert client.get(URL).json()['publication'] is None
