"""Explicit browser-only deletion, preserving exact research and review history.

Every mutation locks accounts before revoking credentials or changing identity.
Unused accounts are removed; remaining FK identities are permanently disabled
tombstones. Nothing is transferred to a later owner of the same email or handle.
"""
import hmac
import json
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import delete, or_, select, update

from . import beta_access as beta
from .account_identity import DELETED_PREFIX, deleted_handle
from .db import Base, LoginSession, User
from .schemas import Input
from .security import mac, token_hash

ACTION = 'account_deleted'
RECENT_SECONDS = 600


class DeleteInput(Input):
    request_id: UUID
    expected_handle: str = Field(min_length=3, max_length=32, pattern=r'^[a-z0-9_]+$')


def deleted_ids():
    return select(User.id).where(User.handle.startswith(DELETED_PREFIX, autoescape=True))


def _refs(session, user_id):
    """Unknown new dependencies retain the disabled identity rather than losing work."""
    for table in Base.metadata.sorted_tables:
        columns = [fk.parent for fk in table.foreign_keys if fk.target_fullname == 'users.id']
        if columns and session.scalar(select(1).select_from(table).where(
                or_(*(column == user_id for column in columns))).limit(1)) is not None:
            return True
    return False


def _remove_credentials(session, target, now):
    from .github_auth import GitHubFlow, GitHubIdentity
    from .machine_auth import DeviceConnection, MachineToken
    from .password_recovery import PasswordReset
    from .registration import RegistrationFlow, RegistrationMail, RegistrationOAuth
    from .researcher_profiles import ResearcherProfile
    beta.revoke_credentials(session, target.id, now)
    # Cancel all completed receipts so lost-Join replay cannot restore access.
    flows = select(RegistrationFlow.id).where(RegistrationFlow.completed_user_id == target.id)
    session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id.in_(flows)))
    session.execute(delete(RegistrationOAuth).where(RegistrationOAuth.flow_id.in_(flows)))
    session.execute(delete(RegistrationFlow).where(RegistrationFlow.completed_user_id == target.id))
    # Other tabs' linking flows lose their session and provider state together.
    github_states = select(GitHubFlow.state_hash).where(GitHubFlow.original_user_id == target.id)
    session.execute(delete(RegistrationOAuth).where(RegistrationOAuth.state_hash.in_(github_states)))
    for model, column in ((GitHubIdentity, GitHubIdentity.user_id), (GitHubFlow, GitHubFlow.original_user_id),
                          (PasswordReset, PasswordReset.user_id), (beta.VerifiedMailbox, beta.VerifiedMailbox.user_id),
                          (beta.MailboxVerification, beta.MailboxVerification.user_id),
                          (ResearcherProfile, ResearcherProfile.user_id)):
        session.execute(delete(model).where(column == target.id))
    session.execute(update(DeviceConnection).where(DeviceConnection.approved_user_id == target.id)
                    .values(approved_user_id=None, token_id=None, denied_at=now, expires_at=now))
    session.execute(delete(MachineToken).where(MachineToken.user_id == target.id))
    # Recipient-bound credentials stay unusable; their synthetic contact frees
    # the reusable signup-link/email constraint without replaying an old invite.
    invitation_ids = list(session.scalars(select(beta.BetaInvitation.id).where(
        beta.BetaInvitation.redeemed_by == target.id)))
    for identifier in invitation_ids:
        replacement = 'deleted-' + identifier + '@example.invalid'
        session.execute(update(beta.BetaSignupInvitation).where(beta.BetaSignupInvitation.invitation_id == identifier)
                        .values(email=replacement))
        session.execute(update(beta.BetaInvitation).where(beta.BetaInvitation.id == identifier)
                        .values(email=replacement, revoked_at=now, redeemed_by=None))
    session.execute(update(beta.BetaInvitation).where(beta.BetaInvitation.created_by == target.id).values(created_by=None))
    session.execute(update(beta.BetaSignupLink).where(beta.BetaSignupLink.redeemed_by == target.id)
                    .values(redeemed_by=None, redeemed_at=None, revoked_at=now,
                            assigned_email='deleted-' + target.id + '@example.invalid'))
    for column in (beta.BetaSignupLink.created_by, beta.BetaSignupLink.assigned_by):
        session.execute(update(beta.BetaSignupLink).where(column == target.id).values({column.key: None}))
    target.password_hash = None


