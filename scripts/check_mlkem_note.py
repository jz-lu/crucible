#!/usr/bin/env python3
"""Finite arithmetic and model-account checks for the ML-KEM foundation.

These checks do not prove lattice hardness, justify independent rounding, or
certify a fixed SHA3/SHAKE implementation. No challenge service is contacted.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import module_compressed_v4_core as core
from scripts import mlkem_correctness_certificate as certificate

OUTPUT = ROOT / 'docs/evidence/mlkem-note-20261203.json'


def require_separate_g_inputs(p):
    left, right = core.domain(p, 'keygen'), core.domain(p, 'encapsulation')
    lengths = (len(left)+33, len(right)+p.message_bytes+32)
    if lengths[0] == lengths[1] and (left.startswith(right) or right.startswith(left)):
        raise ValueError('Key generation and encapsulation may reuse a G input')
    return lengths


def selected_bound(n, saved):
    mode = ('conservative-compression' if n <= 64
            else 'independent-uniform-u-compression')
    row = next(r for r in saved['configurations']
               if r['candidate_anchor'] == 'ML-KEM-512' and r['rank'] == 2 and r['n'] == n)
    record = next(r for r in row['evidence'] if r['mode'] == mode)
    if record['argument'] == 'deterministic-support':
        assert certificate.certificate(n, 2, 3, mode) == record
        return {'mode': mode, 'independent_noise_bound': '0', 'seed_collision_allowance': '0',
                'correctness_bound': '0', 'support_bound': record['support_bound']}
    witness = Fraction(record['witness']['numerator'], record['witness']['denominator'])
    assert certificate.certificate(n, 2, 3, mode, witness) == record
    first, second, additive = certificate.distributions(3, mode)
    raw = 2*n*(certificate.mgf(first, witness)*certificate.mgf(second, witness))**(2*n)
    raw *= certificate.mgf(additive, witness)/witness**certificate.threshold()
    corrected = raw + Fraction(1, 1 << 256)
    # Use the unrounded rational: rounding the endpoint to 2^-128 before
    # adding a collision allowance would incorrectly consume all its margin.
    assert corrected <= Fraction(1, 1 << 128)
    digest = hashlib.sha256((hex(corrected.numerator)+'/'+hex(corrected.denominator)).encode()).hexdigest()
    return {'mode': mode, 'independent_noise_bound': record['failure_bound'],
            'independent_noise_rational_sha256': record['rational_bound_sha256'],
            'seed_collision_allowance': '2^-256',
            'correctness_bound': f'2^-{certificate.dyadic_bits(corrected)}',
            'corrected_rational_sha256': digest}


def schoolbook(a, b):
    n = len(a)
    result = [0]*n
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            result[(i+j) % n] += x*y*(1 if i+j < n else -1)
    return [x % core.Q for x in result]


def build():
    saved = json.loads((ROOT/'docs/mlkem-correctness-candidates.json').read_text())
    result = {'format': 'crucible-mlkem-foundation-evidence-v1',
              'scope': 'Finite source/arithmetic checks and exact conditional-model accounting; no hardness or model-applicability proof.',
              'source_sha256': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in (
                  'crucible/module_compressed_v4_core.py', 'crucible/lattice_module_v4.py',
                  'scripts/mlkem_correctness_certificate.py', 'scripts/check_mlkem_note.py',
                  'docs/mlkem-correctness-candidates.json', 'tests/fixtures/module-compressed-v4-acvp.json')},
              'profiles': []}
    for level, n in enumerate((8, 16, 32, 64, 128, 256), 1):
        p = core.Parameters(n, 2, 3)
        lengths = require_separate_g_inputs(p)
        root = pow(17, 256//n, core.Q)
        assert pow(root, n, core.Q) == 1 and pow(root, n//2, core.Q) != 1
        _, gammas = core._roots(n)
        assert len(set(gammas)) == n//2
        assert all(pow(g, n//2, core.Q) == core.Q-1 for g in gammas)
        assert all(pow(g, (core.Q-1)//2, core.Q) == (core.Q-1 if n == 256 else 1) for g in gammas)
        a = [(i*i+3*i+7) % core.Q for i in range(n)]
        b = [(5*i*i+i+11) % core.Q for i in range(n)]
        assert core.inverse_ntt(core.ntt(a)) == a
        # Compare the NTT-domain product against independent negacyclic code.
        product = core.inverse_ntt(core.multiply_ntts(core.ntt(a), core.ntt(b)))
        assert product == schoolbook(a, b)
        fixtures = 0
        first_key = None
        for index in range(3):
            prefix = f'crucible/mlkem-foundation/{n}/{index}/'.encode()
            d = hashlib.sha256(prefix+b'd').digest()
            z = hashlib.sha256(prefix+b'z').digest()
            public, private = core.keygen_internal(p, d, z)
            if first_key is None:
                first_key = public, private
            messages = [bytes(p.message_bytes), bytes([255])*p.message_bytes,
                        (1 << (n-1)).to_bytes(p.message_bytes, 'little'),
                        hashlib.shake_256(prefix+b'm').digest(p.message_bytes)]
            for message in messages:
                ciphertext, key = core.encapsulate_internal(p, public, message)
                assert len(public) == 3*n+32 and len(ciphertext) == 3*n and len(key) == 32
                assert core.decapsulate(p, private, ciphertext) == key
                assert core._decrypt(p, private[:p.pke_private_key_bytes], ciphertext) == message
                fixtures += 1
        exhaustive = None
        if n == 8:
            public, private = first_key
            ciphertexts = set()
            for value in range(256):
                message = bytes([value])
                ciphertext, key = core.encapsulate_internal(p, public, message)
                assert ciphertext not in ciphertexts
                ciphertexts.add(ciphertext)
                assert core.decapsulate(p, private, ciphertext) == key
            exhaustive = {'messages': 256, 'keys': 1, 'distinct_ciphertexts': len(ciphertexts),
                          'scope': 'All native messages for one deterministic synthetic key; not all keys.'}
        result['profiles'].append({'profile_id': f'module-lwe-v4-tier-{level}', 'degree': n,
            'native_message_bits': n, 'shared_key_bytes': 32,
            'public_key_bytes': 3*n+32, 'ciphertext_bytes': 3*n,
            'g_input_lengths': list(lengths),
            'quadratic_factors_are_irreducible': n == 256,
            'roundtrip_fixtures': fixtures, 'first_level_exhaustive_messages': exhaustive,
            **selected_bound(n, saved)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    text = json.dumps(build(), sort_keys=True, indent=2)+'\n'
    if args.check:
        if OUTPUT.read_text() != text:
            raise SystemExit('ML-KEM foundation evidence differs')
    else:
        OUTPUT.write_text(text)
    print('Checked all six profiles, exact conditional bounds and synthetic conformance fixtures.')


if __name__ == '__main__':
    main()
