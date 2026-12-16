"""Every packaged report binds to the actual qualified application registry."""
import json
import zipfile

from crucible import reference_resources as ref, registry
from scripts.package_vm_resources import verify_rows


def test_current_comparison_and_historical_references_keep_their_exact_configurations():
    index = ref._index()
    comparison = index['comparison']
    counts = {'provisional': [0, 0], 'same-machine': [0, 0]}
    current, profiles = {}, set()
    for entry in index['entries']:
        if entry['id'] == ref.PUBLICATION_ID:  # The original standalone RSA report has its own checks.
            continue
        key = entry['scheme_id'], entry['version']
        data = ref.document(*key, entry['id'], projection='charts')
        publication = data['publication']
        assert publication['id'] == entry['id']
        assert publication['source']['kind'] == 'packaged-reference'
        assert not publication['provenance']['authenticated_workflow']
        rows = data['resources']['configurations']
        assert {r['configuration'] for r in rows} == {r['configuration'] for r in publication['binding']['profiles']}
        status = 'same-machine' if entry['id'] in comparison['report_ids'] else 'provisional'
        assert publication['measurement_status'] == status
        if status == 'same-machine':
            profiles.update(data['resources']['measurement_profiles'])
            assert len(profiles) == len(data['resources']['measurement_profiles']) == 1
            # Repeat the full protocol and parameter checks on the actual
            # release workers, including the native NTRU Prime adapter.
            with zipfile.ZipFile(ref.archive(entry['id'])) as archive:
                batch = json.loads(archive.read('report/batch.json'))
            verify_rows(publication['binding'], ref.document(*key, entry['id'])['resources'], batch)
            assert entry['default'] and ref.default_id(*key) == entry['id']
            assert publication['provenance']['comparison_sha256'] == comparison['sha256']
            assert publication['source']['machine_profile_sha256'] == comparison['profile_sha256']
            assert [r['configuration'] for r in rows] == [
                r['configuration'] for r in publication['binding']['profiles']]
            assert key[0] not in current
            current[key[0]] = key[1]
        counts[status][0] += 1
        counts[status][1] += len(rows)
        for row in rows:
            assert 'security' not in row and 'correctness' not in row
            for op in ('keygen', 'encapsulate', 'decapsulate'):
                evidence, = row['native_evidence']
                assert evidence['computation'][op]['duration_ns']['n'] == 100
                assert evidence['memory_components'][op + ':rss']['values']['n'] == 5
    assert counts == {'provisional': [15, 450], 'same-machine': [11, 490]}
    assert current == registry.CURRENT
