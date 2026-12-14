"""Offline native addition boundaries; no Docker, network or executable payload."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import zipfile

import pytest

from test_release_pipeline import release


def fixture_payload(extra=(), *, worker=None):
    worker = worker if worker is not None else b'\x7fELF\x02\x01\x01' + b'\0' * 11 + b'\x3e\0' + b'fixture-not-executable'
    values = {'crucible-ntru-natural-worker': worker, 'build-manifest.json': b'{"fixture":true}\n'}
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        for name, value in values.items():
            archive.writestr('native/' + name, value)
        for name, value in extra:
            archive.writestr(name, value)
    raw = stream.getvalue()
    layer = {'format': 'crucible-native-addition-v1', 'base_image': 'fixed-base',
             'scheme_id': 'sntrup', 'version': '4', 'directory': '.native/ntru-natural',
             'archive': {'size': len(raw), 'sha256': release.digest(raw),
                         'repository': 'jz-lu/crucible', 'workflow': '.github/workflows/ntru-native-candidate.yml',
                         'artifact_id': 123, 'run_id': 456, 'run_attempt': 1, 'source_revision': 'a' * 40},
             'files': [{'name': name, 'member': 'native/' + name, 'size': len(value),
                        'sha256': release.digest(value), 'mode': 0o555 if name.endswith('worker') else 0o444}
                       for name, value in values.items()]}
    return raw, layer, values


def contract_for(layer):
    return {'app_base': 'fixed-base', 'releases': [{'scheme_id': 'sntrup', 'version': '4'}],
            'native_addition': layer}


def prepared(tmp_path, monkeypatch, layer):
    output = tmp_path / 'release'
    (output / 'context').mkdir(parents=True)
    policy_path = tmp_path / 'contract.json'
    policy_path.write_text(json.dumps(contract_for(layer)))
    monkeypatch.setattr(release, 'POLICY_PATH', policy_path)
    (output / 'prepared.json').write_text(json.dumps({
        'runtime_contract_sha256': release.digest(policy_path.read_bytes())}))
    return output


def test_stages_only_two_pinned_members_without_extracting_evidence(tmp_path, monkeypatch):
    raw, layer, values = fixture_payload([('evidence/ignored.txt', b'not part of runtime')])
    output = prepared(tmp_path, monkeypatch, layer)
    archive = tmp_path / 'candidate.zip'
    archive.write_bytes(raw)
    receipt = release.stage_native(output, archive)
    target = output / 'context/native-addition'
    assert {p.name for p in target.iterdir()} == set(values)
    assert all((target / name).read_bytes() == value for name, value in values.items())
    assert stat.S_IMODE((target / 'crucible-ntru-natural-worker').stat().st_mode) == 0o555
    assert stat.S_IMODE((target / 'build-manifest.json').stat().st_mode) == 0o444
    assert receipt['executed'] is False and receipt['published'] is False
    assert json.loads((output / 'native-addition.json').read_text()) == receipt
    with pytest.raises(ValueError, match='fresh native staging'):
        release.stage_native(output, archive)
    assert not (output / 'context/evidence').exists()


@pytest.mark.parametrize('change', [lambda data: data + b'x', lambda data: data[:-1], lambda data: b'x' + data[1:]])
def test_archive_identity_is_checked_before_parsing_or_writing(change):
    raw, layer, _ = fixture_payload()
    with pytest.raises(ValueError, match='reviewed bytes'):
        release.native_payload(change(raw), layer)


@pytest.mark.parametrize('field,value', [('directory', '.native/sntrup'), ('directory', '../elsewhere'),
                                        ('base_image', 'another-base'), ('version', '3')])
def test_layer_cannot_replace_a_historical_worker_or_change_base(field, value):
    _, layer, _ = fixture_payload()
    layer[field] = value
    with pytest.raises(ValueError):
        release.native_addition(contract_for(layer))


def test_layer_requires_registered_release_and_exact_inventory():
    _, layer, _ = fixture_payload()
    contract = contract_for(layer)
    contract['releases'] = []
    with pytest.raises(ValueError, match='release'):
        release.native_addition(contract)
    for mutation in (lambda l: l['files'].append(dict(l['files'][0])),
                     lambda l: l['files'][0].update(member='../worker'),
                     lambda l: l['files'][0].update(mode=0o777),
                     lambda l: l['archive'].update(size=9 * 1024 * 1024)):
        candidate = deepcopy(layer)
        mutation(candidate)
        with pytest.raises(ValueError):
            release.native_addition(contract_for(candidate))


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'native\\escape'])
def test_archive_paths_are_checked_even_when_unselected(name):
    raw, layer, _ = fixture_payload([(name, b'unused')])
    with pytest.raises(ValueError, match='archive path'):
        release.native_payload(raw, layer)


def test_archive_rejects_duplicate_members_links_and_wrong_architecture():
    with pytest.warns(UserWarning, match='Duplicate name'):
        raw, layer, _ = fixture_payload([('native/build-manifest.json', b'duplicate')])
    with pytest.raises(ValueError, match='inventory'):
        release.native_payload(raw, layer)
    link = zipfile.ZipInfo('evidence/link')
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    raw, layer, _ = fixture_payload([(link, b'/private')])
    with pytest.raises(ValueError, match='file type'):
        release.native_payload(raw, layer)
    raw, layer, _ = fixture_payload(worker=b'not-linux-amd64')
    with pytest.raises(ValueError, match='ELF64 AMD64'):
        release.native_payload(raw, layer)


def test_member_hashes_and_sizes_are_independently_checked():
    raw, layer, _ = fixture_payload()
    for field, value, message in [('size', 10, 'size mismatch'), ('sha256', '0' * 64, 'identity mismatch')]:
        altered = deepcopy(layer)
        altered['files'][0][field] = value
        with pytest.raises(ValueError, match=message):
            release.native_payload(raw, altered)


def test_changed_prepared_contract_or_symlink_cannot_stage(tmp_path, monkeypatch):
    raw, layer, _ = fixture_payload()
    output = prepared(tmp_path, monkeypatch, layer)
    archive = tmp_path / 'candidate.zip'; archive.write_bytes(raw)
    linked = tmp_path / 'linked.zip'; linked.symlink_to(archive)
    with pytest.raises(ValueError, match='archive'):
        release.stage_native(output, linked)
    release.POLICY_PATH.write_text(release.POLICY_PATH.read_text() + '\n')
    with pytest.raises(ValueError, match='contract changed'):
        release.stage_native(output, archive)
    assert not (output / 'context/native-addition').exists()


def test_prepare_refuses_replacement_and_requires_staged_native_files(tmp_path, monkeypatch):
    _, layer, _ = fixture_payload()
    root = tmp_path / 'repo'; root.mkdir()
    for name in release.SOURCE_DIRS:
        (root / name).mkdir()
        (root / name / 'fixture.txt').write_text(name)
    for name in release.SOURCE_FILES:
        (root / name).write_text('fixture\n')
    contract = {**release.policy(), **contract_for(layer), 'baseline_files': release.source_files(root),
                'reviewed_overlay_files': {}}
    contract.pop('dependency_layer', None)
    # This synthetic repository registers only NTRU. Actual research worker
    # selections and their source inventories are tested on the real package.
    contract.pop('code_native_addition', None)
    for family in release.RESEARCH_WORKERS:
        contract.pop(family + '_native_addition', None)
    monkeypatch.setattr(release, 'policy', lambda: contract)
    for args in (['init'], ['add', '.'], ['-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                                          'commit', '-m', 'fixture']):
        subprocess.run(['git', '-C', str(root), *args], capture_output=True, check=True)
    output = tmp_path / 'prepared'
    release.prepare(root, output, release.git(root, 'rev-parse', 'HEAD'))
    dockerfile = (output / 'context/Dockerfile').read_text()
    assert 'RUN test ! -e /opt/crucible/.native/ntru-natural && test ! -L ' in dockerfile
    assert 'COPY --chown=0:0 native-addition/ /opt/crucible/.native/ntru-natural/' in dockerfile
    assert 'rm -rf /opt/crucible/.native' not in dockerfile
    assert not (output / 'context/native-addition').exists()  # Build fails until the pinned payload is staged.


def test_installed_inventory_hash_modes_and_ownership_are_required(tmp_path, monkeypatch):
    _, layer, values = fixture_payload()
    directory = tmp_path / layer['directory']; directory.mkdir(parents=True)
    for item in layer['files']:
        path = directory / item['name']; path.write_bytes(values[item['name']]); path.chmod(item['mode'])
    original_stat = Path.stat
    def root_owned(path, *args, **kwargs):
        observed = original_stat(path, *args, **kwargs)
        if path.parent == directory:
            fields = list(observed); fields[4] = 0
            return os.stat_result(fields)
        return observed
    monkeypatch.setattr(Path, 'stat', root_owned)
    assert release.verify_native_addition(tmp_path, contract_for(layer))['status'] == 'passed'
    target = directory / 'build-manifest.json'; target.chmod(0o644)
    with pytest.raises(ValueError, match='Installed native addition'):
        release.verify_native_addition(tmp_path, contract_for(layer))
    target.chmod(0o444)
    (directory / 'unreviewed').write_text('extra')
    with pytest.raises(ValueError, match='inventory'):
        release.verify_native_addition(tmp_path, contract_for(layer))


def test_workflow_stages_bounded_payload_before_build_without_writer_access():
    text = (release.ROOT / '.github/workflows/release-beta.yml').read_text()
    start = text.index('      - name: Stage the exact reviewed native addition')
    end = text.index('      - name: Obtain one-hour private registry credential', start)
    block = text[start:end]
    assert 'GH_TOKEN: ${{ github.token }}' in block
    assert 'DIGITALOCEAN_' not in block and 'secrets.' not in block
    assert 'ulimit -f 16384' in block and 'timeout 90 gh api --hostname github.com --method GET' in block
    assert 'stage-native --output "$RELEASE_OUTPUT" --native-archive "$archive"' in block
    assert text.index('Build application image offline') > end
    assert 'native-addition.json' in text
