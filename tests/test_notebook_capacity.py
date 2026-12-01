"""A useful storage allowance must not require unbounded history transfers."""
from io import BytesIO
import asyncio
import json
import re
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from crucible import notebook, notebook_limits
from scripts import crucible_cli as cli
from test_notebook import system, content, create, revise, revision_body, request_publication, approve
from test_notebook_agents import agent


def history_fixture(app, saved, total, *, body_size=100):
    with app.state.db.transaction(write=True) as session:
        note = session.get(notebook.NotebookNote, saved['id'])
        for number in range(note.latest_revision + 1, total + 1):
            value = content(body=str(number) + 'λ' * body_size)
            digest = notebook._hash(value)
            session.add(notebook.NotebookRevision(id=str(uuid4()), note_id=note.id,
                revision=number, created_at=app.state.clock() + number, content=value,
                content_sha256=digest, idempotency_key=str(uuid4()), request_sha256=digest))
        note.latest_revision = total
    return saved['id']


def test_large_history_saves_and_downloads_without_the_import_file_limit(system, tmp_path, monkeypatch):
    app, owner, _, reader, _ = system
    saved = create(owner)
    identifier = history_fixture(app, saved, 25, body_size=50000)
    usage = owner.client.get('/api/notebook/storage').json()
    assert usage['limit_bytes'] == 256 * 1024 * 1024
    assert usage['used_bytes'] > notebook.MAX_WORKSPACE_BYTES
    current = owner.client.get('/api/notebook/notes/' + identifier).json()['note']
    revised = revise(owner, current, content(body='The next draft still fits.'))
    assert revised['revision'] == 26
    assert revised['revision_count'] == 26
    assert len(revised['revisions']) == notebook_limits.DETAIL_REVISIONS
    assert owner.client.get('/api/notebook/export').status_code == 409
    foreign = create(reader, content(title='Private foreign note'))
    monkeypatch.setattr(notebook.tempfile, 'tempdir', str(tmp_path))
    response = owner.client.get('/api/notebook/export?download=true')
    assert response.status_code == 200, response.text[:100]
    archive = response.json()
    assert response.headers['x-crucible-note-count'] == '1'
    assert len(response.content) > notebook.MAX_WORKSPACE_BYTES
    assert len(archive['notes'][0]['revisions']) == 26
    assert archive['notes'][0]['revisions'][0]['body'] == content()['body']
    assert archive['notes'][0]['revisions'][-1]['body'] == 'The next draft still fits.'
    assert foreign['id'] not in response.text
    assert not list(tmp_path.glob('crucible-notebook-*.json'))
    oversized = owner.post('/api/notebook/import', {'workspace': archive, 'idempotency_key': str(uuid4())})
    assert oversized.status_code == 413


def test_revision_101_pins_publication_and_paged_history_preserve_visibility(system):
    app, owner, reviewer, reader, _ = system
    saved = create(owner)
    identifier = history_fixture(app, saved, 100)
    current = owner.client.get('/api/notebook/notes/' + identifier).json()['note']
    current = revise(owner, current, content(body='## Theorem\nRevision 101.'))
    assert current['revision'] == 101
    request_publication(owner, current)
    approve(reviewer, current)
    history_fixture(app, current, 110)
    pinned = owner.client.get('/api/notebook/notes/' + identifier, params={'revision': 1,
        'sha256': saved['content_sha256']}).json()['note']
    assert pinned['revision_count'] == 110 and pinned['revision'] == 1
    assert len(pinned['revisions']) == notebook_limits.DETAIL_REVISIONS + 1
    assert pinned['revisions'][0]['content_sha256'] == saved['content_sha256']
    assert len(pinned['history']['revisions']) == 50
    numbers = [row['revision'] for row in pinned['history']['revisions']]
    before = pinned['history']['next_before']
    sql = []
    def capture(_conn, _cursor, statement, *_args):
        sql.append(statement)
    event.listen(app.state.db.engine, 'before_cursor_execute', capture)
    try:
        while before is not None:
            page = owner.client.get('/api/notebook/notes/' + identifier + '/history', params={'before': before}).json()
            assert all('content' not in row for row in page['revisions'])
            numbers.extend(row['revision'] for row in page['revisions'])
            before = page['next_before']
    finally:
        event.remove(app.state.db.engine, 'before_cursor_execute', capture)
    assert numbers == list(range(110, 0, -1))
    assert not any(re.search(r'notebook_revisions\.content(?:\s|,)', statement) for statement in sql)
    public_history = reader.client.get('/api/notebook/notes/' + identifier + '/history').json()
    assert [row['revision'] for row in public_history['revisions']] == [101]
    assert public_history['next_before'] is None
    assert reader.client.get('/api/notebook/notes/' + identifier, params={'revision': 110}).status_code == 404
    assert reader.client.get('/api/notebook/notes/' + identifier).json()['note']['revision_count'] == 1
    api = agent(app, owner, scopes=('notebook:read',))
    assert api.get('/api/notebook/notes/' + identifier + '/history').status_code == 200
    assert api.get('/api/notebook/storage').json()['limit_bytes'] == 256 * 1024 * 1024
    foreign = create(reader)
    assert api.get('/api/notebook/notes/' + foreign['id'] + '/history').status_code == 404


