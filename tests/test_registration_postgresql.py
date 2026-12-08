"""Concurrent final joins and irreversible controls on disposable PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text

from crucible import beta_access as beta
from crucible.db import User
from test_beta_transfer import postgres
from test_registration_flow import (make_signup_app, verified, complete, count,
    test_signup_survives_routing_between_activation_phases as activation_handoff)
from test_account_deletion import joined, remove, body


@pytest.fixture
def signup_pg(postgres, tmp_path, monkeypatch):
    app = make_signup_app(tmp_path, monkeypatch,
        database_url=postgres.url.render_as_string(hide_password=False), initialize=False)
    yield app
    app.state.db.engine.dispose()


def test_activation_handoff_on_shared_postgresql(signup_pg):
    activation_handoff(signup_pg)


def test_private_frozen_copy_erasure_on_postgresql(signup_pg):
    from test_account_deletion import test_deletion_erases_private_frozen_copies_but_preserves_packet_commitment
    test_deletion_erases_private_frozen_copies_but_preserves_packet_commitment(signup_pg)


def test_late_screening_cannot_restore_deleted_content_on_postgresql(signup_pg):
    from test_account_deletion import test_late_automatic_screening_cannot_restore_deleted_private_content
    test_late_automatic_screening_cannot_restore_deleted_private_content(signup_pg)


def test_cleanup_progress_on_postgresql(signup_pg):
    from test_account_deletion import test_cleanup_passes_retained_history_and_keeps_each_sweep_bounded
    test_cleanup_passes_retained_history_and_keeps_each_sweep_bounded(signup_pg)


def test_private_scheme_copy_erasure_on_postgresql(signup_pg):
    from test_account_deletion import test_legacy_private_scheme_copies_are_erased_with_the_note
    test_legacy_private_scheme_copies_are_erased_with_the_note(signup_pg)


def test_published_withdrawal_history_survives_deletion_on_postgresql(signup_pg):
    from test_account_deletion import test_withdrawn_publication_remains_history_while_new_private_revision_is_erased
    test_withdrawn_publication_remains_history_while_new_private_revision_is_erased(signup_pg)


@pytest.mark.parametrize('collision', ['email', 'handle'])
def test_concurrent_joins_create_exactly_one_complete_account(signup_pg, collision):
    app = signup_pg
    first = verified(app, email='one@example.invalid')
    second = verified(app, email='one@example.invalid' if collision == 'email' else 'two@example.invalid')
    barrier = Barrier(2)
    def join(index):
        actor, flow, _ = (first, second)[index]
        barrier.wait(timeout=5)
        return complete(actor, flow, handle='shared' if collision == 'handle' else 'person_' + str(index))[1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(join, (0, 1)))
    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    assert count(app, User) == count(app, beta.BetaMembership) == count(app, beta.VerifiedMailbox) == count(app, beta.BetaInvitation) == 1


def test_racing_identical_join_recovers_one_identity_and_receipt(signup_pg):
    app = signup_pg
    actor, flow, _ = verified(app)
    request = {**flow, 'request_id':str(uuid4()), 'handle':'joined_once', 'password':'Synthetic local signup password'}
    raw = actor.client.cookies.get(app.state.settings.cookie_name)
    barrier = Barrier(2)
    def finish(_):
        with TestClient(app) as client:
            client.cookies.set(app.state.settings.cookie_name, raw)
            barrier.wait(timeout=5)
            return client.post('/api/auth/registration/complete', json=request,
                headers={'Origin':'http://testserver','X-CSRF-Token':actor.csrf})
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(finish, (0, 1)))
    assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
    assert responses[0].json()['user'] == responses[1].json()['user']
    assert count(app, User) == count(app, beta.BetaMembership) == 1


def test_deletion_serializes_with_a_new_note_and_revokes_every_later_write(signup_pg):
    app = signup_pg
    actor = joined(app)
    raw, csrf = actor.client.cookies.get(app.state.settings.cookie_name), actor.csrf
    from test_notebook import content
    request = body(actor)
    barrier = Barrier(2)
    def operation(action):
        with TestClient(app) as client:
            client.cookies.set(app.state.settings.cookie_name, raw)
            barrier.wait(timeout=5)
            return client.post('/api/auth/account/delete' if action == 'delete' else '/api/notebook/notes',
                json=request if action == 'delete' else {'content':content(),'idempotency_key':str(uuid4())},
                headers={'Origin':'http://testserver','X-CSRF-Token':csrf})
    with ThreadPoolExecutor(max_workers=2) as pool:
        deleted, written = list(pool.map(operation, ('delete','write')))
    assert deleted.status_code == 200, deleted.text
    assert written.status_code in (200, 401), written.text
    assert remove(actor, request).json() == deleted.json()
    from crucible.notebook import NotebookRevision
    assert count(app, NotebookRevision) == 0
    assert actor.client.get('/api/methods').status_code == 401
    fresh = joined(app)
    assert fresh.user['id'] != actor.user['id']


def test_cancel_racing_final_join_never_leaves_a_partial_account(signup_pg):
    app = signup_pg
    actor, flow, _ = verified(app)
    raw, csrf = actor.client.cookies.get(app.state.settings.cookie_name), actor.csrf
    barrier = Barrier(2)

    def operation(action):
        with TestClient(app) as client:
            client.cookies.set(app.state.settings.cookie_name, raw)
            barrier.wait(timeout=5)
            return client.post('/api/auth/registration/' + action,
                json=flow if action == 'cancel' else {**flow, 'request_id':str(uuid4()),
                    'handle':'cancel_race', 'password':'Synthetic local signup password'},
                headers={'Origin':'http://testserver','X-CSRF-Token':csrf})

    with ThreadPoolExecutor(max_workers=2) as pool:
        joined_response, cancelled_response = list(pool.map(operation, ('complete','cancel')))
    assert joined_response.status_code in (200, 409), joined_response.text
    assert cancelled_response.status_code in (200, 403, 409), cancelled_response.text
    expected = int(joined_response.status_code == 200)
    assert count(app, User) == count(app, beta.BetaMembership) == count(app, beta.VerifiedMailbox) == count(app, beta.BetaInvitation) == expected
    assert (cancelled_response.status_code == 200) == (expected == 0)


def test_runtime_role_can_join_and_delete_without_schema_ownership(postgres, tmp_path, monkeypatch):
    role = 'registration_fixture_' + uuid4().hex
    with postgres.begin() as connection:
        connection.execute(text('CREATE ROLE '+role+" LOGIN PASSWORD 'synthetic-only'"))
        connection.execute(text('GRANT USAGE ON SCHEMA public TO '+role))
        connection.execute(text('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO '+role))
    app = None
    try:
        app = make_signup_app(tmp_path, monkeypatch, database_url=postgres.url.set(
            username=role, password='synthetic-only').render_as_string(hide_password=False), initialize=False)
        actor = joined(app)
        assert remove(actor).status_code == 200
        with app.state.db.transaction() as session:
            assert session.scalar(text("SELECT has_schema_privilege(current_user,'public','CREATE')")) is False
    finally:
        if app: app.state.db.engine.dispose()
        with postgres.begin() as connection:
            connection.execute(text('DROP OWNED BY '+role))
            connection.execute(text('DROP ROLE '+role))


def test_expansion_retains_legacy_sessions_and_allows_old_column_writes(postgres, tmp_path, monkeypatch):
    """Database compatibility only; an old image's exact-head startup still needs a bridge."""
    from alembic import command
    from sqlalchemy import MetaData, Table
    from crucible.db import LoginSession
    from crucible.security import token_hash
    from test_researcher_profiles_migration import migration_config

    config = migration_config(postgres.url.render_as_string(hide_password=False), tmp_path, monkeypatch)
    command.downgrade(config, '0044')
    old_sessions = Table('login_sessions', MetaData(), autoload_with=postgres)
    identifier = str(uuid4())
    with postgres.begin() as connection:
        connection.execute(User.__table__.insert().values(id=identifier, handle='legacy_member', created_at=1))
        connection.execute(old_sessions.insert().values(token_hash=token_hash('before-expansion'),
            user_id=identifier, expires_at=4_000_000))
        before = dict(connection.execute(select(old_sessions)).mappings().one())
    command.upgrade(config, 'head')
    command.check(config)
    with postgres.begin() as connection:
        assert dict(connection.execute(select(old_sessions)).mappings().one()) == before
        connection.execute(old_sessions.insert().values(token_hash=token_hash('old-writer-after-expansion'),
            user_id=identifier, expires_at=4_000_100))
        rows = connection.execute(select(LoginSession.__table__)).mappings().all()
        assert len(rows) == 2 and all(row['authenticated_at'] is None for row in rows)
        connection.execute(LoginSession.__table__.insert().values(token_hash=token_hash('new-writer'),
            user_id=identifier, expires_at=4_000_200, authenticated_at=3_600_600))
        assert len(connection.execute(select(old_sessions)).all()) == 3
