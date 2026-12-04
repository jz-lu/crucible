"""Exercise the standalone CLI's HTTP client against isolated real API routes."""
from io import BytesIO
import json
import time
from urllib.error import HTTPError, URLError

import pytest

from scripts import crucible_cli as cli
from crucible import machine_auth, notebook, notebook_trash
from test_notebook import system, content, count, workspace, create, revise, request_publication, publication_body
from test_notebook_agents import agent


@pytest.fixture
def connected_cli(system, tmp_path, monkeypatch, request):
    app, owner, *_ = system
    api = agent(app, owner, scopes=getattr(request, "param", machine_auth.NOTEBOOK_SCOPES))
    config = tmp_path / "credentials.json"
    server = "http://localhost:8000"
    cli.save_json(config, {"format": "crucible-client-config-v1", "default_server": server,
        "servers": {server: {"access_token": api.headers["Authorization"].removeprefix("Bearer "),
                             "expires_at": time.time() + 3600, "handle": "author"}}})
    state = {"requests": [], "lose_once": False, "bad_hash": False}

    class Reply(BytesIO):
        def __init__(self, data, url, headers):
            super().__init__(data)
            self.url = url
            self.headers = headers

    class Transport:
        def open(self, request, timeout):
            path = request.full_url.removeprefix(server)
            state["requests"].append((request.get_method(), path, request.data))
            result = api.request(request.get_method(), path, content=request.data, headers=dict(request.header_items()))
            if result.status_code >= 400:
                raise HTTPError(request.full_url, result.status_code, "fixture", result.headers, BytesIO(result.content))
            if state["lose_once"] and request.get_method() == "POST":
                state["lose_once"] = False
                raise URLError("lost after commit")
            data = result.content
            if state["bad_hash"] and "note" in result.json():
                body = result.json()
                body["note"]["revisions"][-1]["content"]["body"] = "tampered"
                data = cli.encode(body)
            if state.get("bad_cancellation") and "publication" in result.json():
                body = result.json()
                body["publication"]["content_sha256"] = "f" * 64
                data = cli.encode(body)
            return Reply(data, request.full_url, result.headers)

    original = cli.Client.__init__
    def initialize(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.opener = Transport()
    monkeypatch.setattr(cli.Client, "__init__", initialize)
    def invoke(*args):
        return cli.main(["--config", str(config), "--json", "notebook", *map(str, args)])
    return app, owner, invoke, state, config, tmp_path


def output(capsys):
    return json.loads(capsys.readouterr().out)


def test_cli_storage_and_history_read_pages_without_body_downloads(connected_cli, capsys):
    _, owner, invoke, state, _, _ = connected_cli
    first = create(owner)
    revise(owner, first)
    assert invoke('storage') == 0
    assert output(capsys)['limit_bytes'] == 256 * 1024 * 1024
    assert invoke('history', first['id'], '--limit', 1) == 0
    page = output(capsys)
    assert [item['revision'] for item in page['revisions']] == [2]
    assert page['next_before'] == 2 and 'content' not in page['revisions'][0]
    assert invoke('history', first['id'], '--before', 2) == 0
    assert [item['revision'] for item in output(capsys)['revisions']] == [1]
    assert all(method == 'GET' for method, *_ in state['requests'])


@pytest.mark.parametrize("connected_cli", [("notes:read", *machine_auth.NOTEBOOK_SCOPES)], indirect=True)
def test_cli_resolves_derived_section_without_mutating_or_retargeting(connected_cli, capsys):
    app, owner, _, state, config, _ = connected_cli
    note = create(owner, content(body='## Assumption · Test domain\nOnly this domain.'))
    loc = str(note['number']) + '.1@1'
    state['requests'].clear()
    assert cli.main(['--config', str(config), '--json', 'notes', 'resolve', loc]) == 0
    resolved = output(capsys)
    assert resolved['loc'] == loc
    assert resolved['reference'] == {'note_id': note['id'], 'revision': 1, 'content_sha256': note['content_sha256'], 'passage':'p1-b-1-2'}
    assert [method for method, *_ in state['requests']] == ['GET']
    assert cli.main(['--config', str(config), '--json', 'notes', 'resolve', loc, '--revision', '2']) == 1
    assert 'without revision overrides' in output(capsys)['error']['message']


def test_create_lost_response_retries_exact_write_and_rejects_changed_content(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    source = root / "note.json"
    cli.save_json(source, content())
    state["lose_once"] = True
    assert invoke("create", "--file", source) == 1
    assert output(capsys)["error"]["code"] == "network_error"
    assert count(app, notebook.NotebookNote) == 1
    retry = root / "note.json.create-retry.json"
    assert retry.stat().st_mode & 0o777 == 0o600
    assert "receipt" not in cli.load_json(retry)
    assert invoke("create", "--file", source) == 0
    receipt = output(capsys)["receipt"]
    assert receipt["revision"] == 1 and receipt["publication_status"] == "private"
    assert state["requests"][0] == state["requests"][1]
    assert count(app, notebook.NotebookNote) == 1
    cli.save_json(source, content(title="Changed after sending"))
    before = len(state["requests"])
    assert invoke("create", "--file", source) == 1
    assert output(capsys)["error"]["code"] == "notebook_retry_changed"
    assert len(state["requests"]) == before


def test_cli_import_export_and_followup_publication_are_end_to_end(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    source = root / "workspace.json"
    cli.save_json(source, workspace())
    assert invoke("import", "--file", source) == 0
    receipt = output(capsys)["receipt"]
    identifier = receipt["id_map"]["local-note"]
    assert invoke("list", "--search", "Imported") == 0
    assert [note["id"] for note in output(capsys)["notes"]] == [identifier]
    assert invoke("show", identifier) == 0
    note = output(capsys)["note"]
    assert invoke("export", "--note-id", identifier, "--out", root / "export.json") == 0
    output(capsys)
    exported = cli.load_json(root / "export.json")
    assert exported["notes"][0]["id"] == identifier
    assert exported["notes"][0]["revisions"][0]["body"] == content()["body"]
    retry = root / "publication.json"
    state["lose_once"] = True
    args = ("request-publication", identifier, "--revision", 1, "--sha256", note["content_sha256"], "--retry", retry)
    assert invoke(*args) == 1
    output(capsys)
    assert invoke(*args) == 0
    assert output(capsys)["receipt"]["publication_status"] == "submitted"
    assert count(app, notebook.NotebookPublication) == 1
    assert count(app, notebook.NotebookNote) == 1
    writes = [item for item in state["requests"] if item[0] == "POST"]
    assert writes[-1] == writes[-2]
    assert invoke("import", "--file", source) == 0
    assert output(capsys)["receipt"]["replayed"]
    assert count(app, notebook.NotebookImport) == 1


def test_cli_revision_checks_base_and_does_not_publish_edits(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    first = create(owner)
    source = root / "revised.json"
    cli.save_json(source, content(title="CLI revision"))
    args = ("revise", first["id"], "--file", source, "--revision", 1, "--sha256", first["content_sha256"])
    assert invoke(*args) == 0
    receipt = output(capsys)["receipt"]
    assert receipt["revision"] == 2 and receipt["publication_status"] == "private"
    assert invoke(*args) == 0
    assert output(capsys)["receipt"]["revision"] == 2
    assert count(app, notebook.NotebookRevision) == 2
    assert invoke(*args, "--retry", root / "new-request.json") == 1
    assert output(capsys)["error"]["code"] == "http_409"
    assert count(app, notebook.NotebookRevision) == 2
    assert invoke("request-publication", first["id"], "--revision", 1, "--sha256", first["content_sha256"]) == 1
    assert output(capsys)["error"]["code"] == "http_409"
    assert count(app, notebook.NotebookPublication) == 0


def test_cli_cancel_publication_retries_lost_response_and_checks_exact_receipt(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    note = create(owner)
    request_publication(owner, note)
    retry = root / 'cancel-retry.json'
    args = ('cancel-publication', note['id'], '--revision', 1, '--sha256', note['content_sha256'], '--retry', retry)
    state['lose_once'] = True
    assert invoke(*args) == 1
    assert output(capsys)['error']['code'] == 'network_error'
    state['bad_cancellation'] = True
    assert invoke(*args) == 1
    assert 'receipt' in output(capsys)['error']['message']
    assert 'receipt' not in cli.load_json(retry)
    state['bad_cancellation'] = False
    assert invoke(*args) == 0
    assert output(capsys)['receipt']['status'] == 'cancelled'
    assert state['requests'][0] == state['requests'][1] == state['requests'][2]
    assert count(app, notebook.NotebookPublication) == 1
    assert owner.client.get('/api/notebook/notes/' + note['id']).json()['note']['publication_status'] == 'cancelled'


def test_original_publication_retry_reports_later_author_cancellation(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    note = create(owner)
    args = ('request-publication', note['id'], '--revision', 1, '--sha256', note['content_sha256'],
            '--retry', root / 'publish-retry.json')
    state['lose_once'] = True
    assert invoke(*args) == 1
    output(capsys)
    assert owner.post('/api/notebook/notes/' + note['id'] + '/publication-cancellations',
                      publication_body(note)).status_code == 200
    assert invoke(*args) == 0
    assert output(capsys)['receipt']['publication_status'] == 'cancelled'
    assert count(app, notebook.NotebookPublication) == 1


def test_cli_retry_is_bound_to_owner_and_server(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    source = root / "note.json"
    cli.save_json(source, content())
    assert invoke("create", "--file", source) == 0
    output(capsys)
    saved = cli.configuration(config)
    original = saved["default_server"]
    saved["servers"][original]["handle"] = "reviewer"
    cli.save_json(config, saved)
    before = len(state["requests"])
    assert invoke("create", "--file", source) == 1
    assert output(capsys)["error"]["code"] == "notebook_retry_changed"
    saved["servers"][original]["handle"] = "author"
    saved["servers"]["http://127.0.0.1:8000"] = saved["servers"][original]
    cli.save_json(config, saved)
    assert invoke("create", "--file", source, "--server", "http://127.0.0.1:8000") == 1
    assert output(capsys)["error"]["code"] == "notebook_retry_changed"
    assert len(state["requests"]) == before


def test_cli_checks_returned_content_hash_and_rejects_unpinned_publication(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    note = create(owner)
    state["bad_hash"] = True
    assert invoke("show", note["id"]) == 1
    assert "hash" in output(capsys)["error"]["message"]
    before = len(state["requests"])
    assert invoke("request-publication", note["id"], "--revision", 1, "--sha256", "bad") == 1
    output(capsys)
    assert len(state["requests"]) == before
    assert count(app, notebook.NotebookPublication) == 0


def test_cli_permanent_delete_requires_confirmation_and_survives_lost_response(connected_cli, capsys):
    app, owner, invoke, state, config, root = connected_cli
    note = create(owner, content(title="Disposable CLI test"))
    pin = (note["id"], "--revision", note["revision"], "--sha256", note["content_sha256"])
    assert invoke("delete", *pin) == 1
    assert output(capsys)["error"]["code"] == "permanent_delete_confirmation_required"
    deletion_args = ("delete", *pin, "--permanent", "--retry", root / "delete-1.json")
    state["lose_once"] = True
    assert invoke(*deletion_args) == 1
    assert output(capsys)["error"]["code"] == "network_error"
    assert invoke(*deletion_args) == 0
    deletion = output(capsys)["receipt"]
    assert deletion["deleted"] is deletion["permanent"] is True
    assert state["requests"][-1] == state["requests"][-2]
    assert invoke("show", *pin) == 1
    assert output(capsys)["error"]["code"] == "http_410"
    assert invoke("list", "--deleted") == 0
    assert output(capsys)["notes"] == []
    assert invoke("show", *pin, "--deleted") == 1
    assert output(capsys)["error"]["code"] == "http_404"
    assert invoke("export", "--out", root / "export.json") == 0
    assert output(capsys)["notes"] == 0
    assert invoke("restore", note["id"], "--deletion-id", deletion["deletion_id"],
                  "--retry", root / "restore-1.json") == 1
    assert output(capsys)["error"]["code"] == "http_409"
    assert invoke(*deletion_args) == 0
    assert output(capsys)["receipt"]["permanent"] is True
    assert count(app, notebook.NotebookRevision) == 0
    assert count(app, notebook.NotebookPublication) == 0


def test_cli_screening_requires_an_explicit_policy_pin_before_writing(connected_cli, capsys, monkeypatch):
    app, owner, invoke, state, config, root = connected_cli
    note = create(owner)
    policy = {'mode': 'automatic', 'screening_required': True, 'policy_id': 'b' * 64,
              'processor': 'OpenAI', 'notice': 'Synthetic notice: external screening and automatic publication.'}
    original = cli.Client.request
    def request(self, path, *args, **kwargs):
        return policy if path == '/api/notebook/publication-policy' else original(self, path, *args, **kwargs)
    monkeypatch.setattr(cli.Client, 'request', request)
    assert invoke('publication-policy') == 0
    assert output(capsys) == policy
    args = ('request-publication', note['id'], '--revision', 1, '--sha256', note['content_sha256'],
            '--retry', root / 'consented-request.json')
    assert invoke(*args) == 1
    assert output(capsys)['error']['code'] == 'screening_consent_required'
    assert count(app, notebook.NotebookPublication) == 0
    assert not (root / 'consented-request.json').exists()
    assert not any(method == 'POST' for method, *_ in state['requests'])
    state['lose_once'] = True
    assert invoke(*args, '--screening-policy-id', policy['policy_id']) == 1
    assert output(capsys)['error']['code'] == 'network_error'
    # An uncertain retry preserves consent, identity and content instead of
    # silently adopting a new notice. Server enforces pins on new requests.
    policy['policy_id'] = 'c' * 64
    assert invoke(*args, '--screening-policy-id', 'b' * 64) == 0
    assert output(capsys)['receipt']['publication_status'] == 'submitted'
    writes = [item for item in state['requests'] if item[0] == 'POST']
    assert writes[-1] == writes[-2]
    assert json.loads(writes[-1][2])['screening_consent'] is True
    assert json.loads(writes[-1][2])['screening_policy_id'] == 'b' * 64
    assert count(app, notebook.NotebookPublication) == 1


def test_cli_rejects_invalid_screening_pins_before_any_request(connected_cli, capsys):
    app, owner, invoke, state, *_ = connected_cli
    note = create(owner)
    assert invoke('request-publication', note['id'], '--revision', 1, '--sha256', note['content_sha256'],
                  '--screening-policy-id', 'not-a-policy') == 1
    assert 'policy_id' in output(capsys)['error']['message']
    assert state['requests'] == []
    assert count(app, notebook.NotebookPublication) == 0


def test_cli_terminal_withdrawal_retries_without_hiding_published_content(connected_cli, capsys):
    from published_note_fixtures import publish_fixture
    app, owner, invoke, state, config, root = connected_cli
    saved = publish_fixture(owner, create(owner))
    args = ('withdraw', saved['id'], '--revision', 1, '--sha256', saved['content_sha256'], '--retry', root / 'withdraw.json')
    state['lose_once'] = True
    assert invoke(*args) == 1
    assert output(capsys)['error']['code'] == 'network_error'
    assert invoke(*args) == 0
    assert output(capsys)['receipt']['withdrawn'] is True
    assert state['requests'][0] == state['requests'][1]
    assert invoke('request-publication',saved['id'],'--revision',1,'--sha256',saved['content_sha256'],'--retry',root/'restore.json') == 1
    assert output(capsys)['error']['code'] == 'http_409'
    read = owner.client.get('/api/notebook/notes/' + saved['id']).json()['note']
    assert read['publication_status'] == 'approved' and read['author_withdrawal'] and not read['can_edit']
    assert count(app,notebook.NotebookRevision) == 1
