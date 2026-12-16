"""Code-family reads preserve the reviewed comparison and exact provisional history."""
import hashlib
import zipfile

import pytest

from crucible import beta_access, code_hqc_v4 as hqc, code_mceliece_v2 as mc, registry
from crucible import reference_resources as resources
from crucible.app import create_app
from crucible.config import HOSTED_NOTE_PRESENTATIONS, Settings, approved_beta_releases
from test_note_presentations import Actor, ORIGIN
from test_people import add_user


@pytest.fixture(params=[
    pytest.param({
        'adapter': mc, 'old_version': 'length-research-v1', 'count': 63, 'old_count': 50,
        'correctness_status': 'unconditional',
        'provisional_publication': '71454c1d301ed013fa1ff8ff76cee10b8fa59a51c8db6fc894e2d6d20ee04ad7',
        'provisional_source_commit': '92187b5e07ba6881bc2f8e173fbc0ed92d106fb7',
        'provisional_raw_sha256': '0bd31329e32cdea8b5a1cf0210620756f2ff0ad529ead0c89bff216eb713e997',
        'implementation': 'be3d3a3c1f27d7668683080b3481a065be4001ac0769b9e2e389d44a6678fdea',
    }, id='mceliece63'),
    pytest.param({
        'adapter': hqc, 'old_version': 'modeled-research-v3', 'count': 67, 'old_count': 66,
        'correctness_status': 'conditional',
        'provisional_publication': '207104c5a2ff82005d64a29c2627154b89d543c7110390b13ebcc46ce069e835',
        'provisional_source_commit': '8f4df46afe58c56bb57d0b071e845b55de0ca41e',
        'provisional_raw_sha256': '1d9daf8f50c85fd6e207bce012d110c3760a2daa8cf9e2ef9a509f4765f10929',
        'implementation': '02b41ca50c9626f61d65b142f4a9388123db26d02e11dd9593ca9969aeb1fb8e',
    }, id='hqc67'),
])
def case(request):
    return request.param


@pytest.fixture
def reader(tmp_path):
    settings = Settings(f'sqlite:///{tmp_path / "code-read.db"}', b'm'*32,
        production=True, access_mode='beta', origins=(ORIGIN,), rate_limits=False,
        beta_releases=approved_beta_releases(),
        note_presentation_bindings_path=str(HOSTED_NOTE_PRESENTATIONS))
    app = create_app(settings, clock=lambda: 3600600.0, initialize=True)
    identifier = add_user(app, 'code-reader')
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session, identifier, 'active', app.state.clock())
    actor = Actor(app, identifier)
    try:
        yield actor
    finally:
        actor.client.close()
        app.state.db.engine.dispose()


def test_current_code_api_has_exact_settings_and_preserves_old_releases(reader, case):
    adapter = case['adapter']
    response = reader.client.get('/api/schemes')
    assert response.status_code == 200, response.text
    row = next(r for r in response.json()['schemes'] if r['id'] == adapter.SCHEME_ID)
    assert row['version'] == adapter.SCHEME_VERSION == registry.CURRENT[adapter.SCHEME_ID]
    assert [p['id'] for p in row['profiles']] == [m['id'] for m in adapter.manifests()]
    assert len(row['profiles']) == case['count'] and row['scoring_eligible']
    old, = [r for r in row['previous_releases'] if r['version'] == case['old_version']]
    assert len(old['profiles']) == case['old_count'] and old['scoring_eligible']
    pause = {'admitted': False, 'reason': 'deployed_scheme', 'history_retained': True}
    assert row['generation_admission'] == old['generation_admission'] == pause
    assert row['participant_count'] == 0
    assert all(m['initial_security_estimate'] is None for m in adapter.manifests())
    assert row['initial_security_model'] is None
    if adapter is hqc:
        assert any('owner accepted' in text and '2^-127' in text for text in row['overview']['limitations'])
        assert any('reproduction remains unfinished' in text for text in row['overview']['limitations'])


