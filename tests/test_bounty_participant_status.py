"""Own solution state stays distinct from its still-open bounty."""
import pytest
from test_bounties import system, opened, published, submit, assess, historical_decision, historical_partial
from test_notebook_agents import agent
from test_notebook import revise, content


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
    assert all(s['pipeline_decision'] is None and s['review_history'] == [] for s in foreign['submissions'])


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
    assert len(closed) == 1 and closed[0]['your_submission']['status'] == state
    detail = client.get('/api/bounties/' + result['bounty']['id']).json()['bounty']
    own = next(s for s in detail['submissions'] if s['id'] == later_id)
    assert own['status'] == state and not own['capabilities']['qualify']
    assert bool(own['pipeline_decision']) == (state == 'qualified')
