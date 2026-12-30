"""The curated map follows beta admission and serves only reviewed assets."""
from html.parser import HTMLParser
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from crucible import notebook, notebook_graph
from test_beta_boundary import private_app


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ('src', 'href'):
            if key in attrs:
                self.urls.append(attrs[key])


def test_map_is_private_in_beta(private_app):
    with TestClient(private_app) as visitor:
        for path in ('index.html', 'notes.html', 'catalogue.js', 'notes-data.js',
                     'notes.json', 'catalogue.json'):
            for method in ('GET', 'HEAD'):
                result = visitor.request(method, '/map/' + path)
                assert result.status_code == 401
                assert result.headers['cache-control'] == 'no-store'


def test_map_links_and_assets_for_members(private_app):
    member = private_app.test_login('participant').client
    shell = member.get('/')
    assert 'id="nav-notebook"' in shell.text
    assert 'id="nav-map"' not in shell.text
    assert '/map/index.html' in member.get('/notebook/notebook.js').text
    for page in ('index.html', 'notes.html'):
        response = member.get('/map/' + page)
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        assert response.headers['x-frame-options'] == 'DENY'
        links = Links()
        links.feed(response.text)
        for url in links.urls:
            if url.startswith('#'):
                continue
            target = url.split('#', 1)[0]
            if not target.startswith('/'):
                target = '/map/' + target
            assert member.get(target).status_code == 200, target
    for path in ('build.py', 'README.txt', '.env', 'archive', 'candidate-template.json'):
        assert member.get('/map/' + path).status_code == 404


