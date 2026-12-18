"""The normal review routes also accept the submitting access administrator."""
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select

from crucible import machine_auth, notebook, protocol_admission
from crucible.app import create_app
from crucible.bounty_models import BountyAward, BountyDecision
from test_bounties import system, available, body, boost, create, post, published, request, submit
from test_bounty_private_solutions import approval, note_path, pin, private_submission
from test_notebook import Actor, content, create as note, publication_body, request_publication, revise
from test_notebook_agents import agent
import test_proposal_implementation as progress
import test_protocol_proposals as schemes
import test_research_reviews as research
import test_statement_workflow as statements


@pytest.fixture
def admins(system):
    # Reopen the same durable database with two explicit access admins who
    # have no separate reviewer grant. Keep a reviewer and a member for contrast.
    original, poster, _, solver, *_ = system
    settings = replace(original.state.settings, access_admin_ids=(poster.identifier, solver.identifier))
    app = create_app(settings, clock=original.state.clock)
    try:
        yield (app, *(Actor(app, person.identifier) for person in system[1:-1]), system[-1])
    finally:
        app.state.db.engine.dispose()


def test_admin_publication_is_durable_and_stays_bound_to_one_revision(admins, system):
    app, author, reviewer, _, reader, *_ = admins
    first = note(author)
    pending = request_publication(author, first)
    assert pending['can_review'] and pending['admin_self_review']
    path = '/api/notebook/notes/' + first['id'] + '/publication-reviews'
    payload = publication_body(first, decision='approved', reason='Reviewed this exact revision.')
    assert agent(app, author).post(path, json=payload).status_code == 403
    assert author.post(path, {**payload, 'content_sha256': '0'*64}).status_code == 409
    later = revise(author, first, content(body='Second private revision.'))
    assert reader.client.get(note_path(first)).status_code == 404
    for _ in range(2):
        assert author.post(path, payload).status_code == 200
    assert reviewer.post(path, dict(payload, idempotency_key=str(uuid4()))).status_code == 409
    # A later role change does not publish newer text or hide a real decision.
    for viewer in (reader, system[4]):
        page = viewer.client.get(note_path(first))
        assert page.status_code == 200 and 'Second private revision' not in page.text
        assert viewer.client.get(note_path(later)).status_code == 404
    with app.state.db.transaction() as session:
        pub = session.scalars(select(notebook.NotebookPublication)).one()
        assert pub.author_id == pub.reviewer_id == author.identifier
        assert pub.decision_source == 'admin_self' and not pub.test_only_self_review
    # A bare legacy self-decision without the server's receipt is not public.
    with app.state.db.transaction(write=True) as session:
        session.scalars(select(notebook.NotebookPublication)).one().decision_source = 'human'
    assert reader.client.get(note_path(first)).status_code == 404


def admission(value):
    return body(value, terms_sha256=value['bounty']['terms_sha256'], decision='approved',
                reason='The exact brief and its sources satisfy the checklist.',
                checks=dict(scope=True, ownership=True, verification=True, duplicates=True))


def test_admin_can_admit_with_normal_cost_and_checks(admins):
    app, author, reviewer, _, reader, *_ = admins
    source = published(author, author)
    pending = request(author, create(author, source_notes=[source]))
    assert pending['bounty']['capabilities']['review_admission']
    assert pending['bounty']['capabilities']['admin_self_review']
    assert available(author) == 9
    route = '/api/bounties/' + pending['bounty']['id']
    path = route + '/admission-decisions'
    assert reader.client.get(route).status_code == 404
    payload = admission(pending)
    bearer = agent(app, author, machine_auth.BOUNTY_SCOPES)
    assert bearer.post(path, json=payload).status_code == 403
    post(author, path, dict(payload, checks=dict(payload['checks'], verification=False)), 422)
    post(author, path, dict(payload, checks=dict(payload['checks'], admin_self_review=True)), 422)
    post(author, path, dict(payload, terms_sha256='0'*64), 409)
    post(author, path, dict(payload, decision='declined', flag_author=True), 403)
    assert available(author) == 9
    accepted = post(author, path, payload)
    assert post(author, path, payload)['receipt'] == accepted['receipt']
    post(reviewer, path, admission(pending), 409)
    assert available(author) == 9
    task = reader.client.get(route).json()['bounty']
    assert task['status'] == 'open' and task['reward_points'] == 100
    assert task['terms'] == pending['bounty']['terms']
    with app.state.db.transaction() as session:
        decision = session.scalars(select(BountyDecision)).one()
        assert decision.actor_id == author.identifier and decision.checks['admin_self_review']


