"""Version-4 conformance; no security or independent admission claim."""
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from crucible import ntru_natural as kem
from crucible import ntru_reference as reference
from scripts.export_ntru_natural_profiles import build


def test_exact_arithmetic_progression_and_published_endpoint():
    exported = build()
    assert json.loads(kem.PARAMETERS.read_bytes()) == exported
    assert len(kem.PROFILES) == 18
    assert [(r['p'], r['w']) for r in kem.PROFILES] == sorted(
        (r['p'], r['w']) for r in kem.PROFILES)
    assert (kem.PROFILES[0]['p'], kem.PROFILES[0]['q'], kem.PROFILES[0]['w']) == (5, 79, 2)
    assert (kem.PROFILES[-1]['p'], kem.PROFILES[-1]['q'], kem.PROFILES[-1]['w']) == (653, 4621, 288)
    assert all(m['initial_security_estimate'] is None for m in kem.manifests())
    assert all(m['correctness']['failure_bound'] == '0' for m in kem.manifests())


@pytest.mark.parametrize('configuration', range(1, 19))
def test_native_roundtrip_and_independent_decode_at_every_new_configuration(configuration):
    profile = kem.profile_for_size(configuration)
    row = kem.PROFILES[configuration-1]
    p, q, w = (row[k] for k in ('p', 'q', 'w'))
    public, private = kem.keygen(profile)
    ciphertext, secret = kem.encapsulate(profile, public)
    assert kem.decapsulate(profile, private, ciphertext) == secret
    assert reference.decapsulate(p, q, w, private.value, ciphertext) == secret
    assert (len(public), len(private.value), len(ciphertext)) == kem._sizes(row)
    f = reference.small_decode(private.value[:(p+3)//4], p)
    assert sum(v != 0 for v in f) == w
    altered = ciphertext[:-1] + bytes([ciphertext[-1] ^ 1])
    rejected = kem.decapsulate(profile, private, altered)
    assert rejected != secret
    assert rejected == reference.decapsulate(p, q, w, private.value, altered)


def test_all_published_653_decapsulation_vectors():
    vectors = json.loads((Path(__file__).parent/'fixtures/sntrup653-kat.json').read_text())['vectors']
    assert len(vectors) == 3
    for row in vectors:
        actual = kem.decapsulate(kem.profile_for_size(18),
            kem.PrivateKey(bytes.fromhex(row['sk'])), bytes.fromhex(row['ct']))
        assert actual.hex() == row['ss'].lower()


def test_new_release_is_separate_and_preserves_old_source_identity():
    from crucible import registry, ntru_frontier as old
    assert registry.CURRENT['sntrup'] == '4'
    assert registry.ADAPTERS[('sntrup', '4')] is kem
    assert registry.ADAPTERS[('sntrup', '3')] is old
    descriptor = registry.descriptor(kem)
    assert 'sntrup653' in descriptor['summary']
    assert descriptor['default_progression']['configuration_count'] == 18
    assert descriptor['default_progression']['additional_configuration_ids'] == []
    assert {kem.profile_for_size(i) for i in range(1, 19)}.isdisjoint(
        old.profile_for_size(i) for i in range(1, 28))
    assert kem.WORKER != old.WORKER and kem.PARAMETERS != old.PARAMETERS
    assert hashlib.sha256(old.PARAMETERS.read_bytes()).hexdigest() == old.PARAMETERS_SHA256
    artifact = kem.verify_artifact()
    assert artifact['scheme_version'] == '4'
    for name, digest in kem.FILE_PINS.items():
        assert hashlib.sha256((kem.ROOT/name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize('value', [True, 0, 19, '1'])
def test_only_exact_reviewed_configuration_selectors_are_allowed(value):
    with pytest.raises(ValueError):
        kem.profile_for_size(value)


@pytest.mark.parametrize('operation,extra', [('keygen', b'x'), ('encapsulate', b''), ('decapsulate', b'')])
def test_worker_rejects_wrong_input_length_without_output(operation, extra):
    result = subprocess.run([str(kem.WORKER), '1', operation], input=extra,
        capture_output=True, timeout=5)
    assert result.returncode != 0 and result.stdout == b''


@pytest.mark.parametrize('field', ['WORKER', 'PARAMETERS'])
def test_changed_binary_or_table_fails_closed(tmp_path, monkeypatch, field):
    fake = tmp_path/'modified'
    fake.write_bytes(b'not the reviewed artifact')
    monkeypatch.setattr(kem, field, fake)
    if field == 'PARAMETERS':
        with pytest.raises(kem.NativeImplementationError):
            kem._read_parameters()
    else:
        with pytest.raises(kem.NativeImplementationError):
            kem.verify_artifact()