def test_map_notes_and_projection_remain_consistent():
    root = Path(__file__).resolve().parents[1] / 'web' / 'map'
    workspace = json.loads((root / 'notes.json').read_text())
    catalogue = json.loads((root / 'catalogue.json').read_text())
    notebook.validate_curated_workspace(workspace)
    spec = importlib.util.spec_from_file_location('research_map_builder', root / 'build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    builder.validate(catalogue, workspace)
    assert all(entry['kind'] == 'kem' for entry in catalogue['schemes'])
    scored = {entry['scheme'] for entry in catalogue['scoring_snapshot']['releases']}
    highlighted = {entry['scheme'] for entry in catalogue['highlights']}
    assert highlighted <= scored <= {entry['id'] for entry in catalogue['schemes']}


def map_inputs():
    root = Path(__file__).resolve().parents[1] / 'web' / 'map'
    spec = importlib.util.spec_from_file_location('active_map_builder', root / 'build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder, json.loads((root / 'catalogue.json').read_text()), json.loads((root / 'notes.json').read_text())


@pytest.mark.parametrize('field', ['explanation', 'rationale', 'review'])
@pytest.mark.parametrize('location', ['introduction', 'scheme'])
def test_private_review_fields_are_rejected(field, location):
    builder, catalogue, workspace = map_inputs()
    if location == 'introduction':
        target = catalogue['introductions']['ekem']
    else:
        target = next(s for s in catalogue['schemes'] if s['id'] == 'ekem')
    target[field] = 'Private editorial text'
    with pytest.raises(ValueError, match='Map introduction|Descriptive content'):
        builder.project(catalogue, workspace)


def test_only_two_new_literature_entries_and_no_unselected_nominations():
    builder, catalogue, workspace = map_inputs()
    view = builder.project(catalogue, workspace)
    entries = {s['id']: s for s in view['schemes']}
    assert len(entries) == len(view['schemes']) == 13
    assert {k for k, s in entries.items() if s['note_ref'].get('published_source')} == {
        'mr39', 'ekem', 'shannonkem'}
    assert entries['ekem']['parameter_table']['rows'] == [[26764026, 10248940]]
    assert entries['shannonkem']['parameter_table']['rows'] == [
        [669352, 622587], [1516072, 1382364], [2870824, 2736234]]
    for key in ('shannonkem', 'ekem'):
        assert entries[key]['note_ref']['revision'] == 1
        assert entries[key]['status'] == 'research'

    assert entries['ekem']['parameter_table']['row_labels'] == ['0x38']
    assert entries['shannonkem']['parameter_table']['row_labels'] == ['b7', 'b4', 'b6']
    sources = {s['id']: s for s in view['sources']}
    for key in ('shannonkem', 'ekem'):
        entry = entries[key]
        assert sources[entry['design_source']]['author'] == 'Claude (Anthropic)'
        assert sources[entry['note_ref']['published_source']]['proposer'] == 'countableclouds'
        assert key + '-sizes' in view['reading'][key]
        assert entry['scoring_admission'] is None
        assert key not in {r['scheme'] for r in view['scoring_snapshot']['releases']}


@pytest.mark.parametrize('field', ['byline', 'source', 'label', 'length', 'pin'])
def test_literature_credits_sizes_and_revision_must_match(field):
    builder, catalogue, workspace = map_inputs()
    entry = next(s for s in catalogue['schemes'] if s['id'] == 'shannonkem')
    if field == 'byline':
        next(s for s in catalogue['sources'] if s['id'] == entry['design_source']).pop('author')
    elif field == 'source':
        entry['design_source'] = entry['note_ref']['published_source']
    elif field == 'label':
        entry['parameter_table']['row_labels'][1] = 'b7'
    elif field == 'length':
        entry['parameter_table']['rows'][0].pop()
    else:
        entry['note_ref']['revision'] += 1
    with pytest.raises(ValueError):
        builder.project(catalogue, workspace)


def test_card_introductions_preserve_source_summaries_and_require_current_pins():
    builder, catalogue, workspace = map_inputs()
    projected = builder.project(catalogue, workspace)
    designs = {d['id']: d for d in projected['schemes']}
    copy = catalogue.pop('introductions')
    originals = {d['id']: d for d in builder.project(catalogue, workspace)['schemes']}
    for key, entry in designs.items():
        assert entry['summary'] == originals[key]['summary']
        if key in copy:
            assert entry['introduction'] == copy[key]['text']
        else:
            assert 'introduction' not in entry
        assert not {'explanation', 'rationale', 'review'} & entry.keys()
    catalogue['introductions'] = copy
    for key in ('ml-kem', 'shannonkem', 'ekem'):
        copy[key]['content_sha256'] = '0' * 64
        with pytest.raises(ValueError, match=f'Map introduction for {key}'):
            builder.validate(catalogue, workspace)
        copy[key]['content_sha256'] = designs[key]['note_ref']['content_sha256']


def test_code_based_region_has_only_two_new_entries():
    builder, catalogue, workspace = map_inputs()
    view = builder.project(catalogue, workspace)
    assert {d['id'] for d in view['domains']} == {'lattices', 'codes', 'number-theory'}
    domains = {f['id']: f['domain'] for f in view['families']}
    assert {s['id'] for s in view['schemes'] if domains[s['family']] == 'codes'} == {
        'classic-mceliece', 'hqc', 'mr39', 'shannonkem', 'ekem'}
    assert len(view['schemes']) == 13


def test_map_overview_positions_and_implementation_pins():
    builder, catalogue, workspace = map_inputs()
    view = builder.project(catalogue, workspace)
    keys = {s['id'] for s in view['schemes']}
    assert len(keys) == 13 and keys == set(view['reading'])
    assert {s['id'] for s in view['schemes'] if s.get('specification')} == {
        'ml-kem', 'frodokem', 'sntrup', 'classic-mceliece', 'hqc', 'mr39',
        'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'csidh-kem', 'qfesta-kem'}
    for field in ['position', 'pin', 'passage']:
        invalid = deepcopy(catalogue)
        spec = next(s['specification'] for s in invalid['schemes'] if s['id'] == 'mr39')
        if field == 'position':
            invalid['domains'][0]['rows'][0][0] = 'rsa-kem'
        elif field == 'pin':
            spec['note_ref']['content_sha256'] = '0' * 64
        else:
            spec['passages'][0]['line'] = 0
        with pytest.raises(ValueError):
            builder.project(invalid, workspace)


def test_active_map_cannot_link_to_an_archived_note():
    builder, catalogue, workspace = map_inputs()
    target = catalogue['schemes'][0]['note_ref']['note_id']
    workspace['extensions']['editorial_selection']['archived'][target] = 'Superseded explanation.'
    with pytest.raises(ValueError, match='archived note'):
        builder.project(catalogue, workspace)


def test_csidh_map_credits_original_proposal_and_keeps_reference_notes_separate():
    builder, catalogue, workspace = map_inputs()
    projected = builder.project(catalogue, workspace)
    entry = next(item for item in projected['schemes'] if item['id'] == 'csidh-kem')
    assert entry['name'] == 'CSIDH-KEM' and entry['scoring_admission'] is None
    ref = entry['note_ref']
    assert (ref['note_id'], ref['revision']) == ('research-csidh-kem', 5)
    history = next(note for note in workspace['notes'] if note['id'] == ref['note_id'])['revisions']
    assert builder.content_hash(history[0]) == '9b0eb4f771d0d76c104752164c43a382b1a99b9c612098e52ed4c43f0f0253ec'
    assert builder.content_hash(history[1]) == 'dfe686b24697f0689437eeba3627cb0170a7f404113f206d570a1eb1a2ddd1cd'
    assert builder.content_hash(history[2]) == 'a49beaba8c2ed2d78272ca041dd483023ac9bafcb321d2072b9f50d3a77e33de'
    assert builder.content_hash(history[3]) == '010490f9c81f6a9913efbeb9c588168b367de233bc35cc6907fdfb9522f8d3d3'
    assert len(history) >= ref['revision']
    article = history[ref['revision'] - 1]
    assert article['extensions']['scheme_context'] == {'scheme_id': 'csidh-kem', 'version': 'csidh-action-v1'}
    assert all([d['configuration_ids'] == [f'csidh-n{n}' for n in range(11, 75)]
                for arg in article['arguments'] for d in arg['dependencies']])
    assert builder.content_hash(article) == ref['content_sha256']
    assert [section['id'] for section in article['sections']] == ['overview', 'correctness', 'security', 'parameters']
    sources = {source['id']: source['url'] for source in catalogue['sources']}
    assert [citation['url'] for citation in article['references'][:3]] == [sources[key] for key in entry['sources']]
    assert entry['implementation_notes']['proposal'] == {
        'published_source': 'csidh-proposal', 'proposer': 'christine',
        'note_id': '1bf126fd-f268-4511-a551-12a71e9ef087', 'revision': 2,
        'content_sha256': '2dd2a4f68608575a3891ac79d19faf115aa0b26111e21070168d9285cbd97434'}
    assert entry['implementation_notes']['author'] == 'jzlu'
    refs = entry['implementation_notes']['references']
    assert [(r['note_id'], r['revision'], r['content_sha256']) for r in refs] == [
        ('6e79f9a7-9669-48da-b1f5-4a5ddb1e8a09', 2, '22de8df9f0d6c838977860926f18326215234bd5aba119bfff611fdfd5434f90'),
        ('49606b55-8b8b-4b2f-9cdf-cb6856c8869f', 4, 'e5851e14ae51682ddc585da6e9535d97763e7da1c80277f2800ce11196395553')]
    lengths = [44, 85, 129, 177, 228, 282, 338, 393, 451, 511]
    assert entry['parameter_table']['rows'] == [
        [n, bits, (bits + 7) // 8, (bits + 7) // 8] for n, bits in zip(range(11, 75, 7), lengths)]
    assert all(r['scheme'] != entry['id'] for r in projected['scoring_snapshot']['releases'])
    raw = next(item for item in catalogue['schemes'] if item['id'] == entry['id'])
    raw['implementation_notes']['references'][1]['revision'] += 1
    with pytest.raises(ValueError, match='exact notebook citation'):
        builder.validate(catalogue, workspace)


def test_qfesta_preserves_source_pins_and_adds_a_separate_research_version():
    from crucible import qfesta, registry
    builder, catalogue, workspace = map_inputs()
    projected = builder.project(catalogue, workspace)
    entry = next(item for item in projected['schemes'] if item['id'] == 'qfesta-kem')
    assert entry['name'] == 'QFESTA Split'
    assert entry['scoring_admission'] is None and 'qfesta-i' not in registry.CURRENT
    assert not any(scheme == 'qfesta-i' for scheme, _ in registry.ADAPTERS)
    x, y = 2**130, 3**81
    torsion = x**3
    assert (x - y) * (x*x + x*y + y*y) + 3**243 == torsion
    prime = 165 * torsion - 1
    exponent = torsion.bit_length() - 1
    record = 2 * ((prime.bit_length() + 7) // 8) + 3 * ((exponent + 7) // 8)
    assert 'parameter_table' not in entry
    # The research map is available even in a deployment with a restricted
    # challenge registry. Compare its source directly with the frozen release.
    version = qfesta.SCHEME_VERSION
    assert version == 'qfesta-split-v1'
    profiles = qfesta.manifests()
    assert len(profiles) == 32
    end = profiles[-1]
    assert end['parameters']['field_bits'] == prime.bit_length()
    assert end['encoding']['public_key_bytes'] == record + 8
    assert end['encoding']['ciphertext_bytes'] == 2 * record + 8
    ref = entry['note_ref']
    assert (ref['note_id'], ref['revision']) == ('research-qfesta-i', 7)
    history = next(n for n in workspace['notes'] if n['id'] == ref['note_id'])['revisions']
    assert len(history) >= ref['revision']
    article, prior, third, fourth, fifth, sixth, companion = history[:ref['revision']]
    assert builder.content_hash(sixth) == '13ba130f7be4729c5c3319bf3797d9bd23f8b37925596d94c0b23b38aa1bcfb3'
    assert builder.content_hash(fourth) == '763c31460c6e8fb1da025df8f7311f71d8b1b65d4f4acd6102e055f8eb24db15'
    assert builder.content_hash(third) == 'b1398cf856fa4504fd7a147e3027b15552c9efd68399066b0d27cd3e97e934f8'
    assert builder.content_hash(article) == '577ea6598b335e5c0f0408604faf859422eb2a3ff81d8b655ec19523d7ba886b'
    assert builder.content_hash(prior) == '6d827cb8a818467e84fcf4b9dd67b66c63817a6c5eda694488c059615ce5b573'
    assert builder.content_hash(fifth) == 'b0c07c2dc8730e2d99c1c772570faa3c4564aac0739fd30b3bbd6e9f9dd71edf'
    assert builder.content_hash(companion) == ref['content_sha256']
    assert companion['extensions']['scheme_context'] == {'scheme_id': 'qfesta-kem', 'version': version}
    assert all(dep['configuration_ids'] == [row['id'] for row in profiles]
               for arg in companion['arguments'] for dep in arg['dependencies'])
    assert [r['url'] for r in article['references']] == [r['url'] for r in companion['references'][:-1]]
    assert companion['references'][-1]['url'].endswith('/download')
    # Keep the original map candidate and its earlier, narrower argument intact.
    assert [s['id'] for s in article['sections']] == ['overview', 'correctness', 'security', 'parameters']
    assert 'scheme_context' not in article['extensions']
    assert 'full-size' in article['sections'][-1]['body']
    assert '3^{243}=2^{390}' in article['body']
    assert f'**{3*record + 16} bytes**' in article['body']
    assert 'per-position bound is unproved' in article['body']
    assert f'first {(prime.bit_length() - 1) // 2} steps' in article['body']
    interior = exponent - 1
    assert rf'2^{{-183}}+3\cdot{interior}\cdot2^{{-140}}<2^{{-128}}' in article['body']
    # Verify the proposed conditional sum with a common denominator of 2^183.
    assert 1 + 3 * interior * 2**43 < 2**55
    credits = entry['implementation_notes']
    assert (credits['proposal']['proposer'], credits['author']) == ('jzlu', 'countableclouds')
    sources = {s['id']: s['url'] for s in catalogue['sources']}
    # Appendix A on intermediate products belongs to the theta paper.
    assert '/2023/1747/' in sources['qfesta-theta'] and sources['qfesta-theta'].endswith('#page=29')
    pins = [credits['proposal'], *credits['references']]
    assert [(p['note_id'], p['revision'], p['content_sha256']) for p in pins] == [
        ('cb419553-1da8-45ee-b469-0c416f90acdb', 3, '84d78d473947f812eafbb15af85188409a48f61de753901bad72dd024c041474'),
        ('070dcc3d-047a-4ac0-ad59-49339f267a76', 10, 'a13e049e25db0c410a044281b309c2e24f3e1750a9ac49183b474b7df06edc02')]
    assert [ref['url'] for ref in article['references']] == [sources[k] for k in entry['sources']]
    original = next(row for row in catalogue['schemes'] if row['id'] == 'qfesta-kem')
    original['implementation_notes']['references'][0]['revision'] -= 1
    with pytest.raises(ValueError, match='exact notebook citation'):
        builder.project(catalogue, workspace)


def test_mr39_parameters_and_published_revision():
    builder, catalogue, workspace = map_inputs()
    scheme = next(item for item in catalogue['schemes'] if item['id'] == 'mr39')
    assert scheme['status'] == 'research'
    assert all(release['scheme'] != scheme['id'] for release in catalogue['scoring_snapshot']['releases'])
    rows = scheme['parameter_table']['rows']
    assert [row[0] for row in rows] == [9, 11, 14, 18, 23, 30, 39, 50, 64, 81]
    for m, k, h, cap, pk_bytes, ct_bytes in rows:
        assert (k, h) == (3201 * m**2 // 6561, m**2 - k)
        assert (pk_bytes, ct_bytes) == (40 + (39*h + 7)//8, 8 + (39*(k+39) + 7)//8)
        # Exact integer form of 80 * sum(2^(-c*(m-i)), i=0..3) < 2^-149.
        def meets_bound(c):
            return (80 << 149) * sum(1 << (c*i) for i in range(4)) < 1 << (c*m)
        assert meets_bound(cap) and not meets_bound(cap-1)
    scheme['note_ref']['revision'] += 1
    with pytest.raises(ValueError, match='exact notebook citation'):
        builder.project(catalogue, workspace)


def test_unused_seed_notes_are_removed_without_deleting_developed_history():
    builder, catalogue, workspace = map_inputs()
    held = {'saber', 'ntru', 'ntrulpr', 'bike', 'rqc'}
    active = {row['id'] for row in catalogue['schemes']}
    assert not active & held
    archived = workspace['extensions']['editorial_selection']['archived']
    assert not any(note['id'].startswith(('landscape-', 'literature-', 'starter-', 'launch-'))
                   for note in workspace['notes'])
    assert next(note for note in workspace['notes'] if note['id'] == 'research-frodokem')['revisions'][0]['revision'] == 1
    assert next(note for note in workspace['notes'] if note['id'] == 'display-evidence-teaching-dh-kem-7')['revisions']
    projected = builder.project(catalogue, workspace)
    assert all(row['note_ref']['note_id'] not in archived for row in projected['schemes'])
    assert not {row['id'] for row in projected['note_index']} & set(archived)
    assert all({row['from'], row['to']} <= active for row in projected['relationships'])


def test_removed_seed_notes_are_absent_from_served_corpus_and_metadata(private_app):
    member = private_app.test_login('participant').client
    workspace = member.get('/map/notes.json')
    assert workspace.status_code == 200
    assert not any(note['id'].startswith(('landscape-', 'literature-', 'starter-', 'launch-'))
                   for note in workspace.json()['notes'])
    metadata = member.get('/api/notebook/curated-note-numbers')
    assert metadata.status_code == 200
    for identifier in ('landscape-bike', 'landscape-ml-kem', 'literature-high-corruption-csp',
                       'starter-01-purpose', 'launch-start-here'):
        assert 'curated:' + identifier not in metadata.json()['numbers']
        assert 'curated:' + identifier not in metadata.json()['metadata']
    # Developed notes retain their actual historical revisions and hash pins.
    retained = next(note for note in workspace.json()['notes'] if note['id'] == 'research-frodokem')
    assert len(retained['revisions']) >= 5
    assert 'curated:research-frodokem' in metadata.json()['numbers']


def test_retained_note_citations_resolve_after_seed_removal():
    builder, _, workspace = map_inputs()
    revisions = {('curated:' + note['id'], revision['revision']): revision
                 for note in workspace['notes'] for revision in note['revisions']}
    checked = 0
    for source, revision in revisions.items():
        content = {key: value for key, value in revision.items() if key in notebook.CONTENT_FIELDS}
        for reference in notebook_graph.references(content):
            if not reference['target_note_id'].startswith('curated:'):
                continue
            target = revisions.get((reference['target_note_id'], reference['target_revision']))
            assert target is not None, (source, reference)
            assert builder.content_hash(target) == reference['target_sha256'], (source, reference)
            checked += 1
    assert checked > 0


def test_descriptive_note_can_precede_map_admission_and_challenges():
    builder, catalogue, workspace = map_inputs()
    original = next(note for note in workspace['notes'] if note['id'] == catalogue['schemes'][0]['note_ref']['note_id'])
    revision = deepcopy(original['revisions'][-1])
    revision.update(revision=1, title='Synthetic proposed KEM')
    revision['extensions']['research_note']['scheme_ids'] = ['synthetic-proposal']
    workspace['notes'].append({'id': 'synthetic-proposal-note', 'revisions': [revision]})
    # A note is not itself map admission; its subject may be a new construction.
    assert 'synthetic-proposal' not in {row['id'] for row in builder.project(catalogue, workspace)['schemes']}
    entry = deepcopy(catalogue['schemes'][0])
    # This new description has no registered implementation of its own.
    entry.pop('specification', None)
    entry.update(id='synthetic-proposal', status='research', note_ref={
        'note_id': 'synthetic-proposal-note', 'revision': 1, 'content_sha256': builder.content_hash(revision)})
    catalogue['schemes'].append(entry)
    projected = builder.project(catalogue, workspace)
    assert 'synthetic-proposal' in {row['id'] for row in projected['schemes']}
    assert 'synthetic-proposal' not in {row['scheme'] for row in projected['scoring_snapshot']['releases']}