@pytest.mark.parametrize('private', [True, False])
def test_self_accepted_solution_requires_consent_and_cannot_earn_points(admins, system, private):
    app, poster, reviewer, solver, reader, *_ = admins
    pending = request(poster, create(poster))
    active = post(poster, '/api/bounties/'+pending['bounty']['id']+'/admission-decisions', admission(pending))
    active = boost(reader, active)
    assert active['bounty']['reward_points'] == 200 and available(reader) == 9
    if private:
        first = note(solver)
        _, value = private_submission(admins, first, active)
        later = revise(solver, first, content(body='Do not publish this version.'))
        assert reader.client.get(note_path(first)).status_code == 404
    else:
        value = submit(solver, active, published(solver, solver))
    path, payload = approval(value)
    sub = value['bounty']['submissions'][0]
    assert sub['capabilities']['qualify'] and sub['capabilities']['admin_self_review']
    assert sub['will_publish_on_acceptance'] == private
    assert agent(app, solver, machine_auth.BOUNTY_SCOPES).post(path, json=payload).status_code == 403
    if private:
        post(solver, path, dict(payload, publish_private_solution=False), 422)
    post(solver, path, dict(payload, decision='declined', flag_author=True, publish_private_solution=False), 403)
    out = post(solver, path, payload)
    assert post(solver, path, payload)['receipt'] == out['receipt']
    post(reviewer, path, dict(payload, idempotency_key=str(uuid4())), 409)
    assert out['bounty']['status'] == 'completed'
    assert out['bounty']['award']['points'] == 0
    assert available(reader) == 10 and available(poster) == 9
    assert out['bounty']['award']['user_id'] == solver.identifier
    if private:
        assert out['receipt']['published_solution'] == pin(first)
        assert reader.client.get(note_path(first)).status_code == 200
        assert reader.client.get(note_path(later)).status_code == 404
    with system[0].state.db.transaction() as session:
        award = session.scalars(select(BountyAward)).one()
        assert award.points == 0 and award.user_id == solver.identifier
        assert session.get(BountyDecision, award.pipeline_decision_id).checks['admin_self_review']


def test_admin_cannot_skip_an_earlier_claim_and_other_solves_still_earn_points(admins):
    _, poster, reviewer, solver, peer, *_ = admins
    value = request(poster, create(poster))
    active = post(poster, '/api/bounties/'+value['bounty']['id']+'/admission-decisions', admission(value))
    first = submit(peer, active, published(peer, reviewer))
    other = submit(solver, first, published(solver, reviewer))
    own = next(x for x in other['bounty']['submissions'] if x['id'] == other['receipt']['submission_id'])
    assert own['review_blocked_reason'] == 'earlier_submission' and not own['capabilities']['qualify']
    path, payload = approval(other)
    post(solver, path, payload, 409)
    path, payload = approval({**other, 'receipt': first['receipt']})
    result = post(poster, path, payload)['bounty']
    assert result['award']['user_id'] == peer.identifier and result['award']['points'] == 100


@pytest.mark.parametrize('kind', ['research', 'scheme'])
def test_approval_starts_integration_without_claiming_independent_review(admins, kind):
    app, author, reviewer, *_ = admins
    if kind == 'research':
        record = research.submit(author, note(author), purpose='general_proposal')
        path = '/api/notebook/research-requests/' + record['id'] + '/assessments'
        payload = research.decision(record, start_implementation=True)
        assert record['can_review'] and record['admin_self_review']
    else:
        record = schemes.submit(author)
        path = f"{schemes.SUBMIT}/{record['id']}/reviews"
        payload = schemes.review_body(record, start_implementation=True, notes='Checked this specification and the pinned evidence.')
        queue = author.client.get('/api/protocol/review-queue').json()['proposals']
        assert any(item['id'] == record['id'] for item in queue)
    result = post(author, path, payload)
    post(author, path, payload)
    if kind == 'research':
        decision = result['request']['assessment']
        assert not decision['test_only_self_review'] and decision['effective']
    else:
        decision = result['review']
        readonly = agent(app, author, ('proposals:read',))
        detail = readonly.get(f"{schemes.SUBMIT}/{record['id']}")
        assert detail.status_code == 200
        assert not detail.json()['proposal']['implementation']['can_update']
        assert not decision['checks'].get('test_only_self_review')
        assert "cannot satisfy independent admission" in decision['scope']
        with app.state.db.transaction() as session, pytest.raises(ValueError, match='independent'):
            protocol_admission.check_admission(session, record['id'], 'teaching-dh-kem', '4')
    assert decision['checks']['admin_self_review'] and not decision['checks'].get('public_feedback')
    for viewer in author, reviewer:
        state = progress.read(viewer, kind, record['id'])
        assert state['can_update'] and state['status'] == 'in_progress'
        assert record['id'] in viewer.client.get('/api/proposal-implementations').text


def test_admin_who_only_wrote_supporting_material_still_needs_another_reviewer(admins):
    _, admin, _, _, member, *_ = admins
    primary = note(member, content(extensions={'note_type':'proposal', 'proposal_kind':'general_proposal'}))
    support = published(admin, admin)
    sources = [research.request_body(primary)['sources'][0], support]
    record = research.submit(member, primary, purpose='general_proposal', sources=sources,
                             title=primary['revisions'][0]['content']['title'])
    path = '/api/notebook/research-requests/' + record['id']
    view = admin.client.get(path).json()['request']
    assert view['self_review'] and not view['admin_self_review'] and not view['can_review']
    assert admin.post(path + '/assessments', research.decision(view)).status_code == 403


def test_local_adoption_does_not_claim_independence(admins):
    original, author, _, _, reader, *_ = admins
    app = create_app(replace(original.state.settings, local_note_corpus_only=True), clock=original.state.clock, initialize=True)
    try:
        owner, viewer = Actor(app, author.identifier), Actor(app, reader.identifier)
        saved = note(owner, statements.structured())
        statements.publish(owner, owner, saved)
        record = statements.propose(owner, statements.proposal(saved))
        assert record['can_review']
        path = statements.ROOT + '/updates/' + record['id'] + '/review'
        assert post(owner, path, statements.review_body(record))['update']['status'] == 'approved'
        target = viewer.client.get(statements.ROOT + '/targets/toy-attack').json()
        assert target['current']['independent_review'] is False
        assert target['history'][0]['independent_review'] is False
    finally:
        app.state.db.engine.dispose()
