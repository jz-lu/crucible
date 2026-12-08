"""Membership changes affect discovery/ranking, never historical earned evidence."""
from uuid import uuid4
from contextlib import contextmanager
from sqlalchemy import event

from crucible import beta_access as beta
from crucible.db import User
from test_bounties import system, opened, published, submit, assess


def test_beta_leaderboard_tracks_membership_and_suspension_without_erasing_awards(system):
    app, owner, reviewer, solver, supporter, _, now = system
    value = submit(solver, opened(system), published(solver, reviewer))
    assess(reviewer, value, 'pipeline')
    pending = str(uuid4())
    with app.state.db.transaction(write=True) as session:
        session.add(User(id=pending, handle='unfinished', created_at=now[0]))

    def board(**params):
        response = owner.client.get('/api/people', params=params)
        assert response.status_code == 200, response.text
        return response.json()

    first = board(limit=1)
    assert first['people'][0]['handle'] == 'solver'
    assert first['people'][0]['points'] == 100
    assert first['pagination']['total'] == 3
    for suffix in ('', '/milestones'):
        assert owner.client.get('/api/people/unfinished' + suffix).status_code == 404
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session, solver.identifier, True, now[0], actor_id=reviewer.identifier)
    suspended = board()
    assert {p['handle'] for p in suspended['people']} == {'poster', 'supporter'}
    assert all(p['rank'] == 1 for p in suspended['people'])
    assert suspended['pagination']['total'] == 2
    history = owner.client.get('/api/people/solver').json()['person']
    assert history['points'] == 100 and history['rank'] is None
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session, solver.identifier, False, now[0], actor_id=reviewer.identifier)
    assert board()['people'][0]['points'] == 100
    with app.state.db.transaction(write=True) as session:
        beta.set_membership(session, solver.identifier, 'revoked', now[0], actor_id=reviewer.identifier)
    assert {p['handle'] for p in board()['people']} == {'poster', 'supporter'}
    assert owner.client.get('/api/people/solver').json()['person']['rank'] is None
    with app.state.db.transaction(write=True) as session:
        beta.set_membership(session, pending, 'active', now[0], actor_id=reviewer.identifier)
    assert 'unfinished' in {p['handle'] for p in board()['people']}
    assert owner.client.get('/api/people/unfinished').status_code == 200


def test_eligibility_is_batched_and_not_cached_between_membership_changes(system):
    app, owner, reviewer, solver, supporter, _, now = system
    @contextmanager
    def queries():
        statements = []
        def capture(_, __, statement, ___, ____, _____):
            if statement.lstrip().lower().startswith(('select', 'with')): statements.append(statement)
        event.listen(app.state.db.engine, 'before_cursor_execute', capture)
        try: yield statements
        finally: event.remove(app.state.db.engine, 'before_cursor_execute', capture)
    with queries() as first:
        response = owner.client.get('/api/people?include_records=false')
    assert response.headers['cache-control'] == 'no-store'
    with app.state.db.transaction(write=True) as session:
        for index in range(30):
            identifier = str(uuid4())
            session.add(User(id=identifier, handle=f'pending_{index}', created_at=now[0]));session.flush()
            if index % 3 == 0: beta.set_membership(session, identifier, 'active', now[0])
        beta.set_suspension(session, solver.identifier, True, now[0], actor_id=reviewer.identifier)
    with queries() as second:
        changed = owner.client.get('/api/people?include_records=false')
    assert changed.status_code == 200
    assert len(second) == len(first)
    assert 'solver' not in {row['handle'] for row in changed.json()['people']}
    assert changed.json()['pagination']['total'] == 12
