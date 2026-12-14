"""Public preview metadata must never become an anonymous member session."""
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from crucible.config import ROOT
from crucible.public_assets import PublicAssets
from crucible.public_preview import Document
from test_beta_boundary import private_app
from test_bounties import system, create as bounty, request, decision
from test_notebook import content, create, revise, request_publication, approve


@pytest.mark.parametrize('locked', [True, False])
def test_preview_only_shows_recovery_records_for_unlocked_schemes(locked):
    from crucible.public_preview_data import _schemes
    scheme = {'id': 'sample', 'name': 'Sample scheme', 'participant_count': 12,
              'profiles': [{'id': 'p', 'stage_label': 'Level 7'}],
              'largest_recovered_profile_id': 'p', 'first_recovery': {'handle': 'prior_solver'},
              'generation_admission': {'reason': 'deployed_scheme' if locked else 'active',
                                       'admitted': not locked, 'history_retained': True}}
    (row,), _ = _schemes({'schemes': [scheme], 'recovery_scoring': {}})
    assert row['participants'] == 12 and row['admitted'] is not locked
    assert row['largest_recovery'] == (None if locked else 'Level 7')
    assert row['recovered_by'] == (None if locked else 'prior_solver')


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
    for name in ('home', 'challenge', 'bounties', 'notebook', 'about', 'people'):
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
    for offset in (0, 1, 50):
        page = TestClient(app).get('/api/preview/notes', params={'limit': 1, 'offset': offset})
        assert page.status_code == 200
        assert not any('Only '+state in page.text for state in ('hidden', 'unsafe', 'withdrawn', 'deleted', 'archived'))


def test_preview_notes_pages_merge_curated_and_published_metadata_without_gaps(system, monkeypatch):
    from crucible import notebook
    app, owner, reviewer, *_, now = system
    expected = []
    for index in range(7):
        now[0] += 10
        note = create(owner, content(title='Page note '+str(index), body='BODY NEVER IN LISTING'))
        request_publication(owner, note); approve(reviewer, note)
        expected.append({'id': note['id'], 'title': 'Page note '+str(index), 'published_at': now[0]})
    curated = []
    for index, shift in enumerate((-100, -45, -30, -30, 100)):
        record = {'id': 'curated:preview-'+str(index), 'created_at': now[0]+shift,
                  'revisions': [{'revision': 1, 'content_sha256': str(index)*64,
                      'content': content(title='Curated page '+str(index))}]}
        curated.append(record)
        expected.append({'id': record['id'], 'title': record['revisions'][0]['content']['title'],
                         'published_at': record['created_at']})
    monkeypatch.setattr(notebook, 'curated_collection', lambda **kwargs: curated)
    expected.sort(key=lambda row: (-row['published_at'], row['id']))
    anonymous = TestClient(app)
    seen = []
    for offset in range(0, len(expected)+4, 2):
        response = anonymous.get('/api/preview/notes', params={'limit': 2, 'offset': offset})
        assert response.status_code == 200, response.text
        assert response.headers['cache-control'] == 'no-store' and 'set-cookie' not in response.headers
        result = response.json()
        titles = [row['title'] for row in result['items']]
        assert titles == [row['title'] for row in expected[offset:offset+2]]
        assert result['pagination'] == {'limit': 2, 'offset': offset, 'has_more': offset+2 < len(expected)}
        assert all(set(row) == {'title', 'tags', 'author', 'published_at', 'upvotes'} for row in result['items'])
        assert 'BODY NEVER' not in response.text
        seen.extend(titles)
    assert seen == [row['title'] for row in expected]


