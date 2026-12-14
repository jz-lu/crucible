"""CSIDH and QFESTA staging uses only inert bytes. No registry or deployment is contacted."""
from copy import deepcopy
import hashlib
import json
import stat
import zipfile

import pytest

from deploy import release, review_csidh_worker, review_research_worker
from scripts import build_csidh_worker, build_qfesta_worker


@pytest.fixture(params=['csidh', 'qfesta'])
def family(request):
    return request.param


def archive(tmp_path, family, *, receipt_change=None, other=False):
    builder = build_csidh_worker if family == 'csidh' else build_qfesta_worker
    worker = b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\x00' + b'inert test data'
    library = '1' * 64
    dep = dict(format='crucible-dependency-build-v1', source_version=builder.OPENSSL,
               source_archive_sha256=builder.ARCHIVE, builder_sha256=builder.BUILDER,
               library_sha256=library)
    info = {
        'format': f'crucible-{family}-worker-v1', 'worker_sha256': release.digest(worker), 'checked': 64 if family == 'csidh' else 32,
        'sources': {k: builder.digest(builder.SOURCE/k) for k in builder.SOURCES},
        'profiles_sha256': builder.digest(builder.PROFILES),
        'libcrypto': dep['source_version'],
        'static_dependency': dict(machine='x86_64', archive_sha256=dep['source_archive_sha256'],
                                  builder_sha256=dep['builder_sha256'], library_sha256=library),
    }
    if receipt_change:
        receipt_change(info)
    path = tmp_path / 'candidate.zip'
    with zipfile.ZipFile(path, 'w') as candidate:
        candidate.writestr(family + '/worker', worker)
        candidate.writestr(family + '/receipt.json', json.dumps(info))
        candidate.writestr('dependency.json', json.dumps(dep))
        if other:
            candidate.writestr('extras.txt', b'not part of the qualification')
    return path


def proposed(path, family, **kwargs):
    details = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), revision='a'*40,
                   run=23, attempt=1, artifact=45)
    review = review_research_worker.proposed_layer(release.policy(), path, family=family, **{**details, **kwargs})
    if family == 'csidh':
        assert review_csidh_worker.proposed_layer(release.policy(), path, **{**details, **kwargs}) == review
    return review


def test_unqualified_admission_is_rejected(tmp_path, family):
    contract = release.policy()
    contract.pop(family + '_native_addition', None)
    assert release.research_selection(tmp_path, contract, family) is None
    policy = tmp_path / 'crucible/data/approved_beta_releases.json'
    policy.parent.mkdir(parents=True)
    spec = release.RESEARCH_WORKERS[family]
    policy.write_text(json.dumps({'releases': [spec.scheme + '@' + spec.version]}))
    with pytest.raises(release.ReleaseError, match='requires a reviewed AMD64 worker'):
        release.research_selection(tmp_path, contract, family)


def test_exact_candidate_can_be_staged_offline_only(tmp_path, monkeypatch, family):
    path = archive(tmp_path, family)
    layer = proposed(path, family)
    contract = {**release.policy(), family + '_native_addition': layer}
    assert release.research_selection(tmp_path, contract, family) == layer
    pin = tmp_path / 'policy.json'
    pin.write_text(json.dumps(contract))
    monkeypatch.setattr(release, 'POLICY_PATH', pin)
    output = tmp_path / 'offline'
    (output / 'context').mkdir(parents=True)
    (output / 'prepared.json').write_text(json.dumps({'runtime_contract_sha256': release.digest(pin.read_bytes())}))
    result = release.stage_native(output, path, family=family)
    assert not result['executed'] and not result['published']
    directory = output / 'context' / (family + '-native-addition')
    assert set(p.name for p in directory.iterdir()) == {'worker', 'receipt.json'}
    assert not (output / 'context/native-addition').exists()
    for item in layer['files']:
        f = directory / item['name']
        assert stat.S_IMODE(f.stat().st_mode) == item['mode']
        assert release.digest(f.read_bytes()) == item['sha256']
    with pytest.raises(release.ReleaseError, match='fresh native staging'):
        release.stage_native(output, path, family=family)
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
def test_wrong_machine_incomplete_checks_or_different_inputs_rejected(tmp_path, mutation, family):
    with pytest.raises(release.ReleaseError, match=release.RESEARCH_WORKERS[family].title):
        proposed(archive(tmp_path, family, receipt_change=mutation), family)


def test_qualification_provenance_and_placement(tmp_path, family):
    path = archive(tmp_path, family)
    layer = proposed(path, family)
    for override in ({'run': False}, {'revision': 'branch'}, {'sha256': 'f'*64}, {'artifact': 0}):
        with pytest.raises(release.ReleaseError):
            proposed(path, family, **override)
    for change in [lambda l: l.update(directory='.native/ntru-natural'),
                   lambda l: l['archive'].update(workflow='.github/workflows/ntru-native-candidate.yml'),
                   lambda l: l['files'][0].update(member='native/worker'),
                   lambda l: l['files'][0].update(mode=0o777)]:
        wrong = deepcopy(layer)
        change(wrong)
        with pytest.raises(release.ReleaseError):
            release.research_native_addition({**release.policy(), family + '_native_addition': wrong}, family)
    other = 'qfesta' if family == 'csidh' else 'csidh'
    with pytest.raises(release.ReleaseError, match='inventory'):
        proposed(path, other)
    with pytest.raises(release.ReleaseError, match='inventory'):
        proposed(archive(tmp_path, family, other=True), family)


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


