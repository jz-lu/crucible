"""Crucible adapter for the ten seeded MR39 profiles in notebook revision 4."""
from copy import deepcopy
import hashlib
import hmac
import json
from pathlib import Path
from urllib.parse import urlencode

from . import mr39_core as kem
from .pq_native import GeneratedChallenge

SCHEME_ID, SCHEME_VERSION = 'mr39', 'mr39-ladder-v1'
ROOT = Path(__file__).resolve().parents[1]
_IMPLEMENTATION_FILES = ('crucible/mr39.py', 'crucible/mr39_core.py',
                         'crucible/data/mr39_specification.json', 'crucible/pq_native.py')
_FILES = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in _IMPLEMENTATION_FILES}
IMPLEMENTATION_SHA256 = _FILES['crucible/mr39.py']
_SPEC = json.loads((ROOT / 'crucible/data/mr39_specification.json').read_bytes())
NOTE_HASH = '53453926a25edf75c1c28678487ff5a7b4d04c6f759ba789805c8dbc3df2e367'
NOTE_URL = ('https://crucible.fail/#notebook?note=ef21a064-86f9-4105-873b-38e2dc921c2b'
            '&revision=4&sha256=' + NOTE_HASH)
_CONFIGS = {f'mr39-m{m}': kem.Configuration(m) for m in kem.DIMENSIONS}
SIZE_PARAMETER = {'name': 'Matrix side length', 'meaning': 'Number of rows and columns in each binary matrix',
                  'symbol': 'm', 'unit': 'rows', 'mapping': _SPEC['parameters']['mapping'],
                  'comparison_scope': 'scheme-version'}


def artifact_manifest():
    artifact = {'format': 'crucible-mr39-artifact-v1', 'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION,
                'note_revision': 4, 'note_content_sha256': NOTE_HASH, 'files': dict(_FILES)}
    raw = json.dumps(artifact, sort_keys=True, separators=(',', ':')).encode()
    artifact['artifact_sha256'] = hashlib.sha256(raw).hexdigest()
    return artifact


def verify_artifact():
    for name, digest in _FILES.items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise RuntimeError('MR39 adapter source differs from the loaded release')
    return artifact_manifest()


def configuration(profile_id):
    if type(profile_id) is not str or profile_id not in _CONFIGS:
        raise ValueError('Unknown MR39 profile')
    return _CONFIGS[profile_id]


def profile_for_size(size):
    if type(size) is not int or size not in kem.DIMENSIONS:
        raise ValueError('Unknown MR39 matrix dimension')
    return f'mr39-m{size}'


def get_manifest(profile_id):
    cfg = configuration(profile_id)
    spec = _SPEC
    correctness = deepcopy(spec['correctness'])
    correctness.update(evidence_status='Revision 4 gives the rank argument and finite sampling bound.',
                       implementation_checks='The revision 4 transcript covers 40 honest exchanges across all ten profiles.')
    encoding = {**spec['encoding'], 'public_key_bytes': 40 + (39*cfg.h+7)//8,
                'private_key_bytes': 8 + (39*cfg.k+7)//8, 'ciphertext_bytes': 8 + (39*(cfg.k+39)+7)//8}
    return {'id': profile_id, 'profile_id': profile_id, 'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION,
            'name': f'MR39 · m={cfg.m}', 'profile_label': f'm={cfg.m}', 'profile_kind': 'research-tier',
            'instance_size': cfg.m, 'parameter_bits': cfg.m, 'parameter_label': 'binary matrix side length',
            'record_inheritance': False, 'educational': False, 'shared_secret_bytes': 32,
            'parameters': {'m': cfg.m, 'n': cfg.m, 'k': cfg.k, 'h': cfg.h, 'wire_id': cfg.profile,
                           'r': 4, 'd': 4, 'length': 39, 'dimension': 7, 'radius': 16, 'basis_attempts': cfg.attempts},
            'size_parameter': dict(SIZE_PARAMETER), 'encoding': encoding, 'kdf': {'construction': 'Low 256 bits of the uniform 273-bit message, packed little-endian.'},
            'algorithms': dict(spec['algorithms']), 'distribution': spec['parameters']['distribution'],
            'correctness': correctness, 'security_claim': spec['security']['claim'],
            'assumption_context': spec['security']['assumptions'], 'initial_security_estimate': None,
            'implementation': {'source': 'crucible/mr39.py', 'source_sha256': IMPLEMENTATION_SHA256,
                               'artifact_sha256': artifact_manifest()['artifact_sha256'], 'version': SCHEME_VERSION,
                               'runtime': 'Python standard library, variable-time reference arithmetic'},
            'admission': {'status': 'local-research', 'official_ranked': False,
                          'reason': 'Concrete hardness and hosted challenge calibration are unestimated.'},
            'references': [{'title': 'MR39 specification and reference implementation, revision 4', 'url': NOTE_URL}]}


def manifests():
    return [get_manifest(profile_id) for profile_id in _CONFIGS]


def specification():
    spec = deepcopy(_SPEC)
    url = '/api/protocol/source?' + urlencode({'scheme_id': SCHEME_ID, 'version': SCHEME_VERSION})
    spec['implementation'] = {'url': url, 'sha256': IMPLEMENTATION_SHA256,
                              'artifact_sha256': artifact_manifest()['artifact_sha256'],
                              'entrypoint': 'crucible.mr39.generate(profile_id)',
                              'runtime': 'Python standard library, variable-time reference arithmetic'}
    spec['references'].append({'title': 'Reviewed MR39 construction and reference sources', 'url': NOTE_URL})
    return spec


def generate(profile_id):
    manifest = get_manifest(profile_id)
    artifact = verify_artifact()
    pk, sk = kem.keygen(manifest['instance_size'])
    ct, target = kem.encapsulate(pk)
    try:
        recovered = kem.decapsulate(sk, ct)
        agrees = hmac.compare_digest(recovered, target)
    except kem.DecodeFailure:
        agrees = False
    public = {key: manifest[key] for key in ('scheme_id', 'version', 'profile_id', 'profile_kind', 'profile_label',
              'instance_size', 'parameter_bits', 'parameters', 'encoding', 'kdf', 'record_inheritance')}
    public.update(public_key=pk.hex(), ciphertext=ct.hex(), implementation_sha256=IMPLEMENTATION_SHA256,
                  artifact_sha256=artifact['artifact_sha256'])
    return GeneratedChallenge(public, target, {'honest_trials': 1, 'correctness_checked': True,
                              'shared_secret_matches': agrees, 'implementation_sha256': IMPLEMENTATION_SHA256,
                              'artifact_sha256': artifact['artifact_sha256']})
