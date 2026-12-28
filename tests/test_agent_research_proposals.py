"""Agents may submit published proposal pins, separately from review and notebook access."""
import json
from io import BytesIO
from urllib.error import HTTPError
from uuid import uuid4

import pytest

from crucible import machine_auth, notebook, research_reviews as rr
from scripts import crucible_cli as cli
from published_note_fixtures import publish_fixture
from test_notebook import system, create, content, count, revise
from test_notebook_agents import agent
from test_notebook_cli import connected_cli, output
from test_research_reviews import request_body, decision

SUBMIT = '/api/notebook/research-requests'
GRANT = ('research:submit',)


def test_consent_submission_receipts_and_review_boundaries(system):
    app, owner, reviewer, *_ = system
    public = publish_fixture(owner, create(owner))
    assert 'research:submit' not in machine_auth.DEFAULT_SCOPES + machine_auth.NOTEBOOK_SCOPES
    previous = agent(app, owner, tuple(s for s in machine_auth.SCOPES if s != 'research:submit'))
    previous.cookies.update(owner.client.cookies)
    denied = previous.post(SUBMIT, json=request_body(public, purpose='map_nomination'))
    assert denied.status_code == 403 and 'research:submit' in denied.json()['detail']

    client = agent(app, owner, GRANT)
    assert cli.SCOPES == machine_auth.SCOPES
    assert set(cli.RESEARCH_PURPOSES) == set(rr.PROPOSAL_PURPOSES)
    for purpose in rr.PROPOSAL_PURPOSES:
        body = request_body(public, purpose=purpose)
        first = client.post(SUBMIT, json=body)
        assert first.status_code == 200, first.text
        receipt = first.json()['request']
        path = SUBMIT + '/' + receipt['id']
        full = owner.client.get(path).json()['request']
        assert first.json() == {'request': {'id': full['id'], 'purpose': purpose, 'sources': body['sources'],
                                            'packet_sha256': full['packet_sha256']}}
        assert client.post(SUBMIT, json=body).json() == first.json()
        assert client.post(SUBMIT, json={**body, 'title': 'Changed title'}).status_code == 409
        assert client.get(path).status_code == client.get(path + '/feedback').status_code == 403
    assert count(app, rr.ResearchRequest) == 6
    assert count(app, rr.ResearchAssessment) == 0
    assert client.get('/api/notebook/notes').status_code == 403
    assert client.post('/api/protocol/proposals', json={}).status_code == 403
    assert client.post(path + '/retraction', json={}).status_code == 403

    reviewing = agent(app, reviewer, machine_auth.SCOPES)
    reviewing.cookies.update(reviewer.client.cookies)
    assert reviewing.get(SUBMIT + '?review=true').status_code == reviewing.get(path).status_code == 403
    assert reviewing.post(path + '/assessments', json=decision(full)).status_code == 403
    assert reviewing.get(path + '/feedback').status_code == 404
    assert reviewer.post(path + '/assessments', decision(full)).status_code == 200
    assert client.post(SUBMIT, json=body).json() == first.json()
    assert previous.get(path + '/feedback').json()['assessment']['outcome'] == 'recommend'


def test_only_published_proposal_sources_are_eligible(system):
    app, owner, _, other, _ = system
    own_draft, other_draft = create(owner), create(other)
    client = agent(app, owner, machine_auth.SCOPES)
    assert client.post(SUBMIT, json=request_body(own_draft)).status_code == 403
    assert client.post(SUBMIT, json=request_body(own_draft, purpose='technical_review')).status_code == 422
    public = publish_fixture(owner, create(owner))
    body = request_body(public, purpose='map_nomination')
    for note, code in ((own_draft, 404), (other_draft, 404), (public, 422)):
        mixed = {**body, 'sources': body['sources'] + request_body(note)['sources']}
        assert client.post(SUBMIT, json=mixed).status_code == code
    body['sources'][0]['content_sha256'] = '0' * 64
    assert client.post(SUBMIT, json=body).status_code == 409
    assert count(app, rr.ResearchRequest) == 0
    assert owner.post(SUBMIT, request_body(own_draft)).status_code == 200
    shared = publish_fixture(other, other_draft)
    third_party = agent(app, owner, GRANT)
    assert third_party.post(SUBMIT, json=request_body(shared, purpose='highlight_nomination')).status_code == 200


def test_only_the_published_revision_can_accompany_a_curated_source(system):
    app, owner, *_ = system
    published = publish_fixture(owner, create(owner))
    draft = revise(owner, published, content(body='A later unpublished edit.'))
    guide = next(note for note in notebook.curated_collection() if note['id'] == 'curated:proposal-advice')
    pin = request_body({'id': guide['id'], **guide['revisions'][-1]})['sources'][0]
    client = agent(app, owner, GRANT)
    body = request_body(draft, purpose='procedure')
    body['sources'].append(pin)
    assert client.post(SUBMIT, json=body).status_code == 404
    assert count(app, rr.ResearchRequest) == 0
    body['sources'][0] = request_body(published)['sources'][0]
    result = client.post(SUBMIT, json=body)
    assert result.status_code == 200 and result.json()['request']['sources'] == body['sources']


def test_shared_browser_and_agent_decision_slot(system):
    app, owner, *_ = system
    note = create(owner, content(extensions={'note_type': 'proposal', 'proposal_kind': 'general_proposal'}))
    body = request_body(publish_fixture(owner, note), purpose='general_proposal')
    initial = owner.post(SUBMIT, body).json()['request']
    client = agent(app, owner, GRANT)
    retry = {**body, 'idempotency_key': str(uuid4())}
    assert client.post(SUBMIT, json=retry).json()['request']['id'] == initial['id']
    assert client.post(SUBMIT, json={**retry, 'question': 'Changed question'}).status_code == 409
    assert client.post(SUBMIT, json={**retry, 'purpose': 'map_nomination'}).status_code == 409
    assert count(app, rr.ResearchRequest) == 1


