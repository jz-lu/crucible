"""Describe one downloaded CSIDH qualification archive for offline review.

No network, file extraction, execution, contract write, or admission change.
Supply the artifact identity and SHA-256 from the independent run record.
"""
import argparse
import io
import json
from pathlib import Path
import zipfile

if __package__:
    from . import release
else:
    import release


def proposed_layer(contract, path, *, sha256, revision, run, attempt, artifact):
    release.require(path.is_file() and not path.is_symlink() and
                    0 < path.stat().st_size <= 8 * 1024 * 1024, 'Missing or oversized CSIDH archive')
    with path.open('rb') as stream:
        raw = stream.read(8 * 1024 * 1024 + 1)
    release.require(len(raw) <= 8 * 1024 * 1024 and release.digest(raw) == sha256,
                    'CSIDH archive does not match the independent run record')
    layer = {
        'format': 'crucible-native-addition-v1', 'base_image': contract['app_base'],
        'scheme_id': 'csidh-kem', 'version': 'csidh-action-v1', 'directory': '.local/csidh',
        'archive': {'repository': 'jz-lu/crucible', 'workflow': '.github/workflows/code-native-candidates.yml',
                    'artifact_id': artifact, 'run_id': run, 'run_attempt': attempt,
                    'source_revision': revision, 'size': len(raw), 'sha256': sha256},
        'files': [],
    }
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = [i.filename for i in archive.infolist() if not i.is_dir()]
        release.require(sorted(files) == ['csidh/receipt.json', 'csidh/worker', 'dependency.json'],
                        'Unexpected CSIDH candidate inventory')
        for name, maximum, mode in [('worker', 6*1024*1024, 0o555), ('receipt.json', 65536, 0o444)]:
            item = archive.getinfo('csidh/' + name)
            release.require(0 < item.file_size <= maximum, 'Unexpected CSIDH file size')
            layer['files'].append({'name': name, 'member': item.filename, 'size': item.file_size,
                                   'mode': mode, 'sha256': release.digest(archive.read(item))})
        item = archive.getinfo('dependency.json')
        release.require(0 < item.file_size <= 65536, 'Unexpected dependency receipt size')
        dependency = json.loads(archive.read(item))
    release.csidh_native_addition({**contract, 'csidh_native_addition': layer})
    payload = release.native_payload(raw, layer)
    release.verify_csidh_receipt(payload, contract)
    static = json.loads(payload['receipt.json'])['static_dependency']
    release.require(type(dependency) is dict and dependency.get('format') == 'crucible-dependency-build-v1' and
                    dependency.get('source_version') == '3.6.3' and
                    dependency.get('library_sha256') == static['library_sha256'] and
                    dependency.get('source_archive_sha256') == static['archive_sha256'] and
                    dependency.get('builder_sha256') == static['builder_sha256'],
                    'CSIDH dependency evidence changed')
    return layer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    for field in ('sha256', 'revision'):
        parser.add_argument('--' + field, required=True)
    for field in ('run', 'attempt', 'artifact'):
        parser.add_argument('--' + field, required=True, type=int)
    result = proposed_layer(release.policy(), **vars(parser.parse_args()))
    print(json.dumps({'csidh_native_addition': result}, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
