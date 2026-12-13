"""CSIDH staging uses only inert bytes. No registry or deployment is contacted."""
from copy import deepcopy
import hashlib
import json
import stat
import zipfile

import pytest

from deploy import release, review_csidh_worker
from scripts import build_csidh_worker


def archive(tmp_path, *, receipt_change=None, other=False):
    worker = b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\x00' + b'inert test data'
    library = '1' * 64
    dep = dict(format='crucible-dependency-build-v1', source_version=build_csidh_worker.OPENSSL,
               source_archive_sha256=build_csidh_worker.ARCHIVE, builder_sha256=build_csidh_worker.BUILDER,
               library_sha256=library)
    info = {
        'format': 'crucible-csidh-worker-v1', 'worker_sha256': release.digest(worker), 'checked': 64,
        'sources': {k: build_csidh_worker.digest(build_csidh_worker.SOURCE/k) for k in build_csidh_worker.SOURCES},
        'profiles_sha256': build_csidh_worker.digest(build_csidh_worker.PROFILES),
        'libcrypto': dep['source_version'],
        'static_dependency': dict(machine='x86_64', archive_sha256=dep['source_archive_sha256'],
                                  builder_sha256=dep['builder_sha256'], library_sha256=library),
    }
    if receipt_change:
        receipt_change(info)
    path = tmp_path / 'candidate.zip'
    with zipfile.ZipFile(path, 'w') as candidate:
        candidate.writestr('csidh/worker', worker)
        candidate.writestr('csidh/receipt.json', json.dumps(info))
        candidate.writestr('dependency.json', json.dumps(dep))
        if other:
            candidate.writestr('extras.txt', b'not part of the qualification')
    return path


def proposed(path, **kwargs):
    details = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), revision='a'*40,
                   run=23, attempt=1, artifact=45)
    return review_csidh_worker.proposed_layer(release.policy(), path, **{**details, **kwargs})


def test_unqualified_admission_is_rejected(tmp_path):
    contract = release.policy()
    contract.pop('csidh_native_addition', None)
    assert release.csidh_selection(tmp_path, contract) is None
    policy = tmp_path / 'crucible/data/approved_beta_releases.json'
    policy.parent.mkdir(parents=True)
    policy.write_text(json.dumps({'releases': ['csidh-kem@csidh-action-v1']}))
    with pytest.raises(release.ReleaseError, match='requires a reviewed AMD64 worker'):
        release.csidh_selection(tmp_path, contract)


def test_exact_candidate_can_be_staged_offline_only(tmp_path, monkeypatch):
    path = archive(tmp_path)
    layer = proposed(path)
    contract = {**release.policy(), 'csidh_native_addition': layer}
    assert release.csidh_selection(tmp_path, contract) == layer
    pin = tmp_path / 'policy.json'
    pin.write_text(json.dumps(contract))
    monkeypatch.setattr(release, 'POLICY_PATH', pin)
    output = tmp_path / 'offline'
    (output / 'context').mkdir(parents=True)
    (output / 'prepared.json').write_text(json.dumps({'runtime_contract_sha256': release.digest(pin.read_bytes())}))
    result = release.stage_native(output, path, csidh=True)
    assert not result['executed'] and not result['published']
    directory = output / 'context/csidh-native-addition'
    assert set(p.name for p in directory.iterdir()) == {'worker', 'receipt.json'}
    assert not (output / 'context/native-addition').exists()
    for item in layer['files']:
        f = directory / item['name']
        assert stat.S_IMODE(f.stat().st_mode) == item['mode']
        assert release.digest(f.read_bytes()) == item['sha256']
    with pytest.raises(release.ReleaseError, match='fresh native staging'):
        release.stage_native(output, path, csidh=True)
    with pytest.raises(release.ReleaseError, match='reviewed bytes'):
        release.native_payload(path.read_bytes() + b'changed', layer)


