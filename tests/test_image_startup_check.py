"""Portable boundaries for the synthetic exact-entrypoint release check."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('startup_check', ROOT / 'deploy/startup_check.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
IMAGE = 'crucible-beta-check:' + 'a' * 40
CONFIG = 'sha256:' + 'b' * 64


def image_fixture():
    return {'Id': CONFIG, 'Os': 'linux', 'Architecture': 'amd64',
            'Config': {'User': '10001:10001', 'WorkingDir': '/opt/crucible',
                       'Entrypoint': check.ENTRYPOINT[:], 'Cmd': None}}, {
            'status': 'passed', 'local_image': IMAGE, 'local_image_id': CONFIG,
            'image_config_digest': CONFIG, 'source_revision': 'a' * 40}


@pytest.mark.parametrize('field,value', [
    ('User', 'root'), ('WorkingDir', '/tmp'), ('Entrypoint', ['python', 'other.py']),
    ('Cmd', ['unexpected']),
])
def test_actual_image_command_is_required(field, value):
    inspected, verified = image_fixture()
    check.validate_image(inspected, IMAGE, verified)
    inspected['Config'][field] = value
    with pytest.raises(ValueError, match='entrypoint/configuration'):
        check.validate_image(inspected, IMAGE, verified)


@pytest.mark.parametrize('key,value', [('local_image_id', 'changed'),
    ('image_config_digest', 'changed'), ('source_revision', 'c' * 40), ('status', 'failed')])
def test_startup_check_cannot_follow_another_image_or_unverified_build(key, value):
    inspected, verified = image_fixture()
    verified[key] = value
    with pytest.raises(ValueError, match='verification/image'):
        check.validate_image(inspected, IMAGE, verified)


def test_app_uses_default_entrypoint_and_only_its_internal_network(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'must-not-inherit')
    monkeypatch.setenv('OPENAI_API_KEY', 'must-not-inherit')
    env = check.environment('synthetic-ca')
    assert env['DATABASE_URL'] == check.RUNTIME_URL
    assert 'must-not-inherit' not in json.dumps(env)
    args = check.app_arguments('fixture-app', 'fixture-net', tmp_path, IMAGE, env)
    assert args[-2:] == ['--detach', IMAGE]
    assert '--entrypoint' not in args and '--publish' not in args and '-p' not in args
    assert args[args.index('--network') + 1] == 'fixture-net'
    assert '--read-only' in args and '--cap-drop' in args
    assert args[args.index('--security-opt') + 1] == 'no-new-privileges'
    assert 'production' in env.values() and env['CRUCIBLE_ACCESS_MODE'] == 'beta'
    assert env['CRUCIBLE_PUBLICATION_SCREENING_MODE'] == 'disabled'
    assert env['CRUCIBLE_PUBLICATION_SCREENING_WORKER_ENABLED'] == 'true'
    seed = check.app_arguments('fixture-seed', 'fixture-net', tmp_path, IMAGE,
                               check.environment('synthetic-ca', owner=True), seed='0038')
    assert seed[-5:] == [IMAGE, '-B', '/fixture/startup_check.py', 'seed', '0038']
    with pytest.raises(ValueError, match='migration target'):
        check.app_arguments('x', 'n', tmp_path, IMAGE, env, seed='production')


def test_seed_refuses_host_execution_before_importing_database_code(monkeypatch):
    monkeypatch.setenv('CRUCIBLE_IMAGE_STARTUP_FIXTURE', 'synthetic-only')
    monkeypatch.setenv('DATABASE_URL', check.OWNER_URL)
    with pytest.raises(ValueError, match='non-fixture database'):
        check.seed('head')


def test_cleanup_cannot_remove_unlabelled_resources(monkeypatch):
    calls = []
    def docker(*args, **kwargs):
        calls.append(args)
        return type('Result', (), {'returncode': 0, 'stdout': json.dumps([
            {'Config': {'Labels': {check.LABEL: 'another-owned-network'}}}]).encode()})()
    monkeypatch.setattr(check, 'docker', docker)
    with pytest.raises(ValueError, match='unrelated container'):
        check.remove_container('fixture', 'expected')
    assert len(calls) == 1 and calls[0] == ('inspect', 'fixture')


def test_workflow_executes_and_retains_startup_before_publication():
    workflow = (ROOT / '.github/workflows/release-beta.yml').read_text()
    assert workflow.index('deploy/release.py check-image') < workflow.index('deploy/startup_check.py')
    assert workflow.index('deploy/startup_check.py') < workflow.index('- name: Publish the tested image')
    assert '${{ runner.temp }}/crucible-release/startup-verified.json' in workflow
    assert check.POSTGRES in (ROOT / '.github/workflows/tests.yml').read_text()