def test_account_note_count_is_governed_by_bytes_and_failed_saves_are_atomic(system, monkeypatch):
    app, owner, *_ = system
    saved = create(owner)
    with app.state.db.transaction(write=True) as session:
        for _ in range(200):
            identifier, key = str(uuid4()), str(uuid4())
            value = content(); digest = notebook._hash(value)
            session.add(notebook.NotebookNote(id=identifier, author_id=owner.identifier,
                created_at=app.state.clock(), latest_revision=1, idempotency_key=key, request_sha256=digest))
            session.flush()
            session.add(notebook.NotebookRevision(id=str(uuid4()), note_id=identifier, revision=1,
                created_at=app.state.clock(), content=value, content_sha256=digest,
                idempotency_key=key, request_sha256=digest))
    assert create(owner)['revision'] == 1
    before = owner.client.get('/api/notebook/storage').json()
    monkeypatch.setattr(notebook, 'MAX_ACCOUNT_BYTES', before['used_bytes'] + 1)
    response = owner.post('/api/notebook/notes/' + saved['id'] + '/revisions', revision_body(saved, content(body='Unsaved draft')))
    assert response.status_code == 409
    assert 'draft has not been saved' in response.json()['detail']
    assert owner.client.get('/api/notebook/storage').json()['used_bytes'] == before['used_bytes']
    assert owner.client.get('/api/notebook/notes/' + saved['id']).json()['note']['revision'] == 1


def test_cli_download_is_chunked_private_and_preserves_prior_file_on_incomplete_transfer(tmp_path):
    class Reply(BytesIO):
        def __init__(self, value, declared=None):
            super().__init__(value)
            self.headers = {'X-Crucible-Notebook-Format': notebook.FORMAT,
                'X-Crucible-Note-Count': '1', 'Content-Length': str(len(value) if declared is None else declared)}
            self.largest_read = 0
        def read(self, size=-1):
            assert 0 < size <= 65536
            self.largest_read = max(size, self.largest_read)
            return super().read(size)
    path = tmp_path / 'archive.json'
    payload = json.dumps({'format': notebook.FORMAT, 'notes': [], 'views': [], 'fixture': 'x' * 3000000}).encode()
    result = cli.private_download(Reply(payload), path, cli.MAX_NOTE_DOWNLOAD)
    assert result['bytes'] == len(payload)
    assert path.read_bytes() == payload and path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(cli.ClientError, match='incomplete'):
        cli.private_download(Reply(b'{', declared=100), path, cli.MAX_NOTE_DOWNLOAD)
    assert path.read_bytes() == payload
    assert not list(tmp_path.glob('.crucible-*'))


def test_disconnected_download_removes_the_private_temporary_archive(tmp_path):
    archive = tmp_path / 'private-archive.json'
    archive.write_text('{"private":"synthetic research"}')
    async def receive():
        return {'type': 'http.disconnect'}
    async def broken_send(_message):
        raise OSError('Synthetic disconnected client')
    with pytest.raises(OSError, match='Synthetic disconnected client'):
        asyncio.run(notebook.NotebookDownload(archive)(
            {'type': 'http', 'method': 'GET', 'headers': [], 'extensions': {}}, receive, broken_send))
    assert not archive.exists()
