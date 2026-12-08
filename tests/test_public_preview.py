"""Public preview metadata must never become an anonymous member session."""
import re

from fastapi.testclient import TestClient
from sqlalchemy import event

from crucible.config import ROOT
from crucible.public_assets import PublicAssets
from crucible.public_preview import Document
from test_beta_boundary import private_app
from test_bounties import system, create as bounty, request, decision
from test_notebook import content, create, revise, request_publication, approve


def test_preview_reads_no_database_and_keeps_private_endpoints_private(private_app):
    client = TestClient(private_app)
    reads = []
    def before(*args):
        reads.append(args[2])
    event.listen(private_app.state.db.engine, 'before_cursor_execute', before)
    try:
        response = client.get('/preview')
    finally:
        event.remove(private_app.state.db.engine, 'before_cursor_execute', before)
    assert response.status_code == 200 and not reads
    assert 'set-cookie' not in response.headers
    assert response.headers['cache-control'] == 'private, no-cache, no-transform'
    assert client.get('/preview', headers={'If-None-Match': response.headers['etag']}).status_code == 304
    parsed = Document(response.text).root
    assert parsed.find(lambda n: n.attrs.get('id') == 'account-menu') is None
    for name in ('home', 'challenge', 'bounties', 'notebook', 'about'):
        assert parsed.find(lambda n: n.tag == 'template' and n.attrs.get('id') == 'preview-' + name)
    scripts = []
    def inspect(node):
        if node.tag == 'script' and 'src' in node.attrs:
            scripts.append(node.attrs['src'])
        return False
    parsed.find(inspect)
    assert len(scripts) == 1 and scripts[0].startswith('/preview.js?v=')
    for url in re.findall(r'(?:src|href)="(/[^"?]+\?v=[a-f0-9]{24})"', response.text):
        assert client.get(url).status_code == 200, url
    for path in ('/notebook/notebook.js', '/map/catalogue.json', '/api/notebook/notes', '/api/people',
                 '/api/bounties/review-queue', '/api/access/accounts'):
        assert client.get(path).status_code == 401
    assert client.get('/preview/notebook.js').status_code == 404


def test_preview_shares_only_reviewed_fragments_and_styles():
    assets = PublicAssets(ROOT / 'web').snapshot()
    preview = assets['/preview'].body.decode()
    assert 'data-public-preview' in preview
    assert 'Example researcher' not in preview and 'example content' not in preview
    assert 'Build new cryptography.' in preview
    assert 'id="home-workspace"' in preview and 'id="catalogue-workspace"' in preview
    assert 'This is only a preview.' in preview
    assert 'preview-banner' not in preview
    assert 'account-menu' not in re.sub(r'<style.*?</style>|<script.*?</script>', '', preview, flags=re.S)
    assert assets['/preview/notebook.css'].body == (ROOT / 'web/notebook/notebook.css').read_bytes()
    assert assets['/preview/bounties.css'].body == (ROOT / 'web/notebook/bounties.css').read_bytes()
    # No fixture bundle joins the sign-in page or loads before someone asks for it.
    main = assets['/'].body.decode()
    assert 'id="preview-home"' not in main and 'src="/preview.js' not in main
    assert 'id="access-preview"' in main


def test_preview_lists_only_current_public_metadata_independent_of_viewer(system):
    app, owner, reviewer, *_ = system
    published = create(owner, content(title='Public preview title', body='BODY MUST NOT ENTER PREVIEW'))
    request_publication(owner, published); approve(reviewer, published)
    revise(owner, published, content(title='PRIVATE LATER DRAFT', body='PRIVATE LATER BODY'))
    draft = create(owner, content(title='PRIVATE NEVER PUBLISHED'))
    waiting = create(owner, content(title='PENDING SCREENING TITLE'))
    request_publication(owner, waiting)
    private_bounty = bounty(owner, title='PRIVATE BOUNTY TITLE')
    pending_bounty = request(owner, bounty(owner, title='PENDING BOUNTY TITLE'))
    public_bounty = decision(reviewer, request(owner, bounty(owner, title='Actual active task')))
    anonymous = TestClient(app)
    statements = []
    def observe(*args): statements.append(args[2].lower())
    event.listen(app.state.db.engine, 'before_cursor_execute', observe)
    try:
        response = anonymous.get('/api/preview')
    finally:
        event.remove(app.state.db.engine, 'before_cursor_execute', observe)
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    assert 'set-cookie' not in response.headers
    assert response.json() == owner.client.get('/api/preview').json() == reviewer.client.get('/api/preview').json()
    assert any(n['title'] == 'Public preview title' for n in response.json()['notes']['items'])
    assert response.json()['top_bounties'][0]['title'] == 'Actual active task'
    for secret in ('BODY MUST NOT', 'PRIVATE', 'PENDING', published['id'], draft['id'],
                   private_bounty['bounty']['id'], pending_bounty['bounty']['id'], public_bounty['bounty']['id']):
        assert secret not in response.text
    assert not any('bounty_decisions' in sql or 'bounty_submissions' in sql or 'bounty_terms' in sql for sql in statements)
    assert not any(sql.lstrip().startswith(('insert ', 'update ', 'delete ')) for sql in statements)
    assert set(response.json()) == {'schemes', 'weekly', 'top_bounties', 'bounties', 'notes'}
    assert anonymous.get('/api/bounties').status_code == 401
    assert anonymous.get('/api/notebook/notes/'+published['id']).status_code == 401
    assert anonymous.post('/api/preview', json={}).status_code == 404


def test_preview_excludes_withdrawn_hidden_deleted_and_archived_publications(system, monkeypatch):
    from crucible import notebook, notebook_author_withdrawal, notebook_moderation, notebook_trash, notebook_visibility
    app, owner, reviewer, *_ = system
    records = {}
    for state in ('kept', 'hidden', 'unsafe', 'withdrawn', 'deleted', 'archived'):
        note = create(owner, content(title='Only '+state))
        request_publication(owner, note); approve(reviewer, note); records[state] = note
    # The predicates themselves have endpoint/state-machine coverage; exercise
    # every visibility source here so a public preview cannot bypass any one.
    from sqlalchemy import literal, select
    with app.state.db.transaction() as session:
        revision_ids = {state: session.scalar(select(notebook.NotebookRevision.id).where(
            notebook.NotebookRevision.note_id == note['id'])) for state,note in records.items()}
    monkeypatch.setattr(notebook_visibility, 'hidden_ids', lambda: select(literal(revision_ids['hidden'])))
    monkeypatch.setattr(notebook_moderation, 'withdrawn_ids', lambda: select(literal(revision_ids['unsafe'])))
    monkeypatch.setattr(notebook_author_withdrawal, 'ids', lambda: select(literal(records['withdrawn']['id'])))
    monkeypatch.setattr(notebook_trash, 'deleted_ids', lambda: select(literal(records['deleted']['id'])))
    old = notebook.archived_publications()
    monkeypatch.setattr(notebook, 'archived_publications', lambda: [*old, {
        'note_id': records['archived']['id'], 'revision': 1, 'content_sha256': records['archived']['content_sha256']}])
    result = TestClient(app).get('/api/preview')
    assert result.status_code == 200, result.text
    titles = [n['title'] for n in result.json()['notes']['items'] if n['title'].startswith('Only ')]
    assert titles == ['Only kept']
