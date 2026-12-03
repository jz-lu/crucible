#!/usr/bin/env python3
"""Finite conformance evidence for the elliptic-curve foundation.

The public certificates prove arithmetic facts. These checks do not prove CDH
hardness, a SHA-256 modeling premise, or correctness of every execution path.
Run check_ec_parameters.py with Sage for independent point counts/arithmetic.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import ec_compressed as ec

OUTPUT = ROOT / 'docs/evidence/ec-note-20261203.json'


def wire(row, point):
    x, y = point
    return bytes([2 + (y % 2)]) + x.to_bytes((row['p'].bit_length()+7)//8, 'big')


def framed_key(profile, row, public, ciphertext, shared):
    parameters = json.dumps({k: row[k] for k in ('p', 'a', 'b', 'q', 'g')},
                            sort_keys=True, separators=(',', ':')).encode()
    fields = [profile.encode(), parameters, public, ciphertext, wire(row, shared)]
    framed = b'crucible/ec-compressed-v2/shared-secret\x00' + b''.join(
        len(value).to_bytes(4, 'big') + value for value in fields)
    return hashlib.sha256(framed).digest(), len(framed)


def build():
    result = {'format': 'crucible-ec-foundation-check-v1',
              'scope': 'Exact certificate checks, parameter-grid identities and finite Python-adapter conformance; no hardness, random-oracle transfer, native performance or all-input code proof.',
              'sources': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in (
                  'crucible/ec_compressed.py', 'crucible/ec_parameters.json',
                  'scripts/generate_ec_parameters.py')}, 'profiles': []}
    for row in ec._parameters():
        tier, p, q = (row[k] for k in ('tier', 'p', 'q'))
        profile = f'ec-compressed-v2-tier-{tier}'
        # Integer comparisons avoid using rounded display exponents as proofs.
        bits = 17 + (240*(tier-1)+48)//49
        assert p.bit_length() == bits
        assert q**49 >= 1 << (16*49+240*(tier-1))
        assert row['g'][1] == min(row['g'][1], p-row['g'][1])
        for x in range(row['g'][0]):
            rhs = (x*x*x+row['a']*x+row['b']) % p
            assert rhs == 0 or pow(rhs, (p-1)//2, p) == p-1
        checked = []
        for x, r in ((1, 1), (1, q-1), (q-1, 1), (q-1, q-1), (17, 29)):
            with patch.object(ec.secrets, 'randbelow', side_effect=[x-1, r-1]) as draw:
                public, private = ec.keygen(profile)
                ciphertext, key = ec.encapsulate(profile, public)
            assert draw.call_count == 2
            assert all(call.args == (q-1,) for call in draw.call_args_list)
            assert private.scalar == x
            assert ec.decapsulate(profile, private, ciphertext) == key
            shared = ec._mul(p, row['a'], tuple(row['g']), x*r % q)
            expected, frame_bytes = framed_key(profile, row, public, ciphertext, shared)
            assert key == expected
            point_bytes = 1+(bits+7)//8
            assert len(public) == len(ciphertext) == point_bytes
            checked.append({'private_scalar': x, 'ephemeral_scalar': r,
                            'transcript_sha256': hashlib.sha256(public+ciphertext+key).hexdigest()})
        result['profiles'].append({'id': profile, 'field_bits': bits, 'group_order': q,
                                   'point_bytes': point_bytes, 'kdf_input_bytes': frame_bytes,
                                   'full_nonzero_scalar_range': True, 'fixtures': checked})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    result = build()
    if args.check:
        if json.loads(OUTPUT.read_text()) != result:
            raise SystemExit('Elliptic-curve foundation evidence differs')
    else:
        OUTPUT.write_text(json.dumps(result, indent=2)+'\n')
    print('All 50 certified profiles, full-range sampler bounds and 250 framed-key fixtures agree.')


if __name__ == '__main__':
    main()
