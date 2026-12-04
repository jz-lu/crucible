"""Terminal author withdrawal; never changes a revision's read permissions."""
from fastapi import HTTPException
from sqlalchemy import Float, ForeignKey, Integer, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class AuthorWithdrawal(Base):
    __tablename__ = 'notebook_author_withdrawals'
    __table_args__ = (UniqueConstraint('author_id', 'idempotency_key', name='uq_author_withdrawal_key'),)
    note_id: Mapped[str] = mapped_column(ForeignKey('notebook_notes.id'), primary_key=True)
    author_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    revision: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)
    idempotency_key: Mapped[str] = mapped_column(String(36))
    request_sha256: Mapped[str] = mapped_column(String(64))


def ids():
    return select(AuthorWithdrawal.note_id)


def get(session, note_id):
    return session.get(AuthorWithdrawal, note_id)


def records(session, note_ids):
    return {row.note_id: {'created_at': row.created_at} for row in session.scalars(
        select(AuthorWithdrawal).where(AuthorWithdrawal.note_id.in_(note_ids)))} if note_ids else {}


def ensure_active(session, note_id):
    if get(session, note_id):
        raise HTTPException(409, 'This note is withdrawn. Its published revisions remain citable; create a new linked note for further work.')
