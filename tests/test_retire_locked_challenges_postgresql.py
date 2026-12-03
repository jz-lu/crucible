"""Reset transaction parity on SQLite and the fixed disposable PostgreSQL service.

The imported fixture creates a private test schema and rolls it back. It never
uses application settings, an operator DSN or any production credential.
"""
from contextlib import contextmanager
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from crucible.db import Base, Challenge, Method, Submission, User
from scripts.retire_locked_challenges import FAMILIES, retire
from test_metadata_relations import connection


class IsolatedDatabase:
    def __init__(self, connection):
        self.connection = connection
        self.sqlite = connection.dialect.name == 'sqlite'

    @contextmanager
    def transaction(self, *, write=False):
        with Session(bind=self.connection, join_transaction_mode='create_savepoint') as session:
            with session.begin():
                yield session


def seed(db):
    Base.metadata.create_all(db.connection)
    with db.transaction(write=True) as session:
        session.add(User(id='owner', handle='synthetic_owner', created_at=1))
        session.flush()
        for family, version in [(family, 'historic') for family in sorted(FAMILIES)] + [
                ('rsa-kem', 'current'), ('frodokem', 'open'), ('unrelated', 'retained')]:
            key = family + '@' + version
            session.add(Method(id=key, user_id='owner', name='Synthetic fixture', pseudocode='No attack.', created_at=1))
            session.add(Challenge(id=key, user_id='owner', scheme_id=family, scheme_version=version,
                profile_id=key, round_id=1, issued_at=3601, starts_at=3600, ends_at=7200,
                public_data={}, manifest={}, target_mac='fixture', correctness_passed=True))
            session.flush()
            session.add(Submission(id=key, challenge_id=key, user_id='owner', method_id=key, profile_id=key,
                scheme_version=version, round_id=1, idempotency_key=str(uuid4()), payload_mac='fixture',
                correct=True, received_at=3602, elapsed_seconds=1, compute={}))


def remaining(db):
    with db.transaction() as session:
        return {model.__name__: set(session.scalars(select(model.id))) for model in (Challenge, Submission, Method)}


def test_exact_family_transaction_and_mid_delete_rollback(connection):
    db = IsolatedDatabase(connection)
    seed(db)
    original = remaining(db)
    preview = retire(db)
    assert preview['counts']['challenges'] == 6
    assert preview['counts']['submissions'] == 6
    assert remaining(db) == original

    def fail_after_receipt_deletion(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('DELETE FROM methods '):
            raise RuntimeError('Synthetic interruption after receipt deletion')

    event.listen(connection, 'before_cursor_execute', fail_after_receipt_deletion)
    try:
        with pytest.raises(RuntimeError, match='Synthetic interruption'):
            retire(db, preview)
    finally:
        event.remove(connection, 'before_cursor_execute', fail_after_receipt_deletion)
    assert remaining(db) == original
    assert retire(db) == preview
    assert retire(db, preview)['status'] == 'retired'
    assert remaining(db) == {name: {'frodokem@open', 'unrelated@retained'} for name in original}
    assert retire(db, preview)['status'] == 'already_empty'