def _purge_private_work(session, settings, target, now, control):
    """Erase private notebook bodies even when older work references them."""
    from . import notebook, notebook_trash, notebook_publication_lifecycle, publication_screening_jobs
    from .bounty_models import BountyTask, BountyTerms, BountySubmission, BountyDecision, BountyAward
    from .bounty_allowance import Event
    from . import bounty_allowance
    # Import archives and source metadata are private copies, not publication
    # records. Removing the account also removes those recoverable copies.
    session.execute(delete(notebook.NotebookImport).where(notebook.NotebookImport.author_id == target.id))
    # The caller holds control→account; note identities precede publications.
    for note in session.scalars(select(notebook.NotebookNote).where(
            notebook.NotebookNote.author_id == target.id)
            .order_by(notebook.NotebookNote.id).with_for_update()):
        revision = notebook.NotebookRevision
        revisions = session.execute(select(revision.id, revision.revision, revision.content_sha256).where(
            revision.note_id == note.id)).all()
        latest = next((row for row in revisions if row.revision == note.latest_revision), None)
        if latest is None and note.latest_revision > 0:
            raise HTTPException(409, 'A draft has inconsistent history. Contact support before deleting this account.')
        public = set(session.scalars(select(revision.id).join(notebook.NotebookPublication,
            notebook.NotebookPublication.revision_id == revision.id).where(revision.note_id == note.id,
                notebook.publication_screening.published_history_clause(
                    allow_development=not settings.production and settings.allow_self_review))))
        private = [row.id for row in revisions if row.id not in public]
        publications = list(session.scalars(select(notebook.NotebookPublication).where(
            notebook.NotebookPublication.revision_id.in_(private))
            .order_by(notebook.NotebookPublication.id).with_for_update()))
        for publication in publications:
            if publication.decision is None:
                notebook_publication_lifecycle.cancel(session, publication, now=now, key=str(uuid4()),
                    commitment=notebook._hash({'action': 'delete-account', 'user_id': target.id,
                                               'publication_id': publication.id}))
        publication_screening_jobs.cancel_publications(session, [row.id for row in publications],
            control=control, now=now, erase_results=True)
        notebook_trash.purge_revisions(session, note, private)
        note.source_metadata = None
        # A pre-upgrade permanent deletion can leave frozen review copies after
        # its original revision row is gone. Purge them without reviving the note
        # or replacing its durable deletion receipt.
        if note.latest_revision == 0:
            continue
        if public:
            note.latest_revision = max(row.revision for row in revisions if row.id in public)
        else:
            old = notebook_trash.active(session, note.id)
            if old:
                old.restored_at = now
                session.flush()
            session.add(notebook_trash.NotebookDeletion(id=str(uuid4()), note_id=note.id, author_id=target.id,
                revision=latest.revision, content_sha256=latest.content_sha256,
                deleted_at=now, idempotency_key=str(uuid4())))
            note.latest_revision = 0
    for task in session.scalars(select(BountyTask).where(BountyTask.owner_id == target.id,
            BountyTask.status == 'draft').order_by(BountyTask.id).with_for_update()):
        if (task.reservation_id or task.policy_id or task.qualified_submission_id or task.reward_points or task.base_reward_points
                or any(session.scalar(select(model.task_id).where(model.task_id == task.id).limit(1))
                       for model in (Event, BountySubmission, BountyDecision, BountyAward))):
            continue
        session.execute(delete(BountyTerms).where(BountyTerms.task_id == task.id))
        task.title = task.summary = ''
        task.background_tags = []
        task.terms_sha256 = bounty_allowance.digest({})
        task.scope = 1
        task.status = 'deleted'
        task.version += 1
        task.updated_at = now


