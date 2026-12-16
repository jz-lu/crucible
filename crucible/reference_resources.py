"""Immutable release-packaged reports, distinct from authenticated publications.

The index pins reviewed operator evidence, never creates database activations,
and supersedes only explicitly retained workflow identities. A new activation
or publication invalidates that choice. The last hosted diagnostic run is
frozen separately so new runner measurements cannot acquire default status.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / 'crucible/data/reference_resources'
PUBLICATION_ID = '35675cc05d0af204305a4b634e13772edd1f118eb796bb94e68a9189cdeac94e'
WORKFLOW_INDEX_SHA256 = '2e329d79d61d28f7e83a3d7d412812224fd9fde863864c66cf38b08a307e9a78'
INDEX_SHA256 = '2da339be14a51e32fb952122c770209a034fb29ef9b61513a36209d98a108e0c'
METHODOLOGY_SOURCE_SHA256 = '1e36adc135897c3923779b899956027d63ad44b099cd374b0f60415f436597fc'
SHA = re.compile(r'[0-9a-f]{64}\Z')


def _checked(path, expected, limit, size=None):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Packaged reference is missing or oversized')
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    if len(raw)>limit or size is not None and len(raw)!=size or hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError('Packaged reference identity changed')
    return raw


@lru_cache(maxsize=1)
def _index():
    data=json.loads(_checked(DIRECTORY/'index.json',INDEX_SHA256,256*1024))
    if data.get('format')!='crucible-packaged-references-v1' or not 1<=len(data['entries'])<=64:
        raise ValueError('Invalid packaged reference index')
    entries=data['entries']; ids=set(); defaults=set()
    for row in entries:
        identity=row['id']; key=(row['scheme_id'],row['version'])
        if not SHA.fullmatch(identity) or identity in ids or row['archive']!=identity+'.zip' or row['document'] not in (identity+'.json','rsa-v5.json'):
            raise ValueError('Invalid packaged reference path or identity')
        ids.add(identity)
        if row['default']:
            if key in defaults: raise ValueError('Ambiguous packaged default')
            defaults.add(key)
    if 'comparison' in data:
        _verify_comparison(data)
    return data


def _verify_comparison(index):
    # The reviewed index is a single cutover. An old machine label, a
    # diagnostic report or an unreviewed individual file cannot opt in.
    comparison = index['comparison']
    reports = comparison['report_ids']
    by_id = {item['id']: item for item in index['entries']}
    if (len(reports) != 11 or len(set(reports)) != len(reports)
            or not all(SHA.fullmatch(comparison[key]) for key in ('sha256', 'plan_sha256', 'profile_sha256'))
            or not re.fullmatch(r'[a-f0-9]{40}', comparison['source_commit'])):
        raise ValueError('Incomplete reference comparison')
    for identity in reports:
        item = by_id.get(identity)
        if not item or not item['default'] or not SHA.fullmatch(item['binding_sha256']):
            raise ValueError('Missing reference comparison report')
        metadata = item['metadata']
        source = metadata['source']
        if (metadata['id'] != identity or metadata['measurement_status'] != 'same-machine'
                or source['kind'] != 'packaged-reference' or source['commit'] != comparison['source_commit']
                or source['machine_profile_sha256'] != comparison['profile_sha256']
                or source['collection_plan_sha256'] != comparison['plan_sha256']):
            raise ValueError('Mixed reference comparison')


def _entry(identity):
    return next((r for r in _index()['entries'] if r['id']==identity),None)


def default_id(scheme,version):
    row=next((r for r in _index()['entries'] if (r['scheme_id'],r['version'])==(scheme,version) and r['default']),None)
    return row['id'] if row else None


def metadata(scheme,version):
    return [deepcopy(r['metadata']) for r in _index()['entries'] if (r['scheme_id'],r['version'])==(scheme,version)]


@lru_cache(maxsize=1)
def _frozen_workflows():
    # Exactly the last reviewed diagnostic run. Changing the machine label
    # does not create a new entry here, even for an otherwise valid workflow.
    raw = _checked(DIRECTORY.parent / 'reference_workflows_20261214.json',
                   WORKFLOW_INDEX_SHA256, 128 * 1024)
    info = json.loads(raw)
    if info['format'] != 'crucible-frozen-workflows-v1':
        raise ValueError('Unsupported workflow snapshot')
    records = {}
    for row in info['entries']:
        key = row['scheme_id'], row['version']
        if key in records or not all(SHA.fullmatch(row[k]) for k in (
                'binding_sha256', 'activation_id', 'publication_id', 'fingerprint', 'producer_sha256')):
            raise ValueError('Ambiguous or invalid frozen workflow')
        records[key] = row
    return records


def frozen_workflow(scheme, version, activation, current_id):
    if not activation or not current_id:
        return None
    row = _frozen_workflows().get((scheme, version))
    if (row and row['publication_id'] == current_id and
            all(row[k] == activation[k] for k in ('activation_id', 'fingerprint', 'producer_sha256'))):
        return row
    return None


def prefer_default(scheme,version,*,activation,current_id,has_history,retired):
    if default_id(scheme,version) is None or retired:
        return False
    if activation is None:
        return not has_history and current_id is None
    frozen = frozen_workflow(scheme, version, activation, current_id)
    if frozen:
        identity = default_id(scheme, version)
        if frozen['reference_id'] == identity:
            return True
        if identity in _index().get('comparison', {}).get('report_ids', []):
            return _entry(identity)['binding_sha256'] == frozen['binding_sha256']
    actual={'scheme_id':scheme,'version':version,'publication_id':current_id,
            **{k:activation[k] for k in ('activation_id','fingerprint','producer_sha256')}}
    return any(all(actual[k]==row[k] for k in actual) for row in _index()['superseded_workflows'])


@lru_cache(maxsize=16)
def _verified_archive(identity):
    row=_entry(identity)
    if row is None: return None
    path=DIRECTORY/row['archive']
    _checked(path,identity,128*1024**2,row['archive_bytes'])
    return path


def _read(identity):
    from .resource_publications import validate_binding
    row=_entry(identity)
    raw=_checked(DIRECTORY/row['document'],row['document_sha256'],16*1024**2,row['document_bytes'])
    data=json.loads(raw); publication=data['publication']
    if (data['scheme_id'],data['version'],publication['id'],publication['source']['kind'])!=(row['scheme_id'],row['version'],identity,'packaged-reference'):
        raise ValueError('Packaged report identity differs')
    validate_binding(publication['binding'])
    comparison = _index().get('comparison', {})
    if identity in comparison.get('report_ids', []):
        from .resource_publications import digest
        if (digest(publication['binding']) != row['binding_sha256']
                or publication['provenance']['comparison_sha256'] != comparison['sha256']
                or publication['measurement_status'] != 'same-machine'
                or publication['source'] != row['metadata']['source']
                or publication['measurement']['profile_sha256'] != comparison['profile_sha256']):
            raise ValueError('Packaged comparison identity differs')
    if identity==PUBLICATION_ID:
        files=publication['provenance']['files']
        if set(files)!={'crucible/rsa_v5.py','crucible/rsa_v5_spec.py'} or any(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=value for name,value in files.items()):
            raise ValueError('Historical reference implementation changed')
    _verified_archive(identity)
    return data


@lru_cache(maxsize=16)
def _charts(identity):
    from .resource_publications import _chart_resources
    data=_read(identity)
    data['resources']=_chart_resources(data['resources'])
    data['projection']='charts'
    return data


@lru_cache(maxsize=2)
def _full(identity):
    data=_read(identity)
    for config in data['resources'].get('configurations',[]):
        config.pop('security',None); config.pop('correctness',None)
    return data


def document(scheme,version,publication_id=None,*,projection=None):
    identity=default_id(scheme,version) if publication_id is None else publication_id
    row=_entry(identity) if identity else None
    if row is None or (row['scheme_id'],row['version'])!=(scheme,version):
        return None
    return deepcopy(_charts(identity) if projection=='charts' else _full(identity))


def archive(publication_id):
    return _verified_archive(publication_id)


@lru_cache(maxsize=8)
def methodology_evidence(checksum):
    if not SHA.fullmatch(checksum):
        return None
    manifest = json.loads(_checked(ROOT/'docs/evidence/resource-methodology-source-20261204.json',
                                   METHODOLOGY_SOURCE_SHA256,32*1024))
    row = next((item for item in manifest['links'] if item['sha256']==checksum),None)
    if row is None:
        return None
    name = row['filename']
    if not re.fullmatch(r'[A-Za-z0-9-]+\.(?:md|json)',name):
        raise ValueError('Invalid methodology artifact name')
    path = ROOT/'crucible/data/resource_methodology'/(checksum+Path(name).suffix)
    _checked(path,checksum,256*1024,row['bytes'])
    return path,name
