"""Explicit admin cleanup of never-admitted registrations; no automatic expiry.

Keep an inaccessible audit identity while releasing its username. No published
content or membership history is removed, and a new signup gets a new user ID.
"""
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, or_, select, update

from . import beta_access as beta
from .db import Base, User
from .github_auth import GitHubFlow, GitHubIdentity
from .machine_auth import DeviceConnection
from .password_recovery import PasswordReset

ACTION = 'registration_discarded'


class DiscardInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    expected_handle: str = Field(min_length=3, max_length=32, pattern=r'^[a-z0-9_]+$')


def discarded_ids():
    return select(beta.AccessEvent.user_id).where(beta.AccessEvent.action == ACTION,
                                                beta.AccessEvent.user_id.is_not(None))


def check_unused(session, user_id):
    # These are registration credentials/audits, not participant contributions.
    # Unknown/new dependent tables fail closed rather than silently losing work.
    allowed = {
        'access_events': {'user_id', 'actor_id'},
        'account_moderation_events': {'user_id'},
        'account_states': {'user_id'}, 'login_sessions': {'user_id'},
        'github_identities': {'user_id'}, 'github_flows': {'original_user_id'},
        'password_resets': {'user_id'}, 'mailbox_verifications': {'user_id'},
        'machine_tokens': {'user_id'}, 'device_connections': {'approved_user_id'},
    }
    for table in Base.metadata.sorted_tables:
        columns = [fk.parent for fk in table.foreign_keys if fk.target_fullname == 'users.id'
                   and fk.parent.name not in allowed.get(table.name, set())]
        if columns and session.scalar(select(1).select_from(table).where(
                or_(*(column == user_id for column in columns))).limit(1)) is not None:
            raise HTTPException(409, 'This account has membership or participant history. It cannot be discarded as an unfinished registration.')
    if session.scalar(select(1).select_from(beta.AccessEvent).where(beta.AccessEvent.user_id == user_id,
            beta.AccessEvent.action == 'membership_granted').limit(1)) is not None:
        raise HTTPException(409, 'This account previously joined. Its registration cannot be discarded.')


def register_route(app, db, settings, clock, reviewer, throttle):
    @app.post('/api/access/accounts/{user_id}/discard-registration')
    def discard(user_id: UUID, body: DiscardInput, request: Request):
        with db.transaction() as session:
            actor_id = reviewer(session, request).id
        throttle(request, 'discard-registration', 20, 3600, account_id=actor_id)
        target_id, event_id = str(user_id), str(body.request_id)
        with db.transaction(write=True) as session:
            for identifier in sorted({actor_id, target_id}):
                if beta.lock_user(session, identifier) is None:
                    raise HTTPException(404, 'Account not found.')
            actor = reviewer(session, request, True)
            if actor.id != actor_id:
                raise HTTPException(403, 'Your session changed. Refresh and try again.')
            details = {'released_handle': body.expected_handle}
            old = session.get(beta.AccessEvent, event_id)
            if old is not None:
                if (old.action, old.user_id, old.actor_id, old.details) != (ACTION, target_id, actor.id, details):
                    raise HTTPException(409, 'This request ID has already been used for another action.')
                return {'discarded': True, 'user_id': target_id, **details, 'replayed': True}
            target = session.get(User, target_id)
            if target.id == actor.id or target.id in beta.reviewer_ids(settings):
                raise HTTPException(403, 'Reviewer and administrator accounts cannot be discarded here.')
            if settings.access_mode != 'beta' or target.handle != body.expected_handle:
                raise HTTPException(409, 'The account changed. Refresh before discarding it.')
            check_unused(session, target_id)
            now = clock()
            beta.set_suspension(session, target_id, True, now, actor_id=actor.id,
                                reason='Unfinished registration discarded by an administrator.')
            for model, column in ((GitHubIdentity, GitHubIdentity.user_id), (GitHubFlow, GitHubFlow.original_user_id),
                                  (PasswordReset, PasswordReset.user_id), (beta.MailboxVerification, beta.MailboxVerification.user_id)):
                session.execute(delete(model).where(column == target_id))
            session.execute(update(DeviceConnection).where(DeviceConnection.approved_user_id == target_id)
                            .values(denied_at=now, expires_at=now))
            # Never assign this identity to a new registrant or reuse its tokens.
            target.handle = 'discarded_' + uuid4().hex[:22]
            target.password_hash = None
            session.add(beta.AccessEvent(id=event_id, user_id=target_id, actor_id=actor.id,
                                        action=ACTION, created_at=now, details=details))
            return {'discarded': True, 'user_id': target_id, **details, 'replayed': False}
