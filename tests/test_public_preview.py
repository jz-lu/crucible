"""The public demo is synthetic; its shell cannot bootstrap an account."""
import re

from fastapi.testclient import TestClient
from sqlalchemy import event

from crucible.config import ROOT
from crucible.public_assets import PublicAssets
from crucible.public_preview import Document
from test_beta_boundary import private_app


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
    assert response.headers['cache-control'] == 'private, no-cache'
    assert client.get('/preview', headers={'If-None-Match': response.headers['etag']}).status_code == 304
    parsed = Document(response.text).root
    assert parsed.find(lambda n: n.attrs.get('id') == 'account-menu') is None
    for name in ('home', 'challenge', 'bounties', 'notebook', 'people', 'about'):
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
    assert 'Example researcher' in preview and 'example content' in preview
    assert 'account-menu' not in re.sub(r'<style.*?</style>|<script.*?</script>', '', preview, flags=re.S)
    assert assets['/preview/notebook.css'].body == (ROOT / 'web/notebook/notebook.css').read_bytes()
    assert assets['/preview/bounties.css'].body == (ROOT / 'web/notebook/bounties.css').read_bytes()
    # No fixture bundle joins the sign-in page or loads before someone asks for it.
    main = assets['/'].body.decode()
    assert 'id="preview-home"' not in main and 'src="/preview.js' not in main
    assert 'id="access-preview"' in main
