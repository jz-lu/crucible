"""Bulk publication hints exclude hidden history, without reading note bodies."""
from sqlalchemy import event

from crucible import notebook
from test_notebook import system, content, create, revise, request_publication, approve
from test_notebook_moderation import withdraw
from test_notebook_publication_cancellation import cancel
from test_notebook_trash import legacy_delete
from test_notebook_visibility import retract


def availability(actor, **params):
    response = actor.client.get('/api/notebook/notes', params=params)
    assert response.status_code == 200, response.text
    return response.json()['capabilities']['has_publishable_notes']


def test_empty_foreign_published_and_pending_are_not_bulk_invitations(system):
    _, owner, reviewer, reader, _ = system
    assert availability(owner) is False
    draft = create(owner)
    assert availability(owner) is True
    assert availability(reader) is False
    request_publication(owner, draft)
    assert availability(owner) is False
    approve(reviewer, draft)
    assert availability(owner) is False
    assert availability(reader) is False
    revise(owner, draft, content(title='An unpublished improvement'))
    assert availability(owner) is True


def test_archived_and_deleted_private_history_does_not_offer_publish_all(system, monkeypatch):
    app, owner, *_ = system
    archived = create(owner)
    removed = create(owner)
    legacy_delete(owner, removed)
    monkeypatch.setattr(notebook, 'archived_publications', lambda: [{
        'note_id': archived['id'], 'revision': archived['revision'],
        'content_sha256': archived['content_sha256'], 'reason': 'Retained prototype'}])
    for params in ({}, {'scope': 'mine'}, {'projection': 'index'}, {'projection': 'index', 'scope': 'mine'}):
        assert availability(owner, **params) is False
    # The history is still readable and the exact archived pin is unchanged.
    assert owner.client.get('/api/notebook/notes/' + archived['id']).status_code == 200
    with app.state.db.transaction() as session:
        assert session.get(notebook.NotebookNote, archived['id']).latest_revision == 1
    revise(owner, archived, content(title='A new substantive revision'))
    assert availability(owner) is True


def test_hint_is_account_wide_even_when_filter_page_or_index_omits_draft(system, monkeypatch):
    _, owner, *_ = system
    create(owner, content(title='Private draft', tags=['ai-written']))
    assert availability(owner, q='no matching title') is True
    assert availability(owner, scope='human') is True
    assert availability(owner, proposals_only=True) is True
    monkeypatch.setattr(notebook, 'SUMMARY_INDEX_MAX_NOTES', 0)
    response = owner.client.get('/api/notebook/notes?projection=index').json()
    assert response['complete'] is False and response['notes'] == []
    assert response['capabilities']['has_publishable_notes'] is True


def test_retracted_cancelled_and_moderated_revisions_keep_their_real_publication_rules(system):
    _, owner, reviewer, *_ = system
    saved = create(owner)
    request_publication(owner, saved)
    assert cancel(owner, saved).status_code == 200
    assert availability(owner) is True
    request_publication(owner, saved); approve(reviewer, saved)
    assert availability(owner) is False
    assert retract(owner, saved).status_code == 200
    assert availability(owner) is True
    assert withdraw(reviewer, saved).status_code == 200
    assert availability(owner) is False


def test_candidate_hint_is_one_metadata_exists_read(system):
    app, owner, *_ = system
    create(owner, content(body='A body that must not be hydrated'))
    queries = []
    def record(_connection, _cursor, statement, _parameters, _context, _many):
        queries.append(statement.lower())
    event.listen(app.state.db.engine, 'before_cursor_execute', record)
    try:
        with app.state.db.transaction() as session:
            assert notebook.has_bulk_publication_candidates(session, type('Viewer', (), {'id': owner.identifier})()) is True
    finally:
        event.remove(app.state.db.engine, 'before_cursor_execute', record)
    selects = [query for query in queries if query.lstrip().startswith('select')]
    assert len(selects) == 1 and 'exists' in selects[0]
    assert 'notebook_revisions.content' not in selects[0].replace('notebook_revisions.content_sha256', '')
    assert 'notebook_notes.source_metadata' not in selects[0]


def test_closed_proposals_and_withdrawn_private_drafts_never_offer_bulk_publication(system):
    from test_publish_and_submit import combined, proposal_content
    from test_proposal_case_lifecycle import publish, read_request
    from test_research_reviews import decision
    from test_note_author_withdrawal import withdraw as author_withdraw
    app, owner, reviewer, *_ = system
    proposal = create(owner, proposal_content('general'))
    record = combined(owner, proposal).json()['note']['revisions'][-1]['requests'][0]
    publish(reviewer, proposal)
    draft = revise(owner, proposal, {**proposal_content('general'), 'body':'Saved before acceptance.'})
    packet = read_request(reviewer, record['id'])
    assert reviewer.post('/api/notebook/research-requests/'+record['id']+'/assessments', decision(packet)).status_code == 200
    assert availability(owner) is False
    published = create(owner); request_publication(owner, published); approve(reviewer, published)
    private = revise(owner, published)
    assert author_withdraw(owner, private).status_code == 200
    assert availability(owner) is False
    for params in ({'scope':'mine'}, {'projection':'index','scope':'mine'}):
        result = owner.client.get('/api/notebook/notes',params=params).json()
        assert result['capabilities']['has_publishable_notes'] is False
        assert all(not row['can_edit'] for row in result['notes'])
    # A real editable draft still enables the action; closed records stay out.
    ordinary = create(owner)
    assert availability(owner) is True
