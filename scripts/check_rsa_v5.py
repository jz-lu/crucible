#!/usr/bin/env python3
"""RSA v5 conformance evidence. Only PUBLIC TEST KEYS are saved.

Generate: python scripts/check_rsa_v5.py --output /tmp/rsa-v5.json
Replay:   python scripts/check_rsa_v5.py --replay /tmp/rsa-v5.json

The saved inputs reproduce arithmetic/encoding checks, not entropy or native
keygen timing. This is not a benchmark or a proof of software correctness.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import math
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import cryptography
from cryptography.hazmat.backends.openssl.backend import backend
from crucible import rsa_v5 as rsa


def require(ok,message):
    if not ok: raise ValueError(message)


def exact_prime(value):
    # Optional audit of PUBLIC TEST KEYS. This is not called by keygen.
    import flint
    require(flint.__version__=='0.9.0' and flint.__FLINT_VERSION__=='3.6.0',
            'Use python-flint 0.9.0 / FLINT 3.6.0 for this audit')
    return flint.fmpz(value).is_prime()==1


def exercise(row, prove_primes=False):
    stage=row['stage']; identifier=f'rsa-v5-stage-{stage}'
    profile=rsa._profile(identifier)
    p,q,d=(int(row[name],16) for name in ('p','q','d'))
    n=p*q; width=profile.width
    require(n.bit_length()==profile.parameter_bits,'Wrong modulus size')
    require(p != q,'Repeated factors')
    if prove_primes:
        require(exact_prime(p) and exact_prime(q),'Invalid prime factors')
    require(sorted((p.bit_length(),q.bit_length())) == [profile.parameter_bits//2,(profile.parameter_bits+1)//2],'Wrong factor sizes')
    require(rsa.EXPONENT*d % math.lcm(p-1,q-1) == 1,'Invalid inverse relation')
    pk=n.to_bytes(width,'big')+bytes.fromhex('010001')
    sk=rsa.PrivateKey(p,q,d)
    cases=0
    for z in (0,1,p,q,n-1,n//2):
        with patch.object(rsa.secrets,'randbelow',lambda bound:z):
            ct,key=rsa.encapsulate(identifier,pk)
        require(ct==pow(z,65537,n).to_bytes(width,'big'),'Ciphertext mismatch')
        require(key==hashlib.sha256(bytes.fromhex('00000001')+z.to_bytes(width,'big')).digest(),'Independent KDF mismatch')
        require(pow(int.from_bytes(ct,'big'),d,n)==z,'Independent RSA inversion failed')
        require(rsa.decapsulate(identifier,sk,ct)==key,'Decapsulation mismatch')
        public=rsa.serialize(identifier,pk,ct)
        require(public['public_key']==pk.hex() and public['ciphertext']==ct.hex(),'Serialization mismatch')
        cases+=1
    rejected=0
    for operation in (
        lambda:rsa.decapsulate(identifier,sk,ct[1:]),
        lambda:rsa.decapsulate(identifier,sk,ct+b'\0'),
        lambda:rsa.decapsulate(identifier,sk,n.to_bytes(width,'big')),
        lambda:rsa.decapsulate(identifier,sk,'00'),
        lambda:rsa.encapsulate(identifier,pk[:-1]+b'\x03'),
        lambda:rsa.encapsulate(identifier,pk[1:]),
        lambda:rsa.encapsulate(identifier,pk+b'\0')):
        try: operation()
        except ValueError: rejected+=1
        else: raise ValueError('Malformed input accepted')
    return cases,rejected


def rfc_check():
    f=json.loads((ROOT/'tests/fixtures/rfc9690-rsa-kem.json').read_text())
    z=bytes.fromhex(f['z']); n=int(f['n'],16)
    pk=n.to_bytes(384,'big')+bytes.fromhex('010001')
    sk=rsa.PrivateKey(*(int(f[k],16) for k in ('p','q','d')))
    with patch.object(rsa.secrets,'randbelow',lambda bound:int(f['z'],16)):
        ct,key=rsa.encapsulate('rsa-v5-stage-50',pk)
    require(ct.hex()==f['ciphertext'],'RFC ciphertext mismatch')
    require(rsa.kdf3(z,16).hex()==f['shared_secret_16'],'RFC shared secret mismatch')
    require(rsa.decapsulate('rsa-v5-stage-50',sk,ct)==key,'RFC decapsulation mismatch')


def check(replay=None, prove_primes=False):
    rfc_check()
    if replay:
        require(replay['implementation_sha256']==rsa.IMPLEMENTATION_SHA256,'Different implementation identity')
        rows=replay['public_test_keys']
        require([r['stage'] for r in rows]==list(range(1,51)),'Incomplete configurations')
    else:
        rows=[]
        for stage in range(1,51):
            _,key=rsa.keygen(f'rsa-v5-stage-{stage}')
            rows.append({'stage':stage,**{k:format(getattr(key,k),'x') for k in ('p','q','d')}})
    totals=[exercise(row,prove_primes) for row in rows]
    return {'format':'crucible-rsa-v5-conformance-v1','scheme_id':'rsa-kem','version':'5',
        'implementation_sha256':rsa.IMPLEMENTATION_SHA256,
        'scope':'PUBLIC TEST KEYS, never use for actual challenges. Replay checks arithmetic and encoding on these inputs. Optional exact primality audit checks these test keys only. Neither certifies future generation, native randomness, software correctness, constant time or resources.',
        'primality_audit':({'package':'python-flint 0.9.0','library':'FLINT 3.6.0','proved_test_factors':2*len(rows),'not_part_of_selected_keygen':True} if prove_primes else None),
        'python':platform.python_version(),'cryptography':cryptography.__version__,'openssl':backend.openssl_version_text(),
        'rfc9690_appendix_d':'pass','profiles':len(rows),'agreement_cases':sum(x[0] for x in totals),
        'malformed_rejections':sum(x[1] for x in totals),'public_test_keys':rows}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--output',type=Path); group.add_argument('--replay',type=Path)
    parser.add_argument('--prove-primes',action='store_true',help='Optional independent exact check of public test factors; requires research-audit extra')
    args=parser.parse_args()
    result=check(json.loads(args.replay.read_text()) if args.replay else None,args.prove_primes)
    if args.output: args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('rfc9690_appendix_d','profiles','agreement_cases','malformed_rejections')}))
