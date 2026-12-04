"""Per-note metadata stays exact when filtered pages use correlated lookups."""
import json

import pytest

from test_notebook import system, content, create, revise
from test_notebook_browse import browse, page
from test_note_ratings import agent, publish, vote
from test_notebook_moderation import withdraw


@pytest.mark.parametrize('order', ['newest', 'recent', 'hot', 'upvotes'])
def test_filtered_pages_keep_each_notes_publication_support_and_number(system, order):
    _, owner, reviewer, reader, now = system
    notes, published = [], {}
    for title in ('Needle first', 'Needle second', 'Needle third', 'Unrelated'):
        note = publish(owner, reviewer, create(owner, content(title=title,
            tags=['ai-written', 'algebra'])))
        notes.append(note)
        published[note['id']] = now[0]
        now[0] += 50
    first, second, third, unrelated = notes
    for actor, note, value in ((reader, first, 1), (reader, second, 2),
                               (reviewer, second, 1), (reader, unrelated, 1)):
        assert vote(agent(actor), note, value).status_code == 200
    # Metadata follows each note's still-public history, not the selected
    # revision's creation time or a different note returned by the search.
    revise(owner, first, content(title='PRIVATE_LATER_TITLE', tags=['ai-written']))
    expected = ([third, second, first] if order in {'newest', 'recent'}
                else [second, first, third])
    rows, sizes = browse(reader, q='needle', tag='algebra', order=order, limit=1)
    assert [row['id'] for row in rows] == [note['id'] for note in expected]
    assert sizes == [1, 1, 1]
    assert len({row['number'] for row in rows}) == 3
    assert 'PRIVATE_LATER_TITLE' not in json.dumps(rows)
    ratings = {
        first['id']: dict(score=1, raters=1, upvotes=1, double_upvotes=0),
        second['id']: dict(score=2, raters=2, upvotes=1, double_upvotes=1),
        third['id']: dict(score=0, raters=0, upvotes=0, double_upvotes=0),
    }
    for row in rows:
        assert row['published_at'] == published[row['id']]
        assert row['rating'] == ratings[row['id']]
        assert row['revision'] == 1 and row['publication_status'] == 'approved'
        numbered = page(reader, q='#' + str(row['number']), order=order, limit=1)
        assert numbered['notes'] == [row] and numbered['next_after'] is None
    assert first['id'] not in {row['id'] for row in page(owner, q='needle')['notes']}


def test_metadata_excludes_withdrawn_revision_support_without_hiding_newer_publication(system):
    _, owner, reviewer, reader, now = system
    first = publish(owner, reviewer, create(owner, content(title='Needle old')))
    assert vote(agent(reader), first).status_code == 200
    now[0] += 50
    newer = publish(owner, reviewer, revise(owner, first, content(title='Needle revised')))
    published = now[0]
    assert withdraw(reviewer, first).status_code == 200
    for order in ('newest', 'recent', 'hot', 'upvotes'):
        rows = page(reader, q='needle', order=order)['notes']
        assert len(rows) == 1 and rows[0]['revision'] == newer['revision']
        assert rows[0]['published_at'] == published
        assert rows[0]['rating'] == dict(score=0, raters=0, upvotes=0, double_upvotes=0)
