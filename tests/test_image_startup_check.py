"""Portable boundaries for the synthetic exact-entrypoint release check."""
import importlib.util
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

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
    assert env['CRUCIBLE_PUBLICATION_SCREENING_WORKER_ENABLED'] == 'false'
    assert env['CRUCIBLE_REGISTRATION_FLOW_ENABLED'] == 'true'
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


def test_registration_and_account_boundaries_are_required_in_the_built_image():
    contract = json.loads((ROOT / 'deploy/release-runtime.json').read_text())
    assert set(contract['native_test_batches']['registration-account']) == {
        'test_registration_flow.py', 'test_registration_github.py',
        'test_login_identifiers.py', 'test_account_deletion.py', 'test_notebook_link_policy.py',
    }


def test_cleanup_timeout_or_removal_failure_does_not_abandon_other_resources(tmp_path, monkeypatch):
    (tmp_path / 'evidence').mkdir()
    key = tmp_path / 'key'
    key.write_text('synthetic')
    removed, calls = [], []
    def docker(*args, **kwargs):
        calls.append(args)
        if args[:2] == ('logs', 'fixture-new'):
            raise subprocess.TimeoutExpired('docker', 15)
        if args[:2] == ('network', 'inspect'):
            raw = json.dumps([{'Labels': {check.LABEL: 'fixture-net'}, 'Containers': {}}]).encode()
        else:
            raw = b''
        return SimpleNamespace(returncode=0, stdout=raw, stderr=b'')
    def remove(name, _network):
        removed.append(name)
        if name == 'fixture-new':
            raise RuntimeError('Synthetic removal failure')
    monkeypatch.setattr(check, 'docker', docker)
    monkeypatch.setattr(check, 'remove_container', remove)
    failures = check.cleanup(tmp_path, {'db': 'fixture-db', 'old': 'fixture-old', 'new': 'fixture-new'},
                             'fixture-net', key)
    assert failures == ['new:logs', 'new:remove']
    assert removed == ['fixture-new', 'fixture-old', 'fixture-db']
    assert ('network', 'rm', 'fixture-net') in calls and not key.exists()


def test_early_certificate_failure_cleans_key_and_preserves_primary_error(tmp_path, monkeypatch):
    inspected, verified = image_fixture()
    (tmp_path / 'verified.json').write_text(json.dumps(verified))
    (tmp_path / 'evidence').mkdir()
    monkeypatch.setattr(check, 'docker', lambda *_args, **_kwargs:
        SimpleNamespace(returncode=0, stdout=json.dumps([inspected]).encode()))
    def fail_certificate(args, **_kwargs):
        Path(args[args.index('-keyout') + 1]).write_text('partial synthetic key')
        raise RuntimeError('Primary certificate failure')
    observed = []
    def clean(_output, _names, _network, key):
        observed.append(key.exists())
        key.unlink()
        return ['a separate cleanup failure']
    monkeypatch.setattr(check, 'run', fail_certificate)
    monkeypatch.setattr(check, 'cleanup', clean)
    with pytest.raises(RuntimeError, match='Primary certificate failure'):
        check.check(tmp_path.resolve(), IMAGE)
    assert observed == [True] and not (tmp_path / 'synthetic-startup/tls/server.key').exists()
    assert not (tmp_path / 'startup-verified.json').exists()
    assert json.loads((tmp_path / 'evidence/startup-cleanup.json').read_text())['status'] == 'failed'


def test_synthetic_seed_creates_a_distinct_reviewed_baseline_for_marked_platform():
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from crucible import implementation_builds as builds
    from crucible.db import AdapterVersion
    engine = create_engine('sqlite:///:memory:')
    AdapterVersion.__table__.create(engine)
    builds.ImplementationBuild.__table__.create(engine)
    pair = {'source_sha256': 'a' * 64, 'artifact_sha256': 'b' * 64}
    marked = {**pair, 'admission': {'format': builds.ADMISSION_FORMAT,
        'kind': 'reviewed-additional-platform',
        'platform': {'system': 'Linux', 'machine': 'x86_64'}}}
    adapters = {('plain-fixture', '1'): SimpleNamespace(manifests=lambda: [{'implementation': pair}]),
                ('marked-fixture', '1'): SimpleNamespace(manifests=lambda: [{'implementation': marked}])}
    try:
        with Session(engine) as session, session.begin():
            check._seed_implementations(session, adapters)
            for scheme, implementation in (('plain-fixture', pair), ('marked-fixture', marked)):
                baseline = session.get(AdapterVersion, (scheme, '1'))
                original = (baseline.source_sha256, baseline.artifact_sha256)
                if scheme == 'plain-fixture':
                    assert original == tuple(pair.values())
                else:
                    assert original != tuple(pair.values())
                assert builds.implementation_is_compatible(session, {
                    'scheme_id': scheme, 'version': '1', 'implementation': implementation})
            rows = list(session.scalars(select(builds.ImplementationBuild)))
            assert len(rows) == 1 and rows[0].scheme_id == 'marked-fixture'
            assert rows[0].reviewed_by == 'Synthetic fixture'
            assert 'not admit any production build' in rows[0].review_basis
    finally:
        engine.dispose()
