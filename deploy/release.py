#!/usr/bin/env python3
"""Intentional beta releases from an explicitly reviewed, unchanged runtime.

No database, migration, implementation admission or provider configuration change
is performed. Promoting the beta tag can trigger an already-configured automatic
deployment. Runtime changes require a new reviewed contract.
"""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
from typing import NamedTuple
import platform
import re
import shutil
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = Path(__file__).with_name('release-runtime.json')
SOURCE_DIRS = ('crucible', 'scripts', 'web', 'docs', 'migrations')
SOURCE_FILES = ('requirements.lock', 'pyproject.toml', 'alembic.ini')
REGISTRY = 'registry.digitalocean.com'
REPOSITORY = REGISTRY + '/crucible-beta/app'
CHANNEL = REPOSITORY + ':beta'
GIT_REPOSITORY = 'https://github.com/jz-lu/crucible.git'
DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']


class ReleaseError(ValueError):
    """An operator-readable fixed message; never raw provider error text."""


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n')


def policy():
    return json.loads(POLICY_PATH.read_text())


def runtime_path(name):
    return name.split('/')[0] in SOURCE_DIRS or name in SOURCE_FILES


def source_files(root):
    """Inventory only the source tree; never traverse data directories or links."""
    result = {}
    for name in SOURCE_DIRS:
        directory = root / name
        require(directory.is_dir() and not directory.is_symlink(), 'Missing source directory: ' + name)
        for path in sorted(directory.rglob('*')):
            require(not path.is_symlink(), 'Symlink in runtime source')
            if '__pycache__' in path.parts:
                continue
            if path.is_file():
                result[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    for name in SOURCE_FILES:
        path = root / name
        require(path.is_file() and not path.is_symlink(), 'Missing runtime input: ' + name)
        result[name] = digest(path.read_bytes())
    return result


def check_contract(files, contract):
    baseline = contract['baseline_files']
    changed = sorted(name for name in files.keys() | baseline.keys() if files.get(name) != baseline.get(name))
    # Preserve the original runtime inventory. An explicitly reviewed overlay
    # pins a particular source change; it does not make that module mutable.
    reviewed = contract.get('reviewed_overlay_files', {})
    require(isinstance(reviewed, dict) and all(
        isinstance(name, str) and runtime_path(name) and
        isinstance(sha, str) and re.fullmatch('[0-9a-f]{64}', sha)
        for name, sha in reviewed.items()), 'Invalid reviewed source overlay')
    expected = {**baseline, **reviewed}
    deviations = sorted(name for name in files.keys() | expected.keys() if files.get(name) != expected.get(name))
    allowed = set(contract['mutable_files'])
    blocked = [name for name in deviations if name in reviewed or (name not in allowed and
               not any(name.startswith(prefix) for prefix in contract['mutable_prefixes']))]
    require(not blocked, 'Reviewed runtime changed; ordinary release refused: ' + ', '.join(blocked))
    return changed


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], timeout=30).decode().strip()


def dependency_layer(contract, lock_bytes):
    """Validate the reviewed wheel-only change to the otherwise retained base."""
    layer = contract.get('dependency_layer')
    if layer is None:
        return [], b''
    require(layer.get('base_image') == contract['app_base'] and
            layer.get('requirements_sha256') == digest(lock_bytes), 'Dependency layer/base/lock mismatch')
    wheels = layer.get('wheels')
    require(isinstance(wheels, list) and 0 < len(wheels) <= 64, 'Invalid dependency wheel inventory')
    lines, names, filenames = [], set(), set()
    for wheel in wheels:
        name, version, filename = wheel['name'], wheel['version'], wheel['filename']
        url = urllib.parse.urlsplit(wheel['url'])
        require(re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', name) and name not in names and
                re.fullmatch('[0-9]+(?:\\.[0-9]+)*', version), 'Invalid dependency identity')
        require(filename == name.replace('-', '_') + '-' + version + '-py3-none-any.whl' and
                filename not in filenames and url.scheme == 'https' and url.netloc == 'files.pythonhosted.org' and
                not url.query and not url.fragment and url.path.startswith('/packages/') and
                url.path.rsplit('/', 1)[-1] == filename, 'Unreviewed wheel source')
        require(type(wheel['size']) is int and 0 < wheel['size'] <= 2097152 and
                re.fullmatch('[0-9a-f]{64}', wheel['sha256']), 'Invalid wheel bounds or hash')
        require((name + '==' + version) in lock_bytes.decode().splitlines(), 'Wheel differs from locked dependency')
        names.add(name)
        filenames.add(filename)
        lines.append(name + '==' + version + ' --hash=sha256:' + wheel['sha256'])
    return wheels, ('\n'.join(lines) + '\n').encode()


def fetch_dependencies(output):
    """Fetch only reviewed public wheels; Docker installation stays offline."""
    contract = policy()
    prepared = json.loads((output / 'prepared.json').read_text())
    require(prepared['runtime_contract_sha256'] == digest(POLICY_PATH.read_bytes()), 'Prepared dependency contract changed')
    context = output / 'context'
    wheels, requirements = dependency_layer(contract, (context / 'source/requirements.lock').read_bytes())
    if not wheels:
        return {'status': 'not_required', 'wheels': []}
    target = context / 'dependencies'
    require(target.is_dir() and not target.is_symlink() and
            (target / 'requirements.lock').read_bytes() == requirements, 'Dependency staging changed')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    verified = []
    for wheel in wheels:
        destination = target / wheel['filename']
        require(not destination.exists() and not destination.is_symlink(), 'Use fresh dependency staging')
        with opener.open(wheel['url'], timeout=30) as response:
            require(response.status == 200, 'Dependency download failed')
            raw = response.read(wheel['size'] + 1)
        require(len(raw) == wheel['size'] and digest(raw) == wheel['sha256'], 'Dependency download identity mismatch')
        with destination.open('xb') as handle:
            handle.write(raw)
        destination.chmod(0o444)
        verified.append({key: wheel[key] for key in ('name', 'version', 'filename', 'sha256', 'size')})
    result = {'status': 'passed', 'base_image': contract['app_base'], 'wheels': verified,
              'runtime_contract_sha256': prepared['runtime_contract_sha256']}
    write_json(output / 'dependency-wheels.json', result)
    return result


