"""QFESTA Split. One isolated, disposable KEM exchange per research instance."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode

from . import pq_native

SCHEME_ID = 'qfesta-kem'
SCHEME_VERSION = 'qfesta-split-v1'
RESOURCE_BINDING_SHA256 = '8d9cec91109f973a258af3b3761834fa403e437a7ca5697de11c928c2e3a6657'
ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / '.local/qfesta'
SCALES = (*range(10, 18), *range(18, 33, 2), *range(36, 65, 4), *range(72, 129, 8))
_NATIVE = ('ce_kem.h', 'qfesta_adapter.c', 'qfesta_codec.h', 'qfesta_coins.h',
           'qfesta_curve.h', 'qfesta_field.h', 'qfesta_norm.h', 'qfesta_radical.h',
           'qfesta_tables.h', 'qfesta_theta.h', 'settings.json', 'specification.txt', 'worker.c')
_SOURCES = ('crucible/qfesta.py', 'crucible/pq_native.py', 'crucible/data/qfesta_profiles.json',
            'crucible/data/qfesta_specification.json', 'scripts/build_qfesta_worker.py',
            *(f'scripts/qfesta/{name}' for name in _NATIVE))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


_FILES = {name: _sha(ROOT / name) for name in _SOURCES}
IMPLEMENTATION_SHA256 = _FILES['crucible/qfesta.py']
_TABLE = json.loads((ROOT / 'crucible/data/qfesta_profiles.json').read_bytes())
_SPEC = json.loads((ROOT / 'crucible/data/qfesta_specification.json').read_bytes())
_SETUP = json.loads((ROOT / 'scripts/qfesta/settings.json').read_bytes())
_CONFIGS = {f"qfesta-t{r['scale']}": (r, setup) for r, setup in zip(_TABLE['profiles'], _SETUP, strict=True)}
if (_TABLE['scheme'] != SCHEME_ID or _TABLE['release'] != SCHEME_VERSION
        or _SPEC['version'] != SCHEME_VERSION
        or _SPEC['parameters']['supported_tiers'] != {'kind': 'list', 'values': list(SCALES)}
        or [r['scale'] for r in _TABLE['profiles']] != list(SCALES)
        or len({r['configuration'] for r, _ in _CONFIGS.values()}) != len(SCALES)
        or _TABLE['specification_sha256'] != _FILES['scripts/qfesta/specification.txt']
        or _TABLE['header_sha256'] != _FILES['scripts/qfesta/ce_kem.h']
        or _TABLE['setup_sha256'] != _FILES['scripts/qfesta/settings.json']
        or _TABLE['native'] != {k: _FILES[f'scripts/qfesta/{k}'] for k in _NATIVE if k.startswith('qfesta_')}):
    raise RuntimeError('QFESTA release files differ from the declared construction')
for _row, _setup in _CONFIGS.values():
    if _row['scale'] != _setup['scale'] or _row['setup_sha256'] != _hash(_setup):
        raise RuntimeError('QFESTA public parameters differ from the configuration')

SIZE_PARAMETER = {'name': 'Scale', 'meaning': 'Parameter controlling the length of the two paths',
                  'symbol': 't', 'unit': 'scale', 'mapping': _SPEC['parameters']['mapping'],
                  'comparison_scope': 'scheme-version'}


def artifact_manifest():
    artifact = {'format': 'crucible-qfesta-artifact-v1', 'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION,
                'specification_sha256': _TABLE['specification_sha256'], 'files': dict(_FILES),
                'schemes_implementation_sha256': _TABLE['implementation_sha256']}
    artifact['artifact_sha256'] = _hash(artifact)
    return artifact


def verify_artifact():
    """Require the local reviewed build. Do not compile in the request path."""
    try:
        if any(_sha(ROOT / name) != sha for name, sha in _FILES.items()):
            raise pq_native.Unavailable('QFESTA source changed after startup')
        receipt = json.loads((BUILD / 'receipt.json').read_bytes())
        if (not isinstance(receipt, dict) or receipt.get('format') != 'crucible-qfesta-worker-v1'
                or not str(receipt.get('libcrypto', '')).startswith('3.')
                or receipt.get('profiles_sha256') != _FILES['crucible/data/qfesta_profiles.json']
                or receipt.get('checked') != len(SCALES)
                or receipt.get('sources') != {k: _FILES[f'scripts/qfesta/{k}'] for k in _NATIVE}
                or receipt.get('worker_sha256') != _sha(BUILD / 'worker')):
            raise pq_native.Unavailable('QFESTA worker receipt mismatch')
    except (OSError, ValueError):
        raise pq_native.Unavailable('QFESTA worker or receipt unavailable') from None
    return artifact_manifest()


def profile_for_size(size):
    if type(size) is not int or size not in SCALES:
        raise ValueError('Unknown QFESTA scale')
    return f'qfesta-t{size}'


def get_manifest(profile_id):
    if type(profile_id) is not str or profile_id not in _CONFIGS:
        raise ValueError('Unknown QFESTA profile')
    row, setup = _CONFIGS[profile_id]
    t, e = row['scale'], setup['a']
    bits = int(setup['p']).bit_length()
    params = {'scale': t, 'field_bits': bits, 'binary_steps': e,
              'ternary_steps': 3 * setup['b1'], 'message_bits': e - 2,
              'setup': deepcopy(setup), 'setup_sha256': row['setup_sha256'],
              'configuration_id': row['configuration']}
    encoding = {**_SPEC['encoding'], **{f'{key}_bytes': v for key, v in row['sizes'].items()}}
    correctness = deepcopy(_SPEC['correctness'])
    correctness.update(evidence_status='Conditional agreement. Independent mathematical review remains open.',
                       implementation_checks='Sage replayed one exchange at every size and checked 222 product fixtures.')
    return {'id': profile_id, 'profile_id': profile_id, 'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION,
            'name': f'QFESTA · t={t}', 'profile_label': f't={t}', 'profile_kind': 'research-tier',
            'instance_size': t, 'parameter_bits': t, 'parameter_label': 'scale',
            'record_inheritance': False, 'educational': False, 'shared_secret_bytes': 49,
            'parameters': params, 'size_parameter': dict(SIZE_PARAMETER), 'encoding': encoding,
            'kdf': {'construction': encoding['shared_secret']}, 'algorithms': dict(_SPEC['algorithms']),
            'distribution': _SPEC['parameters']['distribution'], 'correctness': correctness,
            'security_claim': _SPEC['security']['claim'], 'assumption_context': _SPEC['security']['assumptions'],
            'initial_security_estimate': None,
            'implementation': {'source': 'crucible/qfesta.py', 'source_sha256': IMPLEMENTATION_SHA256,
                               'artifact_sha256': artifact_manifest()['artifact_sha256'], 'version': SCHEME_VERSION,
                               'runtime': 'Isolated variable-time C11 worker with OpenSSL 3'},
            'admission': {'status': 'local-research', 'official_ranked': False,
                          'reason': 'Research proposal. Recovery costs have not been measured.'},
            'references': deepcopy(_SPEC['references'])}


def manifests():
    return [get_manifest(k) for k in _CONFIGS]


def specification():
    spec = deepcopy(_SPEC)
    url = '/api/protocol/source?' + urlencode({'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION})
    spec['implementation'] = {'url': url, 'sha256': IMPLEMENTATION_SHA256,
                              'artifact_sha256': artifact_manifest()['artifact_sha256'],
                              'entrypoint': 'crucible.qfesta.generate(profile_id)',
                              'runtime': 'Isolated variable-time C11 worker with OpenSSL 3'}
    return spec


def _check_records(data, kind, setup, f, s):
    t, e, p = setup['scale'], setup['a'], int(setup['p'])
    size = 2 * f + 3 * s
    if len(data) != 8 + kind*size or data[:8] != b'QFS\x01' + bytes([kind, t]) + e.to_bytes(2, 'big'):
        raise pq_native.Unavailable('Malformed QFESTA record header')
    for offset in range(8, len(data), size):
        record = data[offset:offset+size]
        a, b = (int.from_bytes(record[i:i+f], 'big') for i in (0, f))
        x, y, z = (int.from_bytes(record[i:i+s], 'big') for i in range(2*f, size, s))
        if (max(a, b) >= p or (b == 0 and a in (2, p-2))
                or max(x, y, z) >= 1 << e or not ((x | y) & 1)):
            raise pq_native.Unavailable('Noncanonical QFESTA record')


def generate(profile_id):
    profile = get_manifest(profile_id)
    artifact = verify_artifact()
    t, params = profile['instance_size'], profile['parameters']
    f = (params['field_bits'] + 7) // 8
    s = (params['binary_steps'] + 7) // 8
    frame = pq_native._execute(BUILD / 'worker', f'{t:03}{f:02}{s:02}', timeout=14)
    if (len(frame) != 73 + 3*(2*f + 3*s) or frame[:7] != b'QFK1' + bytes([t, f, s])
            or frame[7] not in (0, 1)):
        raise pq_native.Unavailable('Malformed QFESTA worker response')
    end = 8 + profile['encoding']['public_key_bytes']
    pk, ct = frame[8:end], frame[end:-49]
    _check_records(pk, 1, params['setup'], f, s)
    _check_records(ct, 2, params['setup'], f, s)
    public = {key: profile[key] for key in ('scheme_id', 'version', 'profile_id', 'profile_kind',
              'profile_label', 'instance_size', 'parameter_bits', 'parameters', 'encoding',
              'kdf', 'record_inheritance')}
    public.update(public_key=pk.hex(), ciphertext=ct.hex(), implementation_sha256=IMPLEMENTATION_SHA256,
                  artifact_sha256=artifact['artifact_sha256'])
    return pq_native.GeneratedChallenge(public, frame[-49:], {
        'honest_trials': 1, 'correctness_checked': True, 'shared_secret_matches': bool(frame[7]),
        'implementation_sha256': IMPLEMENTATION_SHA256, 'artifact_sha256': artifact['artifact_sha256']})
