"""The new construction has an exact local binding; old identities stay fixed."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from crucible import ntru_natural as kem, platform_pins as pins


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def test_reviewed_linux_metadata_binds_retained_native_conformance():
    path = pins.METADATA_ROOT / (kem.LINUX_METADATA_SHA256 + '.json')
    raw = path.read_bytes()
    assert sha(raw) == kem.LINUX_METADATA_SHA256
    value = json.loads(raw)
    assert (value['scheme_id'], value['scheme_version']) == ('sntrup', '4')
    assert value['platform'] == {'system': 'Linux', 'machine': 'x86_64'}
    assert value['files'] == {'worker': 'ac888ea6b4e677935f807187f6365dcec17e7a3ad1058ceed4e97ad3e364df74'}
    assert 'conformance' in value['build']['evidence']
    receipt_path = kem.ROOT / 'docs/evidence/ntru-natural-linux-20261204.json'
    assert sha(receipt_path.read_bytes()) == value['build']['evidence']['conformance']
    receipt = json.loads(receipt_path.read_bytes())
    assert receipt['worker_sha256'] == value['files']['worker']
    assert receipt['conformance'] == 'passed' and receipt['admitted'] is False
    assert len(receipt['configurations']) == 18
    for name, digest in receipt['sources_sha256'].items():
        assert sha((kem.ROOT / name).read_bytes()) == digest
    assert value['build']['evidence']['github-artifact-zip'] == '728048ad8b270093dd7504cd0e843789d57a757f5d0ffabe4a4e8ed206824322'
    assert ('sntrup', '4', 'Linux', 'x86_64') not in pins.REVIEWED_METADATA


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    original = json.loads((pins.METADATA_ROOT / (kem.LINUX_METADATA_SHA256 + '.json')).read_bytes())
    worker = tmp_path / 'inert-worker'
    worker.write_bytes(b'reviewed inert platform test fixture')
    original['files']['worker'] = sha(worker.read_bytes())
    monkeypatch.setattr(kem, 'WORKER', worker)
    monkeypatch.setattr(pins, 'METADATA_ROOT', tmp_path)
    monkeypatch.setattr(pins.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(pins.platform, 'machine', lambda: 'x86_64')
    def select(value=None):
        raw = (json.dumps(value or original, sort_keys=True)+'\n').encode()
        checksum = sha(raw)
        (tmp_path / (checksum+'.json')).write_bytes(raw)
        monkeypatch.setattr(kem, 'LINUX_METADATA_SHA256', checksum)
        return kem._platform_binding()
    return worker, original, select


def test_version_local_binding_leaves_shared_trust_anchor_unchanged(fixture):
    _, _, select = fixture
    before = dict(pins.REVIEWED_METADATA), pins._SOURCE_SHA256
    binding = select()
    assert binding.additional and binding.build()['evidence']['conformance']
    assert binding.source_files()['crucible/platform_pins.py'] == before[1]
    assert (dict(pins.REVIEWED_METADATA), pins._SOURCE_SHA256) == before
    with pytest.raises(TypeError):
        binding.pins['worker'] = '0'*64


@pytest.mark.parametrize('change', [
    lambda x: x.update(scheme_version='3'),
    lambda x: x.update(scheme_id='another'),
    lambda x: x.update(platform={'system':'Linux','machine':'aarch64'}),
    lambda x: x['files'].update(worker='0'*64),
    lambda x: x['files'].update(extra='1'*64),
    lambda x: x['build'].update(evidence={}),
])
def test_wrong_reviewed_identity_cannot_run(fixture, change):
    _, original, select = fixture
    value = deepcopy(original)
    change(value)
    with pytest.raises(pins.Unavailable):
        select(value)


def test_changed_metadata_or_worker_fails_closed(fixture):
    worker, _, select = fixture
    binding = select()
    metadata = pins.METADATA_ROOT / (binding.metadata_sha256+'.json')
    original = metadata.read_bytes()
    metadata.write_bytes(original+b' ')
    with pytest.raises(pins.Unavailable, match='metadata differs'):
        kem._platform_binding()
    metadata.write_bytes(original)
    worker.write_bytes(b'changed')
    with pytest.raises(pins.Unavailable, match='worker differs'):
        kem._platform_binding()


def test_symlink_worker_and_unknown_platform_cannot_run(fixture, monkeypatch):
    worker, _, select = fixture
    select()
    original = worker.read_bytes()
    worker.unlink()
    target = worker.with_name('target'); target.write_bytes(original)
    worker.symlink_to(target)
    with pytest.raises(pins.Unavailable):
        kem._platform_binding()
    monkeypatch.setattr(pins.platform, 'machine', lambda: 'aarch64')
    with pytest.raises(pins.Unavailable, match='No reviewed'):
        kem._platform_binding()
