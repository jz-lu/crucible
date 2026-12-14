"""Build one isolated QFESTA worker outside the website process.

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
SOURCE = ROOT / 'scripts' / 'qfesta'
BUILD = ROOT / '.local' / 'qfesta'
PROFILES = ROOT / 'crucible' / 'data' / 'qfesta_profiles.json'
SOURCES = ('ce_kem.h',
           'qfesta_adapter.c',
           'qfesta_codec.h',
           'qfesta_coins.h',
           'qfesta_curve.h',
           'qfesta_field.h',
           'qfesta_norm.h',
           'qfesta_radical.h',
           'qfesta_tables.h',
           'qfesta_theta.h',
           'settings.json',
           'specification.txt',
           'worker.c')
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
            raise RuntimeError('QFESTA requires OpenSSL 3 libcrypto')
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


def check_exchanges(binary):
    profiles = json.loads(PROFILES.read_bytes())
    settings = json.loads((SOURCE / 'settings.json').read_bytes())
    if len(settings) != 32 or len(profiles['profiles']) != len(settings):
        raise RuntimeError('Expected the complete 32-level route')
    for row, setup in zip(profiles['profiles'], settings):
        scale = row['scale']
        prime = int(setup['p'])
        e = setup['a']
        f, s = (prime.bit_length() + 7) // 8, (e + 7) // 8
        if setup['scale'] != scale or e != 3 * (scale + 2):
            raise RuntimeError('QFESTA setting mismatch')
        frame = subprocess.run([str(binary), f'{scale:03}{f:02}{s:02}'], check=True, timeout=14,
                               stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                               env={'PATH': '/usr/bin:/bin'}).stdout
        size = 2 * f + 3 * s
        if len(frame) != 73 + 3 * size or frame[:8] != b'QFK1' + bytes([scale, f, s, 1]):
            raise RuntimeError(f'QFESTA exchange failed at scale {scale}')
        public = frame[8:16 + size]
        ciphertext = frame[16 + size:-49]
        for kind, data in enumerate((public, ciphertext), 1):
            expected = b'QFS\x01' + bytes([kind, scale]) + e.to_bytes(2, 'big')
            if data[:8] != expected or len(data) != 8 + kind * size:
                raise RuntimeError('Noncanonical QFESTA exchange header')
            for off in range(8, len(data), size):
                if any(int.from_bytes(data[j:j+f], 'big') >= prime for j in (off, off+f)):
                    raise RuntimeError('Noncanonical QFESTA field component')
    return len(settings)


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
                        str(SOURCE / 'worker.c'), str(SOURCE / 'qfesta_adapter.c'),
                        *flags, *link, '-o', str(binary)], check=True, timeout=90)
        if pinned:
            if not 0 < binary.stat().st_size <= 6 * 1024 * 1024:
                raise RuntimeError('Worker exceeds the reviewed release size limit')
            dynamic = subprocess.check_output(['readelf', '-dW', binary], text=True, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
            needed = set(re.findall(r'\(NEEDED\).*?\[([^\]]+)\]', dynamic))
            if not needed or not needed <= {'libc.so.6', 'libdl.so.2', 'libpthread.so.0'}:
                raise RuntimeError('Unexpected dynamic dependency in QFESTA worker')
        count = check_exchanges(binary)
        if (hashes != {name: digest(SOURCE / name) for name in SOURCES}
                or profiles_hash != digest(PROFILES)
                or (pinned and (version, flags, pinned) != _openssl(dependency))):
            raise RuntimeError('QFESTA inputs changed during the build')
        receipt = {'format': 'crucible-qfesta-worker-v1', 'libcrypto': version,
                   'sources': hashes, 'worker_sha256': digest(binary),
                   'profiles_sha256': profiles_hash, 'checked': count}
        if pinned:
            receipt.update(static_dependency=pinned)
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
    print('QFESTA worker verified', receipt['checked'], 'exchanges.', receipt['worker_sha256'])
