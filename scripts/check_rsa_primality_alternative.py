#!/usr/bin/env python3
"""Time an UNSELECTED exact-primality check on published RSA TEST keys.

Install the optional research-audit extra first. This is a local comparison,
not a standardized resource report and not a change to challenge generation.
"""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_rsa_v5 import exact_prime
from crucible import rsa_v5


def measure(samples):
    path = ROOT / 'docs/evidence/rsa-v5-20261130.json'
    raw = path.read_bytes()
    receipt = json.loads(raw)
    if receipt['implementation_sha256'] != rsa_v5.IMPLEMENTATION_SHA256:
        raise ValueError('Conformance inputs belong to a different implementation')
    rows = []
    for key in receipt['public_test_keys']:
        if key['stage'] not in (1, 30, 40, 50):
            continue
        factors = [int(key[name], 16) for name in ('p', 'q')]
        timings = []
        for _ in range(samples):
            start = time.perf_counter()
            accepted = all(exact_prime(value) for value in factors)
            elapsed = time.perf_counter() - start
            if not accepted:
                raise ValueError('A published test factor failed the audit')
            timings.append(elapsed)
        rows.append({'stage': key['stage'],
                     'modulus_bits': (factors[0]*factors[1]).bit_length(),
                     'seconds_for_both_factors': timings,
                     'median_seconds': statistics.median(timings)})
    return {
        'format': 'crucible-rsa-primality-comparison-v1',
        'selected_for_keygen': False,
        'scope': 'Same published test key per stage; repeated exact validation only. '
                 'Not a distributional timing study, resource curve or latency guarantee. '
                 'No key generation, encapsulation or decapsulation is timed.',
        'machine': {'system': platform.system(), 'release': platform.release(),
                    'architecture': platform.machine(), 'python': platform.python_version()},
        'verifier': {'python_flint': '0.9.0', 'flint': '3.6.0'},
        'sources': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (path, Path(__file__), ROOT/'scripts/check_rsa_v5.py')},
        'samples_per_key': samples, 'measurements': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=3, choices=range(1, 11))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = measure(args.samples)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({'stages': len(result['measurements']),
                      'samples_per_key': args.samples, 'selected_for_keygen': False}))
