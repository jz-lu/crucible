"""Every packaged report binds to the actual qualified application registry."""
from crucible import reference_resources as ref


def test_all_fifteen_reference_reports_and_450_exact_configurations():
    count=0
    for entry in ref._index()['entries']:
        if entry['id']==ref.PUBLICATION_ID:continue
        data=ref.document(entry['scheme_id'],entry['version'],entry['id'],projection='charts')
        assert data['publication']['id']==entry['id']
        assert data['publication']['source']['kind']=='packaged-reference'
        assert data['publication']['measurement_status']=='provisional'
        assert not data['publication']['provenance']['authenticated_workflow']
        rows=data['resources']['configurations']
        assert {r['configuration'] for r in rows}=={r['configuration'] for r in data['publication']['binding']['profiles']}
        count+=len(rows)
        for row in rows:
            assert 'security' not in row and 'correctness' not in row
            for op in ('keygen','encapsulate','decapsulate'):
                evidence=row['native_evidence'][0]
                assert evidence['computation'][op]['duration_ns']['n']==100
                assert evidence['memory_components'][op+':rss']['values']['n']==5
    assert count==450
