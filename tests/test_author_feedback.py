"""Read delegates see their author's exact feedback, never reviewer-only data."""
import pytest

from test_notebook import create, content, request_publication, publication_body, approve, revise
from test_bounties import make_system
from test_notebook_agents import agent
from test_research_reviews import submit, decision


@pytest.fixture
def system(tmp_path, monkeypatch):
    actors = make_system('sqlite:///' + str(tmp_path / 'feedback.db'), monkeypatch)
    yield (*actors[:4], actors[-1])
    actors[0].state.db.engine.dispose()


@pytest.mark.parametrize('outcome', ['recommend', 'changes_requested', 'decline'])
def test_research_feedback_is_owned_scoped_read_only(system, outcome):
    app, author, reviewer, other, _ = system
    note = create(author)
    request = submit(author, note)
    path = '/api/notebook/research-requests/' + request['id']
    payload = decision(request, outcome=outcome, findings='Private exact-revision feedback.')
    response = reviewer.post(path + '/assessments', payload)
    assert response.status_code == 200, response.text
    own = agent(app, author, ['proposals:read'])
    result = own.get(path + '/feedback')
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    assert result.json()['assessment']['effective'] is True
    assert result.json()['assessment']['findings'] == payload['findings']
    assert result.json()['packet_sha256'] == request['packet_sha256']
    assert result.json()['sources'][0]['content_sha256'] == note['content_sha256']
    assert 'content' not in result.json()['sources'][0]
    for reader in (reviewer, other):
        forbidden = agent(app, reader, ['proposals:read'])
        forbidden.cookies.update(author.client.cookies)
        assert forbidden.get(path + '/feedback').status_code == 404
    assert agent(app, author, ['notes:read']).get(path + '/feedback').status_code == 403
    assert own.get('/api/notebook/research-requests?review=true').status_code == 403
    assert own.post(path + '/assessments', json=payload).status_code == 403


def test_note_feedback_retains_exact_revision_and_never_leaks_to_public_reader(system):
    app, author, reviewer, other, _ = system
    note = create(author)
    request_publication(author, note)
    response = reviewer.post('/api/notebook/notes/' + note['id'] + '/publication-reviews',
        publication_body(note, decision='changes_requested', reason='Private publication correction.'))
    assert response.status_code == 200, response.text
    owner = agent(app, author, ['notebook:read'])
    path = '/api/notebook/notes/' + note['id']
    response = owner.get(path).json()['note']
    assert response['revisions'][0]['publication']['reason'] == 'Private publication correction.'
    newer = revise(author, note, content(title='Corrected note'))
    request_publication(author, newer)
    approve(reviewer, newer)
    old = owner.get(path, params={'revision': note['revision']}).json()['note']
    assert old['content_sha256'] == note['content_sha256']
    assert old['revisions'][0]['publication']['reason'] == 'Private publication correction.'
    outsider = agent(app, other, ['notebook:read'])
    assert outsider.get(path, params={'revision': note['revision']}).status_code == 404
    # The own-notebook bearer route is author-only even for published notes.
    assert outsider.get(path).status_code == 404
    published = other.client.get(path).json()['note']
    assert all('reason' not in revision.get('publication', {}) for revision in published['revisions'])
    public_agent = agent(app, other, ['notes:read'])
    public = public_agent.get('/api/agent/notes/' + note['id'])
    assert public.status_code == 200, public.text
    assert 'Private publication correction.' not in public.text
