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
            read('web/map/catalogue.json'), read('docs/examples/scheme-companions-v3.json'))


def content(revision):
    return {k: v for k, v in revision.items() if k not in ('createdAt', 'revision')}


def test_all_companions_rebuild_from_the_exact_preceding_edition():
    workspace, bindings, catalogue, text = inputs()
    expected = deepcopy((workspace, bindings, catalogue))
    assert {n['id'] for n in workspace['notes']} == set(text) == set(PREVIOUS)
    for note in workspace['notes']:
        name = note['id']
        history = note['revisions']
        assert [rev['revision'] for rev in history] == [1, 2, 3]
        original, latest = content(history[1]), content(history[2])
        assert notebook._hash(original) == text[name]['prior_sha256'] == PREVIOUS[name]
        for key in ('statements', 'arguments', 'artifacts', 'references', 'body'):
            assert original[key] == latest[key]
        # The reading order now explains agreement before discussing security.
        # Existing section identifiers still anchor every cross-reference.
        trailing = 'resources' if name == 'research-mr39' else 'parameters'
        anchors = [s['id'] for s in latest['sections']]
        assert anchors == ['overview', 'correctness', 'security', trailing]
        assert sorted(s['id'] for s in original['sections']) == sorted(anchors)
        scheme = latest['extensions']['scheme_context']['scheme_id']
        release = next(row for row in bindings['releases'] if row['scheme_id'] == scheme)
        assert release['note'] == {'id': 'curated:' + name, 'revision': 3,
                                  'content_sha256': notebook._hash(latest)}
        prior = {'revision': 2, 'content_sha256': PREVIOUS[name]}
        release['note'].update(prior)
        if scheme != 'mr39':
            card = next(row for row in catalogue['schemes'] if row['id'] == scheme)
            card['note_ref'].update(prior)
        history.pop()
    apply_reading_revision(workspace, bindings, catalogue, text)
    assert (workspace, bindings, catalogue) == expected
    apply_reading_revision(workspace, bindings, catalogue, text)
    assert (workspace, bindings, catalogue) == expected


@pytest.mark.parametrize('change', ['source', 'revision', 'statement', 'anchor', 'binding', 'proposal'])
def test_reading_changes_cannot_retarget_or_overwrite_a_citation(change):
    workspace, bindings, catalogue, text = inputs()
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
        apply_reading_revision(workspace, bindings, catalogue, text)
