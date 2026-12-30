"""Reading revisions keep the research record and its citations intact."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from crucible import notebook
from scripts.package_mr39_note import apply_reading_revision
from scripts import reference_readings as readings

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = {
    'research-mr39': 'c9d88f270cb98f40854fc2f41862d9ceb4b53aa2ad26c15758b6a4fc3a1f87d4',
    'research-csidh-kem': 'dfe686b24697f0689437eeba3627cb0170a7f404113f206d570a1eb1a2ddd1cd',
    'research-qfesta-i': '6d827cb8a818467e84fcf4b9dd67b66c63817a6c5eda694488c059615ce5b573',
}
READING_REVISIONS = {'research-mr39': 5, 'research-csidh-kem': 5, 'research-qfesta-i': 7}
SCHEME_NOTES = {'mr39': 'research-mr39', 'csidh-kem': 'research-csidh-kem',
                'qfesta-kem': 'research-qfesta-i'}


def inputs():
    def read(path):
        return json.loads((ROOT/path).read_bytes())
    notes = [item for item in read('web/map/notes.json')['notes'] if item['id'] in PREVIOUS]
    by_id = {note['id']: note for note in notes}
    for note in notes:
        note['revisions'] = note['revisions'][:READING_REVISIONS[note['id']]]
    bindings = read('crucible/data/scheme_note_bindings.json')
    # Rehearse the reading packaging at its exact historical boundary; later
    # append-only revisions remain outside this companion fixture.
    for row in bindings['releases']:
        identifier = SCHEME_NOTES.get(row['scheme_id'])
        if identifier is not None:
            latest = by_id[identifier]['revisions'][READING_REVISIONS[identifier] - 1]
            row['note'] = {'id': 'curated:' + identifier, 'revision': latest['revision'],
                           'content_sha256': notebook._hash(content(latest))}
    return ({'notes': notes}, bindings,
            read('web/map/catalogue.json'), read('docs/examples/scheme-companions-v3.json'),
            read('docs/examples/qfesta-split-reading-v4.json'),
            read('docs/examples/qfesta-split-sampling-v5.json'), read('docs/examples/scheme-exchange-costs.json'))


def content(revision):
    return {k: v for k, v in revision.items() if k not in ('createdAt', 'revision')}


def test_all_companions_rebuild_from_the_exact_preceding_edition():
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    expected = deepcopy((workspace, bindings, catalogue))
    assert {n['id'] for n in workspace['notes']} == set(text) == set(PREVIOUS)
    for note in workspace['notes']:
        name = note['id']
        history = note['revisions']
        qfesta = name == 'research-qfesta-i'
        expected_revisions = [1, 2, 3, 4, 5, 6, 7] if qfesta else [1, 2, 3, 4, 5]
        assert [rev['revision'] for rev in history] == expected_revisions
        original, latest = content(history[1]), content(history[-2])
        previous, measured = content(history[-3]), content(history[-1])
        assert notebook._hash(previous) == costs[name]['prior_sha256']
        assert latest['sections'][0] == {**previous['sections'][0], 'body': costs[name]['opening']}
        assert latest['sections'][1:-1] == previous['sections'][1:-1]
        assert latest['sections'][-1] == costs[name]['section']
        assert latest['references'] == previous['references'] + costs[name]['references']
        assert latest['arguments'] == previous['arguments'] and latest['statements'] == previous['statements']
        if qfesta:
            assert 'provisional timings' not in latest['sections'][-1]['body']
            assert latest['body'] == previous['body'].replace(
                'This proposal asks for a 32-level research challenge.',
                'This note describes the 32 levels of the QFESTA Split challenge.')
            third = content(history[2])
            assert notebook._hash(third) == fourth['prior_sha256'] == 'b1398cf856fa4504fd7a147e3027b15552c9efd68399066b0d27cd3e97e934f8'
            replacement = deepcopy(third)
            assert replacement['sections'][2]['id'] == fourth['section']['id'] == 'security'
            replacement['sections'][2] = fourth['section']
            assert replacement == content(history[3])
            assert notebook._hash(replacement) == fifth['prior_sha256'] == '763c31460c6e8fb1da025df8f7311f71d8b1b65d4f4acd6102e055f8eb24db15'
            replacement['sections'][1]['body'] += '\n\n' + fifth['correctness_addendum']
            replacement['statements'][4]['definition'] = fifth['definition']
            replacement['body'] = replacement['body'].replace(fifth['previous_evidence'], fifth['evidence'])
            assert replacement == previous
            assert '36 cases' not in json.dumps(latest)
            assert 'Levels 21–32' in latest['body'] and 'Levels 12–32' in latest['body']
            assert 'remaining 33 searches' in latest['sections'][1]['body']
            premise = next(st for st in latest['statements'] if st['id'] == 'bounded-sampling')
            for detail in ('16,384', 'Level 20', 'Level 11', '33 searches'):
                assert detail in premise['definition']
            assert r'X=\phi(P)' in fourth['section']['body']
            assert r'Y=\phi(Q)' in fourth['section']['body']
            assert 'all four masked points' in fourth['section']['body']
        assert notebook._hash(original) == text[name]['prior_sha256'] == PREVIOUS[name]
        for key in ('statements', 'arguments', 'artifacts', 'references', 'body'):
            assert original[key] == (content(history[3]) if qfesta else previous)[key]
        # The reading order now explains agreement before discussing security.
        # Existing section identifiers still anchor every cross-reference.
        trailing = 'resources' if name == 'research-mr39' else 'parameters'
        anchors = [s['id'] for s in latest['sections']]
        assert anchors == ['overview', 'correctness', 'security', trailing]
        assert sorted(s['id'] for s in original['sections']) == sorted(anchors)
        scheme = latest['extensions']['scheme_context']['scheme_id']
        release = next(row for row in bindings['releases'] if row['scheme_id'] == scheme)
        assert notebook._hash(latest) == readings.PREVIOUS[scheme]
        assert measured == readings.update_costs(latest, costs[name]['references'][0])
        assert release['note'] == {'id': 'curated:' + name, 'revision': expected_revisions[-1],
                                  'content_sha256': notebook._hash(measured)}
        prior = {'revision': 2, 'content_sha256': PREVIOUS[name]}
        release['note'].update(prior)
        if scheme != 'mr39':
            card = next(row for row in catalogue['schemes'] if row['id'] == scheme)
            card['note_ref'].update(prior)
        del history[2:]
    apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)
    assert (workspace, bindings, catalogue) == expected
    apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)
    assert (workspace, bindings, catalogue) == expected


@pytest.mark.parametrize('change', ['source', 'revision', 'statement', 'anchor', 'binding', 'proposal'])
def test_reading_changes_cannot_retarget_or_overwrite_a_citation(change):
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    mr = next(n for n in workspace['notes'] if n['id'] == 'research-mr39')
    if change == 'source':
        text[mr['id']]['prior_sha256'] = '1' * 64
    elif change == 'revision':
        mr['revisions'][-1]['claim'] += ' edited'
    elif change == 'statement':
        mr['revisions'][1]['statements'][0]['title'] += ' edited'
    elif change == 'anchor':
        text[mr['id']]['sections'][0]['id'] = 'edited'
    elif change == 'binding':
        row = next(row for row in bindings['releases'] if row['scheme_id'] == 'csidh-kem')
        row['note']['revision'] = 1
    elif change == 'proposal':
        next(row for row in catalogue['schemes'] if row['id'] == 'mr39')['note_ref']['revision'] = 3
    with pytest.raises(ValueError):
        apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)


@pytest.mark.parametrize('previous', [3, 4, 5, 6])
def test_qfesta_reading_can_advance_the_previous_editions(previous):
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    expected = deepcopy((workspace, bindings, catalogue))
    note = next(n for n in workspace['notes'] if n['id'] == 'research-qfesta-i')
    del note['revisions'][previous:]
    source = {3: fourth, 4: fifth, 5: costs['research-qfesta-i'],
              6: {'prior_sha256': readings.PREVIOUS['qfesta-kem']}}[previous]
    prior = {'revision': previous, 'content_sha256': source['prior_sha256']}
    next(row for row in bindings['releases'] if row['scheme_id'] == 'qfesta-kem')['note'].update(prior)
    next(row for row in catalogue['schemes'] if row['id'] == 'qfesta-kem')['note_ref'].update(prior)
    apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)
    assert (workspace, bindings, catalogue) == expected


@pytest.mark.parametrize('change', ['predecessor', 'target', 'old_text', 'new_text'])
def test_qfesta_security_revision_rejects_a_changed_source_or_an_overwrite(change):
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    history = next(n for n in workspace['notes'] if n['id'] == 'research-qfesta-i')['revisions']
    if change == 'predecessor':
        fourth['prior_sha256'] = '0' * 64
    elif change == 'target':
        fourth['section']['id'] = 'correctness'
    elif change == 'old_text':
        history[2]['sections'][2]['body'] += ' edited'
    else:
        history[3]['sections'][2]['body'] += ' edited'
    with pytest.raises(ValueError):
        apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)


@pytest.mark.parametrize('change', ['predecessor', 'anchor', 'extra', 'prior_text', 'current_text'])
def test_qfesta_sampling_revision_requires_pinned_evidence(change):
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    history = next(n for n in workspace['notes'] if n['id'] == 'research-qfesta-i')['revisions']
    if change == 'predecessor':
        fifth['prior_sha256'] = '0' * 64
    elif change == 'anchor':
        fifth['previous_evidence'] = 'unrelated paragraph'
    elif change == 'extra':
        fifth['references'] = []
    elif change == 'prior_text':
        history[3]['body'] += ' edited'
    else:
        history[4]['statements'][4]['definition'] += ' edited'
    with pytest.raises(ValueError):
        apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)


@pytest.mark.parametrize('change', ['prior', 'section', 'history', 'evidence'])
def test_exchange_costs_require_the_reviewed_text_and_evidence(change):
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    identifier = 'research-csidh-kem'
    update = costs[identifier]
    if change == 'prior':
        update['prior_sha256'] = '0' * 64
    elif change == 'section':
        update['section']['id'] = 'security'
    elif change == 'evidence':
        update['references'] = []
    else:
        history = next(n for n in workspace['notes'] if n['id'] == identifier)['revisions']
        history[-1]['sections'][-1]['body'] += ' edited'
    with pytest.raises(ValueError):
        apply_reading_revision(workspace, bindings, catalogue, text, fourth, fifth, costs)


def test_companions_share_graph_evidence_without_changing_their_arguments():
    from crucible import reference_resources as ref
    workspace, bindings, catalogue, *_, costs = inputs()
    app = (ROOT / 'web/app.js').read_text().split('const OVERVIEW_ASSUMPTION_USES = {', 1)[1]
    for note in workspace['notes']:
        prior, current = map(content, note['revisions'][-2:])
        scheme = current['extensions']['scheme_context']['scheme_id']
        version = current['extensions']['scheme_context']['version']
        identity = ref.default_id(scheme, version)
        assert identity in ref._index()['comparison']['report_ids']
        assert [r['url'] for r in current['references'] if '/api/resource-publications/' in r['url']] == [
            f'https://crucible.fail/api/resource-publications/{identity}/download']
        assert {k: v for k, v in current.items() if k not in ('references', 'sections')} == {
            k: v for k, v in prior.items() if k not in ('references', 'sections')}
        assert current['sections'][:-1] == prior['sections'][:-1]
        position = prior['references'].index(costs[note['id']]['references'][0])
        refs = deepcopy(current['references'])
        refs[position] = prior['references'][position]
        assert refs == prior['references']
        assert f"'{scheme}/{version}': {{\n    content_sha256: '{notebook._hash(current)}'," in app
        if scheme == 'mr39':
            assert current['sections'] == prior['sections']
            assert current['references'][-1] == prior['references'][-1]
            continue
        section = current['sections'][-1]
        assert section['body'].rsplit('\n\n', 1)[0] == prior['sections'][-1]['body'].rsplit('\n\n', 1)[0]
        publication = ref.document(scheme, version)
        last = publication['resources']['configurations'][-1]
        operations = last['native_evidence'][0]['computation']
        for op in ('encapsulate', 'decapsulate'):
            assert f"**{operations[op]['duration_ns']['median'] / 1e6:.3g} ms**" in section['body']
