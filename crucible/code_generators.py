"""Exact, version-local adapters for the reviewed code-family generators.

Describing a retained Linux artifact does not execute it or grant admission.
Generation verifies that exact artifact before and after one bounded child draw.
The answer-bearing CPQ1 packet never becomes a public response.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import platform
import re
import struct

from .pq_native import _execute, GeneratedChallenge, GenerationLimit, Unavailable

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / 'crucible/data/code_native_profiles.json'
MAPPING_SHA256 = 'a0121fdb6afe6ca4aee52c99c9f0fcc3bcbb2a8339f4d4017c334574417c5fcd'
PRODUCER = 'd479d6630d6b63009bd455bd70274d212c03b739'
BUILDS = {
    ('hqc', 'staged-v51-research-v4'): '1bad562632c76f3e9d6278ead2754c21d7a6661f4e786da65cd5e50e003f2aa2',
    ('classic-mceliece', 'rate-research-v2'): 'e81f67419029f6dc37e9993b0f3ed869940a44efec1103e7a763695089298658',
}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise Unavailable('Native artifact is missing or exceeds its bound')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Unavailable('Native artifact exceeds its bound')
    return raw


def _json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


class Adapter:
    def __init__(self, module_path, scheme_id, version, description):
        self.path = Path(module_path)
        self.scheme_id, self.version, self.description = scheme_id, version, description
        raw = _read(MAPPING, 1024 * 1024)
        if _digest(raw) != MAPPING_SHA256:
            raise Unavailable('Code-family parameter mapping differs from its reviewed hash')
        self.binding, = [b for b in json.loads(raw)['bindings'] if (b['scheme_id'], b['website_version']) == (scheme_id, version)]
        self.rows = {row['website_profile_id']: row for row in self.binding['configurations']}
        self.build_path = ROOT / 'crucible/data/code_native_builds' / (scheme_id + '-' + version + '.json')
        self.root = ROOT / '.native/code-generators' / scheme_id
        self.files = {str(path.relative_to(ROOT)): _digest(_read(path, 1024 * 1024))
                      for path in (self.path, Path(__file__), ROOT / 'crucible/pq_native.py', MAPPING, self.build_path)}
        if self.files[str(self.build_path.relative_to(ROOT))] != BUILDS[(scheme_id, version)]:
            raise Unavailable('Code-family Linux metadata differs from its reviewed hash')
        self._artifact = None

    def profile(self, profile_id):
        if type(profile_id) is not str or profile_id not in self.rows:
            raise ValueError('Unknown exact code-family profile')
        return self.rows[profile_id]

    def profile_for_size(self, size):
        if type(size) is not int or not 1 <= size <= len(self.rows):
            raise ValueError('Unknown code-family challenge level')
        return next(row['website_profile_id'] for row in self.rows.values() if row['instance_size'] == size)

    def artifact_manifest(self):
        if self._artifact is None:
            try:
                raw = _read(self.build_path, 512 * 1024)
                if _digest(raw) != BUILDS[(self.scheme_id, self.version)]:
                    raise ValueError()
                build = json.loads(raw)
                if (build['format'] != 'crucible-code-generators-linux-v1'
                        or (build['scheme_id'], build['version']) != (self.scheme_id, self.version)
                        or build['platform'] != {'system': 'Linux', 'machine': 'x86_64'}
                        or build['producer_revision'] != PRODUCER
                        or build['producer_specification_sha256'] != self.binding['specification_sha256']
                        or build['producer_implementation_sha256'] != self.binding['implementation_sha256']
                        or set(build['workers']) != set(self.rows)):
                    raise ValueError()
                for identifier, worker in build['workers'].items():
                    if (worker['configuration'] != self.rows[identifier]['producer_configuration_id']
                            or not re.fullmatch('[0-9a-f]{64}', worker['worker_sha256'])
                            or type(worker['worker_bytes']) is not int or not 0 < worker['worker_bytes'] <= 16 * 1024 * 1024
                            or worker['functional_check']['honest_draws'] != 1
                            or worker['functional_check']['reported_agreement'] is not True):
                        raise ValueError()
                artifact = {'format': 'crucible-code-generator-artifact-v1', 'scheme_id': self.scheme_id,
                            'version': self.version, 'files': dict(self.files),
                            'native_build_manifest_sha256': _digest(raw), 'native_build': build}
                artifact['artifact_sha256'] = _digest(_json_bytes(artifact))
                self._artifact = artifact
            except (OSError, KeyError, TypeError, ValueError):
                raise Unavailable('Reviewed code-family artifact metadata is inconsistent') from None
        return deepcopy(self._artifact)

    def verify_artifact(self, profile_id=None):
        artifact = self.artifact_manifest()
        try:
            if any(_digest(_read(ROOT / name, 1024 * 1024)) != pin for name, pin in self.files.items()):
                raise ValueError()
            if any(parent.is_symlink() for parent in (self.root, self.root.parent, self.root.parent.parent)):
                raise ValueError()
            ids = list(self.rows) if profile_id is None else [self.profile(profile_id)['website_profile_id']]
            for identifier in ids:
                pin = artifact['native_build']['workers'][identifier]
                raw = _read(self.root / identifier, 16 * 1024 * 1024)
                if (len(raw) != pin['worker_bytes'] or _digest(raw) != pin['worker_sha256']
                        or raw[:7] != b'\x7fELF\x02\x01\x01' or raw[18:20] != b'\x3e\x00'):
                    raise ValueError()
        except (OSError, ValueError):
            raise Unavailable('Code-family executable or source changed') from None
        return artifact

    def get_manifest(self, profile_id):
        row = self.profile(profile_id)
        d, p, sizes = self.description, row['parameters'], row['sizes']
        claim = deepcopy(row['correctness']['claim'])
        if claim['kind'] == 'conditional-model':
            claim = deepcopy(d['correctness_envelope'])
            claim['configuration_failure_bound_exponent'] = 127 if row['instance_size'] == 67 else 128
            claim['configuration_model'] = 'Published v5.1 Model 2; approximately 2^-127.9' if row['instance_size'] == 67 else 'Adjusted Model 1; <=2^-128'
        claim.update(policy_id='crucible-honest-agreement-128-v2',
                     evidence_status=d['correctness_evidence'], implementation_checks=d['implementation_checks'])
        return {'id': profile_id, 'profile_id': profile_id, 'scheme_id': self.scheme_id, 'version': self.version,
                'name': d['name'] + ' · Level ' + str(row['instance_size']), 'profile_kind': 'research-tier',
                'profile_label': 'Level ' + str(row['instance_size']), 'instance_size': row['instance_size'],
                'parameter_bits': p['n'], 'parameter_label': d['parameter_label'],
                'size_parameter': deepcopy(d['size_parameter']), 'parameters': deepcopy(p),
                'shared_secret_bytes': 32, 'record_inheritance': False, 'educational': False,
                'encoding': {'public_key': d['public_key'], 'public_key_bytes': sizes['public_key'],
                             'ciphertext': d['ciphertext'], 'ciphertext_bytes': sizes['ciphertext'],
                             'shared_secret': '64 hexadecimal characters encoding the entire 32-byte KEM output',
                             'shared_secret_bytes': 32},
                'kdf': {'construction': d['transform']}, 'distribution': d['distribution'],
                'algorithms': deepcopy(d['algorithms']), 'correctness': claim,
                'security_claim': d['security_claim'], 'assumption_context': d['assumptions'],
                'initial_security_estimate': None,
                'admission': {'status': 'reviewed implementation; exact admission is separate', 'official_ranked': False,
                              'reason': 'Finite native conformance is not a security or correctness proof.'},
                'implementation': {'source': str(self.path.relative_to(ROOT)), 'source_sha256': self.files[str(self.path.relative_to(ROOT))],
                                   'artifact_sha256': self.artifact_sha256(), 'version': self.version,
                                   'runtime': 'Pinned Linux AMD64 CPQ1 worker, statically linked core and OpenSSL; one bounded honest draw',
                                   'producer_commit': PRODUCER, 'producer_implementation_sha256': self.binding['implementation_sha256']},
                'references': deepcopy(d['references'])}

    def artifact_sha256(self):
        if self._artifact is None:
            self.artifact_manifest()
        return self._artifact['artifact_sha256']

    def manifests(self):
        return [self.get_manifest(identifier) for identifier in self.rows]

    def generate(self, profile_id):
        row = self.profile(profile_id)
        if (platform.system(), platform.machine()) != ('Linux', 'x86_64'):
            raise Unavailable('This exact code-family generator requires its reviewed Linux AMD64 runtime')
        artifact = self.verify_artifact(profile_id)
        raw = _execute(self.root / profile_id, 'generate', timeout=25)
        pk, ct = row['sizes']['public_key'], row['sizes']['ciphertext']
        if (len(raw) != 17 + pk + ct + 32 or raw[:4] != b'CPQ1'
                or struct.unpack('>III', raw[4:16]) != (pk, ct, 32) or raw[16] not in (0, 1)):
            raise Unavailable('Invalid code-family worker response')
        self.verify_artifact(profile_id)
        manifest = self.get_manifest(profile_id)
        public = {name: deepcopy(manifest[name]) for name in ('scheme_id', 'version', 'profile_id', 'profile_kind',
                  'profile_label', 'instance_size', 'parameter_bits', 'parameters', 'encoding', 'kdf', 'record_inheritance')}
        public.update(public_key=raw[17:17 + pk].hex(), ciphertext=raw[17 + pk:17 + pk + ct].hex(),
                      implementation_sha256=manifest['implementation']['source_sha256'], artifact_sha256=artifact['artifact_sha256'])
        diagnostics = {'correctness_checked': True, 'shared_secret_matches': bool(raw[16]), 'honest_trials': 1,
                       'implementation_sha256': manifest['implementation']['source_sha256'], 'artifact_sha256': artifact['artifact_sha256']}
        return GeneratedChallenge(public, raw[-32:], diagnostics)
