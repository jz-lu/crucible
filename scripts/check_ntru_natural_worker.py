#!/usr/bin/env python3
"""Check an explicit, unadmitted natural NTRU worker without changing runtime pins.

Only a locally built candidate is accepted. Synthetic keys stay in memory. The
receipt reports conformance observations, never admission or a security level.
"""
from __future__ import annotations

import argparse
import hashlib
from itertools import combinations, product
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import ntru_reference as reference
from scripts import build_ntru_linux as builder

FIXTURE_SHA256 = '10f336fe72301ec0e166f4faac233a015a03b43ffdeb46cf65d62f103eef7cc5'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate(worker, manifest):
    record = json.loads(builder.bounded_bytes(manifest, 2 * 1024**2))
    spec = builder.FAMILIES['natural']
    expected = {
        'upstream_archive_sha256': builder.ARCHIVE_SHA256,
        'parameters_file_sha256': spec['parameters_sha256'],
        'worker_source_sha256': spec['worker_sha256'],
        'adapted_core_sha256': builder.CORE_SHA256,
    }
    require(all(record.get(k) == v for k, v in expected.items()),
            'Build receipt does not identify the exact natural construction')
    if record.get('format') == 'crucible-ntru-linux-candidate-v1':
        require(record.get('scheme_id') == 'sntrup' and record.get('version') == '4',
                'Candidate identifies a different construction')
        require(record.get('platform') == {'system': platform.system(), 'machine': platform.machine()}
                == {'system': 'Linux', 'machine': 'x86_64'}, 'Candidate platform mismatch')
        require(record.get('build_script_sha256') == sha(ROOT / 'scripts/build_ntru_linux.py'),
                'Linux candidate recipe changed')
    elif record.get('format') == 'crucible-ntru-natural-build-v1':
        require((platform.system(), platform.machine()) == ('Darwin', 'arm64'),
                'Original candidate must run on its macOS ARM64 platform')
        require(record.get('build_script_sha256') == sha(ROOT / 'scripts/build_ntru_natural.py'),
                'macOS candidate recipe changed')
    else:
        raise ValueError('Unknown candidate build receipt')
    identity = hashlib.sha256(builder.bounded_bytes(worker, 16 * 1024**2)).hexdigest()
    require(record.get('worker_sha256') == identity, 'Candidate binary differs from build receipt')
    parameters = ROOT / 'crucible/data/ntru_natural_profiles.json'
    profiles = json.loads(builder.checked_file(parameters, spec['parameters_sha256'], 2 * 1024**2))['profiles']
    builder.checked_file(ROOT / 'scripts/native/ntru_frontier_worker.c', spec['worker_sha256'], 1024**2)
    builder.checked_file(ROOT / 'crucible/ntru_reference.py', builder.REFERENCE_SHA256, 1024**2)
    builder.checked_file(ROOT / 'tests/fixtures/sntrup653-kat.json', FIXTURE_SHA256, 1024**2)
    require(len(profiles) == 18 and [r['tier'] for r in profiles] == list(range(1, 19)),
            'Candidate parameter inventory differs')
    return profiles, identity


def run(worker, configuration, operation, payload, expected_size=None):
    result = subprocess.run([str(worker), str(configuration), operation], input=payload,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15,
        env={'PATH': '/usr/bin:/bin'}, close_fds=True)
    if expected_size is None:
        require(result.returncode != 0 and result.stdout == b'', 'Malformed native request was not rejected')
    else:
        require(result.returncode == 0 and len(result.stdout) == expected_size,
                'Native operation failed or returned an unexpected length')
    return result.stdout


