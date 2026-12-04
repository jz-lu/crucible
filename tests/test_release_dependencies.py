"""An overlay may not claim package upgrades that its image never installed."""
from importlib import metadata
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('release_dependencies', ROOT / 'deploy/release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def distribution(name, version):
    return SimpleNamespace(metadata={'Name': name}, version=version)


def test_updated_source_lock_rejects_old_base_installation(tmp_path):
    (tmp_path / 'requirements.lock').write_text('certifi==2026.10.19\n')
    with pytest.raises(release.ReleaseError, match='rebuild dependency base: certifi'):
        release.verify_dependencies(tmp_path, distributions=[distribution('certifi', '2026.7.22')])
    result = release.verify_dependencies(tmp_path, distributions=[distribution('certifi', '2026.10.19')])
    assert result['locked_packages'] == {'certifi': '2026.10.19'}


def test_installed_guard_honors_markers_and_inventories_unlocked_tooling(tmp_path):
    (tmp_path / 'requirements.lock').write_text(
        'certifi==2026.10.19\ngreenlet==3.5.6; platform_machine == "x86_64"\n')
    installed = [distribution('certifi', '2026.10.19'), distribution('pip', '26.2.2')]
    result = release.verify_dependencies(tmp_path, distributions=installed, environment={'platform_machine': 'arm64'})
    assert result['installed_packages']['pip'] == '26.2.2' and 'greenlet' not in result['locked_packages']
    with pytest.raises(release.ReleaseError, match='greenlet'):
        release.verify_dependencies(tmp_path, distributions=installed, environment={'platform_machine': 'x86_64'})


@pytest.mark.parametrize('line', ['certifi>=2026.10.19', 'certifi==2026.*',
                                'certifi @ https://example.invalid/package.whl',
                                'certifi==2026.10.19\ncertifi==2026.10.19'])
def test_installed_guard_rejects_unpinned_or_duplicate_lock(tmp_path, line):
    (tmp_path / 'requirements.lock').write_text(line + '\n')
    with pytest.raises(release.ReleaseError, match='unique, exact'):
        release.verify_dependencies(tmp_path, distributions=[])


def test_installed_guard_rejects_ambiguous_duplicate_metadata(tmp_path):
    (tmp_path / 'requirements.lock').write_text('opentelemetry-api==1.45.2\n')
    with pytest.raises(release.ReleaseError, match='Duplicate installed'):
        release.verify_dependencies(tmp_path, distributions=[
            distribution('opentelemetry-api', '1.45.2'), distribution('opentelemetry_api', '1.45.1')])


@pytest.fixture
def staged(tmp_path, monkeypatch):
    output = tmp_path / 'release'
    source = output / 'context/source'
    source.mkdir(parents=True)
    raw = b'certifi==2026.10.19\n'
    (source / 'requirements.lock').write_bytes(raw)
    wheel_bytes = b'synthetic wheel: never installed'
    wheel = {'name': 'certifi', 'version': '2026.10.19', 'filename': 'certifi-2026.10.19-py3-none-any.whl',
             'url': 'https://files.pythonhosted.org/packages/fixture/certifi-2026.10.19-py3-none-any.whl',
             'sha256': release.digest(wheel_bytes), 'size': len(wheel_bytes)}
    contract = {'app_base': 'fixture@sha256:' + 'a' * 64,
                'dependency_layer': {'base_image': 'fixture@sha256:' + 'a' * 64,
                                     'requirements_sha256': release.digest(raw), 'wheels': [wheel]}}
    policy = tmp_path / 'policy.json'
    policy.write_text(json.dumps(contract))
    monkeypatch.setattr(release, 'POLICY_PATH', policy)
    monkeypatch.setattr(release, 'policy', lambda: contract)
    _, requirements = release.dependency_layer(contract, raw)
    target = output / 'context/dependencies'
    target.mkdir()
    (target / 'requirements.lock').write_bytes(requirements)
    release.write_json(output / 'prepared.json', {'runtime_contract_sha256': release.digest(policy.read_bytes())})
    return output, contract, wheel_bytes


@pytest.mark.parametrize('mutation', ['host', 'redirect-host', 'path', 'size', 'hash', 'version', 'base', 'lock'])
def test_dependency_layer_refuses_drift_and_foreign_downloads(staged, mutation):
    output, contract, _ = staged
    layer = contract['dependency_layer']
    wheel = layer['wheels'][0]
    if mutation == 'host': wheel['url'] = wheel['url'].replace('files.pythonhosted.org', 'example.invalid')
    elif mutation == 'redirect-host': wheel['url'] = wheel['url'].replace('files.pythonhosted.org', 'files.pythonhosted.org@example.invalid')
    elif mutation == 'path': wheel['filename'] = '../unsafe.whl'
    elif mutation == 'size': wheel['size'] = 2097153
    elif mutation == 'hash': wheel['sha256'] = 'unverified'
    elif mutation == 'version': wheel['version'] = '2026.10.18'
    elif mutation == 'base': layer['base_image'] = 'different'
    elif mutation == 'lock': layer['requirements_sha256'] = '0' * 64
    with pytest.raises(release.ReleaseError):
        release.dependency_layer(contract, (output / 'context/source/requirements.lock').read_bytes())


@pytest.mark.parametrize('corrupt', [False, True])
def test_dependency_download_is_bounded_verified_and_cannot_follow_redirects(staged, monkeypatch, corrupt):
    output, contract, wheel_bytes = staged
    observed = {}
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def read(self, limit):
            observed['limit'] = limit
            return b'wrong' if corrupt else wheel_bytes
    class Opener:
        def open(self, url, timeout):
            observed.update(url=url, timeout=timeout)
            return Response()
    def opener(*handlers):
        observed['handlers'] = handlers
        return Opener()
    monkeypatch.setattr(release.urllib.request, 'build_opener', opener)
    if corrupt:
        with pytest.raises(release.ReleaseError, match='identity mismatch'):
            release.fetch_dependencies(output)
        assert not (output / 'dependency-wheels.json').exists()
    else:
        result = release.fetch_dependencies(output)
        assert result['status'] == 'passed'
        assert (output / 'context/dependencies' / contract['dependency_layer']['wheels'][0]['filename']).read_bytes() == wheel_bytes
        with pytest.raises(release.ReleaseError, match='fresh dependency staging'):
            release.fetch_dependencies(output)
    assert observed['timeout'] == 30 and observed['limit'] == len(wheel_bytes) + 1
    assert observed['handlers'][0].proxies == {}
    assert observed['handlers'][1].redirect_request(None, None, None, None, None) is None


def test_actual_test_environment_matches_reviewed_application_lock():
    # CI uses the new lock. This also catches testing the patch only in the old
    # shared environment, where the security versions would remain unexercised.
    # Editable CI installs expose this project as both source egg-info and
    # installed dist-info. The runtime image uses the exact source overlay,
    # not that editable project. Keep every dependency/tooling installation in
    # the real guard, including duplicate dependency metadata.
    result = release.verify_dependencies(ROOT, distributions=[
        d for d in metadata.distributions()
        if d.metadata['Name'].lower().replace('_', '-') != 'crucible-research'])
    assert result['locked_packages']['certifi'] == '2026.10.19'
    assert result['locked_packages']['pytest'] == '9.0.3'


def test_release_installs_only_hash_locked_wheels_and_checks_actual_image():
    workflow = (ROOT / '.github/workflows/release-beta.yml').read_text()
    assert workflow.index('release.py fetch-dependencies') < workflow.index('name: Build application image offline')
    assert '--network none' in workflow and 'dependency-wheels.json' in workflow
    source = (ROOT / 'deploy/release.py').read_text()
    assert '--no-index --no-deps --no-compile --require-hashes' in source
    assert 'dependencies = verify_dependencies(root)' in source
    release.dependency_layer(release.policy(), (ROOT / 'requirements.lock').read_bytes())
