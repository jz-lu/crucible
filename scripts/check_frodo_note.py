#!/usr/bin/env python3
"""Bounded arithmetic and source-conformance checks for the Frodo foundation.

No probability of concrete SHAKE failure, hardness premise, native performance,
or all-input implementation correctness is established by these finite checks.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import lattice_frodo_v3 as frodo
from scripts import lattice_calibrate_frodo as certificate

OUTPUT = ROOT / 'docs/evidence/frodo-note-20261203.json'


def domains(n):
    """Exact input domains of one fixed-profile honest exchange, in bytes."""
    return {
        'public-seed': (16, b''), 'matrix-row': (18, b''),
        'key-noise': (33, b'\x5f'), 'encapsulation-noise': (33, b'\x96'),
        'public-key-hash': (16 + 15*n, b''), 'key-and-coins': (64, b''),
        'final-key': (15*n + 168, b''),
    }


def require_disjoint_domains(rows):
    for left, (width, prefix) in rows.items():
        for right, (other_width, other_prefix) in rows.items():
            if left >= right or width != other_width:
                continue
            if prefix.startswith(other_prefix) or other_prefix.startswith(prefix):
                raise ValueError(f'Overlapping SHAKE input domains: {left}, {right}')


def independent_sample(raw):
    return [(-1 if w & 1 else 1) * sum(c < (w >> 1) for c in certificate.CDF)
            for (w,) in struct.iter_unpack('<H', raw)]


def independent_unpack(raw, count):
    value = int.from_bytes(raw, 'big')
    return [(value >> (15*(count-i-1))) & 32767 for i in range(count)]


def equation_fixture(n):
    """Reconstruct the integer residual independently of decapsulation."""
    key_coins, coins = bytes(range(64)), bytes(range(48))
    pk, sk = frodo.keygen_dimension(n, key_coins)
    ct, key = frodo.encapsulate_dimension(n, pk, coins)
    shake = lambda value, count: hashlib.shake_128(value).digest(count)
    sample = independent_sample(shake(b'\x5f' + key_coins[16:48], 32*n))
    s = [[sample[j*n+i] for j in range(8)] for i in range(n)]
    e = [sample[8*n+8*i:8*n+8*i+8] for i in range(n)]
    seed = shake(shake(pk, 16) + coins, 48)[:32]
    sample = independent_sample(shake(b'\x96' + seed, 16*(2*n+8)))
    sp = [sample[i*n:(i+1)*n] for i in range(8)]
    ep = [sample[8*n+i*n:8*n+(i+1)*n] for i in range(8)]
    epp = [sample[16*n+8*i:16*n+8*i+8] for i in range(8)]
    bp_flat = independent_unpack(ct[:15*n], 8*n)
    bp = [bp_flat[i*n:(i+1)*n] for i in range(8)]
    c = independent_unpack(ct[15*n:15*n+120], 64)
    message = int.from_bytes(coins[:16], 'little')
    residuals = []
    for i in range(8):
        for j in range(8):
            encoded = ((message >> (2*(8*i+j))) & 3)*8192
            residual = sum(sp[i][k]*e[k][j] - ep[i][k]*s[k][j] for k in range(n)) + epp[i][j]
            recovered = (c[8*i+j] - sum(bp[i][k]*s[k][j] for k in range(n))) % 32768
            assert recovered == (encoded + residual) % 32768
            residuals.append(residual)
    assert frodo.decapsulate_dimension(n, sk, ct) == key
    return {'n': n, 'integer_residual_equalities': 64,
            'max_absolute_residual': max(map(abs, residuals)), 'honest_agreement': True}


def trace_fixture(n):
    """Check actual honest call sites, including consistent re-encryption."""
    expected = domains(n)
    original, calls = frodo._shake, []

    def traced(value, length):
        roles = [name for name, (width, prefix) in expected.items()
                 if len(value) == width and value.startswith(prefix)]
        assert len(roles) == 1, 'An implementation SHAKE call has an undeclared domain'
        calls.append((roles[0], value, length))
        return original(value, length)

    with patch.object(frodo, '_shake', traced):
        pk, sk = frodo.keygen_dimension(n, bytes(range(64)))
        ct, key = frodo.encapsulate_dimension(n, pk, bytes(range(48)))
        before_decapsulation = len(calls)
        assert frodo.decapsulate_dimension(n, sk, ct) == key
    first_calls = calls[:before_decapsulation]
    for name, words in [('key-noise', 16*n), ('encapsulation-noise', 16*n+64)]:
        selected = [c for c in first_calls if c[0] == name]
        assert len(selected) == 1 and selected[0][2] == 2*words
        index = first_calls.index(selected[0])
        assert selected[0][1] not in {c[1] for c in first_calls[:index]}
    repeated = [c for c in calls[before_decapsulation:] if c[0] == 'encapsulation-noise']
    assert repeated == [c for c in first_calls if c[0] == 'encapsulation-noise']
    assert {name for name, _, _ in first_calls} == set(expected)
    return {'n': n, 'fresh_key_noise_calls': 1, 'fresh_encapsulation_noise_calls': 1,
            'reencryption_reuses_same_noise_input': True,
            'roles': {name: {'input_bytes': width, 'prefix_hex': prefix.hex()}
                      for name, (width, prefix) in expected.items()}}


def build():
    assert frodo.DIMENSIONS == tuple(range(8, 641, 8))
    for n in frodo.DIMENSIONS:
        require_disjoint_domains(domains(n))
        manifest = frodo.get_manifest(f'frodo-lwe-v3-tier-{n//8}')
        assert manifest['encoding']['public_key_bytes'] == 16+15*n
        assert manifest['encoding']['ciphertext_bytes'] == 15*n+152
    words = b''.join(w.to_bytes(2, 'little') for w in range(65536))
    assert Counter(frodo.sample_words(words)) == Counter(independent_sample(words)) == certificate.distribution()
    rows = [certificate.correctness_certificate(n) for n in frodo.DIMENSIONS]
    assert rows[0]['bound'] == '0'
    assert all(row['bound_exponent'] >= 133 for row in rows[1:])
    assert rows[-1]['bound_exponent'] == 133
    fixture_path = ROOT / 'tests/fixtures/frodo-research-anchor.json'
    vector = json.loads(fixture_path.read_text())
    pk, sk = frodo.keygen_dimension(640, bytes.fromhex(vector['keygen_randomness']))
    ct, key = frodo.encapsulate_dimension(640, pk, bytes.fromhex(vector['encaps_randomness']))
    assert (pk.hex(), sk.value.hex(), ct.hex(), key.hex()) == (vector['pk'], vector['sk'], vector['ct'], vector['ss'])
    paths = ['crucible/lattice_frodo_v3.py', 'scripts/lattice_calibrate_frodo.py',
             'scripts/check_frodo_note.py', 'tests/fixtures/frodo-research-anchor.json']
    return {'format': 'crucible-frodo-foundation-evidence-v1',
            'scope': 'Exact finite arithmetic, bounded equation fixtures and SHAKE call-domain checks. Not a proof of concrete SHAKE rare-event behavior, hardness, native-code refinement or performance.',
            'registered_domains_checked': 80, 'sampler_words_checked': 65536,
            'certificates': rows,
            'equation_fixtures': [equation_fixture(n) for n in (8, 16, 64)],
            'call_traces': [trace_fixture(n) for n in (8, 16, 640)],
            'published_anchor_fixture_matches': True,
            'source_sha256': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in paths}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    rendered = json.dumps(build(), indent=2, sort_keys=True) + '\n'
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text() != rendered:
            raise SystemExit('Frodo evidence differs; inspect before regenerating.')
    else:
        OUTPUT.write_text(rendered)
    print('Checked 80 domains/certificates, 65536 sampler words, 192 residual identities, three honest call traces and the published-anchor fixture.')


if __name__ == '__main__':
    main()
