"""Public archival withdrawal does not expose private drafts or revive jobs."""
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select

from crucible import notebook, notebook_visibility, notebook_author_withdrawal
from test_notebook import system, create, revise, revision_body, publication_body, request_publication, approve, import_workspace
from test_publication_screening_integration import screened, configure, request, run, SyntheticProvider


def endpoint(note):
    return '/api/notebook/notes/' + note['id']


def withdraw(owner, note, body=None):
    return owner.post(endpoint(note) + '/author-withdrawals', body or publication_body(note))


def test_withdrawal_preserves_published_citations_and_never_exposes_private_versions(system):
    app, owner, reviewer, reader, _ = system
    first = create(owner)
    request_publication(owner, first); approve(reviewer, first)
    second = revise(owner, first, {**first['revisions'][-1]['content'], 'title': 'Second public version', 'tags': ['human-written']})
    request_publication(owner, second); approve(reviewer, second)
    private = revise(owner, second, {**second['revisions'][-1]['content'], 'title': 'PRIVATE DRAFT'})
    request_publication(owner, private)
    assert withdraw(reader, private).status_code == 404
    assert withdraw(owner, first).status_code == 409
    body = publication_body(private)
    result = withdraw(owner, private, body)
    assert result.status_code == 200, result.text
    assert withdraw(owner, private, body).json() == result.json()
    for saved in (first, second):
        read = reader.client.get(endpoint(saved), params={'revision': saved['revision']})
        assert read.status_code == 200, read.text
        note = read.json()['note']
        row = next(row for row in note['revisions'] if row['revision'] == saved['revision'])
        assert row['content'] == saved['revisions'][-1]['content']
        assert row['content_sha256'] == saved['content_sha256']
        assert note['author_withdrawal'] and not note['can_edit']
        assert 'PRIVATE DRAFT' not in read.text
    assert reader.client.get(endpoint(private), params={'revision': 3}).status_code == 404
    owned = owner.client.get(endpoint(private)).json()['note']
    assert owned['publication_status'] == 'cancelled' and not owned['can_edit'] and not owned['can_delete']
    assert owner.post(endpoint(private) + '/revisions', revision_body(private)).status_code == 409
    assert owner.post(endpoint(private) + '/publication-requests', publication_body(private)).status_code == 409
    assert owner.post(endpoint(private) + '/delete', {**publication_body(private), 'permanent': True}).status_code == 409
    assert reviewer.post(endpoint(private) + '/publication-reviews', {**publication_body(private), 'decision': 'approved', 'reason': 'Stale review'}).status_code == 409
    exported = owner.client.get('/api/notebook/export', params={'note_id': private['id']}).json()
    extra = deepcopy(exported['notes'][0]['revisions'][-1]); extra.update(revision=4, title='Import bypass')
    exported['notes'][0]['revisions'].append(extra)
    assert import_workspace(owner, exported).status_code == 409
    with app.state.db.transaction() as session:
        assert session.get(notebook.NotebookNote, private['id']).latest_revision == 3
        assert session.get(notebook_author_withdrawal.AuthorWithdrawal, private['id']) is not None


def test_new_withdrawal_does_not_reinterpret_old_make_private_receipts(system):
    app, owner, reviewer, reader, now = system
    saved = create(owner); request_publication(owner, saved); approve(reviewer, saved)
    legacy = publication_body(saved)
    commitment = notebook._hash({'note_id': saved['id'], 'revision': saved['revision'],
        'content_sha256': saved['content_sha256'], 'action': 'retract-note-publications'})
    with app.state.db.transaction(write=True) as session:
        note = session.get(notebook.NotebookNote, saved['id'])
        publications = session.scalars(select(notebook.NotebookPublication).where(notebook.NotebookPublication.author_id == owner.identifier)).all()
        notebook_visibility.record(session, note, publications, private=True, key=legacy['idempotency_key'], commitment=commitment, now=now[0])
    assert owner.post(endpoint(saved) + '/publication-retractions', legacy).status_code == 200
    assert owner.post(endpoint(saved) + '/publication-retractions', publication_body(saved)).status_code == 409
    assert withdraw(owner, saved).status_code == 200
    assert reader.client.get(endpoint(saved)).status_code == 404
    assert owner.client.get(endpoint(saved)).json()['note']['revisions'][0]['author_private']


def test_inflight_screen_cannot_publish_after_terminal_withdrawal(screened):
    configure(screened)
    first = create(screened.owner)
    assert request(screened.owner, first).status_code == 200
    run(screened, SyntheticProvider())
    second = revise(screened.owner, first, {**first['revisions'][-1]['content'], 'title': 'Private in-flight revision'})
    assert request(screened.owner, second).status_code == 200
    results = []
    run(screened, SyntheticProvider(callback=lambda: results.append(withdraw(screened.owner, second))))
    assert results[0].status_code == 200, results[0].text
    current = screened.owner.client.get(endpoint(second)).json()['note']
    assert current['publication_status'] == 'cancelled' and current['author_withdrawal']
    assert screened.reader.client.get(endpoint(second), params={'revision': 2}).status_code == 404
    public = screened.reader.client.get(endpoint(first), params={'revision': 1}).json()['note']
    assert public['author_withdrawal'] and public['publication_status'] == 'approved'
