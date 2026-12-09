"""Retained, bounded source evidence. Fixtures never fetch or execute attacks."""
import copy
import asyncio
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select

from crucible import method_sources as sources
from test_api import Actor
from test_calibrated_api import current_system

spec = importlib.util.spec_from_file_location("source_cli", Path(__file__).resolve().parents[1] / "scripts/crucible_cli.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
COMMIT, TREE = "a" * 40, "b" * 40
URL = "https://github.com/example/research"
CONTENT = "# Stored evidence, never executed.\nraise RuntimeError('inert')\n"


def snapshot():
    return {"format": "crucible-source-v2", "files": [{"path": "solve.py", "content": CONTENT}],
            "repository": {"url": URL, "commit": COMMIT,
                "files": [{"path": "solve.py", "git_blob_sha1": cli.git_blob_digest(CONTENT.encode())}]}}


class GitHubFixture:
    def __init__(self):
        self.calls = []
        self.content = CONTENT.encode()
        self.tree = {"sha": TREE, "truncated": False, "tree": [{"path": "solve.py", "mode": "100644",
            "type": "blob", "size": len(self.content), "sha": cli.git_blob_digest(self.content)}]}

    def read(self, path, limit, accept):
        self.calls.append((path, accept))
        if "/commits/" in path:
            assert path.endswith("/main") or path.endswith("/" + COMMIT)
            return COMMIT.encode()
        assert path.endswith("/git/blobs/" + cli.git_blob_digest(CONTENT.encode()))
        return self.content

    def document(self, path):
        self.calls.append((path, "json"))
        if "/git/commits/" in path:
            assert path.endswith(COMMIT)
            return {"sha": COMMIT, "tree": {"sha": TREE}}
        assert path.endswith("/git/trees/" + TREE)
        return copy.deepcopy(self.tree)


def test_public_import_pins_once_and_retains_selected_bytes_without_execution():
    reader = GitHubFixture()
    value = cli.github_source_bundle(URL, "main", ["solve.py"], reader)
    assert value == snapshot()
    assert len(reader.calls) == 4
    assert sum(path.endswith("/main") for path, _ in reader.calls) == 1
    assert all("raw.githubusercontent" not in path for path, _ in reader.calls)
    model = sources.SourceBundle.model_validate(value)
    canonical, digest = sources.canonical_bundle(model)
    assert canonical == value
    assert digest == hashlib.sha256(cli.encode(value)).hexdigest()


@pytest.mark.parametrize("url", ["http://github.com/a/b", "https://localhost/a/b", "https://github.com@evil.example/a/b",
    "https://github.com/a/b?token=secret", "https://github.com/a/b/tree/main", "https://github.com/a/..",
    "https://github.com/a/b#x", "https://user:secret@github.com/a/b", "https://github.com/a/b/%2e%2e"])
def test_repository_urls_cannot_redirect_credentials_or_choose_arbitrary_hosts(url):
    with pytest.raises(cli.ClientError):
        cli.github_source_bundle(url, "main", ["solve.py"], GitHubFixture())


@pytest.mark.parametrize("change", ["truncated", "symlink", "submodule", "blob", "size", "lfs", "missing", "duplicate"])
def test_public_import_rejects_incomplete_or_nonordinary_files(change):
    reader = GitHubFixture()
    if change == "truncated": reader.tree["truncated"] = True
    if change == "symlink": reader.tree["tree"][0]["mode"] = "120000"
    if change == "submodule": reader.tree["tree"][0].update(mode="160000", type="commit")
    if change == "blob": reader.content += b"tampered"
    if change == "size": reader.tree["tree"][0]["size"] = cli.MAX_SOURCE_FILE + 1
    if change == "lfs":
        reader.content = b"version https://git-lfs.github.com/spec/v1\noid sha256:x\n"
        reader.tree["tree"][0].update(size=len(reader.content), sha=cli.git_blob_digest(reader.content))
        reader.read = lambda path, *args: COMMIT.encode() if "/commits/" in path else reader.content
    if change == "missing": reader.tree["tree"] = []
    if change == "duplicate": reader.tree["tree"] *= 2
    with pytest.raises(cli.ClientError):
        cli.github_source_bundle(URL, "main", ["solve.py"], reader)


@pytest.mark.parametrize("change", ["commit", "file_hash", "missing_pin", "extra_pin", "content", "v1_origin"])
def test_server_and_cli_reject_inconsistent_provenance(change):
    value = snapshot()
    if change == "commit": value["repository"]["commit"] = "main"
    if change == "file_hash": value["repository"]["files"][0]["git_blob_sha1"] = "c" * 40
    if change == "missing_pin": value["repository"]["files"] = []
    if change == "extra_pin": value["repository"]["files"] *= 2
    if change == "content": value["files"][0]["content"] += "changed"
    if change == "v1_origin": value["format"] = "crucible-source-v1"
    with pytest.raises(ValidationError): sources.SourceBundle.model_validate(value)
    with pytest.raises(cli.ClientError): cli.validated_source(value)


def test_old_bundle_hashes_are_unchanged():
    value = {"format": "crucible-source-v1", "files": [{"path": "x", "content": "é\n"}]}
    canonical, digest = sources.canonical_bundle(sources.SourceBundle.model_validate(value))
    assert canonical == value == cli.validated_source(value)
    assert digest == hashlib.sha256(cli.encode(value)).hexdigest()


def test_selected_repository_bytes_remain_private_until_success_and_survive_without_upstream(current_system, monkeypatch, tmp_path):
    app, now, _ = current_system
    author, other = Actor(app), Actor(app)
    author.register("snapshot_owner"); other.register("snapshot_reader")
    method = author.method()
    route = f'/api/methods/{method["id"]}/source'
    value = snapshot()
    response = author.post(route, value)
    assert response.status_code == 200, response.text
    descriptor = response.json()["source"]
    assert descriptor["repository"] == {"url": URL, "commit": COMMIT, "retained": True, "provenance": "participant-supplied"}
    assert other.client.get(route).status_code == TestClient(app).get(route).status_code == 404
    assert author.post(route, value).json()["source"] == descriptor
    changed = snapshot(); changed["repository"]["commit"] = "d" * 40
    assert author.post(route, changed).status_code == 409
    challenge = author.post("/api/challenges", {"scheme_id": "teaching-dh-kem", "instance_size": 1}).json()["challenge"]
    answer = author.post(f'/api/challenges/{challenge["id"]}/submit', author.answer(challenge, method))
    assert answer.status_code == 200
    assert other.client.get(route).json() == value
    # Every download is from retained bytes, with no GitHub dependency.
    monkeypatch.setattr(cli.PublicGitHubReader, "read", lambda *a: pytest.fail("No upstream fetch on reproduction"))
    archive = other.client.get(route + "/download")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as files:
        assert files.namelist() == ["solve.py"]
        assert files.read("solve.py") == CONTENT.encode()
    now[0] = challenge["ends_at"]
    class LocalTransport:
        server = "http://testserver"
        def request(self, path):
            response = other.client.get(path)
            assert response.status_code == 200
            return response.json()
    destination = tmp_path / "repository-reproduction"
    result = cli.reproduce(LocalTransport(), SimpleNamespace(path=str(destination), submission_id=answer.json()["submission"]["id"]))
    assert result["code_executed"] is False
    assert (destination / "source/solve.py").read_bytes() == CONTENT.encode()
    assert json.loads((destination / "source.json").read_text()) == value


def test_per_account_quota_deduplicates_retries_and_reused_snapshots(current_system, monkeypatch):
    app, _, _ = current_system
    author = Actor(app); author.register("quota_owner")
    size = len(CONTENT.encode())
    monkeypatch.setattr(sources, "MAX_ACCOUNT_BYTES", size)
    first, second, third = author.method(), author.method(), author.method()
    route = lambda method: f'/api/methods/{method["id"]}/source'
    assert author.post(route(first), snapshot()).status_code == 200
    assert author.post(route(first), snapshot()).status_code == 200
    assert author.post(route(second), snapshot()).status_code == 200
    assert author.client.get("/api/me/source-usage").json()["used_bytes"] == size
    assert author.client.get("/api/me/source-usage").json()["remaining_bytes"] == 0
    assert TestClient(app).get("/api/me/source-usage").status_code == 401
    changed = snapshot(); changed["repository"]["commit"] = "c" * 40
    response = author.post(route(third), changed)
    assert response.status_code == 413
    assert author.client.get(route(third)).status_code == 404
    other = Actor(app); other.register("quota_second")
    assert other.client.get("/api/me/source-usage").json()["used_bytes"] == 0
    assert other.post(route(other.method()), changed).status_code == 200
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(sources.SourceArtifact)) == 2


