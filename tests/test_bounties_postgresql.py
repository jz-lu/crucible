"""Real locks, runtime grants and backup restoration on the fixed CI PG17 service.

No ambient DSN or live account is accepted. Fixture roles/schema are synthetic
and the shared fixture removes only its own objects. Local absence is explicit.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event as ThreadEvent
from time import monotonic, sleep
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import MetaData, event, func, select, text

from crucible import beta_access, bounty_allowance as allowance
from crucible.bounty_models import BountyAllowanceEvent, BountyAward, BountyWallet
from test_bounties import make_system, opened, boost, submit, published, assess, body, create
from test_bounties import test_private_draft_deletion_erases_all_terms_and_replays_without_recreation as deletion_lifecycle
from test_bounty_independent_completion import (
    test_configured_reviewer_can_assess_another_authors_solution_to_their_bounty as poster_review_lifecycle,
    test_poster_review_settles_later_solution_only_after_earlier_claim_is_resolved as poster_review_settlement,
    test_simultaneous_approvals_cannot_skip_the_first_solution as ordered_review_race,
)
from test_bounty_closure import (
    test_closure_moves_to_past_without_award_or_rejection_and_refunds_boosts_once as closure_lifecycle,
    test_closure_and_award_cannot_both_win_the_same_task_version as closure_award_race,
)
from test_bounties_migration import TABLES
import test_bounty_private_solutions as private_solutions
from test_notebook_numbers_postgresql import pg_tool, preserve_service_identifier
from test_researcher_profiles_migration import snapshot
from test_researcher_profiles_postgresql import postgres, assert_original_unchanged


@pytest.fixture
def pg_system(preserve_service_identifier, postgres, monkeypatch):
    postgres.service_container=preserve_service_identifier
    command.upgrade(postgres.config,'head')
    command.check(postgres.config)
    assert_original_unchanged(postgres)
    value=make_system(postgres.runtime_url,monkeypatch,initialize=False,seed_policy=False)
    try:yield postgres,value
    finally:value[0].state.db.engine.dispose()


def test_different_tasks_cannot_double_spend_one_account(pg_system):
    fixture,system=pg_system
    app,owner,reviewer,solver,supporter,*_=system
    tasks=[opened(system),opened(system)]
    barrier=Barrier(2,timeout=5)
    def spend(value):
        payload=body(value,terms_sha256=value['bounty']['terms_sha256'],policy_id=value['policy']['id'],units=6,confirm_cost_units=6)
        barrier.wait()
        return supporter.post('/api/bounties/'+value['bounty']['id']+'/boosts',payload)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(spend,tasks))
    assert sorted(r.status_code for r in results)==[200,409]
    with app.state.db.transaction() as session:
        assert session.get(BountyWallet,supporter.identifier).available_units==4
        assert session.scalar(select(func.count()).select_from(BountyAllowanceEvent).where(
            BountyAllowanceEvent.user_id==supporter.identifier,BountyAllowanceEvent.kind=='grant'))==1
        assert session.scalar(select(func.sum(BountyAllowanceEvent.available_delta)).where(
            BountyAllowanceEvent.user_id==supporter.identifier))==4


def test_draft_deletion_under_runtime_grants(pg_system):
    deletion_lifecycle(pg_system[1])


def test_private_solution_publication_points_and_visibility_under_runtime_grants(pg_system):
    private_solutions.test_acceptance_publishes_exact_private_solution_and_awards_once(pg_system[1])


def test_withdrawn_private_solution_filters_under_runtime_grants(pg_system):
    private_solutions.test_deleted_private_solution_stays_in_withdrawn_filter_after_bounty_closure(pg_system[1])


@pytest.mark.parametrize('change',['delete_note','delete_account','cancel_publication'])
def test_private_solution_removal_under_runtime_grants(pg_system,change):
    private_solutions.test_removed_private_solution_cannot_be_accepted_or_restored(pg_system[1],change)


def test_private_solution_deletion_and_acceptance_serialize(pg_system):
    from crucible import notebook
    _,system=pg_system
    app,poster,reviewer,solver,reader,*_=system
    note=private_solutions.create(solver)
    _,value=private_solutions.private_submission(system,note)
    path,payload=private_solutions.approval(value)
    barrier=Barrier(2,timeout=5)
    def accept():
        barrier.wait()
        return reviewer.post(path,payload)
    def erase():
        barrier.wait()
        return solver.post('/api/notebook/notes/'+note['id']+'/delete',
                           private_solutions.publication_body(note,permanent=True))
    with ThreadPoolExecutor(max_workers=2) as pool:
        accepted,deleted=pool.submit(accept),pool.submit(erase)
        accepted,deleted=accepted.result(timeout=15),deleted.result(timeout=15)
    assert (accepted.status_code,deleted.status_code) in {(200,409),(404,200),(409,200),(410,200)},(accepted.text,deleted.text)
    with app.state.db.transaction() as session:
        published=session.scalar(select(notebook.NotebookPublication.id).where(notebook.publication_screening.published_history_clause()))
        assert bool(published)==(accepted.status_code==200)
        assert bool(session.get(BountyAward,value['bounty']['id']))==bool(published)
    assert reader.client.get(private_solutions.note_path(note)).status_code==(200 if published else 404)


@pytest.mark.parametrize('choice', ['approved', 'declined'])
def test_poster_review_under_runtime_grants(pg_system, choice):
    poster_review_lifecycle(pg_system[1], choice)


def test_poster_ordered_review_under_runtime_grants(pg_system):
    poster_review_settlement(pg_system[1])


def test_ordered_review_race_under_runtime_grants(pg_system):
    ordered_review_race(pg_system[1])


def test_closure_under_runtime_grants(pg_system):
    closure_lifecycle(pg_system[1])


def test_closure_award_race_under_runtime_grants(pg_system):
    closure_award_race(pg_system[1])


@pytest.mark.parametrize('action', ['close', 'boost'])
def test_task_writer_and_award_use_consistent_account_lock_order(pg_system, action):
    fixture, system = pg_system
    app, owner, reviewer, solver, supporter, reviewer2, *_ = system
    value = submit(solver, opened(system), published(solver, reviewer))
    sid = value['receipt']['submission_id']
    if action == 'close':
        value = boost(supporter, value, 2)
    task_id = value['bounty']['id']
    path = '/api/bounties/' + task_id
    task_locked, release_writer, approval_attempted = (ThreadEvent() for _ in range(3))
    approval_pid = []

    def before(connection, cursor, statement, parameters, context, many):
        if (task_locked.is_set() and not release_writer.is_set()
                and 'FROM users' in statement and 'FOR UPDATE' in statement):
            approval_pid[:] = [connection.connection.driver_connection.info.backend_pid]
            approval_attempted.set()

    def after(connection, cursor, statement, parameters, context, many):
        if ('FROM bounty_tasks' in statement and 'FOR UPDATE' in statement
                and task_id in repr(parameters) and not task_locked.is_set()):
            task_locked.set()
            assert release_writer.wait(10), 'Release the controlled task writer.'

    event.listen(app.state.db.engine, 'before_cursor_execute', before)
    event.listen(app.state.db.engine, 'after_cursor_execute', after)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            if action == 'close':
                writer = pool.submit(reviewer2.post, path + '/closures',
                    body(value, reason='This task is obsolete.'))
            else:
                writer = pool.submit(supporter.post, path + '/boosts', body(value,
                    terms_sha256=value['bounty']['terms_sha256'], policy_id=value['policy']['id'],
                    confirm_cost_units=2, units=2))
            try:
                assert task_locked.wait(5), 'The first writer must hold the task.'
                approval = pool.submit(reviewer.post, path + '/submissions/' + sid + '/decisions',
                    body(value, kind='pipeline', decision='approved', reason='Independent review.'))
                assert approval_attempted.wait(5)
                # Prove real overlap rather than relying on thread timing. With
                # the old order, approval held the owner and waited for the task;
                # the writer then deadlocked on its owner's foreign-key check.
                with fixture.admin.connect() as connection:
                    deadline = monotonic() + 5
                    while not connection.scalar(text('SELECT cardinality(pg_blocking_pids(:pid))'),
                                                {'pid': approval_pid[0]}):
                        assert monotonic() < deadline, 'Approval must be blocked by the first writer.'
                        sleep(.01)
            finally:
                release_writer.set()
            first, second = writer.result(timeout=15), approval.result(timeout=15)
        assert (first.status_code, second.status_code) == (200, 409), (first.text, second.text)
        assert 'This bounty changed' in second.text
        with app.state.db.transaction() as session:
            assert session.get(BountyAward, task_id) is None
            assert session.scalar(select(func.count()).select_from(BountyAllowanceEvent).where(
                BountyAllowanceEvent.task_id == task_id, BountyAllowanceEvent.kind == 'refund')) == (1 if action == 'close' else 0)
        assert supporter.client.get('/api/me/bounty-allowance').json()['allowance']['available_units'] == (10 if action == 'close' else 8)
    finally:
        release_writer.set()
        event.remove(app.state.db.engine, 'before_cursor_execute', before)
        event.remove(app.state.db.engine, 'after_cursor_execute', after)


def test_draft_deletion_and_admission_are_serialized(pg_system):
    _, system = pg_system
    app, owner, *_ = system
    value = create(owner)
    path = '/api/bounties/' + value['bounty']['id']
    admission = body(value, terms_sha256=value['bounty']['terms_sha256'], policy_id=value['policy']['id'], confirm_cost_units=1)
    deletion = body(value)
    barrier = Barrier(2, timeout=5)
    def perform(item):
        route, payload = item
        barrier.wait()
        return owner.post(path + route, payload)
    with ThreadPoolExecutor(max_workers=2) as pool:
        removed, admitted = list(pool.map(perform, [('/deletions', deletion), ('/admission-requests', admission)]))
    assert sorted(response.status_code for response in (removed, admitted)) in ([200, 404], [200, 409])
    if removed.status_code == 200:
        assert owner.client.get(path).status_code == 404
        with app.state.db.transaction() as session:
            assert session.scalar(select(func.count()).select_from(BountyAllowanceEvent).where(BountyAllowanceEvent.task_id == value['bounty']['id'])) == 0
    else:
        current = owner.client.get(path).json()['bounty']
        assert current['status'] == 'pending' and current['terms']['title'] == value['bounty']['title']
        assert current['reservation']['status'] == 'held'


def test_revocation_serializes_before_award_when_account_lock_is_held(pg_system):
    _,system=pg_system
    app,owner,reviewer,solver,*_=system
    value=submit(solver,opened(system),published(solver,reviewer));sid=value['receipt']['submission_id']
    attempting=ThreadEvent()
    def before(connection,cursor,statement,parameters,context,many):
        if 'FROM users' in statement and 'FOR UPDATE' in statement and solver.identifier in repr(parameters):
            attempting.set()
    event.listen(app.state.db.engine,'before_cursor_execute',before)
    path='/api/bounties/'+value['bounty']['id']+'/submissions/'+sid+'/decisions'
    payload=body(value,kind='pipeline',decision='approved',reason='Exact independent review.')
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with app.state.db.transaction(write=True) as session:
                beta_access.lock_user(session,solver.identifier)
                attempting.clear()
                future=pool.submit(reviewer.post,path,payload)
                assert attempting.wait(5),'The settlement must attempt the participant lock.'
                assert not future.done()
                beta_access.set_membership(session,solver.identifier,'revoked',app.state.clock(),reason='Synthetic concurrency check.')
            result=future.result(timeout=15)
        assert result.status_code==409,result.text
        with app.state.db.transaction() as session:
            assert session.scalar(select(func.count()).select_from(BountyAward))==0
    finally:event.remove(app.state.db.engine,'before_cursor_execute',before)


def test_exact_award_and_allowance_survive_readonly_backup_restore(pg_system):
    fixture,system=pg_system
    app,owner,reviewer,solver,supporter,*_=system
    value=boost(supporter,opened(system))
    value=submit(solver,value,published(solver,reviewer));sid=value['receipt']['submission_id']
    value=assess(reviewer,value,'pipeline',submission_id=sid)
    assert value['bounty']['award']['points']==200
    with app.state.db.transaction() as session:
        award=session.get(BountyAward,value['bounty']['id'])
        assert award.poster_decision_id is None
        assert award.pipeline_decision_id==value['receipt']['decision_id']
    metadata=MetaData();metadata.reflect(bind=fixture.owner_engine,only=sorted(TABLES))
    with fixture.backup_engine.connect() as connection:
        before=snapshot(connection,metadata)
        for name in TABLES:
            assert connection.scalar(text('SELECT has_table_privilege(current_user,:t,:p)'),{'t':name,'p':'SELECT'})
            for privilege in ('INSERT','UPDATE','DELETE'):
                assert not connection.scalar(text('SELECT has_table_privilege(current_user,:t,:p)'),{'t':name,'p':privilege})
    with pytest.raises(RuntimeError,match='Preserve independent-reviewer bounty awards before downgrading schema0030'):
        command.downgrade(fixture.config,'0027')
    dumped=pg_tool(fixture.service_container,'pg_dump',fixture.backup,'--format=custom','--no-owner','--no-privileges',
                   *[f'--table={fixture.schema}.{table}' for table in sorted(TABLES)],'crucible_metadata_test')
    assert dumped.returncode==0,dumped.stderr.decode()
    assert dumped.stdout.startswith(b'PGDMP') and len(dumped.stdout)<4*1024*1024
    with fixture.owner_engine.begin() as connection:connection.exec_driver_sql('DROP TABLE '+','.join(sorted(TABLES)))
    restored=pg_tool(fixture.service_container,'pg_restore',fixture.owner,'--no-owner','--no-privileges',
                    '--single-transaction','--exit-on-error','--dbname=crucible_metadata_test',payload=dumped.stdout)
    assert restored.returncode==0,restored.stderr.decode()
    with fixture.runtime_engine.connect() as connection:assert snapshot(connection,metadata)==before
    command.check(fixture.config)
    assert solver.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']['award']==value['bounty']['award']


def test_competing_qualifications_preserve_later_offer_until_final_winner(pg_system):
    from test_bounties import test_rejected_earlier_claim_cannot_destroy_later_qualified_offer
    _,system=pg_system
    test_rejected_earlier_claim_cannot_destroy_later_qualified_offer(system)
