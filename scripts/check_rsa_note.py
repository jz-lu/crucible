#!/usr/bin/env python3
"""Offline, deterministic conformance evidence for the RSA explanation note.

All randomness here is deliberately public test data, never challenge entropy.
No network, database, hosted challenge, or production configuration is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import rsa_v4 as rsa


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_certificate(cert):
    n = cert.value
    if cert.factor is None:
        require(2 <= n < 65536, 'Unbounded certificate leaf')
        require(all(n % d for d in range(2, math.isqrt(n) + 1)), 'Composite leaf')
    else:
        q = check_certificate(cert.factor)
        require(n == 2 * cert.multiplier * q + 1 and q * q > n, 'Invalid certified factor')
        require(pow(2, n - 1, n) == 1, 'Fermat condition failed')
        require(math.gcd(pow(2, (n - 1) // q, n) - 1, n) == 1, 'GCD condition failed')
    return n


def reference_key(profile, public_key, ciphertext, z):
    fields = (profile.id.encode('ascii'), public_key[:-3], bytes.fromhex('010001'),
              ciphertext, z.to_bytes(profile.width, 'big'))
    message = b'crucible/rsa-kem/v4/shared-secret\x00'
    for value in fields:
        message += len(value).to_bytes(4, 'big') + value
    return hashlib.sha256(message).digest()


def check():
    cases = rejected = 0
    rows, vector = [], None
    for stage in range(1, 51):
        profile = rsa._profile(f'rsa-v4-tier-{stage}')
        rng = random.Random(f'crucible-rsa-note-v1:{stage}')
        # Headroom for loaded developer machines. This tests arithmetic and
        # encoding conditional on success, not the live five-second allowance.
        with patch.object(rsa, 'secrets', SimpleNamespace(randbelow=rng.randrange)), patch.object(rsa, 'MAX_GENERATION_SECONDS', 60.0):
            pk, sk = rsa.keygen(profile.id)
        p, q = check_certificate(sk.p_certificate), check_certificate(sk.q_certificate)
        n = p * q
        require((p, q) == (sk.p, sk.q) and p != q, 'Incorrect certified factors')
        require(n.bit_length() == profile.parameter_bits, 'Wrong modulus size')
        require(pk == n.to_bytes(profile.width, 'big') + bytes.fromhex('010001'), 'Wrong public encoding')
        require(65537 * sk.d % ((p - 1) * (q - 1)) == 1, 'Incorrect inverse')
        for z in (0, 1, p, q, n - 1, n // 2):
            with patch.object(rsa, 'secrets', SimpleNamespace(randbelow=lambda bound: z)):
                ct, key = rsa.encapsulate(profile.id, pk)
            require(ct == pow(z, 65537, n).to_bytes(profile.width, 'big'), 'Wrong ciphertext')
            require(key == reference_key(profile, pk, ct, z), 'Independent KDF mismatch')
            require(rsa.decapsulate(profile.id, sk, ct) == key, 'Honest disagreement')
            public = rsa.serialize(profile.id, pk, ct)
            require(public['public_key'] == pk.hex() and public['ciphertext'] == ct.hex(), 'Serializer mismatch')
            cases += 1
            if stage == 1 and z == n // 2:
                vector = dict(purpose='Public conformance example, never a live challenge',
                              profile_id=profile.id, p=str(p), q=str(q), z=str(z),
                              public_key_hex=pk.hex(), ciphertext_hex=ct.hex(), shared_key_hex=key.hex())
        bad_inputs = [(rsa.encapsulate, pk[:-1]), (rsa.encapsulate, pk+b'\0'),
                      (rsa.encapsulate, pk[:-3]+bytes.fromhex('010003')),
                      (rsa.encapsulate, bytes(len(pk))),
                      (rsa.decapsulate, b''), (rsa.decapsulate, bytes(profile.width+1)),
                      (rsa.decapsulate, n.to_bytes(profile.width, 'big'))]
        for function, malformed in bad_inputs:
            try:
                if function is rsa.encapsulate:
                    function(profile.id, malformed)
                else:
                    function(profile.id, sk, malformed)
            except ValueError:
                rejected += 1
            else:
                raise ValueError('Malformed input accepted')
        rows.append(dict(stage=stage, profile_id=profile.id, modulus_bits=profile.parameter_bits,
                         public_key_bytes=len(pk), ciphertext_bytes=profile.width,
                         reference_bits=rsa._initial_security_estimate(profile)['bits']))
    return dict(format='crucible-rsa-note-evidence-v1', scheme_id=rsa.SCHEME_ID, version=rsa.SCHEME_VERSION,
                source_sha256={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                               for name in ['crucible/rsa_v4.py', 'scripts/check_rsa_note.py']},
                checked=dict(profiles=len(rows), certified_factors=2*len(rows), agreement_cases=cases,
                             malformed_rejections=rejected), profiles=rows, public_test_vector=vector,
                test_setup=dict(seed_format='crucible-rsa-note-v1:{stage}', random_generator='Python random.Random.randrange; public test data only', generation_deadline_seconds=60),
                limitations=['One generated key per stage and selected edge cases; not exhaustive software verification.',
                             'Same Python arithmetic and SHA-256 implementation, separately written certificate/KDF checks.',
                             'No entropy, live generation deadline, attack-cost, side-channel or security certification.'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = check()
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result['checked']))