def native_addition(contract):
    """Validate the separately reviewed, additive NTRU-4 runtime payload."""
    layer = contract.get('native_addition')
    if layer is None:
        return None
    require(type(layer) is dict and layer.get('format') == 'crucible-native-addition-v1' and
            layer.get('base_image') == contract['app_base'], 'Native addition/base mismatch')
    require(layer.get('scheme_id') == 'sntrup' and layer.get('version') == '4' and
            layer.get('directory') == '.native/ntru-natural' and
            any((r['scheme_id'], r['version']) == ('sntrup', '4') for r in contract['releases']),
            'Unreviewed native addition destination or release')
    return _native_pair(layer, 'ntru-native-candidate.yml', 'crucible-ntru-natural-worker', 'build-manifest.json', 'native/')


# A source registration does not select or approve a Linux runtime.
# Each worker has one release, one profile set, and its own reviewed directory.
class ResearchWorker(NamedTuple):
    title: str
    scheme: str
    version: str
    levels: int
    sources: tuple


RESEARCH_WORKERS = {
    'csidh': ResearchWorker('CSIDH', 'csidh-kem', 'csidh-action-v1', 64, (
        'ce_kem.h', 'csidh_adapter.c', 'worker.c', 'specification.txt')),
    'qfesta': ResearchWorker('QFESTA Split', 'qfesta-kem', 'qfesta-split-v1', 32, (
        'ce_kem.h', 'qfesta_adapter.c', 'qfesta_codec.h', 'qfesta_coins.h', 'qfesta_curve.h',
        'qfesta_field.h', 'qfesta_norm.h', 'qfesta_radical.h', 'qfesta_tables.h', 'qfesta_theta.h',
        'settings.json', 'specification.txt', 'worker.c')),
}


def research_native_addition(contract, family):
    require(family in RESEARCH_WORKERS, 'Unknown research worker')
    spec = RESEARCH_WORKERS[family]
    layer = contract.get(family + '_native_addition')
    if layer is None:
        return None
    require(type(layer) is dict and layer.get('format') == 'crucible-native-addition-v1' and
            layer.get('base_image') == contract['app_base'] and
            layer.get('scheme_id') == spec.scheme and layer.get('version') == spec.version and
            layer.get('directory') == '.local/' + family and
            any((r['scheme_id'], r['version'], r['profiles']) == (spec.scheme, spec.version, spec.levels)
                for r in contract['releases']), f'Invalid {spec.title} worker destination, base or release')
    return _native_pair(layer, 'code-native-candidates.yml', 'worker', 'receipt.json', family + '/')


def research_selection(root, contract, family):
    layer = research_native_addition(contract, family)
    spec = RESEARCH_WORKERS[family]
    path = root / 'crucible/data/approved_beta_releases.json'
    if path.is_file() and f'{spec.scheme}@{spec.version}' in json.loads(path.read_bytes())['releases']:
        require(layer is not None, f'{spec.title} admission requires a reviewed AMD64 worker')
    return layer


def _native_pair(layer, workflow, worker, metadata, prefix):
    archive = layer['archive']
    require(type(archive) is dict and type(archive.get('size')) is int and
            0 < archive['size'] <= 8 * 1024 * 1024 and
            isinstance(archive.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', archive['sha256']),
            'Invalid native archive bounds or identity')
    require(archive.get('repository') == 'jz-lu/crucible' and
            archive.get('workflow') == '.github/workflows/' + workflow and
            all(type(archive.get(key)) is int and 0 < archive[key] < 10**20
                for key in ('artifact_id', 'run_id', 'run_attempt')) and
            isinstance(archive.get('source_revision'), str) and
            re.fullmatch('[0-9a-f]{40}', archive['source_revision']), 'Invalid native archive provenance')
    files = layer['files']
    require(type(files) is list and len(files) == 2 and
            {f.get('name') for f in files if type(f) is dict} ==
            {worker, metadata}, 'Invalid native payload inventory')
    for item in files:
        executable = item['name'] == worker
        require(item.get('member') == prefix + item['name'] and
                type(item.get('size')) is int and 0 < item['size'] <= (6 * 1024 * 1024 if executable else 65536) and
                isinstance(item.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', item['sha256']) and
                item.get('mode') == (0o555 if executable else 0o444), 'Invalid native payload identity or mode')
    return layer


def verify_research_receipt(payload, contract, family):
    """Check binding to reviewed public source. Never execute a candidate here."""
    spec = RESEARCH_WORKERS[family]
    info = json.loads(payload['receipt.json'])
    require(type(info) is dict and info.get('format') == f'crucible-{family}-worker-v1' and
            info.get('worker_sha256') == digest(payload['worker']) and
            type(info.get('checked')) is int and info['checked'] == spec.levels,
            f'{spec.title} worker or coverage differs from qualification')
    files = {**contract['baseline_files'], **contract['reviewed_overlay_files']}
    expected = {k: files[f'scripts/{family}/{k}'] for k in spec.sources}
    require(info.get('sources') == expected and
            info.get('profiles_sha256') == files[f'crucible/data/{family}_profiles.json'],
            f'{spec.title} worker does not match reviewed sources')
    static = info.get('static_dependency')
    require(type(static) is dict and static.get('machine') == 'x86_64' and
            info.get('libcrypto') == '3.6.3' and
            static.get('archive_sha256') == '243a86649cf6f23eeb6a2ff2456e09e5d77dd9018a54d3d96b0c6bdd6ba6c7f1' and
            static.get('builder_sha256') == 'cbcb61d4eebbad568b58205d8efac79dcd451c274abe0f4c2519353a2b3e4d76' and
            type(static.get('library_sha256')) is str and re.fullmatch('[0-9a-f]{64}', static['library_sha256']),
            f'{spec.title} requires the pinned AMD64 static dependency')


def native_payload(raw, layer):
    """Read two pinned files in memory; never extract archive paths or run code."""
    require(len(raw) == layer['archive']['size'] and digest(raw) == layer['archive']['sha256'],
            'Native archive differs from reviewed bytes')
    result = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        require(0 < len(members) <= 64 and len({m.filename for m in members}) == len(members) and
                sum(m.file_size for m in members) <= 32 * 1024 * 1024,
                'Invalid native archive inventory or expanded size')
        for member in members:
            path = Path(member.filename)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in member.filename and
                    stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG, stat.S_IFDIR),
                    'Invalid native archive path or file type')
        for item in layer['files']:
            member = archive.getinfo(item['member'])
            require(not member.is_dir() and member.file_size == item['size'], 'Native member size mismatch')
            value = archive.read(member)
            require(len(value) == item['size'] and digest(value) == item['sha256'], 'Native member identity mismatch')
            result[item['name']] = value
    research = any(layer.get('scheme_id') == spec.scheme for spec in RESEARCH_WORKERS.values())
    worker = result['worker' if research else 'crucible-ntru-natural-worker']
    require(worker[:7] == b'\x7fELF\x02\x01\x01' and worker[18:20] == b'\x3e\x00',
            'Native worker must be Linux ELF64 AMD64')
    return result


