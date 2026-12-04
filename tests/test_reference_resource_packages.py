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
    assert len(index['entries'])==16
    assert sum(bool(r['default']) for r in index['entries'])==14
    dh=[r for r in index['entries'] if (r['scheme_id'],r['version'])==('teaching-dh-kem','7')]
    assert len(dh)==2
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
