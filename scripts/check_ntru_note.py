#!/usr/bin/env python3
"""Exact finite checks for the Streamlined NTRU Prime foundation.

Independent integer-polynomial certificates, support checks and published
reference decapsulations; no hardness, constant-time or native-code proof.
"""
from __future__ import annotations
import argparse
from functools import lru_cache
import hashlib
from itertools import combinations, product as choices
import json
import math
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import ntru_reference as reference
from scripts.check_scheme_code_arguments import integer_ring_product

OUTPUT = ROOT / 'docs/evidence/ntru-note-20261203.json'


def prime(n):
    return n >= 2 and all(n % k for k in range(2, math.isqrt(n)+1))


def product(a, b, p, q):
    # Integer packing: every raw convolution coefficient is at most
    # p*(q-1)^2, below one digit, so there is no carry between coefficients.
    width = (p*(q-1)**2).bit_length()//8 + 1
    encode = lambda v: int.from_bytes(b''.join(x.to_bytes(width,'little') for x in v), 'little')
    raw = (encode(a)*encode(b)).to_bytes(width*(2*p-1), 'little')
    out = [int.from_bytes(raw[i*width:(i+1)*width], 'little') for i in range(2*p-1)]
    for i in range(p, 2*p-1):
        out[i-p] += out[i]
        out[i-p+1] += out[i]
    return [x % q for x in out[:p]]


def power(a, exponent, p, q):
    answer = [1]+[0]*(p-1)
    while exponent:
        if exponent & 1:
            answer = product(answer, a, p, q)
        exponent >>= 1
        if exponent:
            a = product(a, a, p, q)
    return answer


def trim(a):
    while a and not a[-1]: a.pop()
    return a


def gcd(a, b, q):
    a,b=trim(a[:]),trim(b[:])
    while b:
        while len(a)>=len(b):
            c=a[-1]*pow(b[-1],-1,q)%q; offset=len(a)-len(b)
            for i,v in enumerate(b): a[offset+i]=(a[offset+i]-c*v)%q
            trim(a)
        a,b=b,a
    return a


@lru_cache(maxsize=128)
def certify(p, q):
    assert prime(p) and prime(q)
    x=[0,1]+[0]*(p-2); a=x
    f=[q-1,q-1]+[0]*(p-2)+[1]
    for iteration in range(1,p+1):
        a=power(a,q,p,q)
        if iteration == 1:
            difference=[(u-v)%q for u,v in zip(a,x)]
            assert len(gcd(f,difference,q))==1
    assert a==x
    # Since p is prime, these are exactly Rabin's two irreducibility conditions.
    return {'p':p,'q':q,'prime_p':True,'prime_q':True,
            'gcd_xq_minus_x_is_one':True,'x_to_qp_equals_x':True}


def shorts(p, w):
    for positions in combinations(range(p), w):
        for signs in choices((-1, 1), repeat=w):
            a = [0]*p
            for i, s in zip(positions, signs):
                a[i] = s
            yield a


def build():
    parameters = ROOT / 'crucible/data/ntru_frontier_profiles.json'
    rows = json.loads(parameters.read_text())['profiles']
    rng = random.Random(20261203)
    multiplication_checks = 0
    for p, q in ((5, 79), (13, 313), (17, 67)):
        for _ in range(20):
            a, b = ([rng.randrange(q) for _ in range(p)] for _ in range(2))
            assert product(a, b, p, q) == [v % q for v in reference.multiply(a, b, q)]
            multiplication_checks += 1
    profiles = []
    for row in rows:
        p, q, w = (row[k] for k in ('p', 'q', 'w'))
        assert p % 4 == 1 and q % 6 == 1 and 0 < w <= p
        assert 2*p >= 3*w and q >= 16*w+1
        assert 16*w < q  # exact integer version of 8w < q/2
        assert reference.encoded_length(p, q) == row['public_key_bytes']
        assert reference.encoded_length(p, (q+2)//3)+32 == row['ciphertext_bytes']
        profiles.append({'profile_id': f'sntrup-v3-tier-{row["tier"]}', 'w': w,
            **certify(p, q), 'honest_failure_bound': '0',
            'centered_lift_margin': (q-1)//2-8*w,
            'public_key_bytes': row['public_key_bytes'],
            'ciphertext_bytes': row['ciphertext_bytes']})
    products = 0
    exchanges = 0
    # All ternary partners at every allowed tiny-ring weight; this is a finite
    # check of the general two-contributions-per-source-coefficient argument.
    for w in (1, 2, 3):
        for a in shorts(5, w):
            for b in choices((-1, 0, 1), repeat=5):
                assert max(map(abs, integer_ring_product(a, b))) <= 2*w
                products += 1
        # One honest key of each weight, with g=1. Derive f inverse using the
        # independently certified field and the integer-packing arithmetic.
        p, q = 5, 79
        f = [1]*w+[0]*(p-w)
        inverse = power(f, q**p-2, p, q)
        assert product(f, inverse, p, q) == [1, 0, 0, 0, 0]
        h = [v*pow(3, -1, q) % q for v in inverse]
        public = reference.encode([(v+(q-1)//2) % q for v in h], [q]*p)
        private = (reference.small_encode(f)+reference.small_encode([1, 0, 0, 0, 0])
            + public+reference.small_encode(f)+reference.hash_prefix(4, public))
        ciphertexts = set()
        for r in shorts(p, w):
            ciphertext, key = reference.hide(p, q, w, public, r)
            assert ciphertext not in ciphertexts
            ciphertexts.add(ciphertext)
            assert reference.decapsulate(p, q, w, private, ciphertext) == key
            exchanges += 1
    vectors = json.loads((ROOT/'tests/fixtures/sntrup653-kat.json').read_text())['vectors']
    for row in vectors:
        assert reference.decapsulate(653, 4621, 288, bytes.fromhex(row['sk']),
            bytes.fromhex(row['ct'])).hex() == row['ss'].lower()
    names = ('crucible/ntru_frontier.py', 'crucible/ntru_reference.py',
        'crucible/data/ntru_frontier_profiles.json', 'scripts/build_ntru_frontier.py',
        'scripts/native/ntru_frontier_worker.c', 'scripts/check_ntru_note.py',
        'scripts/check_scheme_code_arguments.py', 'tests/fixtures/sntrup653-kat.json')
    return {'format': 'crucible-ntru-foundation-evidence-v1',
        'scope': 'Exact finite algebra and Python reference checks. No hardness, hash-model, native refinement or timing-security certificate.',
        'source_sha256': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in names},
        'profiles': profiles, 'independent_product_checks': multiplication_checks,
        'tiny_ring_support_products': products,
        'tiny_ring_roundtrips': {'count': exchanges, 'keys': 3, 'p': 5, 'q': 79, 'weights': [1, 2, 3],
            'scope': 'All native inputs for one deterministic honest key at each listed weight, not all keys.'},
        'published_653_decapsulations': len(vectors)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    text = json.dumps(build(), sort_keys=True, indent=2)+'\n'
    if args.check:
        if OUTPUT.read_text() != text:
            raise SystemExit('NTRU foundation evidence differs')
    else:
        OUTPUT.write_text(text)
    print('Checked all 27 exact parameter certificates, tiny-ring bounds and reference exchanges.')


if __name__ == '__main__':
    main()