def stage_native(output, archive_path, *, family=None):
    """Stage a retained, digest-pinned candidate for the offline image build."""
    contract = policy()
    layer = native_addition(contract) if family is None else research_native_addition(contract, family)
    name = 'native-addition' if family is None else family + '-native-addition'
    require(layer is not None, 'No reviewed native addition is selected')
    prepared = json.loads((output / 'prepared.json').read_text())
    require(prepared['runtime_contract_sha256'] == digest(POLICY_PATH.read_bytes()),
            'Prepared native addition contract changed')
    require(archive_path.is_file() and not archive_path.is_symlink() and
            archive_path.stat().st_size == layer['archive']['size'], 'Missing or oversized native archive')
    with archive_path.open('rb') as source:
        raw = source.read(layer['archive']['size'] + 1)
    payload = native_payload(raw, layer)
    if family is not None:
        verify_research_receipt(payload, contract, family)
    context = output / 'context'
    require(context.is_dir() and not context.is_symlink(), 'Invalid prepared context')
    target = context / name
    require(not target.exists() and not target.is_symlink(), 'Use fresh native staging')
    target.mkdir(mode=0o755)
    for item in layer['files']:
        path = target / item['name']
        with path.open('xb') as destination:
            destination.write(payload[item['name']])
        path.chmod(item['mode'])
    receipt = {'status': 'passed', 'base_image': contract['app_base'],
               'archive_sha256': layer['archive']['sha256'], 'directory': layer['directory'],
               'files': {item['name']: item['sha256'] for item in layer['files']},
               'runtime_contract_sha256': prepared['runtime_contract_sha256'],
               'executed': False, 'published': False}
    write_json(output / (name + '.json'), receipt)
    return receipt


def verify_native_addition(root, contract, *, family=None):
    layer = native_addition(contract) if family is None else research_selection(root, contract, family)
    if layer is None:
        return {'status': 'not_required'}
    directory = root / layer['directory']
    require(directory.is_dir() and not directory.is_symlink() and not directory.parent.is_symlink() and
            {p.name for p in directory.iterdir()} == {item['name'] for item in layer['files']},
            'Native addition directory differs from reviewed inventory')
    for item in layer['files']:
        path = directory / item['name']
        require(path.is_file() and not path.is_symlink() and path.stat().st_size == item['size'] and
                stat.S_IMODE(path.stat().st_mode) == item['mode'] and path.stat().st_uid == 0 and
                digest(path.read_bytes()) == item['sha256'], 'Installed native addition differs from reviewed bytes')
    return {'status': 'passed', 'files': {item['name']: item['sha256'] for item in layer['files']}}


def code_native_addition(contract):
    """Only the two qualified new code families, in an unused directory."""
    layer = contract.get('code_native_addition')
    if layer is None:
        return None
    require(type(layer) is dict and layer.get('format') == 'crucible-code-native-addition-v1'
            and layer.get('base_image') == contract['app_base']
            and layer.get('directory') == '.native/code-generators', 'Unreviewed code-native destination or base')
    require(layer.get('repository') == 'jz-lu/crucible'
            and layer.get('workflow') == '.github/workflows/code-native-candidates.yml'
            and layer.get('source_revision') == '33cc2d40083412dec786b8ad03c4562c96e21e6d'
            and layer.get('run_id') == 47307382688 and layer.get('run_attempt') == 1,
            'Unreviewed code-native qualification')
    families = [('hqc', 'staged-v51-research-v4', 67), ('classic-mceliece', 'rate-research-v2', 63)]
    require(all(any((r['scheme_id'], r['version']) == (scheme, version) for r in contract['releases'])
                for scheme, version, _ in families), 'Code-native release missing from contract')
    expected = {scheme + '/' + scheme + '-' + version + '-tier-' + str(n)
                for scheme, version, count in families for n in range(1, count + 1)}
    archives = layer.get('archives')
    require(type(archives) is list and len(archives) == 8, 'Invalid code-native archive set')
    paths, ids = set(), set()
    for archive in archives:
        require(type(archive) is dict and type(archive.get('artifact_id')) is int
                and 0 < archive['artifact_id'] < 10**20 and archive['artifact_id'] not in ids
                and type(archive.get('size')) is int and 0 < archive['size'] <= 64*1024*1024
                and isinstance(archive.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', archive['sha256']),
                'Invalid code-native archive identity or bounds')
        ids.add(archive['artifact_id'])
        require(type(archive.get('files')) is list and 1 <= len(archive['files']) <= 17,
                'Invalid code-native batch inventory')
        for item in archive['files']:
            require(type(item) is dict and item.get('path') in expected and item['path'] not in paths
                    and item.get('member') == 'build/export/' + item['path'].split('/')[1] + '/worker'
                    and type(item.get('size')) is int and 0 < item['size'] <= 16*1024*1024
                    and isinstance(item.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', item['sha256'])
                    and item.get('mode') == 0o555, 'Invalid code-native worker identity or path')
            paths.add(item['path'])
    require(paths == expected, 'Incomplete code-native worker inventory')
    return layer


def code_native_payload(raw, archive_pin):
    """Select exact ELF bytes, never extract paths or execute archive content."""
    require(len(raw) == archive_pin['size'] and digest(raw) == archive_pin['sha256'],
            'Code-native archive differs from reviewed bytes')
    payload = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        require(0 < len(members) <= 512 and len({m.filename for m in members}) == len(members)
                and sum(m.file_size for m in members) <= 256*1024*1024,
                'Invalid code-native archive inventory or expanded size')
        for member in members:
            path = Path(member.filename)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in member.filename
                    and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG, stat.S_IFDIR),
                    'Invalid code-native archive path or file type')
        for item in archive_pin['files']:
            member = archive.getinfo(item['member'])
            require(not member.is_dir() and member.file_size == item['size'], 'Code-native member size mismatch')
            raw_worker = archive.read(member)
            require(len(raw_worker) == item['size'] and digest(raw_worker) == item['sha256'],
                    'Code-native worker differs from reviewed bytes')
            require(raw_worker[:7] == b'\x7fELF\x02\x01\x01' and raw_worker[18:20] == b'\x3e\x00',
                    'Code-native worker must be Linux ELF64 AMD64')
            payload[item['path']] = raw_worker
    return payload