def test_preview_past_bounties_are_public_metadata_with_bounded_pages(system):
    from crucible.bounty_models import BountyTask
    app, owner, reviewer, *_ = system
    expected = []
    for state in ('open', 'frozen', 'completed', 'closed', 'cancelled', 'draft', 'pending', 'deleted', 'declined', 'withdrawn'):
        task = bounty(owner, title='Listing state '+state)['bounty']
        with app.state.db.transaction(write=True) as session:
            session.get(BountyTask, task['id']).status = state
        if state in ('completed', 'closed', 'cancelled'):
            expected.append((task['id'], task['title']))
    expected.sort()
    anonymous = TestClient(app)
    for offset in range(4):
        url = '/api/preview/bounties?status=past&limit=1&offset='+str(offset)
        response = anonymous.get(url)
        assert response.status_code == 200, response.text
        assert response.json() == owner.client.get(url).json() == reviewer.client.get(url).json()
        result = response.json()
        assert [item['title'] for item in result['items']] == [item[1] for item in expected[offset:offset+1]]
        assert result['pagination']['has_more'] is (offset < 2)
        assert all(set(row) == {'title', 'summary', 'background_tags', 'reward_points', 'status'} for row in result['items'])
    active = anonymous.get('/api/preview/bounties').json()
    assert {row['status'] for row in active['items']} == {'open', 'frozen'}


def test_preview_leaderboard_matches_member_ranks_and_excludes_ineligible_accounts(system):
    from crucible import beta_access as beta
    from crucible.account_identity import DELETED_PREFIX
    from crucible.db import User
    app, owner, reviewer, *_ = system
    with app.state.db.transaction(write=True) as session:
        for state in ('pending', 'revoked', 'suspended', 'deleted'):
            identifier = str(uuid4())
            session.add(User(id=identifier, handle=(DELETED_PREFIX if state == 'deleted' else '')+state,
                             created_at=1, password_hash='PRIVATE PASSWORD HASH'))
            session.flush()
            if state != 'pending':
                session.add(beta.BetaMembership(user_id=identifier,
                    status='revoked' if state == 'revoked' else 'active', updated_at=1))
            if state == 'suspended':
                session.add(beta.AccountState(user_id=identifier, suspended_at=1, reason='PRIVATE MODERATION'))
    member = owner.client.get('/api/people?include_records=false').json()['people']
    keys = {'handle', 'rank', 'points', 'accepted_proposal_count'}
    expected = [{key: row[key] for key in keys} for row in member]
    anonymous = TestClient(app)
    seen = []
    for offset in range(0, len(expected)+2, 2):
        url = '/api/preview/people?limit=2&offset='+str(offset)
        response = anonymous.get(url)
        assert response.status_code == 200, response.text
        assert response.json() == owner.client.get(url).json() == reviewer.client.get(url).json()
        assert 'set-cookie' not in response.headers and response.headers['cache-control'] == 'no-store'
        result = response.json()
        assert all(set(row) == keys for row in result['items'])
        assert result['items'] == expected[offset:offset+2]
        assert result['pagination']['has_more'] is (offset+2 < len(expected))
        seen.extend(result['items'])
    assert seen and seen == expected
    assert not any(row['handle'] in ('pending', 'revoked', 'suspended', 'deleted', 'reviewer', 'reviewer2') for row in seen)
    assert anonymous.get('/api/people/'+seen[0]['handle']).status_code == 401


@pytest.mark.parametrize('section', ['notes', 'bounties', 'people'])
def test_preview_page_bounds_and_methods_are_closed(private_app, section):
    anonymous = TestClient(private_app)
    path = '/api/preview/'+section
    for query in ({'limit': 0}, {'limit': 101}, {'limit': 'bad'}, {'offset': -1},
                  {'offset': 10001}, {'offset': 2**63}):
        assert anonymous.get(path, params=query).status_code == 422
    last = anonymous.get(path, params={'offset': 10000})
    assert last.status_code == 200 and last.json()['items'] == []
    assert anonymous.post(path, json={}).status_code == 404
    assert anonymous.get(path+'/private-id').status_code == 404
    if section == 'bounties':
        assert anonymous.get(path, params={'status': 'mine'}).status_code == 422
