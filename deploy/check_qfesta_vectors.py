"""Qualify the QFESTA Split adapter against all 32 frozen synthetic transcripts."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from scripts import build_qfesta_worker as worker


FIXTURES = {
    'kat.py': '8012ffd556ab17c02c5d30cfbebeaa34d0f355edeef6379a3bd7e925b099cc69',
    'kat_driver.c': 'e5cd91a0f55040268d6a05a842eb2c2c243ede80c99f1898c7dcb5ce2e88769e',
    'kat-sha256.json': '12f05b118579d4d550190e1f006502131e904b020b3eccba0246d10b6976ba7b',
}


def check_inputs(producer):
    cases = producer / 'tests/fixtures/qfesta'
    construction = producer / 'schemes/qfesta-kem/constructions/qfesta-split-v1'
    for name, expected in FIXTURES.items():
        if worker.digest(cases / name) != expected:
            raise ValueError(f'QFESTA fixture changed: {name}')
    files = {'ce_kem.h': producer / 'evaluation/kemkit/ce_kem.h',
             'settings.json': construction / 'setup/settings.json',
             'specification.txt': construction / 'specification.txt'}
    for name in worker.SOURCES:
        if name == 'worker.c':
            continue  # The website owns the process wrapper.
        path = files.get(name, producer / 'implementations' / name)
        if worker.digest(path) != worker.digest(worker.SOURCE / name):
            raise ValueError(f'QFESTA producer and website disagree: {name}')
    return cases


def verify(producer, dependency=None):
    cases = check_inputs(producer)
    _, flags, _ = worker._openssl(dependency)
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / 'kat'
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I', str(worker.SOURCE), str(cases / 'kat_driver.c'), *flags, '-o', str(binary)],
                       check=True, timeout=120)
        # The pinned harness checks each digest before emitting its synthetic rows.
        output = subprocess.check_output([sys.executable, '-I', '-B', str(cases / 'kat.py'), str(binary)],
                                         stdin=subprocess.DEVNULL, timeout=180)
    scales = [row['scale'] for row in json.loads(worker.PROFILES.read_bytes())['profiles']]
    if len(scales) != 32 or [row['scale'] for row in json.loads(output)] != scales:
        raise ValueError('Incomplete or reordered QFESTA transcript set')
    return {'profiles': len(scales), 'fixtures': FIXTURES}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--producer', required=True, type=Path)
    parser.add_argument('--dependency', type=Path, help='Pinned Linux OpenSSL receipt for qualification')
    print(json.dumps(verify(**vars(parser.parse_args())), sort_keys=True))
