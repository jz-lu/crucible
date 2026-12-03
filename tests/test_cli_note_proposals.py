"""The agent submits the same authored note and exact revision as the browser."""
from uuid import uuid4

import pytest

from crucible import machine_auth, notebook, protocol_proposals
from scripts import crucible_cli as cli
from test_notebook import system, create, revise, publication_body, count, Actor
from test_notebook_agents import agent
from test_notebook_cli import connected_cli, output
from test_proposal_notes import scheme_content, counts
from test_publication_screening_integration import screened, configure, run, SyntheticProvider
from published_note_fixtures import publish_fixture


PROPOSAL_SCOPES = (*machine_auth.NOTEBOOK_SCOPES, "proposals:read", "proposals:write")


def submit_note(config, note, *options):
    return cli.main(["--config", str(config), "--json", "proposal", "submit-note", note["id"],
                     "--revision", str(note["revision"]), "--sha256", note["content_sha256"],
                     *map(str, options)])


@pytest.mark.parametrize("connected_cli", [PROPOSAL_SCOPES], indirect=True)
def test_saved_note_is_submitted_without_rewriting_or_copying(connected_cli, capsys):
    app, owner, _, state, config, _ = connected_cli
    authored = {**scheme_content(), "title": "Our carefully explained construction",
                "body": "## Correctness\nThe full argument, including its remaining premise.",
                "references": [{"url": "https://example.com/specification", "title": "Exact source"}]}
    note = publish_fixture(owner, create(owner, authored))
    assert submit_note(config, note) == 0
    result = output(capsys)
    assert result["proposal"]["status"] == "submitted"
    assert result["proposal"]["source_note"] == {
        "id": note["id"], "revision": 1, "content_sha256": note["content_sha256"], "deleted": False}
    assert counts(app) == [1, 1, 1, 1, 1, 1]
    readback = owner.client.get('/api/notebook/notes/' + note['id']).json()['note']
    assert readback['revisions'][0]['content'] == note['revisions'][0]['content']
    assert count(app, protocol_proposals.ProtocolProposalReview) == 0
    assert not any("/api/protocol/proposals" == path for _, path, _ in state["requests"])


@pytest.mark.parametrize("connected_cli", [PROPOSAL_SCOPES], indirect=True)
def test_uncertain_reply_reuses_exact_request_and_does_not_resubmit_later_revision(connected_cli, capsys):
    app, owner, _, state, config, root = connected_cli
    note = publish_fixture(owner, create(owner, scheme_content()))
    retry = root / 'scheme-retry.json'
    state['lose_once'] = True
    assert submit_note(config, note, '--retry', retry) == 1
    assert output(capsys)['error']['code'] == 'network_error'
    assert counts(app) == [1, 1, 1, 1, 1, 1]
    later = revise(owner, note, {**scheme_content(), 'body': 'Later private work.'})
    assert submit_note(config, note, '--retry', retry) == 0
    result = output(capsys)
    assert result['proposal']['source_note']['revision'] == 1
    assert counts(app) == [1, 2, 1, 1, 1, 1]
    writes = [entry for entry in state['requests'] if entry[0] == 'POST']
    assert writes[0] == writes[1]
    assert retry.stat().st_mode & 0o777 == 0o600
    assert submit_note(config, later, '--retry', retry) == 1
    assert output(capsys)['error']['code'] == 'notebook_retry_changed'
    assert submit_note(config, later) == 1
    assert output(capsys)['error']['code'] == 'http_409'
    publish_fixture(owner, later)
    assert submit_note(config, later) == 0
    revised = output(capsys)['proposal']
    assert revised['id'] == result['proposal']['id'] and revised['revision'] == 2
    assert revised['source_note']['revision'] == 2
    assert counts(app) == [1, 2, 1, 2, 2, 2]


@pytest.mark.parametrize("scopes", [("proposals:write",), ("notebook:publish",),
                                  machine_auth.NOTEBOOK_SCOPES, machine_auth.DEFAULT_SCOPES])
def test_note_proposal_requires_both_explicit_write_permissions(system, scopes):
    app, owner, *_ = system
    note = create(owner, scheme_content())
    client = agent(app, owner, scopes)
    response = client.post('/api/notebook/notes/' + note['id'] + '/proposal-submissions',
                           json=publication_body(note))
    assert response.status_code == 403
    assert counts(app) == [1, 1, 0, 0, 0, 0]


def test_note_submission_cannot_borrow_another_users_browser_or_review_authority(system):
    app, owner, reviewer, _, _ = system
    note = create(owner, scheme_content())
    client = agent(app, reviewer, PROPOSAL_SCOPES)
    client.cookies.update(owner.client.cookies)
    response = client.post('/api/notebook/notes/' + note['id'] + '/proposal-submissions',
                           json=publication_body(note))
    assert response.status_code == 404
    own = publish_fixture(reviewer, create(reviewer, scheme_content()))
    response = client.post('/api/notebook/notes/' + own['id'] + '/proposal-submissions',
                           json=publication_body(own))
    assert response.status_code == 200
    proposal = response.json()['proposal']
    assert client.post('/api/protocol/proposals/' + proposal['id'] + '/reviews', json={}).status_code == 403
    assert count(app, protocol_proposals.ProtocolProposalReview) == 0