def erase(session, settings, target, now, *, control):
    if target.id in beta.reviewer_ids(settings):
        raise HTTPException(403, 'Remove this account’s configured reviewer or administrator role before deleting it.')
    if deleted_handle(target.handle):
        raise HTTPException(410, 'This account was already deleted.')
    _remove_credentials(session, target, now)
    _purge_private_work(session, settings, target, now, control)
    for model in (beta.BetaMembership, beta.AccountState):
        session.execute(delete(model).where(model.user_id == target.id))
    # Retain operational receipts without their former account association.
    # Published authorship/reviews are not rewritten: those FKs require a tombstone.
    for column in (beta.AccessEvent.user_id, beta.AccessEvent.actor_id):
        session.execute(update(beta.AccessEvent).where(column == target.id).values({column.key: None}))
    session.flush()
    retained = _refs(session, target.id)
    if retained:
        target.handle = DELETED_PREFIX + uuid4().hex[:22]
        session.add(beta.AccountState(user_id=target.id, suspended_at=now, reason='Account deleted.'))
    else:
        session.delete(target)
    session.flush()
    return 'history_retained' if retained else 'removed'


def expire_legacy_registrations(db, settings, now):
    """Conservatively expire old, inactive, never-admitted legacy accounts.

    New signup flows never create pending accounts. This bounded sweep bridges
    the old workflow; a valid session/proof or any participant history protects
    a row. No admitted or suspended account is automatically deleted.
    """
    if settings.access_mode != 'beta':
        return 0
    from . import unfinished_registration
    from .github_auth import GitHubFlow
    from .account_moderation import AccountModerationEvent
    with db.transaction() as session:
        identifiers = list(session.scalars(select(User.id).where(
            User.created_at <= now - 7 * 86400,
            ~User.handle.startswith(DELETED_PREFIX, autoescape=True),
            User.id.not_in(beta.reviewer_ids(settings)),
            User.id.not_in(unfinished_registration.discarded_ids()),
            User.id.not_in(select(beta.BetaMembership.user_id)),
            User.id.not_in(select(beta.AccountState.user_id)),
            User.id.not_in(select(beta.VerifiedMailbox.user_id)),
            User.id.not_in(select(AccountModerationEvent.user_id)),
            # Filter retained history before LIMIT; otherwise the same oldest
            # 100 protected accounts permanently starve all later candidates.
            *(~query.exists() for query in unfinished_registration.history_queries(User.id)),
            User.id.not_in(select(LoginSession.user_id).where(LoginSession.user_id.is_not(None), LoginSession.expires_at > now)))
            .order_by(User.created_at, User.id).limit(100)))
    count = 0
    for identifier in identifiers:
        with db.transaction(write=True) as session:
            from .publication_screening_jobs import lock_for_cancellation
            control = lock_for_cancellation(session)
            target = beta.lock_user(session, identifier)
            if target is None or deleted_handle(target.handle) or target.id in beta.reviewer_ids(settings):
                continue
            if any(session.get(model, identifier) is not None for model in (beta.BetaMembership, beta.AccountState, beta.VerifiedMailbox)):
                continue
            if (session.scalar(select(1).select_from(LoginSession).where(LoginSession.user_id == identifier, LoginSession.expires_at > now).limit(1))
                    or session.scalar(select(1).select_from(beta.MailboxVerification).where(beta.MailboxVerification.user_id == identifier, beta.MailboxVerification.expires_at > now).limit(1))
                    or session.scalar(select(1).select_from(GitHubFlow).where(GitHubFlow.original_user_id == identifier, GitHubFlow.expires_at > now).limit(1))
                    or session.scalar(select(1).select_from(AccountModerationEvent).where(AccountModerationEvent.user_id == identifier).limit(1))):
                continue
            try:
                unfinished_registration.check_unused(session, identifier)
            except HTTPException:
                continue
            result = erase(session, settings, target, now, control=control)
            session.add(beta.AccessEvent(id=str(uuid4()), user_id=None, actor_id=None,
                action='unused_registration_expired', created_at=now,
                details={'target': identifier, 'retention': result, 'inactive_days': 7}))
            count += 1
    return count


