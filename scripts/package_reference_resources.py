"""Replay the original RSA-only report into a new directory for historical inspection."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.resource_publications import validate_binding


def package(archive, destination):
    raw = archive.read_bytes()
    identity = hashlib.sha256(raw).hexdigest()
    with zipfile.ZipFile(archive) as bundle:
        data = json.loads(bundle.read('website-response.json'))
        report = bundle.read('report/resources.json')
        if hashlib.sha256(report).hexdigest() != data['publication']['source']['raw_sha256']:
            raise ValueError('Raw report hash differs')
        inventory = json.loads(bundle.read('report/inventory.json'))
        for row in inventory['files']:
            content = bundle.read('report/' + row['path'])
            if len(content) != row['bytes'] or hashlib.sha256(content).hexdigest() != row['sha256']:
                raise ValueError('Report inventory differs')
    validate_binding(data['publication']['binding'])
    files = data['publication']['provenance']['files']
    if set(files) != {'crucible/rsa_v5.py', 'crucible/rsa_v5_spec.py'}:
        raise ValueError('Unexpected release binding')
    if any(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != value for name, value in files.items()):
        raise ValueError('Reference implementation has changed')
    result = deepcopy(data)
    result.pop('projection', None)
    publication = result['publication']
    publication['original_reference_id'] = publication['id']
    publication['id'] = identity
    publication['outcome'] = 'complete'
    publication['evidence_url'] = '/api/resource-publications/' + identity + '/download'
    publication['source']['kind'] = 'packaged-reference'
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(archive, destination / (identity + '.zip'))
    (destination / 'rsa-v5.json').write_text(json.dumps(result, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n')
    print(json.dumps({'publication_id': identity, 'configurations': len(result['resources']['configurations']), 'source_kind': publication['source']['kind']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('destination', type=Path, help='New archive replay directory')
    args = parser.parse_args()
    package(args.archive, args.destination)
