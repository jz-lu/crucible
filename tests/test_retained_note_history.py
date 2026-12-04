"""Removing explicitly retired seeds must not weaken developed-note history."""
from copy import deepcopy
import json

import pytest

from scripts import check_retained_note_history as history


def collections():
    current = json.loads((history.ROOT / 'web/map/notes.json').read_text())
    seeds = json.loads((history.ROOT / 'tests/fixtures/retired-launch-guides.json').read_text())['notes']
    old = {**deepcopy(current), 'notes': deepcopy(current['notes'] + seeds)}
    return old, current


def test_exact_unused_seed_retirement_keeps_developed_revisions():
    old, current = collections()
    original = deepcopy((old, current))
    assert history.preserve_developed_history(old, current) == current['notes']
    assert (old, current) == original


@pytest.mark.parametrize('damage', ['change-revision', 'delete-note', 'delete-revision', 'unapproved-removal'])
def test_retirement_does_not_authorize_other_history_changes(damage):
    old, current = collections()
    if damage == 'change-revision':
        current['notes'][0]['revisions'][0]['body'] += '\nChanged.'
    elif damage == 'delete-note':
        current['notes'].pop(0)
    elif damage == 'delete-revision':
        current['notes'][0]['revisions'].pop(0)
    else:
        old['notes'].append({'id': 'unapproved-removal', 'revisions': old['notes'][0]['revisions']})
    with pytest.raises(ValueError, match='changed or disappeared'):
        history.preserve_developed_history(old, current)


def test_retired_seed_must_match_the_approved_hash():
    old, current = collections()
    old['notes'][-1]['revisions'][0]['body'] += '\nDifferent seed.'
    with pytest.raises(ValueError, match='exact approved revision'):
        history.preserve_developed_history(old, current)


def test_retired_seed_cannot_return_to_the_served_collection():
    old, current = collections()
    current['notes'].append(deepcopy(old['notes'][-1]))
    with pytest.raises(ValueError, match='must not return'):
        history.preserve_developed_history(old, current)


def test_retirement_manifest_is_exactly_pinned(tmp_path, monkeypatch):
    path = tmp_path / history.SEED_RETIREMENT
    path.parent.mkdir(parents=True)
    path.write_bytes((history.ROOT / history.SEED_RETIREMENT).read_bytes() + b' ')
    monkeypatch.setattr(history, 'ROOT', tmp_path)
    with pytest.raises(ValueError, match='retirement changed'):
        history.retired_seed_pins()
