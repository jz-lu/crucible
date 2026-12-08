"""Own solution state stays distinct from its still-open bounty."""
import pytest
from uuid import uuid4
from test_bounties import system, opened, published, submit, assess, historical_decision, historical_partial, post, body, create, request, decision
from test_notebook_agents import agent
from test_notebook import revise, content


def test_existing_solution_blocks_only_its_author_until_review(system):
    app, owner, reviewer, solver, other, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    identifier, submission_id = value['bounty']['id'], value['receipt']['submission_id']
    path = '/api/bounties/' + identifier
    readers = [solver.client, agent(app, solver, ['bounties:read'])]
    for reader in readers:
        detail = reader.get(path).json()['bounty']
        assert detail['capabilities']['submit'] is False
        assert detail['submit_blocked_reason'] == 'awaiting_review'
        for query in ('?status=mine', '?status=open'):
            row = next(item for item in reader.get('/api/bounties' + query).json()['bounties'] if item['id'] == identifier)
            assert row['capabilities']['submit'] is False
            assert row['submit_blocked_reason'] == 'awaiting_review'
    foreign = other.client.get(path).json()['bounty']
    assert foreign['capabilities']['submit'] is True
    assert foreign['submit_blocked_reason'] is None
    assert foreign['submissions'] == [] and foreign['pending_claim_count'] is None
    next_note = published(solver, reviewer)
    denied = post(solver, path + '/submissions', body(value,
        terms_sha256=value['bounty']['terms_sha256'], contribution_note=next_note,
        claim='solution', explanation='A second complete claim.'), 409)
    assert 'awaiting review' in denied['detail']
    assert len(solver.client.get(path).json()['bounty']['submissions']) == 1
    value = assess(reviewer, value, 'pipeline', 'declined', submission_id=submission_id)
    ready = solver.client.get(path).json()['bounty']
    assert ready['capabilities']['submit'] is True
    assert ready['submit_blocked_reason'] is None
    assert submit(solver, value, next_note)['bounty']['your_submission']['status'] == 'pending'


def test_submission_is_private_but_its_published_note_and_final_award_remain_readable(system):
    app, owner, reviewer, solver, other, *_ = system
    pin=published(solver,reviewer)
    value=submit(solver,opened(system),pin);identifier=value['bounty']['id'];sid=value['receipt']['submission_id']
    for actor in (owner,other):
        for client in (actor.client,agent(app,actor,['bounties:read','notebook:read'])):
            detail=client.get('/api/bounties/'+identifier).json()['bounty']
            assert detail['submissions']==[] and detail['your_submission'] is None
            assert detail['pending_claim_count'] is None and sid not in str(detail)
            board=client.get('/api/bounties').json()['bounties'][0]
            assert board['pending_claim_count'] is None
        public_note=actor.client.get('/api/notebook/notes/'+pin['note_id'])
        assert public_note.status_code==200
        assert public_note.json()['note']['revision']==pin['revision']
        # Notebook agent credentials intentionally retain their separate
        # owner-only read contract; bounty visibility must not widen it.
        assert client.get('/api/notebook/notes/'+pin['note_id']).status_code==404
    note=solver.client.get('/api/notebook/notes/'+pin['note_id']).json()['note']
    revise(solver,note,content(title='Private revision is not the awarded solution'))
    value=assess(reviewer,value,'pipeline')
    public=other.client.get('/api/bounties/'+identifier).json()['bounty']
    assert public['submissions']==[] and public['award']['submission_id']==sid
    assert public['award']['author']['handle']=='solver'
    assert {key:public['award']['solution_note'][key] for key in pin}==pin
    assert 'Private revision' not in str(public)
    post(reviewer,'/api/notebook/notes/'+pin['note_id']+'/publication-withdrawals',{
        'revision':pin['revision'],'content_sha256':pin['content_sha256'],
        'reason':'Remove exposed private information.','idempotency_key':str(uuid4())})
    restricted=other.client.get('/api/bounties/'+identifier).json()['bounty']
    assert restricted['award']['solution_note']['unavailable'] is True
    assert 'title' not in restricted['award']['solution_note']
    assert restricted['award']['points']==public['award']['points']


