"""Reference provenance, exact archive bytes and the complete plotted profile."""
import hashlib
import json
import zipfile

from crucible import reference_resources as reference
from crucible.resource_publications import validate_binding


def test_native_reference_covers_exact_rsa_release_without_ci_provenance():
    data = reference.document('rsa-kem', '5', reference.PUBLICATION_ID, projection='charts')
    publication = data['publication']
    assert publication['source']['kind'] == 'packaged-reference'
    assert 'repository' not in publication['source']
    validate_binding(publication['binding'])
    profiles = publication['binding']['profiles']
    resources = data['resources']
    assert len(profiles) == len(resources['configurations']) == 50
    assert {p['configuration'] for p in profiles} == {c['configuration'] for c in resources['configurations']}
    assert len(resources['measurement_profiles']) == 1
    profile = next(iter(resources['measurement_profiles'].values()))['profile']
    assert profile['method']['id'] == 'serialized-native-honest-v3'
    assert profile['sampling'] == {'workers': 5, 'warmups': 3, 'trials': 20, 'memory_trials': 5}
    for config in resources['configurations']:
        assert 'security' not in config and 'correctness' not in config
        for value in config['native_evidence'][0]['computation'].values():
            assert value['complete'] and value['duration_ns']['n'] == 100
    archive = reference.archive(publication['id'])
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == publication['id']
    with zipfile.ZipFile(archive) as bundle:
        report = bundle.read('report/resources.json')
        assert hashlib.sha256(report).hexdigest() == publication['source']['raw_sha256']
        conformance = json.loads(bundle.read('conformance-linux.json'))
        assert conformance['rfc9690_appendix_d'] == 'passed'
        assert len(conformance['profiles']) == 50
        assert all(row['status'] == 'passed' for row in conformance['profiles'])
        assert conformance['prime_screen_cases'] == 10006
        assert 'report/measurement-settings.json' in bundle.namelist()


def test_reference_does_not_fill_another_release_or_publication():
    assert reference.document('rsa-kem', '4') is None
    assert reference.document('teaching-dh-kem', 'unknown-version') is None
    assert reference.document('rsa-kem', '5', 'a' * 64) is None
    assert reference.document('rsa-kem', '5', '') is None
    assert reference.archive('a' * 64) is None
    data = reference.document('rsa-kem', '5')
    data['publication']['source']['kind'] = 'changed'
    assert reference.document('rsa-kem', '5')['publication']['source']['kind'] == 'packaged-reference'
