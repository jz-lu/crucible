"""Independent known answers, malformed inputs and archived-release separation."""
import hashlib
import json
import math
from pathlib import Path

import pytest

from crucible import registry, rsa_v4, rsa_v5 as rsa
from scripts.solve_rsa_frontier import recover
from test_api import system

FIXTURE = Path(__file__).parent / 'fixtures/rfc9690-rsa-kem.json'


def test_rfc9690_appendix_d_known_answer(monkeypatch):
    vector = json.loads(FIXTURE.read_text())
    values = {k:int(vector[k],16) for k in ('n','p','q','d','z')}
    z = bytes.fromhex(vector['z'])
    ct = bytes.fromhex(vector['ciphertext'])
    pk = values['n'].to_bytes(384,'big') + b'\x01\x00\x01'
    sk = rsa.PrivateKey(values['p'],values['q'],values['d'])
    assert rsa.kdf3(z,16).hex() == vector['shared_secret_16']
    monkeypatch.setattr(rsa.secrets,'randbelow',lambda bound: values['z'])
    generated_ct,key = rsa.encapsulate('rsa-v5-stage-50',pk)
    assert generated_ct == ct
    assert key[:16].hex() == vector['shared_secret_16']
    assert rsa.decapsulate('rsa-v5-stage-50',sk,ct) == key
    assert rsa.kdf3(z,65) == b''.join(hashlib.sha256(i.to_bytes(4,'big')+z).digest() for i in (1,2,3))[:65]


