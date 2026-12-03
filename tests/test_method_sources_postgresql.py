"""Quota races on the existing fixed disposable PG17 CI service, never live DBs."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from crucible import method_sources
from test_notebook import Actor
from test_publication_screening_postgresql import pg_screened
from test_researcher_profiles_postgresql import postgres


@pytest.mark.parametrize("identical", [False, True])
def test_pg_competing_source_attachments_respect_distinct_snapshot_allowance(pg_screened, monkeypatch, identical):
    system = pg_screened
    monkeypatch.setattr(method_sources, "MAX_ACCOUNT_BYTES", 64)
    methods = [system.owner.post("/api/methods", {"name": "Synthetic source race", "pseudocode": "Inert test fixture."}).json()["method"] for _ in range(2)]
    barrier = Barrier(2, timeout=10)
    def attach(index):
        actor = Actor(system.app, system.owner.identifier)
        try:
            value = "x" * 64 if identical or index == 0 else "y" * 64
            body = {"format": "crucible-source-v1", "files": [{"path": "source.txt", "content": value}]}
            barrier.wait()
            return actor.post(f'/api/methods/{methods[index]["id"]}/source', body).status_code
        finally:
            actor.client.close()
    with ThreadPoolExecutor(max_workers=2) as executor:
        tasks = [executor.submit(attach, index) for index in range(2)]
        assert sorted(task.result(timeout=20) for task in tasks) == ([200, 200] if identical else [200, 413])
    usage = system.owner.client.get("/api/me/source-usage")
    assert usage.status_code == 200
    assert usage.json()["used_bytes"] == 64
    with system.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(method_sources.SourceArtifact)) == 1


def test_pg_repository_metadata_projects_without_loading_source_body(pg_screened):
    from test_source_snapshots import snapshot
    system = pg_screened
    method = system.owner.post("/api/methods", {"name": "Repository snapshot", "pseudocode": "Inert provenance fixture."}).json()["method"]
    route = f'/api/methods/{method["id"]}/source'
    response = system.owner.post(route, snapshot())
    assert response.status_code == 200
    descriptor = response.json()["source"]
    assert descriptor["repository"]["commit"] == snapshot()["repository"]["commit"]
    assert descriptor["repository"]["provenance"] == "participant-supplied"
    assert "files" not in descriptor["repository"]
    assert system.reader.client.get(route).status_code == 404
