"""Source identities and answer-bearing native boundaries; no worker execution."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct

import pytest

from crucible import code_generators as common, code_hqc_v4 as hqc, code_mceliece_v2 as mc


@pytest.mark.parametrize('module,count', [(hqc, 67), (mc, 63)])
def test_all_exact_parameter_and_build_identities(module, count):
    adapter = module._adapter
    manifests = module.manifests()
    artifact = module.artifact_manifest()
    assert len(manifests) == count
    assert artifact['native_build']['producer_revision'] == common.PRODUCER
    for ordinal, manifest in enumerate(manifests, 1):
        row = adapter.rows[manifest['id']]
        build = artifact['native_build']['workers'][manifest['id']]
        assert manifest['instance_size'] == ordinal
        assert module.profile_for_size(ordinal) == manifest['id']
        assert manifest['parameters'] == row['parameters']
        assert build['configuration'] == row['producer_configuration_id']
        assert row['parameters_sha256'] == hashlib.sha256(
            common._json_bytes(row['parameters'])).hexdigest()
        assert manifest['encoding']['public_key_bytes'] == row['sizes']['public_key']
        assert manifest['encoding']['ciphertext_bytes'] == row['sizes']['ciphertext']
        assert manifest['initial_security_estimate'] is None
        assert manifest['record_inheritance'] is False
        assert manifest['implementation']['artifact_sha256'] == artifact['artifact_sha256']
    for invalid in (True, 0, count+1, '1'):
        with pytest.raises(ValueError):
            module.profile_for_size(invalid)


def test_hqc_rule_matches_every_native_tuple_and_does_not_round_the_endpoint():
    for manifest in hqc.manifests():
        p = manifest['parameters']
        assert p['encryption_weight'] == p['error_weight'] == (76*p['secret_weight']+66)//67
        if p['secret_weight'] <= 10:
            assert 2*p['secret_weight']*p['encryption_weight']+p['error_weight'] < 32*p['rm_repetitions']*(p['rs_delta']+1)
            assert manifest['correctness']['kind'] == 'perfect'
        else:
            assert manifest['correctness']['failure_bound_exponent'] == 127
            assert manifest['correctness']['configuration_failure_bound_exponent'] == (127 if p['secret_weight']==67 else 128)
    assert 'ceil(76w/67)' in hqc.SIZE_PARAMETER['mapping']
    assert 'message-recovery' in hqc.DESCRIPTION['security_claim']
    assert 'not supplied' in hqc.DESCRIPTION['security_claim']
    assert 'Pr[F|A] <= B/Pr[A]' in hqc.CORRECTNESS_SPEC['scope']
    assert 'preserves the stated failure envelope' in hqc.CORRECTNESS_SPEC['assumptions']


def test_mceliece_natural_rule_sizes_and_common_perfect_claim():
    for manifest in mc.manifests():
        p = manifest['parameters']; m,n,t = p['m'],p['n'],p['t']
        assert t == manifest['instance_size']+1
        assert n == 8*((3488*m*t+6143)//6144) <= 2**m
        assert all(8*((3488*smaller*t+6143)//6144) > 2**smaller for smaller in range(2,m))
        assert manifest['encoding']['public_key_bytes'] == m*t*((n-m*t+7)//8)
        assert manifest['encoding']['ciphertext_bytes'] == (m*t+7)//8
        assert manifest['correctness']['kind'] == 'perfect'
        assert manifest['correctness']['failure_bound'] == '0'


@pytest.mark.parametrize('module,level', [(hqc,1),(hqc,67),(mc,1),(mc,63)])
@pytest.mark.parametrize('agreement', [False,True])
def test_one_draw_keeps_secret_out_of_public_response_and_repr(monkeypatch,module,level,agreement):
    adapter=module._adapter; identifier=module.profile_for_size(level)
    sizes=adapter.rows[identifier]['sizes']; pk,ct=sizes['public_key'],sizes['ciphertext']
    answer=bytes.fromhex('3a'*32)
    packet=b'CPQ1'+struct.pack('>III',pk,ct,32)+bytes([agreement])+b'p'*pk+b'c'*ct+answer
    calls=[];verifications=[]
    monkeypatch.setattr(common.platform,'system',lambda:'Linux')
    monkeypatch.setattr(common.platform,'machine',lambda:'x86_64')
    def verify(profile):
        verifications.append(profile);return adapter.artifact_manifest()
    monkeypatch.setattr(adapter,'verify_artifact',verify)
    monkeypatch.setattr(common,'_execute',lambda *args,**kwargs:(calls.append((args,kwargs)) or packet))
    result=module.generate(identifier)
    assert len(calls)==1 and calls[0]==((adapter.root/identifier,'generate'),{'timeout':25})
    assert verifications==[identifier,identifier]
    assert result.target==answer and result.diagnostics['shared_secret_matches'] is agreement
    assert result.diagnostics['honest_trials']==1
    assert result.public['public_key']=='70'*pk and result.public['ciphertext']=='63'*ct
    assert answer.hex() not in json.dumps(result.public)+repr(result)
    assert not {'target','private_key','secret_key','answer'} & result.public.keys()


@pytest.mark.parametrize('mutation', [
    lambda x:x[:-1],lambda x:x+b'x',lambda x:b'BAD!'+x[4:],
    lambda x:x[:4]+struct.pack('>I',1)+x[8:],
    lambda x:x[:8]+struct.pack('>I',1)+x[12:],
    lambda x:x[:12]+struct.pack('>I',31)+x[16:],
    lambda x:x[:16]+b'\x02'+x[17:],
])
def test_invalid_packet_never_returns_a_challenge(monkeypatch,mutation):
    adapter=hqc._adapter;identifier=hqc.profile_for_size(1);s=adapter.rows[identifier]['sizes']
    packet=b'CPQ1'+struct.pack('>III',s['public_key'],s['ciphertext'],32)+b'\x01'+b'x'*(s['public_key']+s['ciphertext']+32)
    monkeypatch.setattr(common.platform,'system',lambda:'Linux')
    monkeypatch.setattr(common.platform,'machine',lambda:'x86_64')
    monkeypatch.setattr(adapter,'verify_artifact',lambda _:adapter.artifact_manifest())
    calls=[]
    monkeypatch.setattr(common,'_execute',lambda *args,**kwargs:(calls.append(1) or mutation(packet)))
    with pytest.raises(common.Unavailable,match='response'):
        hqc.generate(identifier)
    assert calls==[1]


@pytest.mark.parametrize('error',[common.GenerationLimit('bounded'),common.Unavailable('native failed')])
def test_generation_failure_propagates_without_retries(monkeypatch,error):
    adapter=hqc._adapter;calls=[]
    monkeypatch.setattr(common.platform,'system',lambda:'Linux')
    monkeypatch.setattr(common.platform,'machine',lambda:'x86_64')
    monkeypatch.setattr(adapter,'verify_artifact',lambda _:adapter.artifact_manifest())
    def execute(*args,**kwargs):
        calls.append(1);raise error
    monkeypatch.setattr(common,'_execute',execute)
    with pytest.raises(type(error)):
        hqc.generate(hqc.profile_for_size(1))
    assert calls==[1]


def test_source_and_mapping_changes_fail_before_execution(tmp_path,monkeypatch):
    adapter=common.Adapter(hqc.__file__,hqc.SCHEME_ID,hqc.SCHEME_VERSION,hqc.DESCRIPTION)
    for name in adapter.files:
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes((common.ROOT/name).read_bytes())
    monkeypatch.setattr(common,'ROOT',tmp_path)
    (tmp_path/'crucible/code_hqc_v4.py').write_text('changed source')
    with pytest.raises(common.Unavailable,match='source changed'):
        adapter.verify_artifact(hqc.profile_for_size(1))
    bad=tmp_path/'mapping.json';bad.write_text('{}')
    monkeypatch.setattr(common,'MAPPING',bad)
    with pytest.raises(common.Unavailable,match='parameter mapping'):
        common.Adapter(hqc.__file__,hqc.SCHEME_ID,hqc.SCHEME_VERSION,hqc.DESCRIPTION)


def test_retained_metadata_is_independent_and_cannot_be_mutated_by_callers():
    a=hqc.artifact_manifest();original=a['artifact_sha256']
    a['native_build']['workers'].clear();a['files'].clear()
    assert len(hqc.artifact_manifest()['native_build']['workers'])==67
    assert hqc.artifact_manifest()['artifact_sha256']==original
    manifest=hqc.get_manifest(hqc.profile_for_size(1));manifest['parameters']['n']=1
    assert hqc.get_manifest(hqc.profile_for_size(1))['parameters']['n']==389


def test_code_adoption_preserves_old_releases_and_exact_hqc_exception_scope():
    from crucible import registry, correctness_policy
    assert registry.CURRENT['hqc']==hqc.SCHEME_VERSION
    assert registry.CURRENT['classic-mceliece']==mc.SCHEME_VERSION
    assert registry.CANDIDATE_RELEASES==set()
    assert ('classic-mceliece','length-research-v1') in registry.ADAPTERS
    assert ('hqc','modeled-research-v3') in registry.ADAPTERS
    # The owner approved a whole specification, not arbitrary 127-bit metadata.
    assert correctness_policy.review_gaps({'correctness':hqc.CORRECTNESS_SPEC})
    assert not correctness_policy.review_gaps({'correctness':mc.CORRECTNESS_SPEC})


@pytest.mark.parametrize('production', [False, True])
def test_code_admission_is_paused_even_for_allowlisted_and_archived_releases(production, monkeypatch):
    from types import SimpleNamespace
    from crucible.app import generation_admission
    from crucible.config import approved_beta_releases
    from crucible import registry, challenge_safety
    settings = SimpleNamespace(production=production, access_mode='beta',
                               beta_releases=approved_beta_releases())
    assert {'classic-mceliece', 'hqc'} <= challenge_safety.PAUSED_SCHEMES
    for manifest in [*mc.manifests(), *hqc.manifests()]:
        assert generation_admission(settings, manifest, current_version=registry.CURRENT[manifest['scheme_id']]) == {
            'admitted': False, 'reason': 'deployed_scheme', 'history_retained': True}
    for scheme, version in [('classic-mceliece', 'length-research-v1'), ('hqc', 'modeled-research-v3')]:
        adapter = registry.adapter_for(scheme, version)
        def no_native_manifest():
            raise AssertionError('Archived admission must precede native manifest loading')
        monkeypatch.setattr(adapter, 'manifests', no_native_manifest)
        identity = {'scheme_id': adapter.SCHEME_ID, 'version': adapter.SCHEME_VERSION}
        assert generation_admission(settings, identity, current_version=registry.CURRENT[scheme]) == {
            'admitted': False, 'reason': 'deployed_scheme', 'history_retained': True}
