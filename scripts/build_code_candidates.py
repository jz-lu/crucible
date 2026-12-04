#!/usr/bin/env python3
"""Build exact HQC/McEliece generators without installation or activation.

The public producer performs source/dependency verification and one unconditioned
honest draw. This orchestration additionally verifies the reviewed website map,
retains failures, and exports only executables and nonsecret build evidence.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PRODUCER_COMMIT = 'd479d6630d6b63009bd455bd70274d212c03b739'
MAPPING = ROOT / 'crucible/data/code_native_profiles.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n')


def reviewed_rows(producer, scheme, first, last):
    if subprocess.check_output(['git', '-C', str(producer), 'rev-parse', 'HEAD'], timeout=30).decode().strip() != PRODUCER_COMMIT:
        raise ValueError('Public producer differs from the reviewed commit')
    subprocess.run(['git', '-C', str(producer), 'diff', '--exit-code', 'HEAD', '--'], check=True, capture_output=True, timeout=30)
    sys.path.insert(0, str(producer))
    from crucible_schemes import catalogue as c, implementations
    binding, = [b for b in json.loads(MAPPING.read_bytes())['bindings'] if b['scheme_id'] == scheme]
    rows = binding['configurations']
    if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(rows):
        raise ValueError('Invalid configuration range')
    definition = c.construction(scheme, binding['producer_release'])
    if definition['specification_sha256'] != binding['specification_sha256']:
        raise ValueError('Producer specification differs from the reviewed website mapping')
    if len(rows) != len(definition['configurations']) or len({r['website_profile_id'] for r in rows}) != len(rows):
        raise ValueError('Incomplete or duplicate website mapping')
    for index, row in enumerate(rows, 1):
        config = c.select(definition, configuration=row['producer_configuration_id'])
        snapshot = implementations.select(definition, binding['implementation_id'], configuration=config['id'])
        if (row['instance_size'] != index or config.get('alias') != row['producer_alias']
                or config['parameters'] != row['parameters'] or config['sizes'] != row['sizes']
                or c.digest(config['parameters']) != row['parameters_sha256']
                or c.digest(snapshot) != binding['implementation_sha256']):
            raise ValueError('Configuration or implementation differs from the reviewed website mapping')
    return binding, rows[first - 1:last]


def build(args):
    binding, rows = reviewed_rows(args.producer, args.scheme, args.first, args.last)
    from scripts import build_native_instance
    if Path(build_native_instance.__file__).resolve().parent.parent != args.producer:
        raise ValueError('Unexpected producer module path')
    if args.verify_only:
        return {'status': 'mapping verified', 'scheme': args.scheme, 'configurations': len(rows)}
    if args.source is None or args.dependency is None:
        raise ValueError('Exact source and dependency artifacts are required')
    if args.scheme == 'hqc':
        from scripts.build_hqc_staged import build as core
    else:
        from scripts.build_mceliece_rate import build as core
    args.output.mkdir(parents=True, exist_ok=False)
    export = args.output / 'export'
    export.mkdir()
    record = {'format': 'crucible-code-generator-batch-v1', 'producer_commit': PRODUCER_COMMIT,
              'website_revision': os.environ.get('GITHUB_SHA'), 'run_id': os.environ.get('GITHUB_RUN_ID'),
              'run_attempt': os.environ.get('GITHUB_RUN_ATTEMPT'), 'mapping_sha256': sha(MAPPING),
              'builder_sha256': sha(__file__), 'scheme_id': args.scheme,
              'version': binding['website_version'], 'first': args.first, 'last': args.last,
              'activation': False, 'resource_measurements': False, 'complete': False, 'workers': []}
    write(export / 'batch.json', record)
    for row in rows:
        work = args.output / row['producer_alias']
        work.mkdir()
        core(source=args.source, output=work / 'core', configuration=row['producer_configuration_id'], openssl=args.dependency)
        built = build_native_instance.build(args.scheme, binding['producer_release'], row['producer_configuration_id'],
                                            binding['implementation_id'], work / 'core/artifact.json', work / 'instance')
        if (built['specification_sha256'] != binding['specification_sha256']
                or built['implementation_sha256'] != binding['implementation_sha256']
                or built['sizes'] != row['sizes']
                or built['functional_check']['honest_draws'] != 1
                or built['functional_check']['reported_agreement'] is not True):
            raise ValueError('Generator receipt differs from its exact reviewed input')
        target = export / row['website_profile_id']
        target.mkdir()
        shutil.copyfile(work / 'instance/worker', target / 'worker')
        (target / 'worker').chmod(0o555)
        for source, name in [(work / 'instance/build.json', 'build.json'), (work / 'core/artifact.json', 'core.json')]:
            shutil.copyfile(source, target / name)
        entry = {'profile_id': row['website_profile_id'], 'configuration': row['producer_configuration_id'],
                 'files': {name: {'sha256': sha(target / name), 'bytes': (target / name).stat().st_size}
                           for name in ('worker', 'build.json', 'core.json')}}
        if entry['files']['worker']['sha256'] != built['binary_sha256']:
            raise ValueError('Worker changed during packaging')
        record['workers'].append(entry)
        write(export / 'batch.json', record)
        print(json.dumps({'profile': row['website_profile_id'], 'status': 'one honest draw passed'}), flush=True)
    record['complete'] = True
    write(export / 'batch.json', record)
    return {'status': 'complete', 'scheme': args.scheme, 'configurations': len(rows)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--producer', type=Path, required=True)
    parser.add_argument('--scheme', choices=['hqc', 'classic-mceliece'], required=True)
    parser.add_argument('--first', type=int, required=True)
    parser.add_argument('--last', type=int, required=True)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--dependency', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    for name in ('producer', 'source', 'dependency', 'output'):
        value = getattr(args, name)
        if value is not None:
            setattr(args, name, value.resolve())
    print(json.dumps(build(args)))
