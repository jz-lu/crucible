"""Agents can inspect the same published resource evidence as beta members."""
import hashlib

from fastapi.testclient import TestClient
import pytest

from crucible import machine_auth, reference_resources, beta_access
from test_agent_pipeline import credential
from test_beta_boundary import private_app


PATH = "/api/protocol/resources?scheme_id=rsa-kem&version=5"


def test_challenge_reader_can_follow_exact_resource_evidence(private_app):
    headers = credential(private_app, ["challenges:read"])
    with TestClient(private_app) as agent:
        response = agent.get(PATH, headers=headers)
        assert response.status_code == 200
        document = response.json()
        expected = reference_resources.document("rsa-kem", "5")
        assert document == expected
        publication = document["publication"]
        archive = agent.get(publication["evidence_url"], headers=headers)
        assert archive.status_code == 200
        assert hashlib.sha256(archive.content).hexdigest() == publication["id"]
        assert archive.headers["x-content-sha256"] == publication["id"]
        assert not agent.cookies
        pinned = agent.get(PATH + "&publication_id=" + publication["id"], headers=headers)
        assert pinned.status_code == 200
        assert pinned.json()["publication"]["id"] == publication["id"]


@pytest.mark.parametrize("scope", ["proposals:read", "methods:read", "notes:read", "challenges:write"])
def test_resource_read_needs_the_specific_scope_even_with_member_cookie(private_app, scope):
    member = private_app.test_login("participant")
    headers = credential(private_app, [scope])
    link = reference_resources.document("rsa-kem", "5")["publication"]["evidence_url"]
    for path in (PATH, link):
        assert member.client.get(path, headers=headers).status_code == 403


def test_resource_read_needs_membership_and_does_not_authorize_mutations(private_app):
    headers = credential(private_app, ["challenges:read"])
    link = reference_resources.document("rsa-kem", "5")["publication"]["evidence_url"]
    with TestClient(private_app) as agent:
        for path in (PATH, link):
            assert agent.get(path).status_code == 401
            for method in ("POST", "PUT", "DELETE", "HEAD"):
                assert agent.request(method, path, headers=headers).status_code == 403
        with private_app.state.db.transaction(write=True) as session:
            beta_access.set_membership(session, private_app.test_member, "revoked", private_app.test_now[0])
        assert agent.get(PATH, headers=headers).status_code in (401, 403)
        assert agent.get(link, headers=headers).status_code in (401, 403)


def test_resource_read_scope_matches_only_the_two_exact_get_routes():
    assert machine_auth.required_scope("GET", "/api/protocol/resources") == "challenges:read"
    good = "/api/resource-publications/" + "a" * 64 + "/download"
    assert machine_auth.required_scope("GET", good) == "challenges:read"
    for path in (good + "/extra", good.replace("a" * 64, "A" * 64),
                 "/api/resource-publications", "/api/protocol/resources/extra"):
        assert machine_auth.required_scope("GET", path) is None