@pytest.mark.parametrize('mutation', [
    lambda r: r.update(checked=63), lambda r: r.update(checked=64.0),
    lambda r: r.update(worker_sha256='1'*64), lambda r: r.update(profiles_sha256='3'*64),
    lambda r: r['sources'].update({'worker.c': '0'*64}),
    lambda r: r['static_dependency'].update(machine='aarch64'),
    lambda r: r['static_dependency'].update(archive_sha256='0'*64),
    lambda r: r['static_dependency'].update(library_sha256='2'*64),
])
def test_wrong_machine_incomplete_checks_or_different_inputs_rejected(tmp_path, mutation):
    with pytest.raises(release.ReleaseError, match='CSIDH'):
        proposed(archive(tmp_path, receipt_change=mutation))


def test_qualification_provenance_and_placement(tmp_path):
    path = archive(tmp_path)
    layer = proposed(path)
    for override in ({'run': False}, {'revision': 'branch'}, {'sha256': 'f'*64}, {'artifact': 0}):
        with pytest.raises(release.ReleaseError):
            proposed(path, **override)
    for change in [lambda l: l.update(directory='.native/ntru-natural'),
                   lambda l: l['archive'].update(workflow='.github/workflows/ntru-native-candidate.yml'),
                   lambda l: l['files'][0].update(member='native/worker'),
                   lambda l: l['files'][0].update(mode=0o777)]:
        wrong = deepcopy(layer)
        change(wrong)
        with pytest.raises(release.ReleaseError):
            release.csidh_native_addition({**release.policy(), 'csidh_native_addition': wrong})
    with pytest.raises(release.ReleaseError, match='inventory'):
        proposed(archive(tmp_path, other=True))


def test_worker_qualification_is_manual_and_separate_from_release():
    workflows = release.ROOT/'.github/workflows'
    candidate = (workflows/'code-native-candidates.yml').read_text().split('\n  csidh:\n')[1]
    assert "if: github.event_name == 'workflow_dispatch' && inputs.csidh" in candidate
    assert 'secrets.' not in candidate and 'DIGITALOCEAN' not in candidate
    assert 'b3fc5208a527f40e0aac619d5ea7945ed159d7ca' in candidate
    assert 'deploy.check_csidh_vectors --producer "$root/producer" --dependency' in candidate
    assert candidate.index('deploy.check_csidh_vectors') < candidate.index('scripts/build_csidh_worker.py --dependency')
    assert '-DRAND_priv_bytes' not in candidate
    assert 'path: csidh-candidate/payload/' in candidate and 'include-hidden-files' not in candidate
    text = (workflows/'release-beta.yml').read_text()
    stage = text.split('Stage the reviewed CSIDH worker if selected')[1].split('      - name:')[0]
    assert 'stage-csidh-native' in stage and 'timeout 90' in stage
    assert 'secrets.' not in stage and 'DIGITALOCEAN' not in stage
    assert text.index('stage-csidh-native') < text.index('Obtain one-hour private registry credential')


def test_qualification_inputs_are_pinned_before_compiling(tmp_path, monkeypatch):
    from deploy import check_csidh_vectors as check
    root = tmp_path / 'tests/fixtures/csidh'
    root.mkdir(parents=True)
    harness = root / 'conformance.c'
    harness.write_text('inert')
    cases = root / 'vectors.json'
    with pytest.raises(ValueError, match='conformance input'):
        check.load_cases(tmp_path)
    profiles = json.loads(check.worker.PROFILES.read_bytes())['profiles']
    cases.write_text(json.dumps(profiles))
    monkeypatch.setattr(check, 'FIXTURES', {p.name: check.worker.digest(p) for p in (cases, harness)})
    assert check.load_cases(tmp_path) == (harness, profiles)
    profiles[17]['last_prime'] += 2
    cases.write_text(json.dumps(profiles))
    with pytest.raises(ValueError, match='conformance input'):
        check.load_cases(tmp_path)
    monkeypatch.setitem(check.FIXTURES, cases.name, check.worker.digest(cases))
    with pytest.raises(ValueError, match='field mismatch at n=28'):
        check.load_cases(tmp_path)
