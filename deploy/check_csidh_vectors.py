"""Cross-check CSIDH against the independent full-point fixtures before packaging.

Run as python3 -B -m deploy.check_csidh_vectors --producer PATH.
The deterministic build lives in a temporary directory. The release worker
is built separately with system randomness and fresh exchange checks.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from scripts import build_csidh_worker as worker

# countableclouds/crucible-kems at b3fc5208a527f40e0aac619d5ea7945ed159d7ca.
FIXTURES = {
    'conformance.c': '140647b94a03778ab3c3ea5f8b19f316a8cf5b87c75767dacfa8a2ef6b2325de',
    'vectors.json': 'db3db935901c91f2dcdd13b37e529914d4c5dd209ba57f70749c27237c04dc8c',
}


def load_cases(producer):
    root = producer / 'tests' / 'fixtures' / 'csidh'
    for name, expected in FIXTURES.items():
        if worker.digest(root / name) != expected:
            raise ValueError(f'Unexpected CSIDH conformance input {name}')
    cases = json.loads((root / 'vectors.json').read_bytes())
    profiles = json.loads(worker.PROFILES.read_bytes())['profiles']
    for size, case, profile in zip(range(11, 75), cases, profiles, strict=True):
        keys = ('n', 'last_prime', 'p')
        if case['n'] != size or any(case[key] != profile[key] for key in keys):
            raise ValueError(f'CSIDH field mismatch at n={size}')
    return root / 'conformance.c', cases


def verify(producer, dependency=None):
    harness, cases = load_cases(producer)
    _, flags, _ = worker._openssl(dependency)
    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(scratch) / 'conformance'
        subprocess.run([
            os.getenv('CC', 'cc'), '-std=c11', '-O3', '-Wall', '-Wextra', '-Werror',
            '-DRAND_priv_bytes=csidh_test_random', '-I', str(worker.SOURCE),
            str(worker.SOURCE / 'csidh_adapter.c'), str(harness), *flags, '-o', str(binary)
        ], check=True, timeout=90)
        for case in cases:
            n = str(case['n'])
            expected = [hashlib.sha256(bytes.fromhex(case[key])).hexdigest()
                        for key in ('pk', 'sk', 'ct', 'key')]
            result = subprocess.check_output([str(binary), n, case['p'][2:]], text=True,
                                             stdin=subprocess.DEVNULL, timeout=30)
            if result.splitlines() != expected:
                raise ValueError(f'CSIDH vector mismatch at n={n}')
    return {'profiles': len(cases), 'matching_outputs': 4 * len(cases), 'fixtures': FIXTURES}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--producer', type=Path, required=True)
    cli.add_argument('--dependency', type=Path, help='Pinned Linux OpenSSL receipt for qualification')
    print(json.dumps(verify(**vars(cli.parse_args())), sort_keys=True))
