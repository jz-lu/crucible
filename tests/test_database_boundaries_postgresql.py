"""Real cancellation, rollback and private diagnostics on disposable PG17 only."""
import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from crucible.db import Database, DatabaseDeadlines, WEB_DATABASE_DEADLINES
from test_beta_transfer import postgres
from test_database_failures import (database_system,
    test_failed_note_write_hides_driver_diagnostics_and_rolls_back as check_failed_write)


def database(postgres, deadlines):
    return Database(postgres.url.render_as_string(hide_password=False), deadlines=deadlines)


def test_web_budgets_are_effective_after_connect_and_reconnect(postgres):
    db = database(postgres, WEB_DATABASE_DEADLINES)
    try:
        for _ in range(2):
            with db.engine.connect() as connection:
                assert int(connection.exec_driver_sql('SHOW server_version_num').scalar_one()) // 10000 == 17
                values = connection.exec_driver_sql("""SELECT name, setting FROM pg_settings
                    WHERE name IN ('statement_timeout','lock_timeout','idle_in_transaction_session_timeout')""").all()
                assert dict(values) == {'statement_timeout':'15000', 'lock_timeout':'3000',
                                        'idle_in_transaction_session_timeout':'15000'}
            db.engine.dispose()
    finally:
        db.engine.dispose()


def test_slow_query_is_cancelled_and_its_partial_write_is_rolled_back(postgres):
    # Shorten only the fixture's deadlines. The test above checks actual web
    # values; this one exercises PostgreSQL cancellation without a 15s sleep.
    db = database(postgres, DatabaseDeadlines(2, 300, 100, 1000))
    try:
        with postgres.begin() as connection:
            connection.exec_driver_sql('CREATE TABLE deadline_probe (id integer PRIMARY KEY, value integer NOT NULL)')
        with pytest.raises(DBAPIError) as failure:
            with db.transaction(write=True) as session:
                session.execute(text('INSERT INTO deadline_probe VALUES (1, 1)'))
                session.execute(text('SELECT pg_sleep(2)'))
        assert failure.value.orig.sqlstate == '57014'  # query_canceled
        with db.transaction() as session:
            assert session.scalar(text('SELECT count(*) FROM deadline_probe')) == 0
            assert session.scalar(text('SELECT 1')) == 1
    finally:
        db.engine.dispose()


def test_held_row_fails_at_lock_deadline_then_recovers(postgres):
    db = database(postgres, DatabaseDeadlines(2, 1000, 100, 1000))
    try:
        with postgres.begin() as connection:
            connection.exec_driver_sql('CREATE TABLE deadline_probe (id integer PRIMARY KEY, value integer NOT NULL)')
            connection.exec_driver_sql('INSERT INTO deadline_probe VALUES (1, 0)')
        with postgres.begin() as locker:
            locker.exec_driver_sql('SELECT * FROM deadline_probe WHERE id=1 FOR UPDATE')
            with pytest.raises(DBAPIError) as failure:
                with db.transaction(write=True) as session:
                    session.execute(text('UPDATE deadline_probe SET value=1 WHERE id=1'))
            assert failure.value.orig.sqlstate == '55P03'  # lock_not_available
        with db.transaction(write=True) as session:
            assert session.scalar(text('SELECT value FROM deadline_probe WHERE id=1')) == 0
            session.execute(text('UPDATE deadline_probe SET value=2 WHERE id=1'))
        with db.transaction() as session:
            assert session.scalar(text('SELECT value FROM deadline_probe WHERE id=1')) == 2
    finally:
        db.engine.dispose()


def test_idle_transaction_is_terminated_and_pool_reconnects(postgres):
    db = database(postgres, DatabaseDeadlines(2, 1000, 100, 200))
    try:
        with db.engine.connect() as connection:
            connection.exec_driver_sql('SELECT 1')
            # Intentionally leave this disposable transaction idle past its
            # server deadline, then require the connection to be invalidated.
            time.sleep(.5)
            with pytest.raises(DBAPIError) as failure:
                connection.exec_driver_sql('SELECT 1')
            assert failure.value.connection_invalidated
        with db.transaction() as session:
            assert session.scalar(text('SELECT 1')) == 1
    finally:
        db.engine.dispose()


def test_pg_private_driver_diagnostics_are_sanitized_with_retry_safe_rollback(postgres, monkeypatch, caplog):
    fixture = database_system(postgres.url.render_as_string(hide_password=False), monkeypatch)
    system = next(fixture)
    try:
        check_failed_write(system, caplog)
    finally:
        fixture.close()