def register_routes(app, db, settings, clock, identity, account_for, throttle):
    def browser(request):
        if 'authorization' in request.headers:
            raise HTTPException(403, 'Use your browser account to delete an account.')

    def commitment(target_id, body):
        return mac(settings.secret, 'account-deletion-v1', json.dumps(
            [target_id, body.expected_handle], separators=(',', ':')).encode())

    def recent(record):
        if record.authenticated_at is None or not clock() - RECENT_SECONDS <= record.authenticated_at <= clock():
            raise HTTPException(409, 'Sign out and sign in again, then return here to confirm deletion.')

    def response(result, request_id, *, own=False):
        value = JSONResponse({'deleted': True, 'retention': result, 'receipt_id': request_id})
        # The opaque cookie is already revoked in the database. Leave its bytes
        # until the next session read so a lost response can retry only this
        # exact terminal receipt. It cannot authenticate another operation.
        return value

    @app.post('/api/auth/account/delete')
    def own_delete(body: DeleteInput, request: Request):
        browser(request)
        throttle(request, 'account-delete', 10, 3600)
        raw = request.cookies.get(settings.cookie_name, '')
        supplied = request.headers.get('x-csrf-token', '')
        if not raw or not raw.isascii() or len(raw) > 128 or not supplied.isascii() or not hmac.compare_digest(
                supplied, mac(settings.secret, 'csrf-v1', raw.encode('ascii'))):
            raise HTTPException(403, 'Your session changed. Refresh and try again.')
        key = str(body.request_id)
        with db.transaction(write=True) as session:
            old = session.get(beta.AccessEvent, key)
            if old is not None:
                details = old.details
                if (old.action == ACTION and details.get('mode') == 'self'
                        and hmac.compare_digest(details.get('credential', ''), token_hash(raw))
                        and hmac.compare_digest(details.get('commitment', ''), commitment(details.get('target'), body))):
                    return response(details['retention'], key, own=True)
                raise HTTPException(409, 'This deletion request ID was already used.')
            from .publication_screening_jobs import lock_for_cancellation
            account_for(request, session)
            control = lock_for_cancellation(session)
            actor = account_for(request, session, mutation=True)
            recent(identity(request, session, mutation=True))
            if actor.handle != body.expected_handle:
                raise HTTPException(409, 'The signed-in account changed. Read it again before deleting.')
            target_id = actor.id
            result = erase(session, settings, actor, clock(), control=control)
            session.add(beta.AccessEvent(id=key, user_id=None, actor_id=None, action=ACTION,
                created_at=clock(), details={'mode': 'self', 'target': target_id, 'retention': result,
                    'credential': token_hash(raw), 'commitment': commitment(target_id, body)}))
            return response(result, key, own=True)

    @app.post('/api/access/accounts/{user_id}/delete')
    def admin_delete(user_id: UUID, body: DeleteInput, request: Request):
        browser(request)
        with db.transaction() as session:
            actor_id = account_for(request, session).id
        throttle(request, 'account-delete-admin', 20, 3600, account_id=actor_id)
        target_id, key = str(user_id), str(body.request_id)
        with db.transaction(write=True) as session:
            from .publication_screening_jobs import lock_for_cancellation
            control = lock_for_cancellation(session)
            for identifier in sorted({actor_id, target_id}):
                beta.lock_user(session, identifier)
            actor = account_for(request, session, mutation=True)
            beta.require_access(session, settings, actor, clock())
            if actor.id != actor_id or not beta.is_admin(settings, actor) or actor.id == target_id:
                raise HTTPException(403, 'An administrator must delete another account.')
            recent(identity(request, session, mutation=True))
            digest = commitment(target_id, body)
            old = session.get(beta.AccessEvent, key)
            if old:
                if (old.action == ACTION and old.actor_id == actor.id and old.details.get('mode') == 'admin'
                        and old.details.get('commitment') == digest):
                    return response(old.details['retention'], key)
                raise HTTPException(409, 'This deletion request ID was already used.')
            target = session.get(User, target_id, populate_existing=True)
            if target is None:
                raise HTTPException(404, 'Account not found.')
            if target.handle != body.expected_handle:
                raise HTTPException(409, 'The account changed. Read it again before deleting.')
            result = erase(session, settings, target, clock(), control=control)
            session.add(beta.AccessEvent(id=key, user_id=None, actor_id=actor.id, action=ACTION,
                created_at=clock(), details={'mode': 'admin', 'target': target_id,
                    'commitment': digest, 'retention': result}))
            return response(result, key)