@pytest.mark.parametrize('stage', range(1,51))
def test_all_registered_sizes_independent_roundtrip_and_nonunits(stage,monkeypatch):
    identifier=f'rsa-v5-stage-{stage}'
    pk,sk=rsa.keygen(identifier)
    n=sk.p*sk.q; width=(n.bit_length()+7)//8
    assert n.bit_length() == rsa.MODULUS_BITS_BY_STAGE[stage-1]
    assert int.from_bytes(pk[:-3],'big') == n
    assert math.gcd(rsa.EXPONENT, math.lcm(sk.p-1,sk.q-1)) == 1
    # Includes the zero and nonunit cases required by the [0,N-1] sampler.
    for z in (0,1,sk.p,sk.q,n-1,n//2):
        monkeypatch.setattr(rsa.secrets,'randbelow',lambda bound,z=z:z)
        ct,key=rsa.encapsulate(identifier,pk)
        assert int.from_bytes(ct,'big') == pow(z,65537,n)
        assert key == hashlib.sha256(b'\0\0\0\1'+z.to_bytes(width,'big')).digest()
        assert rsa.decapsulate(identifier,sk,ct) == key
    manifest=rsa.get_manifest(identifier)
    assert manifest['encoding']['public_key_bytes'] == len(pk)
    assert manifest['encoding']['ciphertext_bytes'] == len(ct)
    with pytest.raises(ValueError): rsa.decapsulate(identifier,sk,n.to_bytes(width,'big'))
    with pytest.raises(ValueError): rsa.decapsulate(identifier,sk,ct+b'\0')
    with pytest.raises(ValueError): rsa.decapsulate(identifier,sk,ct[1:])
    with pytest.raises(ValueError): rsa.encapsulate(identifier,pk[:-1]+b'\x03')


def test_tiny_reference_attack_uses_only_public_inputs():
    instance=rsa.generate('rsa-v5-stage-1')
    assert recover(instance.public) == instance.target.hex()
    for word in ('p','q','d','z','target'):
        assert word not in instance.public
    assert instance.target.hex() not in repr(instance)


def test_prime_checker_rejects_pseudoprimes_and_bounds_search(monkeypatch):
    for n in (1,4,561,1105,3215031751,4294967295,3825123056546413051):
        assert not rsa._is_probable_prime(n,rsa._Budget())
    for n in (2,3,65537,4294967291):
        assert rsa._is_probable_prime(n,rsa._Budget())
    with pytest.raises(rsa.PrimeGenerationLimit): rsa._small_prime(16,rsa._Budget(remaining=0))
    with pytest.raises(rsa.PrimeGenerationLimit): rsa._small_prime(16,rsa._Budget(deadline=0))
    monkeypatch.setattr(rsa,'MAX_PAIR_ATTEMPTS',2)
    monkeypatch.setattr(rsa,'_small_prime',lambda bits,budget:65521)
    with pytest.raises(rsa.PrimeGenerationLimit): rsa.keygen('rsa-v5-stage-1')


def test_registry_does_not_reinterpret_archived_release():
    new=registry.descriptor(rsa)
    old=registry.descriptor(rsa_v4)
    assert new['compatible_releases'] == []
    assert old['version'] == '4'
    assert 'transcript' in old['protocol']['shared_secret']
    assert 'transcript' not in new['protocol']['shared_secret']
    assert 'variable-time' in ' '.join(new['overview']['limitations'])
    assert new['protocol']['source_url'].endswith('version=5')
    assert new['default_progression']['stage_count'] == 50
    with pytest.raises(ValueError): rsa.get_manifest('rsa-v4-tier-1')


@pytest.mark.parametrize('z,length',[(b'',32),(b'x'*385,32),(b'x',0),(b'x',4097),(b'x',True),('x',32)])
def test_kdf_input_bounds(z,length):
    with pytest.raises(ValueError): rsa.kdf3(z,length)


def test_complete_attack_bounds_and_public_witness(monkeypatch):
    from crucible.attack_models import rsa_standard
    for stage in range(1,51):
        account=rsa_standard.estimate(f'rsa-v5-stage-{stage}')
        assert account['work_bound']==sum(account['breakdown'].values())
        assert account['success_lower_bound']=='1' and account['memory_bits']>0
        assert account['hash_input_bytes']==(rsa.MODULUS_BITS_BY_STAGE[stage-1]+7)//8+4
    pk,sk=rsa.keygen('rsa-v5-stage-1')
    for z in (0,1,sk.p,sk.q,sk.p*sk.q-1):
        monkeypatch.setattr(rsa.secrets,'randbelow',lambda bound,z=z:z)
        ct,key=rsa.encapsulate('rsa-v5-stage-1',pk)
        answer,meter=rsa_standard.recover('rsa-v5-stage-1',pk,ct)
        assert answer==key
        assert meter['work'] <= rsa_standard.estimate('rsa-v5-stage-1')['work_bound']
    with pytest.raises(ValueError): rsa_standard.recover('rsa-v5-stage-2',b'',b'')


def test_candidate_full_challenge_roundtrip(system,monkeypatch):
    from test_api import Actor
    from uuid import uuid4
    app,clock,_=system
    monkeypatch.setitem(registry.CURRENT,'rsa-kem','5')
    actor=Actor(app); actor.register('rsacandidate')
    response=actor.post('/api/challenges',{'scheme_id':'rsa-kem','scheme_version':'5','profile_id':'rsa-v5-stage-1'})
    assert response.status_code==200,response.text
    challenge=response.json()['challenge']
    assert challenge['scheme_version']=='5'
    assert challenge['scoring_eligible'] is True
    downloaded=actor.client.get(challenge['download_url']).json()
    candidate=recover(downloaded)
    result=actor.post('/api/challenges/'+challenge['id']+'/submit',{
        'candidate':candidate,'method_id':actor.method('Tiny trial-division conformance example')['id'],
        'compute':{'hardware':'Local test CPU','workers':1,'wall_seconds':0.1,
                   'precomputation':'None','peak_memory':'Not measured','notes':'Test fixture'},
        'idempotency_key':str(uuid4())})
    assert result.status_code==200,result.text
    assert result.json()['submission']['status']=='correct'
    profile=actor.client.get('/api/people/rsacandidate').json()['person']
    assert profile['score_breakdown']['early_recovery']==100
    assert candidate not in result.text
    source=actor.client.get('/api/protocol/source?scheme_id=rsa-kem&version=5')
    assert hashlib.sha256(source.content).hexdigest()==rsa.IMPLEMENTATION_SHA256


def test_candidate_specification_does_not_inherit_old_claims():
    from crucible.protocol_specs import builtin_spec
    spec=builtin_spec('rsa-kem','5')
    assert spec['correctness']['kind']=='statistical'
    assert spec['correctness']['failure_bound_exponent']==128
    assert 'unproved' in spec['correctness']['evidence']
    assert 'KDF3' in spec['encoding']['shared_secret']
    assert '00000001' in spec['encoding']['shared_secret']
    assert 'Pocklington' not in json.dumps(spec)
    assert '131072' in spec['algorithms']['keygen']
    assert spec['implementation']['sha256']==rsa.IMPLEMENTATION_SHA256
    assert all(p['version']!='5' for p in next(s for s in registry.catalogue() if s['id']=='rsa-kem')['previous_releases'])


def test_candidate_curve_replays_and_rejects_tampering(tmp_path):
    from copy import deepcopy
    from crucible.attack_models import catalogue
    from scripts.check_rsa_v5_attack import catalogue as reproduce
    data=json.loads(catalogue.CANDIDATE_PATH.read_text())
    assert data==reproduce()
    row=catalogue.for_release('rsa-kem','5',expected_manifests=rsa.manifests())
    assert len(row['estimates'])==50
    altered=deepcopy(data)
    altered['releases']['rsa-kem@5']['estimates'][0]['work_bound']='1'
    path=tmp_path/'bad.json';path.write_text(json.dumps(altered))
    with pytest.raises(ValueError,match='identity mismatch'):
        catalogue.for_release('rsa-kem','5',path=path,expected_manifests=rsa.manifests())
    profiles=deepcopy(rsa.manifests());profiles[0]['parameter_bits']+=1
    with pytest.raises(ValueError,match='exact registered profile'):
        catalogue.for_release('rsa-kem','5',expected_manifests=profiles)
