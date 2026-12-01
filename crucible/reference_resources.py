"""Read-only source-packaged measurements, distinct from OIDC publications.

These exact bytes are reviewed in the release contract. They have no database
activation, CI identity, approval or execution side effect. A later activated
workflow report takes precedence over this initial reference.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / 'crucible/data/reference_resources'
PUBLICATION_ID = '35675cc05d0af204305a4b634e13772edd1f118eb796bb94e68a9189cdeac94e'


@lru_cache(maxsize=1)
def _load():
    from .resource_publications import validate_binding
    data = json.loads((DIRECTORY / 'rsa-v5.json').read_bytes())
    publication = data['publication']
    if (data['scheme_id'], data['version'], publication['source']['kind']) != ('rsa-kem', '5', 'packaged-reference'):
        raise ValueError('Unexpected packaged reference')
    validate_binding(publication['binding'])
    files = publication['provenance']['files']
    if set(files) != {'crucible/rsa_v5.py', 'crucible/rsa_v5_spec.py'}:
        raise ValueError('Unexpected reference implementation files')
    if any(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != sha for name, sha in files.items()):
        raise ValueError('Reference implementation changed')
    identity = publication['id']
    if identity != PUBLICATION_ID:
        raise ValueError('Invalid reference identity')
    archive = DIRECTORY / (identity + '.zip')
    if hashlib.sha256(archive.read_bytes()).hexdigest() != identity:
        raise ValueError('Reference archive changed')
    return data, archive


def document(scheme, version, publication_id=None, *, projection=None):
    if (scheme, version) != ('rsa-kem', '5'):
        return None
    data, _ = _load()
    if publication_id not in (None, data['publication']['id']):
        return None
    result = deepcopy(data)
    if projection == 'charts':
        from .resource_publications import _chart_resources
        result['resources'] = _chart_resources(result['resources'])
        result['projection'] = 'charts'
    else:
        for config in result['resources'].get('configurations', []):
            config.pop('security', None)
            config.pop('correctness', None)
    return result


def archive(publication_id):
    if publication_id != PUBLICATION_ID:
        return None
    data, path = _load()
    return path if publication_id == data['publication']['id'] else None
