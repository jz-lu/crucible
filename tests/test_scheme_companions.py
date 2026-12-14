"""Reading revisions keep the research record and its citations intact."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from crucible import notebook
from scripts.package_mr39_note import apply_reading_revision

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = {
    'research-mr39': 'c9d88f270cb98f40854fc2f41862d9ceb4b53aa2ad26c15758b6a4fc3a1f87d4',
    'research-csidh-kem': 'dfe686b24697f0689437eeba3627cb0170a7f404113f206d570a1eb1a2ddd1cd',
    'research-qfesta-i': '6d827cb8a818467e84fcf4b9dd67b66c63817a6c5eda694488c059615ce5b573',
}


def inputs():
    def read(path):
        return json.loads((ROOT/path).read_bytes())
    notes = [item for item in read('web/map/notes.json')['notes'] if item['id'] in PREVIOUS]
    return ({'notes': notes}, read('crucible/data/scheme_note_bindings.json'),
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
        expected_revisions = [1, 2, 3, 4, 5, 6] if qfesta else [1, 2, 3, 4]
        assert [rev['revision'] for rev in history] == expected_revisions
        original, latest = content(history[1]), content(history[-1])
        previous = content(history[-2])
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
        assert release['note'] == {'id': 'curated:' + name, 'revision': expected_revisions[-1],
                                  'content_sha256': notebook._hash(latest)}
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


@pytest.mark.parametrize('previous', [3, 4, 5])
def test_qfesta_reading_can_advance_the_previous_editions(previous):
    workspace, bindings, catalogue, text, fourth, fifth, costs = inputs()
    expected = deepcopy((workspace, bindings, catalogue))
    note = next(n for n in workspace['notes'] if n['id'] == 'research-qfesta-i')
    del note['revisions'][previous:]
    source = {3: fourth, 4: fifth, 5: costs['research-qfesta-i']}[previous]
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
