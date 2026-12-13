"""One disposable CSIDH-KEM exchange per research challenge."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode

from . import pq_native

SCHEME_ID = 'csidh-kem'
SCHEME_VERSION = 'csidh-action-v1'
# Exact native-v1 definition, implementation and 64 ordered profile mappings.
# A future measurement source change needs a corresponding website review.
RESOURCE_BINDING_SHA256 = '4d0ef331798e901bbf6740eebe0c914d749bc55231cadf40005f3ef524f973c9'
ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / '.local/csidh'
_NATIVE = ('ce_kem.h', 'csidh_adapter.c', 'worker.c', 'specification.txt')
_SOURCES = ('crucible/csidh.py', 'crucible/pq_native.py', 'crucible/data/csidh_profiles.json',
            'crucible/data/csidh_specification.json', 'scripts/build_csidh_worker.py',
            *(f'scripts/csidh/{name}' for name in _NATIVE))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


_FILES = {name: _sha(ROOT / name) for name in _SOURCES}
IMPLEMENTATION_SHA256 = _FILES['crucible/csidh.py']
_TABLE = json.loads((ROOT / 'crucible/data/csidh_profiles.json').read_bytes())
_SPEC = json.loads((ROOT / 'crucible/data/csidh_specification.json').read_bytes())
_CONFIGS = {f"csidh-n{row['n']}": row for row in _TABLE['profiles']}
if (_TABLE['scheme'] != SCHEME_ID or _TABLE['release'] != SCHEME_VERSION
        or [row['n'] for row in _TABLE['profiles']] != list(range(11, 75))
        or len({row['configuration'] for row in _CONFIGS.values()}) != 64
        or _TABLE['specification_sha256'] != _FILES['scripts/csidh/specification.txt']
        or _TABLE['header_sha256'] != _FILES['scripts/csidh/ce_kem.h']
        or _TABLE['adapter_sha256'] != _FILES['scripts/csidh/csidh_adapter.c']):
    raise RuntimeError('CSIDH source or profile table differs from its registered construction')

SIZE_PARAMETER = {'name': 'Odd primes', 'meaning': 'Number of odd primes in the group order',
                  'symbol': 'n', 'unit': 'primes', 'mapping': _SPEC['parameters']['mapping'],
                  'comparison_scope': 'scheme-version'}


def artifact_manifest():
    artifact = {'format': 'crucible-csidh-artifact-v1', 'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION,
                'specification_sha256': _TABLE['specification_sha256'], 'files': dict(_FILES),
                'schemes_implementation_sha256': _TABLE['implementation_sha256']}
    raw = json.dumps(artifact, sort_keys=True, separators=(',', ':')).encode()
    artifact['artifact_sha256'] = hashlib.sha256(raw).hexdigest()
    return artifact


def verify_artifact():
    """The worker is built explicitly. Never compile or fetch code on demand."""
    try:
        if any(_sha(ROOT / name) != digest for name, digest in _FILES.items()):
            raise pq_native.Unavailable('CSIDH source changed after startup')
        receipt = json.loads((BUILD / 'receipt.json').read_bytes())
        if (not isinstance(receipt, dict) or receipt.get('format') != 'crucible-csidh-worker-v1'
                or not str(receipt.get('libcrypto', '')).startswith('3.')
                or receipt.get('sources') != {k: _FILES[f'scripts/csidh/{k}'] for k in _NATIVE}
                or receipt.get('worker_sha256') != _sha(BUILD / 'worker')):
            raise pq_native.Unavailable('CSIDH worker receipt mismatch')
    except (ValueError, OSError):
        raise pq_native.Unavailable('CSIDH worker or receipt unavailable') from None
    return artifact_manifest()


def profile_for_size(size):
    if type(size) is not int or not 11 <= size <= 74:
        raise ValueError('Unknown CSIDH prime count')
    return f'csidh-n{size}'


def get_manifest(profile_id):
    if type(profile_id) is not str or profile_id not in _CONFIGS:
        raise ValueError('Unknown CSIDH profile')
    row = _CONFIGS[profile_id]
    n = row['n']
    bits = int(row['p'], 16).bit_length()
    width = (bits + 7) // 8
    params = {'n': n, 'p': row['p'], 'primes': _TABLE['prefix'][:n-1] + [row['last_prime']],
              'field_bits': bits, 'exponent_bound': 5, 'coefficient_bytes': width,
              'configuration_id': row['configuration']}
    encoding = {**_SPEC['encoding'], 'public_key_bytes': width, 'private_key_bytes': n + width,
                'ciphertext_bytes': width}
    correctness = deepcopy(_SPEC['correctness'])
    correctness.update(evidence_status='Analytical bound under the stated action and randomness assumptions.',
                       implementation_checks='The full-point oracle evaluates both orders on every field.')
    return {'id': profile_id, 'profile_id': profile_id, 'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION,
            'name': f'CSIDH-KEM · n={n}', 'profile_label': f'n={n}', 'profile_kind': 'research-tier',
            'instance_size': n, 'parameter_bits': n, 'parameter_label': 'number of odd primes',
            'record_inheritance': False, 'educational': False, 'shared_secret_bytes': 32,
            'parameters': params, 'size_parameter': dict(SIZE_PARAMETER), 'encoding': encoding,
            'kdf': {'construction': encoding['shared_secret']}, 'algorithms': dict(_SPEC['algorithms']),
            'distribution': _SPEC['parameters']['distribution'], 'correctness': correctness,
            'security_claim': _SPEC['security']['claim'], 'assumption_context': _SPEC['security']['assumptions'],
            'initial_security_estimate': None,
            'implementation': {'source': 'crucible/csidh.py', 'source_sha256': IMPLEMENTATION_SHA256,
                               'artifact_sha256': artifact_manifest()['artifact_sha256'], 'version': SCHEME_VERSION,
                               'runtime': 'Isolated C11 worker, OpenSSL 3, variable-time arithmetic'},
            'admission': {'status': 'local-research', 'official_ranked': False,
                          'reason': 'Research levels. Concrete recovery costs remain uncalibrated.'},
            'references': deepcopy(_SPEC['references'])}


def manifests():
    return [get_manifest(key) for key in _CONFIGS]


def specification():
    spec = deepcopy(_SPEC)
    url = '/api/protocol/source?' + urlencode({'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION})
    spec['implementation'] = {'url': url, 'sha256': IMPLEMENTATION_SHA256,
                              'artifact_sha256': artifact_manifest()['artifact_sha256'],
                              'entrypoint': 'crucible.csidh.generate(profile_id)',
                              'runtime': 'Isolated C11 worker, OpenSSL 3, variable-time arithmetic'}
    return spec


def generate(profile_id):
    profile = get_manifest(profile_id)
    artifact = verify_artifact()
    n, width = profile['instance_size'], profile['encoding']['public_key_bytes']
    frame = pq_native._execute(BUILD / 'worker', f'{n:02}{width:02}', timeout=12)
    if (len(frame) != 39 + 2*width or frame[:6] != b'CSK1' + bytes([n, width]) or frame[6] not in (0, 1)):
        raise pq_native.Unavailable('Malformed CSIDH worker response')
    pk, ct = frame[7:7+width], frame[7+width:-32]
    p = int(profile['parameters']['p'], 16)
    for encoded in (pk, ct):
        a = int.from_bytes(encoded, 'little')
        if a >= p or a in (2, p-2):
            raise pq_native.Unavailable('Noncanonical CSIDH coefficient')
    public = {key: profile[key] for key in ('scheme_id', 'version', 'profile_id', 'profile_kind',
              'profile_label', 'instance_size', 'parameter_bits', 'parameters', 'encoding',
              'kdf', 'record_inheritance')}
    public.update(public_key=pk.hex(), ciphertext=ct.hex(), implementation_sha256=IMPLEMENTATION_SHA256,
                  artifact_sha256=artifact['artifact_sha256'])
    return pq_native.GeneratedChallenge(public, frame[-32:], {
        'honest_trials': 1, 'correctness_checked': True, 'shared_secret_matches': bool(frame[6]),
        'implementation_sha256': IMPLEMENTATION_SHA256, 'artifact_sha256': artifact['artifact_sha256']})