def stage_code_native(output, archive_directory):
    contract = policy()
    layer = code_native_addition(contract)
    require(layer is not None, 'No reviewed code-native addition is selected')
    prepared = json.loads((output / 'prepared.json').read_text())
    require(prepared['runtime_contract_sha256'] == digest(POLICY_PATH.read_bytes()),
            'Prepared code-native contract changed')
    require(archive_directory.is_dir() and not archive_directory.is_symlink(), 'Invalid code-native archive directory')
    context = output / 'context'
    require(context.is_dir() and not context.is_symlink(), 'Invalid prepared context')
    target = context / 'code-native-addition'
    require(not target.exists() and not target.is_symlink(), 'Use fresh code-native staging')
    target.mkdir(mode=0o755)
    target.chmod(0o755)
    for archive_pin in layer['archives']:
        path = archive_directory / (str(archive_pin['artifact_id']) + '.zip')
        require(path.is_file() and not path.is_symlink() and path.stat().st_size == archive_pin['size'],
                'Missing or oversized code-native archive')
        with path.open('rb') as stream:
            payload = code_native_payload(stream.read(archive_pin['size'] + 1), archive_pin)
        for item in archive_pin['files']:
            path = target / item['path']
            path.parent.mkdir(mode=0o755, exist_ok=True)
            path.parent.chmod(0o755)
            with path.open('xb') as destination:
                destination.write(payload[item['path']])
            path.chmod(item['mode'])
    receipt = {'status': 'passed', 'executed': False, 'published': False,
               'runtime_contract_sha256': prepared['runtime_contract_sha256'],
               'files': {i['path']: i['sha256'] for a in layer['archives'] for i in a['files']}}
    write_json(output / 'code-native-addition.json', receipt)
    return receipt


def verify_code_native_addition(root, contract):
    layer = code_native_addition(contract)
    if layer is None:
        return {'status': 'not_required'}
    directory = root / layer['directory']
    require(directory.is_dir() and not directory.is_symlink() and not directory.parent.is_symlink()
            and directory.stat().st_uid == 0 and stat.S_IMODE(directory.stat().st_mode) == 0o755,
            'Invalid installed code-native directory')
    require({p.name for p in directory.iterdir()} == {'hqc', 'classic-mceliece'}, 'Code-native family inventory changed')
    files = {i['path']: i for a in layer['archives'] for i in a['files']}
    for family in ('hqc', 'classic-mceliece'):
        sub = directory / family
        require(sub.is_dir() and not sub.is_symlink() and sub.stat().st_uid == 0
                and stat.S_IMODE(sub.stat().st_mode) == 0o755
                and {family + '/' + p.name for p in sub.iterdir()} == {p for p in files if p.startswith(family + '/')},
                'Code-native profile inventory changed')
    for name, item in files.items():
        path = directory / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size == item['size']
                and stat.S_IMODE(path.stat().st_mode) == 0o555 and path.stat().st_uid == 0
                and digest(path.read_bytes()) == item['sha256'], 'Installed code-native worker changed')
    return {'status': 'passed', 'files': {name: item['sha256'] for name, item in files.items()}}