def submit(config, path, *options):
    return cli.main(['--config', str(config), '--json', 'proposal', 'submit-research', '--file',
                     str(path), *map(str, options)])


@pytest.mark.parametrize('connected_cli', [GRANT], indirect=True)
def test_lost_reply_reuses_original_key_and_freezes_receipt(connected_cli, capsys):
    app, owner, _, state, config, root = connected_cli
    path = root / 'map.json'
    body = request_body(publish_fixture(owner, create(owner)), purpose='map_nomination')
    cli.save_json(path, body)
    state['lose_once'] = True
    assert submit(config, path) == 1
    assert output(capsys)['error']['code'] == 'network_error'
    assert submit(config, path) == 0
    result = output(capsys)
    assert state['requests'][0] == state['requests'][1] == ('POST', SUBMIT, cli.encode(body))
    retry = root / 'map.json.submit-research-retry.json'
    assert retry.stat().st_mode & 0o777 == 0o600
    assert cli.load_json(retry)['receipt']['request'] == result['request']
    for changes in ({'idempotency_key': str(uuid4())}, {'title': 'Changed title'}):
        cli.save_json(path, {**body, **changes})
        assert submit(config, path) == 1
        assert output(capsys)['error']['code'] == 'notebook_retry_changed'
    assert len(state['requests']) == 2 and count(app, rr.ResearchRequest) == 1


@pytest.mark.parametrize('connected_cli', [GRANT], indirect=True)
def test_cli_rejects_invalid_proposals_before_sending_and_checks_receipt(connected_cli, capsys, monkeypatch):
    app, owner, _, state, config, root = connected_cli
    path, retry = root / 'proposal.json', root / 'receipt.json'
    body = request_body(publish_fixture(owner, create(owner)), purpose='general_proposal')
    body.pop('idempotency_key')
    pin, = body['sources']
    for change in ({'purpose': 'source_check'}, {'sources': []}, {'sources': [pin, pin]},
                   {'sources': [{**pin, 'revision': True}]}, {'sources': [{**pin, 'note_id': 'curated:'}]},
                   {'question': ' '}, {'idempotency_key': 'invalid'}, {'extra': 'unknown'}):
        cli.save_json(path, {**body, **change})
        assert submit(config, path, '--retry', retry) == 1
        assert output(capsys)['error']['code'] == 'client_error'
    assert not state['requests'] and not retry.exists()

    cli.save_json(path, body)
    assert submit(config, path, '--retry', retry) == 0
    sent = json.loads(state['requests'][0][2])
    assert sent == {**body, 'idempotency_key': cli.load_json(retry)['idempotency_key']}
    result = output(capsys)['request']
    frozen = retry.read_bytes()
    for change in ({'sources': []}, {'purpose': 'procedure'}, {'id': str(uuid4())}):
        monkeypatch.setattr(cli.Client, 'request', lambda *_: {'request': {**result, **change}})
        assert submit(config, path, '--retry', retry) == 1
        assert 'receipt' in output(capsys)['error']['message']
        assert retry.read_bytes() == frozen
    assert count(app, rr.ResearchRequest) == 1


def test_cli_retries_original_request_after_consent(connected_cli, capsys):
    app, owner, _, state, config, root = connected_cli
    path = root / 'general.json'
    body = request_body(publish_fixture(owner, create(owner)), purpose='general_proposal')
    cli.save_json(path, body)
    assert submit(config, path) == 1
    assert output(capsys)['error']['code'] == 'http_403'
    assert count(app, rr.ResearchRequest) == 0

    # Same account and retry file, with a fresh browser-approved connection.
    approved = agent(app, owner, GRANT)
    credentials = cli.configuration(config)
    credentials['servers'][credentials['default_server']]['access_token'] = (
        approved.headers['Authorization'].removeprefix('Bearer '))
    cli.save_json(config, credentials)
    assert submit(config, path) == 0
    assert output(capsys)['request']['sources'] == body['sources']
    assert state['requests'] == [('POST', SUBMIT, cli.encode(body))] * 2
    assert count(app, rr.ResearchRequest) == 1


def test_403_guidance_distinguishes_browser_only_servers_from_missing_consent(connected_cli, capsys, monkeypatch):
    app, owner, _, state, config, root = connected_cli
    path = root / 'general.json'
    body = request_body(publish_fixture(owner, create(owner)), purpose='general_proposal')
    body.pop('idempotency_key')
    cli.save_json(path, body)
    assert submit(config, path) == 1
    error = output(capsys)['error']
    assert error['code'] == 'http_403' and 'research:submit' in error['message']
    assert 'login --research-proposals' in error['message'] and '--notebook' not in error['message']

    response = {}

    def blocked(self, request, timeout):
        raise HTTPError(request.full_url, 403, 'Forbidden', {}, BytesIO(cli.encode(response)))

    monkeypatch.setattr(type(cli.Client('http://localhost:8000', config).opener), 'open', blocked)
    for detail in ('Agent credentials cannot access this action. Use your browser account.',
                   'Research review actions currently require your browser account.'):
        response['detail'] = detail
        assert submit(config, path) == 1
        message = output(capsys)['error']['message']
        assert 'browser account' in message and 'login' not in message
    for detail in ('Beta access was revoked. Contact the operator.', 'Never echo unknown response text'):
        response['detail'] = detail
        assert submit(config, path) == 1
        message = output(capsys)['error']['message']
        assert detail not in message and 'login' not in message
    assert count(app, rr.ResearchRequest) == 0