def test_current_and_old_code_notes_resolve_their_own_arguments(reader, case):
    import json
    adapter = case['adapter']
    bindings = json.loads(HOSTED_NOTE_PRESENTATIONS.read_text())['releases']
    for version, revision in [(adapter.SCHEME_VERSION, 3), (case['old_version'], 2)]:
        response = reader.client.get('/api/protocol/note-justifications',
            params={'scheme_id': adapter.SCHEME_ID, 'version': version})
        assert response.status_code == 200, response.text
        data = response.json()
        expected = next(r['note'] for r in bindings
            if (r['scheme_id'], r['version']) == (adapter.SCHEME_ID, version))
        assert expected['revision'] == revision
        for role in ('correctness', 'security'):
            link = data['scheme_arguments'][role]['reasoning_source']
            assert {key: link[key] for key in expected} == expected
        assert data['scheme_arguments']['correctness']['status'] == case['correctness_status']
        if version == adapter.SCHEME_VERSION:
            assert data['graph_models'] == {}
            assert 'attack_comparison' not in data and 'quantum_attack_comparison' not in data
            for premise in data['scheme_arguments']['security']['dependencies']:
                assert premise['configuration_ids'] == [m['id'] for m in adapter.manifests()]


def test_code_resources_follow_reviewed_comparison_and_retain_provisional_reports(reader, case):
    adapter = case['adapter']
    params = {'scheme_id': adapter.SCHEME_ID, 'version': registry.CURRENT[adapter.SCHEME_ID],
              'projection': 'charts'}
    # Select by membership in the hash-pinned comparison, independently of the
    # endpoint's choice of a default. Future full collections replace this set.
    index = resources._index()
    comparison = index['comparison']
    current, = [entry for entry in index['entries']
                if entry['scheme_id'] == adapter.SCHEME_ID and entry['version'] == adapter.SCHEME_VERSION
                and entry['id'] in comparison['report_ids']]
    previous = case['provisional_publication']
    assert current['default'] and current['id'] != previous

    response = reader.client.get('/api/protocol/resources', params=params)
    assert response.status_code == 200, response.text
    data = response.json()
    publication = data['publication']
    assert data['state'] == 'current' and data['selected_historical'] is False
    assert publication['id'] == current['id']
    assert publication['measurement_status'] == 'same-machine'
    assert publication['source'] == current['metadata']['source']
    assert publication['source']['commit'] == comparison['source_commit']
    assert publication['source']['machine_profile_sha256'] == comparison['profile_sha256']
    assert publication['provenance']['comparison_sha256'] == comparison['sha256']
    assert previous in {row['id'] for row in data['historical']}
    _check_code_report(data, case, raw_member='report/inventory.json')

    response = reader.client.get('/api/protocol/resources', params={**params, 'publication_id': previous})
    assert response.status_code == 200, response.text
    data = response.json()
    publication = data['publication']
    assert data['state'] == 'outdated' and data['selected_historical'] is True
    assert publication['id'] == previous
    assert publication['measurement_status'] == 'provisional'
    assert publication['source']['commit'] == case['provisional_source_commit']
    assert publication['source']['raw_sha256'] == case['provisional_raw_sha256']
    assert current['id'] in {row['id'] for row in data['historical']}
    _check_code_report(data, case, raw_member='report/resources.json')


def _check_code_report(data, case, *, raw_member):
    adapter = case['adapter']
    publication = data['publication']
    assert publication['source']['kind'] == 'packaged-reference'
    assert publication['provenance']['authenticated_workflow'] is False
    assert not {'run_id', 'run_attempt', 'workflow_ref'} & publication['source'].keys()
    binding = publication['binding']
    assert (binding['scheme_id'], binding['version']) == (adapter.SCHEME_ID, adapter.SCHEME_VERSION)
    assert binding['implementation']['sha256'] == case['implementation']
    assert [p['profile_id'] for p in binding['profiles']] == [m['id'] for m in adapter.manifests()]
    configurations = data['resources']['configurations']
    assert len(configurations) == case['count']
    assert [r['configuration'] for r in configurations] == [p['configuration'] for p in binding['profiles']]
    assert all('security' not in r and 'correctness' not in r for r in configurations)
    archive = resources.archive(publication['id'])
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == publication['id']
    with zipfile.ZipFile(archive) as package:
        assert hashlib.sha256(package.read(raw_member)).hexdigest() == publication['source']['raw_sha256']
