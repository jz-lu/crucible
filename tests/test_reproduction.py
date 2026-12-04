"""Replay original public inputs without exposing secrets or minting new solves."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from crucible import beta_access, machine_auth, registry
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import Challenge, Method, Submission, User
from crucible.reproduction import canonical_sha256
from scripts.solve_teaching_frontier import recover
from test_api import Actor
from test_method_sources import bundle
from test_machine_auth import connected


@pytest.fixture
def replay_system(tmp_path, monkeypatch, allow_synthetic_challenges):
    # Portable integration coverage; no claim about native PQ conformance.
    monkeypatch.setattr(registry, "ADAPTERS", {key: adapter for key, adapter in registry.ADAPTERS.items()
                                             if key[0] in {"teaching-dh-kem", "rsa-kem"}})
    monkeypatch.setattr(registry, "CURRENT", {"teaching-dh-kem": "7", "rsa-kem": "4"})
    clock = [3_600_600.0]
    settings = Settings(f"sqlite:///{tmp_path / 'replay.db'}", b"r" * 32,
                        origins=("http://testserver",), rate_limits=False)
    app = create_app(settings, clock=lambda: clock[0], initialize=True)
    yield app, clock, settings
    app.state.db.engine.dispose()


def recorded(app, *, correct=True, source=True):
    actor = Actor(app)
    actor.register("replay_author")
    method = actor.method()
    if source:
        assert actor.post(f'/api/methods/{method["id"]}/source', bundle()).status_code == 200
    response = actor.post("/api/challenges", {"scheme_id": "teaching-dh-kem", "instance_size": 1})
    assert response.status_code == 200, response.text
    challenge = response.json()["challenge"]
    answer = actor.answer(challenge, method)
    candidate = answer["candidate"]
    if not correct:
        answer["candidate"] = ("01" if candidate.startswith("00") else "00") + candidate[2:]
    response = actor.post(f'/api/challenges/{challenge["id"]}/submit', answer)
    assert response.status_code == 200, response.text
    receipt = response.json()["submission"]
    return actor, challenge, receipt, candidate


def url(receipt):
    return f'/api/submissions/{receipt["id"]}/reproduction'


def test_closed_recovery_exports_exact_frozen_inputs_and_survives_registry_change(replay_system, monkeypatch):
    app, now, _ = replay_system
    actor, challenge, receipt, candidate = recorded(app)
    public = TestClient(app)
    assert public.get(url(receipt)).status_code == 409
    now[0] = challenge["ends_at"]
    response = public.get(url(receipt))
    assert response.status_code == 200, response.text
    evidence = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert evidence["challenge_package"]["challenge"]["public"] == challenge["public"]
    assert recover(evidence["challenge_package"]) == candidate
    assert evidence["challenge_sha256"] == canonical_sha256(evidence["challenge_package"])
    assert evidence["verification"] == {"original_key_verified": True,
                                        "solver_execution_verified": False, "compute_verified": False}
    assert evidence["source"]["sha256"]
    with app.state.db.transaction() as session:
        stored = session.get(Challenge, challenge["id"])
        result = session.get(Submission, receipt["id"])
        assert evidence["challenge_package"]["scheme_manifest"] == stored.manifest
        for secret in (candidate, stored.target_mac, result.payload_mac, result.idempotency_key, result.user_id):
            assert secret not in response.text
    def forbidden(*args, **kwargs):
        raise AssertionError("Historical replay must not consult the current runtime")
    monkeypatch.setattr(registry, "manifest_for", forbidden)
    monkeypatch.setattr(registry, "adapter_for", forbidden)
    now[0] += 7200
    assert public.get(url(receipt)).json() == evidence
    assert public.get(challenge["download_url"]).status_code == 401


def test_replay_checks_key_only_after_round_without_new_records_or_secret_echo(replay_system):
    app, now, _ = replay_system
    author, challenge, receipt, candidate = recorded(app)
    other = Actor(app)
    other.register("independent_researcher")
    path = url(receipt) + "/check"
    body = {"challenge_sha256": "0" * 64, "candidate": candidate}
    assert other.post(path, body).status_code == 409
    now[0] = challenge["ends_at"]
    evidence = other.client.get(url(receipt)).json()
    body["challenge_sha256"] = evidence["challenge_sha256"]
    with app.state.db.transaction() as session:
        before = [session.scalar(select(func.count()).select_from(model)) for model in (Challenge, Submission, Method)]
    for _ in range(2):
        response = other.post(path, body)
        assert response.status_code == 200, response.text
        assert response.json()["candidate_matches"] is True
        assert response.json()["solver_execution_verified"] is False
        assert response.json()["compute_verified"] is False
        assert response.json()["scoring_effect"] == "none"
        assert candidate not in response.text
    wrong = {**body, "candidate": ("00" if candidate[:2] != "00" else "01") + candidate[2:]}
    assert other.post(path, wrong).json()["candidate_matches"] is False
    assert other.post(path, {**body, "challenge_sha256": "0" * 64}).status_code == 409
    assert other.post(path, {**body, "candidate": "00"}).status_code == 422
    assert other.post(path, {**body, "candidate": "not hexadecimal"}).status_code == 422
    assert other.client.post(path, json=body).status_code == 403
    assert TestClient(app).post(path, json=body).status_code in (401, 403)
    with app.state.db.transaction() as session:
        after = [session.scalar(select(func.count()).select_from(model)) for model in (Challenge, Submission, Method)]
    assert before == after


def test_unsuccessful_attempts_never_become_public_replay(replay_system):
    app, now, _ = replay_system
    author, challenge, receipt, candidate = recorded(app, correct=False)
    now[0] = challenge["ends_at"]
    for client in (author.client, TestClient(app)):
        assert client.get(url(receipt)).status_code == 404
    assert author.post(url(receipt) + "/check", {"candidate": candidate, "challenge_sha256": "0" * 64}).status_code == 404
    assert author.client.get(challenge["download_url"]).status_code == 200


@pytest.mark.parametrize("field", ["round_id", "received_before", "received_after", "correctness", "method_owner", "profile_id"])
def test_corrupted_receipt_cannot_publish_any_evidence(replay_system, field):
    app, now, _ = replay_system
    author, challenge, receipt, _ = recorded(app)
    other = Actor(app)
    other_user = other.register("other_author")
    now[0] = challenge["ends_at"]
    with app.state.db.transaction(write=True) as session:
        result = session.get(Submission, receipt["id"])
        stored = session.get(Challenge, challenge["id"])
        method_id = result.method_id
        if field == "round_id": result.round_id += 1
        if field == "received_before": result.received_at = stored.issued_at - 1
        if field == "received_after": result.received_at = stored.ends_at
        if field == "correctness": stored.correctness_passed = False
        if field == "method_owner": session.get(Method, result.method_id).user_id = other_user["id"]
        if field == "profile_id": result.profile_id = "different-profile"
    public = TestClient(app)
    assert public.get(url(receipt)).status_code == 404
    assert public.get(f'/api/submissions/{receipt["id"]}').status_code == 404
    assert public.get(f'/api/methods/{method_id}/source').status_code == 404


def test_reproduction_without_attached_source_preserves_method(replay_system):
    app, now, _ = replay_system
    _, challenge, receipt, _ = recorded(app, source=False)
    now[0] = challenge["ends_at"]
    evidence = TestClient(app).get(url(receipt)).json()
    assert evidence["source"] is None
    assert evidence["submission"]["method"]["pseudocode"]


def test_beta_replay_remains_private_and_revocation_takes_effect(replay_system):
    app, now, settings = replay_system
    author, challenge, receipt, candidate = recorded(app)
    now[0] = challenge["ends_at"]
    with app.state.db.transaction(write=True) as session:
        author_id = session.scalar(select(User.id).where(User.handle == "replay_author"))
        beta_access.set_membership(session, author_id, "active", now[0])
    private = create_app(replace(settings, access_mode="beta"), clock=lambda: now[0])
    client = TestClient(private)
    assert client.get(url(receipt)).status_code == 401
    client.cookies.update(author.client.cookies)
    assert client.get(url(receipt)).status_code == 200
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session, author_id, "revoked", now[0])
    # Revocation also invalidates the login session.
    assert client.get(url(receipt)).status_code == 401
    private.state.db.engine.dispose()


def test_agent_access_and_explicit_scope_contract(replay_system):
    app, now, _ = replay_system
    _, challenge, receipt, candidate = recorded(app)
    now[0] = challenge["ends_at"]
    _, agent, _, _ = connected(app, "replay_agent")
    evidence = agent.get(url(receipt))
    assert evidence.status_code == 200, evidence.text
    check = agent.post(url(receipt) + "/check", json={"candidate": candidate,
        "challenge_sha256": evidence.json()["challenge_sha256"]})
    assert check.status_code == 200 and check.json()["candidate_matches"] is True
    assert machine_auth.required_scope("GET", url(receipt)) == "submissions:read"
    assert machine_auth.required_scope("POST", url(receipt) + "/check") == "submissions:write"
    assert machine_auth.required_scope("DELETE", url(receipt)) is None
