"""Reject substituted candidate inputs before the qualification runner executes."""
import json
import pytest

from scripts import check_ntru_natural_worker as checker


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    monkeypatch.setattr(checker.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(checker.platform, 'machine', lambda: 'x86_64')
    worker = tmp_path / 'candidate'
    worker.write_bytes(b'not executable: validation must precede every native call')
    spec = checker.builder.FAMILIES['natural']
    record = {
        'format': 'crucible-ntru-linux-candidate-v1', 'scheme_id': 'sntrup', 'version': '4',
        'platform': {'system': 'Linux', 'machine': 'x86_64'},
        'upstream_archive_sha256': checker.builder.ARCHIVE_SHA256,
        'parameters_file_sha256': spec['parameters_sha256'],
        'worker_source_sha256': spec['worker_sha256'],
        'adapted_core_sha256': checker.builder.CORE_SHA256,
        'build_script_sha256': checker.sha(checker.ROOT / 'scripts/build_ntru_linux.py'),
        'worker_sha256': checker.sha(worker),
    }
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps(record))
    return worker, manifest, record


@pytest.mark.parametrize('field,value', [
    ('version', '3'), ('scheme_id', 'another-scheme'), ('worker_sha256', '0'*64),
    ('parameters_file_sha256', '0'*64), ('worker_source_sha256', '0'*64),
    ('build_script_sha256', '0'*64), ('adapted_core_sha256', '0'*64),
    ('format', 'unknown'), ('platform', {'system': 'Darwin', 'machine': 'arm64'}),
])
def test_changed_candidate_identity_is_rejected_without_execution(candidate, monkeypatch, field, value):
    worker, manifest, record = candidate
    record[field] = value
    manifest.write_text(json.dumps(record))
    monkeypatch.setattr(checker, 'run', lambda *a, **k: pytest.fail('Unverified candidate executed'))
    with pytest.raises(ValueError):
        checker.check(worker, manifest)


def test_changed_table_is_rejected_before_native_execution(candidate, tmp_path, monkeypatch):
    worker, manifest, record = candidate
    root = tmp_path / 'checkout'
    for name in ('scripts/build_ntru_linux.py', 'crucible/data/ntru_natural_profiles.json'):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((checker.ROOT / name).read_bytes())
    with (root / 'crucible/data/ntru_natural_profiles.json').open('ab') as output:
        output.write(b'\n')
    monkeypatch.setattr(checker, 'ROOT', root)
    monkeypatch.setattr(checker, 'run', lambda *a, **k: pytest.fail('Unverified candidate executed'))
    with pytest.raises(ValueError, match='reviewed byte identity'):
        checker.check(worker, manifest)


def test_candidate_identity_validation_does_not_add_a_runtime_admission(candidate):
    from crucible import platform_pins
    before = dict(platform_pins.REVIEWED_METADATA)
    worker, manifest, record = candidate
    profiles, identity = checker.candidate(worker, manifest)
    assert len(profiles) == 18 and identity == record['worker_sha256']
    assert dict(platform_pins.REVIEWED_METADATA) == before
    assert ('sntrup', '4', 'Linux', 'x86_64') not in before