def prepare(root, output, revision):
    require(re.fullmatch('[0-9a-f]{40}', revision), 'Expected full Git commit')
    require(git(root, 'rev-parse', 'HEAD') == revision, 'Checkout differs from selected commit')
    require(not git(root, 'status', '--porcelain'), 'Release requires a clean committed checkout')
    require(not output.exists() and not output.is_relative_to(root), 'Use a new output directory outside the checkout')
    files = source_files(root)
    tracked = set(git(root, 'ls-files', '-z').split('\0'))
    require(set(files) <= tracked, 'Untracked runtime input')
    require({name for name in tracked if runtime_path(name)} == set(files), 'Runtime inventory differs from Git')
    contract = policy()
    changed = check_contract(files, contract)
    wheels, dependency_requirements = dependency_layer(contract, (root / 'requirements.lock').read_bytes())
    addition = native_addition(contract)
    code_addition = code_native_addition(contract)
    workers = {key: research_selection(root, contract, key) for key in RESEARCH_WORKERS}
    output.mkdir(parents=True)
    context = output / 'context'
    context.mkdir()
    for name in files:
        target = context / 'source' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / name).read_bytes())
        target.chmod(0o444)
    release_id = 'beta-git-' + revision
    inventory = {'format': 'crucible-release-source-v1', 'source_revision': revision,
                 'base_image': contract['app_base'], 'base_config': contract['app_base_config'],
                 'files': files, 'changed_paths': changed,
                 'runtime_contract_sha256': digest(POLICY_PATH.read_bytes())}
    release = {'format': 'crucible-host-release-v1', 'release_id': release_id,
               'source_revision': revision, 'runtime_platform': 'Linux x86_64 Python ' + contract['python_version'],
               'runtime_inventory_file': 'RELEASE_SOURCE.json',
               'runtime_inventory_sha256': digest(canonical(inventory)),
               'review_evidence': 'Retained reviewed runtime; this release requires native image verification before publication.'}
    metadata = context / 'metadata'
    metadata.mkdir()
    (metadata / 'RELEASE_SOURCE.json').write_bytes(canonical(inventory))
    write_json(metadata / 'RELEASE.json', release)
    (metadata / 'SOURCE_REVISION').write_text(revision + '\n')
    for path in metadata.iterdir():
        path.chmod(0o444)
    # Dependency maintenance is explicit, wheel-only, hashed and offline. The
    # final installed versions are checked inside the exact image before native
    # tests/publication; changing the source lock alone cannot claim an upgrade.
    dependency_dockerfile = ''
    if wheels:
        dependencies = context / 'dependencies'
        dependencies.mkdir()
        (dependencies / 'requirements.lock').write_bytes(dependency_requirements)
        dependency_dockerfile = (
            'COPY --chown=0:0 dependencies/ /tmp/crucible-dependencies/\n'
            'RUN /opt/venv/bin/python -I -B -m pip --isolated install --no-index --no-deps --no-compile --require-hashes '
            '--find-links=/tmp/crucible-dependencies -r /tmp/crucible-dependencies/requirements.lock '
            '&& /opt/venv/bin/python -I -B -m pip --isolated check && rm -rf /tmp/crucible-dependencies\n')
    native_dockerfile = ''
    if addition:
        # Refuse replacement of an existing worker directory. The original native
        # runtime is retained; stage-native adds only the two reviewed new files.
        destination = '/opt/crucible/' + addition['directory']
        native_dockerfile = ('RUN test ! -e ' + destination + ' && test ! -L ' + destination + '\n'
                             'COPY --chown=0:0 native-addition/ ' + destination + '/\n')
    if code_addition:
        destination = '/opt/crucible/' + code_addition['directory']
        native_dockerfile += ('RUN test ! -e ' + destination + ' && test ! -L ' + destination + '\n'
                             'COPY --chown=0:0 code-native-addition/ ' + destination + '/\n')
    for key, layer in workers.items():
        if layer:
            destination = '/opt/crucible/' + layer['directory']
            native_dockerfile += ('RUN test ! -e ' + destination + ' && test ! -L ' + destination + '\n'
                                  'COPY --chown=0:0 ' + key + '-native-addition/ ' + destination + '/\n')
    # Replace complete source directories; COPY alone would leave deleted files.
    (context / 'Dockerfile').write_text(
        'FROM ' + contract['app_base'] + '\nUSER 0:0\n' + dependency_dockerfile + native_dockerfile +
        'RUN rm -rf /opt/crucible/crucible /opt/crucible/scripts /opt/crucible/web /opt/crucible/docs /opt/crucible/migrations\n'
        'COPY --chown=0:0 source/ /opt/crucible/\n'
        'COPY --chown=0:0 metadata/ /opt/crucible/\nUSER 10001:10001\n'
        'LABEL org.opencontainers.image.revision="' + revision + '" org.crucible.release="' + release_id + '"\n')
    for path in context.rglob('*'):
        if path.is_dir():
            path.chmod(0o755)
    prepared = {'format': 'crucible-release-prepared-v1', 'source_revision': revision,
                'release_id': release_id, 'release_sha256': digest((metadata / 'RELEASE.json').read_bytes()),
                'runtime_contract_sha256': digest(POLICY_PATH.read_bytes()),
                'retained_backup_image': contract['retained_backup_image'], 'changed_paths': changed}
    write_json(output / 'prepared.json', prepared)
    shutil.copy2(POLICY_PATH, output / POLICY_PATH.name)
    shutil.copy2(Path(__file__), output / 'release.py')
    return prepared


def check_research_exchanges(adapter, spec):
    """Exercise every installed setting and its own encoded key length."""
    manifests = adapter.manifests()
    require(len(manifests) == spec.levels, f'{spec.title} profile count changed')
    for manifest in manifests:
        sample = adapter.generate(manifest['profile_id'])
        require(sample.diagnostics['shared_secret_matches'] is True and
                len(sample.target) == manifest['encoding']['shared_secret_bytes'],
                f'Installed {spec.title} worker failed an honest exchange')
    return len(manifests)


def verify_runtime(root, contract):
    """Executed inside the exact new image, without app startup or database."""
    require(platform.system() == 'Linux' and platform.machine() == 'x86_64', 'Native Linux AMD64 required')
    require(platform.python_version() == contract['python_version'], 'Python runtime changed')
    require(os.geteuid() == 10001 and os.getegid() == 10001, 'Unexpected image user')
    inventory = json.loads((root / 'RELEASE_SOURCE.json').read_text())
    release = json.loads((root / 'RELEASE.json').read_text())
    require(digest(canonical(inventory)) == release['runtime_inventory_sha256'], 'Release inventory mismatch')
    require(inventory['runtime_contract_sha256'] == digest(POLICY_PATH.read_bytes()), 'Runtime contract mismatch')
    require(source_files(root) == inventory['files'], 'Image source differs from exact commit')
    require((root / 'SOURCE_REVISION').read_text().strip() == release['source_revision'] == inventory['source_revision'], 'Revision mismatch')
    check_contract(inventory['files'], contract)
    dependencies = verify_dependencies(root)
    addition = verify_native_addition(root, contract)
    code_addition = verify_code_native_addition(root, contract)
    workers = {key: verify_native_addition(root, contract, family=key) for key in RESEARCH_WORKERS}
    sys.path.insert(0, str(root))
    from crucible import registry
    require(Path(registry.__file__).resolve() == root / 'crucible/registry.py', 'Wrong registry import')
    registry.validate_registry()
    for family, result in workers.items():
        if result['status'] == 'passed':
            spec = RESEARCH_WORKERS[family]
            adapter = registry.adapter_for(spec.scheme, spec.version)
            result['exchanges'] = check_research_exchanges(adapter, spec)
    expected = {(r['scheme_id'], r['version']): r for r in contract['releases']}
    require(set(registry.ADAPTERS) == set(expected), 'Registered release set changed')
    profiles = 0
    for identity, row in expected.items():
        manifests = registry.adapter_for(*identity).manifests()
        require(len(manifests) == row['profiles'] and digest(canonical(manifests)) == row['manifests_sha256'], 'Reviewed scheme manifest changed: ' + repr(identity))
        profiles += len(manifests)
    require(len(expected) == 39 and profiles == 1770, 'Unexpected reviewed catalogue')
    require(not any(name in sys.modules for name in ('crucible.app', 'crucible.db', 'crucible.config')), 'Unexpected application initialization')
    return {'status': 'passed', 'releases': len(expected), 'profiles': profiles, 'database_access': False,
            'source_revision': release['source_revision'], 'dependencies': dependencies,
            'native_addition': addition, 'code_native_addition': code_addition,
            **{k + '_native_addition': value for k, value in workers.items()}}