@pytest.mark.parametrize("connected_cli", [PROPOSAL_SCOPES], indirect=True)
def test_wrong_or_stale_note_pin_has_no_publication_effect(connected_cli, capsys):
    app, owner, _, _, config, _ = connected_cli
    note = create(owner, scheme_content())
    later = revise(owner, note)
    for target in (note, {**later, 'content_sha256': 'f' * 64}, {**later, 'id': str(uuid4())}):
        assert submit_note(config, target) == 1
        assert output(capsys)['error']['code'] in {'http_404', 'http_409'}
    assert counts(app) == [1, 2, 0, 0, 0, 0]


@pytest.mark.parametrize("connected_cli", [PROPOSAL_SCOPES], indirect=True)
def test_cli_requires_publication_and_rejects_a_different_source_note_receipt(connected_cli, capsys, monkeypatch):
    app, owner, _, state, config, _ = connected_cli
    note = create(owner, scheme_content())
    assert submit_note(config, note) == 1
    assert output(capsys)['error']['code'] == 'http_409'
    assert counts(app) == [1, 1, 0, 0, 0, 0]
    publish_fixture(owner, note)
    original = cli.Client.request
    wrong = [True]
    def request(self, path, *args, **kwargs):
        assert path != '/api/notebook/publication-policy', 'Review must not request screening again.'
        result = original(self, path, *args, **kwargs)
        if wrong[0] and path.endswith('/proposal-submissions'):
            result['proposal']['source_note']['content_sha256'] = 'f' * 64
        return result
    monkeypatch.setattr(cli.Client, 'request', request)
    assert submit_note(config, note) == 1
    assert 'source note' in output(capsys)['error']['message']
    assert counts(app) == [1, 1, 1, 1, 1, 1]
    wrong[0] = False
    assert submit_note(config, note) == 0
    assert output(capsys)['proposal']['source_note']['content_sha256'] == note['content_sha256']


def test_bearer_submits_only_after_consented_publication_without_screening_again(screened):
    from crucible.publication_screening_models import ScreeningJob
    app, owner = screened.app, screened.owner
    note = create(owner, scheme_content())
    client = agent(app, owner, PROPOSAL_SCOPES)
    base = '/api/notebook/notes/' + note['id']
    policy = client.get('/api/notebook/publication-policy').json()
    body = publication_body(note)
    for extra in ({}, {'screening_consent': True, 'screening_policy_id': '0' * 64}):
        assert client.post(base + '/publication-requests', json={**body, **extra}).status_code == 422
        assert counts(app) == [1, 1, 0, 0, 0, 0]
    consent = {**body, 'screening_consent': True, 'screening_policy_id': policy['policy_id']}
    assert client.post(base + '/publication-requests', json=consent).status_code == 200
    assert client.post(base + '/proposal-submissions', json=body).status_code == 409
    assert counts(app) == [1, 1, 0, 0, 0, 1]
    configure(screened); run(screened, SyntheticProvider())
    assert screened.reader.client.get(base).status_code == 200
    for _ in range(2):
        response = client.post(base + '/proposal-submissions', json=body)
        assert response.status_code == 200, response.text
        assert response.json()['proposal']['status'] == 'submitted'
    assert counts(app) == [1, 1, 1, 1, 1, 1]
    assert count(app, ScreeningJob) == 1
    assert owner.post(base + '/publication-retractions', publication_body(note)).status_code == 200
    assert client.post(base + '/proposal-submissions', json=body).status_code == 200
    assert screened.reviewer.client.get('/api/protocol/review-queue').json()['proposals'] == []
    assert count(app, ScreeningJob) == 1


@pytest.mark.parametrize("connected_cli", [PROPOSAL_SCOPES], indirect=True)
def test_cli_list_keeps_implementation_progress_and_later_retraction(connected_cli, capsys):
    from test_proposal_implementation import approved_scheme, read, post
    from test_proposal_retractions import scheme_body
    app, owner, _, _, config, _ = connected_cli
    reviewer = Actor(app, app.state.settings.reviewer_ids[0])
    identifier, _, _ = approved_scheme(app, owner, reviewer)
    def listed():
        assert cli.main(['--config', str(config), '--json', 'proposal', 'list']) == 0
        return output(capsys)['proposals'][0]
    proposal = listed()
    assert proposal['id'] == identifier and proposal['status'] == 'approved'
    assert proposal['implementation']['status'] == 'awaiting_implementation'
    state = read(reviewer, 'scheme', identifier)
    post(reviewer, state)
    assert listed()['implementation']['status'] == 'in_progress'
    assert owner.post('/api/protocol/proposals/' + identifier + '/retraction', scheme_body(proposal)).status_code == 200
    retracted = listed()
    assert retracted['retracted'] is True and retracted['status'] == 'approved'
    assert 'implementation' not in retracted