@pytest.mark.parametrize(('family', 'size'), [('csidh', 32), ('qfesta', 49)])
def test_image_check_uses_all_declared_levels_and_the_right_secret_size(family, size):
    from types import SimpleNamespace
    from crucible import csidh, qfesta

    spec = release.RESEARCH_WORKERS[family]
    adapter = csidh if family == 'csidh' else qfesta
    invoked = []
    sample = SimpleNamespace(target=bytes(size), diagnostics={'shared_secret_matches': True})

    def generate(profile):
        invoked.append(profile)
        return sample

    fake = SimpleNamespace(manifests=adapter.manifests, generate=generate)
    assert release.check_research_exchanges(fake, spec) == spec.levels
    assert invoked == [row['profile_id'] for row in adapter.manifests()]
    sample.target = bytes(49 if size == 32 else 32)
    with pytest.raises(release.ReleaseError, match='honest exchange'):
        release.check_research_exchanges(fake, spec)


def test_qfesta_qualification_checks_the_producer_before_building():
    workflows = release.ROOT / '.github/workflows'
    candidate = (workflows/'code-native-candidates.yml').read_text().split('\n  qfesta:\n')[1]
    assert "if: github.event_name == 'workflow_dispatch' && inputs.qfesta" in candidate
    assert 'secrets.' not in candidate and 'DIGITALOCEAN' not in candidate
    assert '08d8a0084b7d243d202d5349b09939d9724bd4e0' in candidate
    assert 'deploy.check_qfesta_vectors --producer "$root/producer" --dependency' in candidate
    assert candidate.index('deploy.check_qfesta_vectors') < candidate.index('scripts/build_qfesta_worker.py --dependency')
    assert 'path: qfesta-candidate/payload/' in candidate and 'include-hidden-files' not in candidate
    text = (workflows/'release-beta.yml').read_text()
    stage = text.split('Stage the reviewed QFESTA Split worker if selected')[1].split('      - name:')[0]
    assert 'stage-qfesta-native' in stage and 'timeout 90' in stage
    assert 'secrets.' not in stage and 'DIGITALOCEAN' not in stage
    assert text.index('stage-qfesta-native') < text.index('Obtain one-hour private registry credential')


def test_changed_transcripts_or_setup_cannot_qualify(tmp_path, monkeypatch):
    from deploy import check_qfesta_vectors as check

    fixtures = tmp_path / 'tests/fixtures/qfesta'
    fixtures.mkdir(parents=True)
    for name in check.FIXTURES:
        (fixtures/name).write_text('fixture')
    with pytest.raises(ValueError, match='fixture changed'):
        check.check_inputs(tmp_path)
    monkeypatch.setattr(check, 'FIXTURES', {p.name: check.worker.digest(p) for p in fixtures.iterdir()})
    construction = tmp_path / 'schemes/qfesta-kem/constructions/qfesta-split-v1'
    for name in check.worker.SOURCES:
        path = {'ce_kem.h': tmp_path / 'evaluation/kemkit/ce_kem.h',
                'specification.txt': construction / 'specification.txt',
                'settings.json': construction / 'setup/settings.json'}.get(name, tmp_path / 'implementations' / name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((check.worker.SOURCE/name).read_bytes())
    assert check.check_inputs(tmp_path) == fixtures
    (construction/'setup/settings.json').write_text('[]')
    with pytest.raises(ValueError, match='settings.json'):
        check.check_inputs(tmp_path)


def test_pinned_candidate_checks_the_size_before_qualification(tmp_path, monkeypatch, family):
    builder = build_csidh_worker if family == 'csidh' else build_qfesta_worker
    monkeypatch.setattr(builder, '_openssl', lambda _: ('3.6.3', [], {'machine': 'x86_64'}))

    def link(command, **kwargs):
        assert '-Wl,--strip-all' in command
        with open(command[command.index('-o') + 1], 'wb') as output:
            output.truncate(6 * 1024 * 1024 + 1)

    monkeypatch.setattr(builder.subprocess, 'run', link)
    out = tmp_path / family
    with pytest.raises(RuntimeError, match='release size limit'):
        builder.build(out, dependency=tmp_path / 'dependency.json')
    assert not (out / 'worker').exists()
    assert not (out / 'receipt.json').exists()


def test_packaged_research_workers_match_the_reviewed_release(family):
    from crucible import registry
    contract = release.policy()
    selection = release.research_selection(release.ROOT, contract, family)
    spec = release.RESEARCH_WORKERS[family]
    # The adapter includes its build script in the downloadable artifact.
    # A linker-only change can therefore change every manifest digest.
    profiles = registry.adapter_for(spec.scheme, spec.version).manifests()
    row, = (r for r in contract['releases']
            if (r['scheme_id'], r['version']) == (spec.scheme, spec.version))
    assert row['profiles'] == len(profiles) == spec.levels
    assert row['manifests_sha256'] == release.digest(release.canonical(profiles))
    assert selection['version'] == spec.version
    assert selection['scheme_id'] == spec.scheme
    assert selection['archive']['source_revision'] == 'b7bfd2f2cdbc88023bf34f9f93d5aec5da59e27c'
    assert selection['archive']['run_id'] == 49214020084
    other = 'qfesta' if family == 'csidh' else 'csidh'
    other_layer = release.research_selection(release.ROOT, contract, other)
    assert selection['archive']['artifact_id'] != other_layer['archive']['artifact_id']
    assert selection['directory'] != other_layer['directory']