def verify_dependencies(root, *, distributions=None, environment=None):
    """Check the installed image, not merely the lock copied into its source.

    No app imports, network or package installation. Extra tooling is inventoried
    separately; every active locked dependency must have exactly one installation
    at its reviewed version. Native artifact validation remains a separate gate.
    """
    from importlib import metadata
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    raw = (root / 'requirements.lock').read_bytes()
    expected, seen = {}, set()
    for line in raw.decode().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        req = Requirement(line)
        name = canonicalize_name(req.name)
        pins = list(req.specifier)
        require(name not in seen and not req.url and not req.extras and
                len(pins) == 1 and pins[0].operator == '==' and '*' not in pins[0].version,
                'Expected unique, exact dependency pins')
        seen.add(name)
        if req.marker is None or req.marker.evaluate(environment):
            expected[name] = pins[0].version
    require(bool(expected), 'Empty dependency lock')
    installed = {}
    for distribution in metadata.distributions() if distributions is None else distributions:
        name = canonicalize_name(distribution.metadata['Name'])
        require(name not in installed, 'Duplicate installed distribution: ' + name)
        installed[name] = distribution.version
    mismatches = sorted(name for name, version in expected.items() if installed.get(name) != version)
    require(not mismatches, 'Installed dependencies differ from lock; rebuild dependency base: ' + ', '.join(mismatches))
    return {'requirements_sha256': digest(raw), 'locked_packages': expected,
            'installed_packages': dict(sorted(installed.items()))}


def docker(*args, timeout=120):
    return subprocess.check_output([*DOCKER, *args], timeout=timeout)


def remove_owned_check(name, image, image_ids):
    try:
        container, = json.loads(docker('container', 'inspect', name, timeout=20))
    except subprocess.CalledProcessError:
        require(not docker('ps', '-aq', '--filter', 'name=^/' + name + '$', timeout=20).strip(),
                'Container cleanup needs operator inspection')
        return
    require(container['Name'] == '/' + name and container['Config']['Image'] == image and
            container['Config']['Labels'].get('org.crucible.release-check') == name and
            container['Image'] in image_ids and re.fullmatch('[0-9a-f]{64}', container['Id']),
            'Refusing cleanup of a container whose ownership differs')
    docker('rm', '-f', container['Id'], timeout=20)


def checked_config_digest(build, inspected):
    """Bind a Docker/containerd build to its actual local image configuration.

    Newer containerd stores use the manifest as image ID and omit Buildx's
    config field. Accept the daemon's config annotation only when both sources
    identify that exact single-platform manifest. Never substitute the image ID
    for the config digest; publication still verifies the registry config.
    """
    value = build.get('containerimage.config.digest')
    observed = inspected.get('Descriptor', {})
    annotation = observed.get('annotations', {}).get('config.digest')
    if value is not None:
        require(isinstance(value, str) and re.fullmatch('sha256:[0-9a-f]{64}', value),
                'Invalid built image config identity')
        require(annotation is None or annotation == value, 'Local config annotation differs from build')
        return value
    descriptor = build.get('containerimage.descriptor', {})
    manifest = build.get('containerimage.digest')
    require(isinstance(manifest, str) and re.fullmatch('sha256:[0-9a-f]{64}', manifest) and
            descriptor.get('digest') == observed.get('digest') == inspected.get('Id') == manifest and
            descriptor.get('mediaType') == observed.get('mediaType') and
            descriptor.get('mediaType') in {'application/vnd.oci.image.manifest.v1+json',
                                           'application/vnd.docker.distribution.manifest.v2+json'} and
            isinstance(annotation, str) and re.fullmatch('sha256:[0-9a-f]{64}', annotation),
            'Missing verified local image config identity')
    return annotation


def recorded_config_digest(output, receipt):
    """Reuse a checked config without changing the original builder metadata."""
    raw = (output / 'build-metadata.json').read_bytes()
    build = json.loads(raw)
    value = build.get('containerimage.config.digest')
    if value is None:
        value = receipt.get('image_config_digest')
        require(receipt.get('build_metadata_sha256') == digest(canonical(build)) and
                build.get('containerimage.digest') == receipt.get('local_image_id') and
                build.get('containerimage.descriptor', {}).get('digest') == receipt.get('local_image_id'),
                'Checked build identity changed')
    require(isinstance(value, str) and re.fullmatch('sha256:[0-9a-f]{64}', value),
            'Missing checked image config identity')
    require(receipt.get('image_config_digest', value) == value, 'Checked config differs from build')
    return value


def check_image(root, output, image):
    require(re.fullmatch(r'crucible-beta-check:[0-9a-f]{40}', image), 'Unexpected local image tag')
    contract = policy()
    inspected, = json.loads(docker('image', 'inspect', image))
    require(inspected['Os'] == 'linux' and inspected['Architecture'] == 'amd64' and
            inspected['Config']['User'] == '10001:10001', 'Unexpected native image configuration')
    prepared = json.loads((output / 'prepared.json').read_text())
    build_raw = (output / 'build-metadata.json').read_bytes()
    config_digest = checked_config_digest(json.loads(build_raw), inspected)
    require(prepared['source_revision'] == image.split(':')[1], 'Image/source mismatch')
    evidence = output / 'evidence'
    evidence.mkdir()
    results = {}
    batches = {'runtime': ['-B', '/checks/release.py', 'verify-runtime']}
    for name, files in contract['native_test_batches'].items():
        batches[name] = ['-B', '-m', 'pytest', '-q', '--tb=short', '-p', 'no:cacheprovider',
                         '-o', 'tmp_path_retention_policy=failed',
                         '-o', 'faulthandler_timeout=30', *['/opt/crucible/tests/' + f for f in files]]
    for label, arguments in batches.items():
        name = 'crucible-release-' + uuid.uuid4().hex
        command = [*DOCKER, 'run', '--name', name, '--label', 'org.crucible.release-check=' + name,
                   '--platform', 'linux/amd64', '--network', 'none',
                   '--read-only', '--cpus', '2', '--memory', '1g', '--memory-swap', '1g', '--pids-limit', '128',
                   '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                   '--tmpfs', '/tmp:rw,noexec,nosuid,size=128m',
                   '--mount', 'type=bind,src=' + str(output) + ',dst=/checks,readonly',
                   # Preserve the source-tree layout: tests resolving sibling
                   # docs/web/data must inspect the exact built image contents.
                   '--mount', 'type=bind,src=' + str(root / 'tests') + ',dst=/opt/crucible/tests,readonly',
                   '--entrypoint', '/opt/venv/bin/python', image, *arguments]
        try:
            with (evidence / (label + '.log')).open('xb') as log:
                completed = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=300)
            require(completed.returncode == 0, 'Native release check failed: ' + label)
            if label != 'runtime':
                log_text = (evidence / (label + '.log')).read_text()
                require(' passed' in log_text and ' skipped' not in log_text, 'Native test suite did not execute completely: ' + label)
            results[label] = 'passed'
        finally:
            # UUID name belongs to this disposable check only. No service or
            # unrelated container is selected, even when the test times out.
            remove_owned_check(name, image, {inspected['Id'], config_digest})
    receipt = {**prepared, 'status': 'passed', 'native_checks': results, 'local_image': image,
               'local_image_id': inspected['Id'], 'image_config_digest': config_digest,
               'build_metadata_sha256': digest(canonical(json.loads(build_raw))),
               'deployment_performed': False, 'published': False}
    write_json(output / 'verified.json', receipt)
    return receipt


