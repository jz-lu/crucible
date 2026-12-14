"""Build one isolated CSIDH worker outside the website process.

Local builds use the system's OpenSSL 3. Linux candidates must use the pinned
static dependency built with the matching crucible-kems source checkout.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts' / 'csidh'
BUILD = ROOT / '.local' / 'csidh'
PROFILES = ROOT / 'crucible' / 'data' / 'csidh_profiles.json'
SOURCES = ('ce_kem.h', 'csidh_adapter.c', 'worker.c', 'specification.txt')
OPENSSL = '3.6.3'
ARCHIVE = '243a86649cf6f23eeb6a2ff2456e09e5d77dd9018a54d3d96b0c6bdd6ba6c7f1'
BUILDER = 'cbcb61d4eebbad568b58205d8efac79dcd451c274abe0f4c2519353a2b3e4d76'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _openssl(dependency):
    """Use only the two standard include paths and static library of this build."""
    if dependency is None:
        version = subprocess.check_output(['pkg-config', '--modversion', 'libcrypto'], text=True).strip()
        if not version.startswith('3.'):
            raise RuntimeError('CSIDH requires OpenSSL 3 libcrypto')
        flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'libcrypto'], text=True)
        return version, shlex.split(flags), None

    dependency = Path(dependency).resolve()
    root = dependency.parent
    lib = root / 'build/libcrypto.a'
    includes = [root / 'build/include', root / f'source/openssl-{OPENSSL}/include']
    info = json.loads(dependency.read_bytes())
    if (platform.system() != 'Linux' or platform.machine() not in ('aarch64', 'x86_64')
            or info.get('format') != 'crucible-dependency-build-v1'
            or info.get('builder_sha256') != BUILDER or info.get('source_archive_sha256') != ARCHIVE
            or info.get('source_version') != OPENSSL or info.get('library') != str(lib)
            or info.get('includes') != [str(p) for p in includes]
            or any(not p.is_dir() or p.resolve() != p for p in includes)
            or lib.resolve() != lib or not lib.is_file() or digest(lib) != info.get('library_sha256')):
        raise RuntimeError('Expected a pinned Linux libcrypto build from crucible-kems')
    inputs = {'archive_sha256': ARCHIVE, 'builder_sha256': BUILDER,
              'library_sha256': info['library_sha256'], 'machine': platform.machine()}
    flags = ['-I' + str(p) for p in includes] + [str(lib), '-ldl', '-pthread']
    return OPENSSL, flags, inputs


def check_exchanges(binary, full=False):
    rows = json.loads(PROFILES.read_bytes())['profiles']
    if [r['n'] for r in rows] != list(range(11, 75)):
        raise RuntimeError('CSIDH prime-count range changed')
    chosen = rows if full else [rows[0], rows[-1]]
    for row in chosen:
        size, p = row['n'], int(row['p'], 16)
        width = (p.bit_length() + 7) // 8
        frame = subprocess.run([str(binary), f'{size:02}{width:02}'], check=True, timeout=12,
                               stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                               env={'PATH': '/usr/bin:/bin'}).stdout
        if len(frame) != 39 + 2*width or frame[:7] != b'CSK1' + bytes([size, width, 1]):
            raise RuntimeError(f'CSIDH worker exchange failed for n={size}')
        for data in (frame[7:7+width], frame[7+width:-32]):
            coefficient = int.from_bytes(data, 'little')
            if coefficient >= p or coefficient in (2, p-2):
                raise RuntimeError(f'Invalid CSIDH coefficient for n={size}')
    return len(chosen)


def build(output=BUILD, *, dependency=None):
    """Install the tested binary and its source receipt. A stale pair fails closed."""
    output.mkdir(mode=0o700, exist_ok=True, parents=True)
    hashes = {name: digest(SOURCE / name) for name in SOURCES}
    version, flags, pinned = _openssl(dependency)
    profiles_hash = digest(PROFILES)
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        binary = Path(scratch) / 'worker'
        # Static libcrypto adds a large symbol table. Link the exact release
        # binary before any size, dependency, exchange or receipt checks.
        link = ['-Wl,--strip-all'] if pinned else []
        subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-O3', '-Wall', '-Wextra', '-Werror',
                        str(SOURCE / 'worker.c'), str(SOURCE / 'csidh_adapter.c'),
                        *flags, *link, '-o', str(binary)], check=True, timeout=90)
        if pinned:
            if not 0 < binary.stat().st_size <= 6 * 1024 * 1024:
                raise RuntimeError('Worker exceeds the reviewed release size limit')
            dynamic = subprocess.check_output(['readelf', '-dW', binary], text=True, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
            needed = set(re.findall(r'\(NEEDED\).*?\[([^\]]+)\]', dynamic))
            if not needed or not needed <= {'libc.so.6', 'libdl.so.2', 'libpthread.so.0'}:
                raise RuntimeError('Unexpected dynamic dependency in CSIDH worker')
        count = check_exchanges(binary, full=pinned is not None)
        if (hashes != {name: digest(SOURCE / name) for name in SOURCES}
                or profiles_hash != digest(PROFILES)
                or (pinned and (version, flags, pinned) != _openssl(dependency))):
            raise RuntimeError('CSIDH inputs changed during the build')
        receipt = {'format': 'crucible-csidh-worker-v1', 'libcrypto': version,
                   'sources': hashes, 'worker_sha256': digest(binary)}
        if pinned:
            receipt.update(static_dependency=pinned, profiles_sha256=profiles_hash, checked=count)
        metadata = Path(scratch) / 'receipt.json'
        metadata.write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
        binary.replace(output / 'worker')
        metadata.replace(output / 'receipt.json')
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=BUILD)
    parser.add_argument('--dependency', type=Path, help='Pinned Linux OpenSSL build receipt (artifact.json)')
    args = parser.parse_args()
    receipt = build(args.output, dependency=args.dependency)
    print('CSIDH worker verified', receipt.get('checked', 2), 'exchanges.', receipt['worker_sha256'])