def check(worker, manifest):
    worker = worker.absolute()
    profiles, identity = candidate(worker, manifest)
    rows = []
    for row in profiles:
        configuration, p, q, w = (row[k] for k in ('tier', 'p', 'q', 'w'))
        n = (p + 3) // 4
        pklen = reference.encoded_length(p, q)
        sklen = 3 * n + pklen + 32
        ctlen = reference.encoded_length(p, (q + 2) // 3) + 32
        counts = dict(keys=0, encapsulations=0, chosen_inputs=0, implicit_rejections=0,
                      malformed_requests=0, short_samples=0, generated_instances=0)
        for _ in range(3):
            keys = run(worker, configuration, 'keygen', b'', pklen + sklen)
            pk, sk = keys[:pklen], keys[pklen:]
            f = reference.small_decode(sk[:n], p)
            require(all(x in (-1, 0, 1) for x in f) and sum(x != 0 for x in f) == w,
                    'Native private key has the wrong coefficient support')
            require(sk[2*n:2*n+pklen] == pk, 'Private key does not retain its public key')
            counts['keys'] += 1
            for _ in range(3):
                encapsulation = run(worker, configuration, 'encapsulate', pk, ctlen + 32)
                ct, key = encapsulation[:ctlen], encapsulation[ctlen:]
                require(run(worker, configuration, 'decapsulate', sk + ct, 32) == key
                        == reference.decapsulate(p, q, w, sk, ct),
                        'Native and independent honest decapsulation disagree')
                counts['encapsulations'] += 1
                modified = ct[:-1] + bytes([ct[-1] ^ 1])
                rejected = run(worker, configuration, 'decapsulate', sk + modified, 32)
                require(rejected != key and rejected == reference.decapsulate(p, q, w, sk, modified),
                        'Native and independent implicit rejection disagree')
                counts['implicit_rejections'] += 1
            # Independent encapsulation, including every one of the first
            # configuration's 40 inputs. Other configurations use three
            # specified supports, not a claim to exhaustive coverage.
            inputs = []
            if configuration == 1:
                for support in combinations(range(p), w):
                    for signs in product((-1, 1), repeat=w):
                        r = [0] * p
                        for i, sign in zip(support, signs):
                            r[i] = sign
                        inputs.append(r)
            else:
                for offset in range(3):
                    r = [0] * p
                    for i in range(w):
                        r[(2*i + offset) % p] = 1 if (i + offset) % 2 else -1
                    inputs.append(r)
            for r in inputs:
                ct, key = reference.hide(p, q, w, pk, r)
                require(run(worker, configuration, 'decapsulate', sk + ct, 32) == key
                        == reference.decapsulate(p, q, w, sk, ct),
                        'Independent chosen-input ciphertext did not decapsulate')
                counts['chosen_inputs'] += 1
            for operation, payload in [('keygen', b'x'), ('encapsulate', pk[:-1]),
                    ('encapsulate', pk+b'x'), ('decapsulate', sk+ct[:-1]),
                    ('decapsulate', sk+ct+b'x'), ('unknown-operation', b'')]:
                run(worker, configuration, operation, payload)
                counts['malformed_requests'] += 1
        for _ in range(10):
            r = reference.small_decode(run(worker, configuration, 'sample-short', b'', n), p)
            require(all(x in (-1, 0, 1) for x in r) and sum(x != 0 for x in r) == w,
                    'Native sampler left its exact support')
            counts['short_samples'] += 1
        generated = run(worker, configuration, 'generate', b'', pklen + ctlen + 64)
        require(generated[-64:-32] == generated[-32:], 'Native instance honest agreement failed')
        counts['generated_instances'] += 1
        rows.append({'configuration': configuration, 'p': p, 'q': q, 'w': w, 'checks': counts})
    fixture = ROOT / 'tests/fixtures/sntrup653-kat.json'
    vectors = json.loads(builder.checked_file(fixture, FIXTURE_SHA256, 1024**2))['vectors']
    require(len(vectors) == 3, 'Published endpoint fixture inventory differs')
    for vector in vectors:
        key = run(worker, 18, 'decapsulate', bytes.fromhex(vector['sk']) + bytes.fromhex(vector['ct']), 32)
        require(key.hex() == vector['ss'].lower(), 'Published endpoint vector disagrees')
    for value in ('0', '19', 'x', '1x'):
        run(worker, value, 'keygen', b'')
    require(sha(worker) == identity, 'Candidate binary changed during checks')
    sources = ['scripts/check_ntru_natural_worker.py', 'scripts/build_ntru_linux.py',
               'scripts/build_ntru_natural.py', 'scripts/native/ntru_frontier_worker.c',
               'crucible/data/ntru_natural_profiles.json', 'crucible/ntru_reference.py',
               'tests/fixtures/sntrup653-kat.json']
    return {'format': 'crucible-ntru-natural-conformance-v1', 'scheme_id': 'sntrup', 'version': '4',
            'platform': {'system': platform.system(), 'machine': platform.machine()},
            'worker_sha256': identity, 'build_manifest_sha256': sha(manifest),
            'sources_sha256': {path: sha(ROOT / path) for path in sources},
            'configurations': rows, 'published_endpoint_vectors': len(vectors),
            'invalid_configuration_rejections': 4, 'conformance': 'passed', 'admitted': False,
            'scope': 'Exact candidate conformance with independent arithmetic and published vectors. '
                     'Finite tests do not prove sampler distributions, all-input correctness, constant time, '
                     'security, scientific admission or suitability of the build for deployment.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    require(not args.receipt.exists(), 'Use a new receipt path; preserve earlier evidence')
    result = check(args.worker, args.manifest)
    with args.receipt.open('x') as output:
        json.dump(result, output, sort_keys=True, indent=2)
        output.write('\n')
    print(json.dumps({'conformance': 'passed', 'configurations': len(result['configurations']),
                      'platform': result['platform'], 'admitted': False}))


if __name__ == '__main__':
    main()