def credentials(directory, raw):
    require(len(raw) <= 16384, 'Invalid registry credential input')
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, 'Duplicate registry credential field')
            value[key] = item
        return value
    value = json.loads(raw, object_pairs_hook=unique)
    require(type(value) is dict and set(value) == {'auths'} and
            type(value['auths']) is dict and set(value['auths']) == {REGISTRY}, 'Unexpected Docker credential hosts')
    entry = value['auths'][REGISTRY]
    require(type(entry) is dict and set(entry) == {'auth'} and type(entry['auth']) is str, 'Credential helpers are not accepted')
    decoded = base64.b64decode(entry['auth'], validate=True)
    require(base64.b64encode(decoded).decode() == entry['auth'], 'Noncanonical registry authentication')
    user, separator, password = decoded.partition(b':')
    require(separator and user and password and all(32 <= b <= 126 for b in decoded), 'Invalid registry authentication')
    directory.mkdir(mode=0o700)
    with open(directory / 'config.json', 'x', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
        json.dump(value, stream)


def authenticate(directory, token):
    """Exchange the repository token for a fresh one-hour registry credential."""
    require(not directory.exists(), 'Use a new registry authentication directory')
    require(type(token) is str and 20 <= len(token) <= 4096 and
            all(33 <= ord(c) <= 126 for c in token), 'Missing registry API token')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_args, **_kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(
        'https://api.digitalocean.com/v2/registries/crucible-beta/docker-credentials?read_write=true&expiry_seconds=3600',
        headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'})
    with opener.open(request, timeout=20) as response:
        require(response.status == 200, 'Registry authentication exchange failed')
        raw = response.read(16385)
    credentials(directory, raw)


def publish(output, run_id, attempt):
    require(re.fullmatch('[0-9]+', run_id) and re.fullmatch('[0-9]+', attempt), 'Expected GitHub run identity')
    receipt = json.loads((output / 'verified.json').read_text())
    require(receipt['status'] == 'passed' and receipt['published'] is False, 'Verified image required')
    local = receipt['local_image']
    inspected, = json.loads(docker('image', 'inspect', local))
    require(inspected['Id'] == receipt['local_image_id'], 'Image changed after verification')
    config_digest = recorded_config_digest(output, receipt)
    tag = 'git-' + receipt['source_revision'] + '-' + run_id + '-' + attempt
    target = REPOSITORY + ':' + tag
    docker('image', 'tag', local, target)
    # The SHA + unique GitHub run/attempt makes this a fresh, non-reused tag.
    # The digest, not tag mutability, is authoritative after publication.
    raw = docker('image', 'push', target, timeout=900).decode()
    matches = re.findall(r'digest: (sha256:[0-9a-f]{64})', raw)
    require(len(matches) == 1, 'Uncertain push outcome; inspect registry before retrying')
    reference = REPOSITORY + '@' + matches[0]
    remote = json.loads(docker('manifest', 'inspect', reference))
    require(remote['config']['digest'] == config_digest, 'Published image config differs from tested build')
    receipt.update(published=True, registry_reference=reference, registry_tag=tag,
                   registry_tag_reference=target,
                   image_config_digest=config_digest, deployment_performed=False)
    write_json(output / 'published.json', receipt)
    return receipt


def current_main(root):
    # Reuse checkout's contents-read GitHub authentication, never a new provider
    # credential. Read the fixed remote directly, not an outdated tracking ref.
    value = git(root, 'ls-remote', '--exit-code', GIT_REPOSITORY, 'refs/heads/main')
    match = re.fullmatch(r'([0-9a-f]{40})\trefs/heads/main', value)
    require(match is not None, 'Could not establish the current main revision')
    return match.group(1)


def registry_manifest(reference):
    require(reference == CHANNEL or re.fullmatch(re.escape(REPOSITORY) + r'@sha256:[0-9a-f]{64}', reference),
            'Unexpected registry manifest reference')
    # Buildx --raw emits the original bytes without a trailing presentation
    # newline. Hash those bytes, never reserialize JSON to identify a manifest.
    raw = docker('buildx', 'imagetools', 'inspect', '--raw', reference, timeout=60)
    require(0 < len(raw) <= 1048576, 'Unexpected registry manifest size')
    return raw


def promote(root, output, run_id, attempt):
    """Move only beta to the exact already-published, tested single manifest."""
    require(re.fullmatch('[0-9]+', run_id) and re.fullmatch('[0-9]+', attempt), 'Expected GitHub run identity')
    require(not (output / 'promotion.json').exists(), 'Promotion already recorded; inspect before retrying')
    verified = json.loads((output / 'verified.json').read_text())
    published = json.loads((output / 'published.json').read_text())
    revision = published['source_revision']
    require(re.fullmatch('[0-9a-f]{40}', revision), 'Expected full published Git commit')
    required_checks = {'runtime': 'passed', **{name: 'passed' for name in policy()['native_test_batches']}}
    require(verified['status'] == published['status'] == 'passed' and
            verified['published'] is False and published['published'] is True and
            verified['native_checks'] == required_checks, 'Successful native verification and publication required')
    require(all(published.get(key) == value for key, value in verified.items() if key != 'published'),
            'Published receipt differs from verified image')
    tag = 'git-' + revision + '-' + run_id + '-' + attempt
    require(published['registry_tag'] == tag and published['registry_tag_reference'] == REPOSITORY + ':' + tag,
            'Publication does not belong to this release run')
    reference = published['registry_reference']
    require(re.fullmatch(re.escape(REPOSITORY) + r'@sha256:[0-9a-f]{64}', reference), 'Expected immutable published reference')
    expected_digest = reference.split('@')[1]
    config_digest = published['image_config_digest']
    require(re.fullmatch('sha256:[0-9a-f]{64}', config_digest) and
            config_digest == recorded_config_digest(output, verified), 'Published config differs from tested build')
    require(git(root, 'rev-parse', 'HEAD') == revision, 'Promotion checkout differs from published source')
    record = {'format': 'crucible-beta-promotion-v1', 'status': 'started',
              'source_revision': revision, 'registry_reference': reference, 'registry_tag': tag,
              'channel_reference': CHANNEL, 'expected_digest': expected_digest,
              'observed_digest': None, 'promotion_attempted': False, 'channel_digest_verified': False,
              'remote_side_effects_possible': False, 'automatic_deployment_may_be_triggered': False,
              'provider_configuration_changed': False, 'live_deployment_verified': False}
    write_json(output / 'promotion.json', record)
    try:
        raw = registry_manifest(reference)
        require('sha256:' + digest(raw) == expected_digest, 'Published manifest bytes differ from immutable digest')
        def unique_fields(pairs):
            value = dict(pairs)
            require(len(value) == len(pairs), 'Duplicate manifest field')
            return value
        manifest = json.loads(raw, object_pairs_hook=unique_fields)
        require(type(manifest) is dict and manifest.get('schemaVersion') == 2 and
                manifest.get('mediaType') in {'application/vnd.oci.image.manifest.v1+json',
                                             'application/vnd.docker.distribution.manifest.v2+json'} and
                'manifests' not in manifest and type(manifest.get('config')) is dict and
                manifest['config'].get('digest') == config_digest and
                type(manifest.get('layers')) is list and 0 < len(manifest['layers']) <= 128,
                'Expected the published single-platform image manifest')
        record['main_before'] = current_main(root)
        require(record['main_before'] == revision, 'Main advanced; publish the newer tested revision before promoting beta')
        # Persist uncertainty before invoking the sole remote mutation. Timeout,
        # cancellation or failed readback must never imply the tag stayed put.
        record.update(promotion_attempted=True, remote_side_effects_possible=True,
                      automatic_deployment_may_be_triggered=True)
        write_json(output / 'promotion.json', record)
        docker('buildx', 'imagetools', 'create', '--prefer-index=false', '--tag', CHANNEL,
               reference, timeout=180)
        record['observed_digest'] = 'sha256:' + digest(registry_manifest(CHANNEL))
        record['channel_digest_verified'] = record['observed_digest'] == expected_digest
        require(record['channel_digest_verified'], 'Beta tag differs from the tested manifest; inspect before retrying')
        # GitHub and the registry cannot form one atomic transaction. Detect a
        # concurrent main change, record the completed tag write, and do not
        # race a newer operator by attempting an automatic rollback.
        record['main_after'] = current_main(root)
        require(record['main_after'] == revision, 'Main changed during promotion; beta may already be deploying')
        record['status'] = 'passed'
    except Exception as error:
        record.update(status='needs_review' if record['promotion_attempted'] else 'blocked',
                      failure_class=type(error).__name__)
        raise
    finally:
        write_json(output / 'promotion.json', record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['contract', 'prepare', 'fetch-dependencies', 'stage-native', 'stage-csidh-native', 'stage-qfesta-native', 'stage-code-native', 'verify-runtime', 'check-image', 'authenticate', 'stage-pull-credentials', 'publish', 'promote'])
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--revision')
    parser.add_argument('--image')
    parser.add_argument('--run-id')
    parser.add_argument('--attempt')
    parser.add_argument('--native-archive', type=Path)
    parser.add_argument('--native-archives', type=Path)
    args = parser.parse_args()
    if args.command == 'contract':
        contract = policy()
        native_addition(contract)
        code_native_addition(contract)
        for family in RESEARCH_WORKERS:
            research_selection(args.source, contract, family)
        result = {'status': 'passed', 'changed_paths': check_contract(source_files(args.source), contract),
                  'scope': 'Source contract only; native verification not run'}
    elif args.command == 'verify-runtime':
        result = verify_runtime(Path('/opt/crucible'), policy())
    elif args.command == 'prepare':
        result = prepare(args.source.resolve(), args.output.resolve(), args.revision)
    elif args.command == 'fetch-dependencies':
        result = fetch_dependencies(args.output.resolve())
    elif args.command in ('stage-native', 'stage-csidh-native', 'stage-qfesta-native'):
        require(args.output is not None and args.native_archive is not None,
                'Native staging requires --output and --native-archive')
        family = None if args.command == 'stage-native' else args.command.split('-')[1]
        result = stage_native(args.output.resolve(), args.native_archive, family=family)
    elif args.command == 'stage-code-native':
        require(args.output is not None and args.native_archives is not None,
                'Code-native staging requires --output and --native-archives')
        result = stage_code_native(args.output.resolve(), args.native_archives)
    elif args.command == 'check-image':
        result = check_image(args.source.resolve(), args.output.resolve(), args.image)
    elif args.command == 'authenticate':
        authenticate(args.output, os.environ.pop('DIGITALOCEAN_REGISTRY_TOKEN', ''))
        result = {'credentials_written': True}
    elif args.command == 'stage-pull-credentials':
        credentials(args.output, os.environ.pop('CRUCIBLE_REGISTRY_PULL_CONFIG', '').encode())
        result = {'credentials_written': True}
    elif args.command == 'publish':
        result = publish(args.output.resolve(), args.run_id, args.attempt)
    else:
        result = promote(args.source.resolve(), args.output.resolve(), args.run_id, args.attempt)
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        # Never print authentication input or raw Docker command errors.
        result = {'status': 'failed', 'failure_class': type(error).__name__}
        if isinstance(error, ReleaseError):
            result['detail'] = str(error)
        print(json.dumps(result), file=sys.stderr)
        raise SystemExit(1)