def test_own_latest_submission_controls_activity_status_and_filters(system):
    app, owner, reviewer, solver, other, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    first_id = value['receipt']['submission_id']
    value = assess(reviewer, value, 'pipeline', 'declined')
    identifier = value['bounty']['id']
    client = agent(app, solver, ['bounties:read'])
    def rows(phase='all'):
        response = client.get('/api/bounties', params={'status': 'mine', 'phase': phase})
        assert response.status_code == 200, response.text
        return response.json()['bounties']
    first = rows()[0]
    assert first['status'] == 'open'
    assert first['your_submission']['status'] == 'declined'
    assert first['your_submission']['id'] == first_id
    assert rows('closed')[0]['id'] == identifier
    assert rows('active') == rows('pending') == []
    poster = owner.client.get('/api/bounties?status=mine').json()['bounties'][0]
    assert poster['your_submission'] is None and poster['status'] == 'open'
    assert other.client.get('/api/bounties?status=mine').json()['bounties'] == []
    pin = published(solver, reviewer)
    value = submit(solver, value, pin)
    note = solver.client.get('/api/notebook/notes/' + pin['note_id']).json()['note']
    revise(solver, note, content(title='Private later title must not leak into the submitted pin'))
    assert rows('pending')[0]['your_submission']['id'] == value['receipt']['submission_id']
    assert rows('pending')[0]['your_submission']['note_title'] == 'A reproducible result'
    assert rows('closed') == []
    detail = client.get('/api/bounties/' + identifier).json()['bounty']
    assert detail['your_submission']['id'] == value['receipt']['submission_id']
    assert detail['your_submission']['status'] == 'pending'
    assert all(s['contribution_note_title'] == 'A reproducible result' for s in detail['submissions'])
    older = next(s for s in detail['submissions'] if s['id'] == first_id)
    assert older['pipeline_decision']['decision'] == 'declined'
    assert older['pipeline_decision']['reason'] and older['review_history']
    foreign = agent(app, other, ['bounties:read']).get('/api/bounties/' + identifier).json()['bounty']
    assert foreign['your_submission'] is None
    assert 'Private later title' not in str(foreign)
    assert foreign['submissions'] == [] and foreign['pending_claim_count'] is None


@pytest.mark.parametrize('state', ['pending', 'qualified', 'partial'])
def test_another_solvers_award_closes_activity_without_inventing_a_decision(system, state):
    app, owner, reviewer, winner, participant, *_ = system
    first = submit(winner, opened(system), published(winner, reviewer))
    first_id = first['receipt']['submission_id']
    pin = published(participant, reviewer)
    later = historical_partial(system, participant, first, pin)[0] if state == 'partial' else submit(participant, first, pin)
    later_id = later['receipt']['submission_id']
    if state == 'qualified':
        later = historical_decision(system, reviewer, later, later_id)
    result = assess(reviewer, later, 'pipeline', submission_id=first_id)
    assert result['bounty']['status'] == 'completed'
    client = agent(app, participant, ['bounties:read'])
    for phase in ('pending', 'active'):
        assert client.get('/api/bounties', params={'status':'mine','phase':phase}).json()['bounties'] == []
    closed = client.get('/api/bounties', params={'status':'mine','phase':'closed'}).json()['bounties']
    expected = 'pending' if state == 'partial' else state
    assert len(closed) == 1 and closed[0]['your_submission']['status'] == expected
    detail = client.get('/api/bounties/' + result['bounty']['id']).json()['bounty']
    own = next(s for s in detail['submissions'] if s['id'] == later_id)
    assert own['status'] == expected and not own['capabilities']['qualify']
    assert bool(own['pipeline_decision']) == (state == 'qualified')
    phase = 'approved_no_award' if state == 'qualified' else 'not_reviewed'
    rows = client.get('/api/bounties',params={'status':'mine','participation':'solutions','phase':phase}).json()['bounties']
    assert [row['id'] for row in rows] == [result['bounty']['id']]


def test_proposed_and_solved_views_are_distinct_and_filter_before_pagination(system):
    app, owner, reviewer, solver, other, *_ = system
    draft=create(owner)
    returned=decision(reviewer,request(owner,create(owner)),'changes_requested')
    declined=decision(reviewer,request(owner,create(owner)),'declined')
    open_task=opened(system)
    own_solution=submit(owner,open_task,published(owner,reviewer))
    external=decision(reviewer,request(solver,create(solver)))
    external=submit(owner,external,published(owner,reviewer))
    private_other=create(other)
    client=agent(app,owner,['bounties:read'])
    def rows(participation,phase='all',**page):
        result=client.get('/api/bounties',params={'status':'mine','participation':participation,'phase':phase,**page})
        assert result.status_code==200,result.text
        return result.json()
    proposed=rows('proposed')['bounties'];solutions=rows('solutions')['bounties']
    assert {row['id'] for row in proposed}=={v['bounty']['id'] for v in (draft,returned,declined,open_task)}
    assert {row['id'] for row in solutions}=={v['bounty']['id'] for v in (own_solution,external)}
    assert all(row['id']!=private_other['bounty']['id'] for row in proposed+solutions)
    assert [row['id'] for row in rows('proposed','active')['bounties']]==[open_task['bounty']['id']]
    assert [row['id'] for row in rows('proposed','draft')['bounties']]==[draft['bounty']['id']]
    assert [row['id'] for row in rows('proposed','changes_requested')['bounties']]==[returned['bounty']['id']]
    assert [row['id'] for row in rows('proposed','declined')['bounties']]==[declined['bounty']['id']]
    first=rows('solutions','pending',limit=1)
    second=rows('solutions','pending',limit=1,offset=1)
    assert first['pagination']['has_more'] and not second['pagination']['has_more']
    assert first['bounties'][0]['id']!=second['bounties'][0]['id']
    assert rows('solutions','draft')['bounties']==[]
    assert client.get('/api/bounties?participation=solutions').status_code==422
    assert client.get('/api/bounties?status=mine&participation=unknown').status_code==422