def test_usage_requires_methods_read_scope(current_system):
    from test_machine_auth import connected
    from crucible import machine_auth
    app, _, _ = current_system
    browser, agent, _, _ = connected(app)
    assert agent.get("/api/me/source-usage").status_code == 200
    assert machine_auth.required_scope("GET", "/api/me/source-usage") == "methods:read"


def test_source_file_over_old_limit_is_roundtrippable(current_system):
    app, _, _ = current_system
    author = Actor(app); author.register("larger_source")
    value = {"format": "crucible-source-v1", "files": [{"path": "table.txt", "content": "x" * (2 * 1024 * 1024)}]}
    assert cli.validated_source(value) == value
    route = f'/api/methods/{author.method()["id"]}/source'
    assert author.post(route, value).status_code == 200
    assert author.client.get(route).json() == value


def test_source_preparation_is_atomic_and_does_not_read_credentials(tmp_path, monkeypatch, capsys):
    output = tmp_path / "source.json"
    monkeypatch.setattr(cli, "configuration", lambda *a: pytest.fail("No credentials needed for public import"))
    monkeypatch.setattr(cli, "github_source_bundle", lambda *a: snapshot())
    assert cli.main(["source-github", URL, "--file", "solve.py", "--output", str(output), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["uploaded"] is report["code_executed"] is False
    assert json.loads(output.read_text()) == snapshot()
    assert output.stat().st_mode & 0o077 == 0
    assert cli.main(["source-github", URL, "--file", "solve.py", "--output", str(output)]) == 1
    assert json.loads(output.read_text()) == snapshot()


@pytest.mark.parametrize('suffix', ['', '/'])
def test_upload_capacity_rejects_without_reading_body_and_releases_after_cancellation(suffix):
    from crucible.app import RequestBoundary
    from crucible.access_policy import AccessPolicy
    from starlette.routing import Route
    policy = AccessPolicy()
    policy.register([Route('/api/methods/{method_id}/source', lambda request: None, methods=['POST'])])
    boundary = RequestBoundary(None, None, None, None, policy=policy)
    scope = {"type": "http", "method": "POST", "path": "/api/methods/11111111-1111-4111-8111-111111111111/source" + suffix}
    messages = []
    async def receive(): pytest.fail("Busy upload must not buffer a request body")
    async def send(message): messages.append(message)
    assert boundary.source_upload_slots.acquire(False)
    assert boundary.source_upload_slots.acquire(False)
    asyncio.run(boundary(scope, receive, send))
    assert messages[0]["status"] == 503
    boundary.source_upload_slots.release()
    boundary.source_upload_slots.release()
    async def interrupted(*args): raise asyncio.CancelledError()
    boundary._request = interrupted
    with pytest.raises(asyncio.CancelledError): asyncio.run(boundary(scope, receive, send))
    assert boundary.source_upload_slots.acquire(False)
    assert boundary.source_upload_slots.acquire(False)


def test_public_transport_sends_no_credentials_and_bounds_raw_bodies():
    reader = cli.PublicGitHubReader()
    requests = []
    class Reply(io.BytesIO):
        url = "https://api.github.com/repos/example/research/git/blobs/" + "a" * 40
    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            assert 0 < timeout <= 20
            return Reply(b"content")
    reader.opener = Opener()
    route = "/repos/example/research/git/blobs/" + "a" * 40
    assert reader.read(route, 10) == b"content"
    assert "Authorization" not in requests[0].headers
    assert "Cookie" not in requests[0].headers
    with pytest.raises(cli.ClientError): reader.read(route, 2)
    reader.deadline = 0
    with pytest.raises(cli.ClientError): reader.read(route, 10)


def test_parallel_source_preparation_cannot_overwrite_a_new_user_file(tmp_path, monkeypatch):
    destination = tmp_path / "snapshot.json"
    def while_fetching(*args):
        destination.write_text("a file created while waiting for GitHub")
        return snapshot()
    monkeypatch.setattr(cli, "github_source_bundle", while_fetching)
    with pytest.raises(FileExistsError):
        cli.source_github(SimpleNamespace(output=str(destination), repository=URL, ref="main", file=["solve.py"]))
    assert destination.read_text() == "a file created while waiting for GitHub"
    assert not list(tmp_path.glob(".crucible-*"))
