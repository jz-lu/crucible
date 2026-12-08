"""Email-verified beta applications, reviewer decisions and a durable mail outbox."""
import asyncio
from contextlib import asynccontextmanager, suppress
import hmac
import secrets
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from . import beta_access as beta
from .db import Base, User
from .invitations import invitation_data, invitation_token
from .security import token_hash
from .account_identity import display_handle
from .mail_delivery import DeliveryUnavailable, send_join_code, send_join_notification, send_join_decline, send_invitation


class JoinRequest(Base):
    __tablename__ = "beta_join_requests"
    __table_args__ = (Index('uq_verified_join_email', 'email', unique=True,
                           sqlite_where=text('verified_at IS NOT NULL'), postgresql_where=text('verified_at IS NOT NULL')),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), index=True)
    institution: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(120))
    about: Mapped[str] = mapped_column(Text, default='', server_default=text("''"))
    created_at: Mapped[float] = mapped_column(Float, index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    code_mac: Mapped[str] = mapped_column(String(64))
    code_expires_at: Mapped[float] = mapped_column(Float)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    send_count: Mapped[int] = mapped_column(Integer, default=0)
    last_send_key: Mapped[str] = mapped_column(String(36))
    last_sent_at: Mapped[float] = mapped_column(Float)
    verified_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    reviewed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    invitation_id: Mapped[str | None] = mapped_column(ForeignKey('beta_invitations.id'), nullable=True)


class JoinNotification(Base):
    __tablename__ = "beta_join_notifications"
    __table_args__ = (Index('uq_join_notification_recipient', 'request_id', 'kind', 'recipient', unique=True),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(ForeignKey('beta_join_requests.id'), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    recipient: Mapped[str] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(String(16), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[float] = mapped_column(Float)
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attempted_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class ApplicationInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    request_id: UUID
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    institution: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=120)
    about: str = Field(default='', max_length=2000)
    _email = field_validator('email')(beta.normalize_email)


class VerifyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=r'^[0-9]{8}$')


class ResendInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: str = Field(pattern=r'^(approve|decline)$')


def code_mac(settings, identifier, code):
    return beta._code_mac(settings, identifier, 'join-request', code)


def existing_email_result(session,settings,email,now):
    """Only call after proving this mailbox; never disclose status on create."""
    mailbox = session.scalar(select(beta.VerifiedMailbox).where(beta.VerifiedMailbox.email == email))
    if mailbox:
        user = session.get(User,mailbox.user_id)
        access = beta.access_payload(session,settings,user)
        if access['allowed']:
            return {'status':'already_member','next_action':'sign_in',
                'message':'This email already belongs to an account with beta access. Sign in to your existing account. Use Forgot your password? on the sign-in form if you need help.'}
        return {'status':'access_unavailable','next_action':'contact_support',
            'message':'This email already belongs to an account, but its beta access is not active. Contact support@crucible.fail for help; another join request will not restore access.'}
    previous = session.scalar(select(JoinRequest).where(JoinRequest.email == email,JoinRequest.verified_at.is_not(None)))
    # A direct invitation can arrive while the original request is still pending.
    # Prefer any usable invitation over an older request/expired invitation.
    invitations = session.scalars(select(beta.BetaInvitation).where(beta.BetaInvitation.email == email)
        .order_by(beta.BetaInvitation.created_at.desc(),beta.BetaInvitation.id.desc()).limit(100)).all()
    choices = [(invitation,invitation_data(session,invitation,None,now)['status']) for invitation in invitations]
    for invitation,status in choices:
        if status != 'available':
            continue
        raw = invitation_token(session,settings,invitation)
        result = {'status':'already_invited','next_action':'check_invitation','expires_at':invitation.expires_at,
            'message':'This email has already been invited to Crucible. Open the invitation email to create your account. If you haven’t received it, check your spam folder or email us at support@crucible.fail.'}
        # New invitation formats are recoverable; legacy random tokens remain
        # email-only. This is disclosed only to the verified mailbox owner.
        if token_hash(raw) == invitation.token_hash:
            result.update(next_action='open_invitation',invitation_url=settings.origins[0]+'/#join?token='+raw)
        return result
    if previous and previous.status == 'declined':
        return {'status':'declined','next_action':'contact_support',
            'message':'A request for this email has already been reviewed and declined. We cannot offer beta access at this time. Contact support@crucible.fail if you have a question; submitting again will not create another request.'}
    if choices:
        status = choices[0][1]
        if status == 'expired':
            return {'status':'invitation_expired','next_action':'contact_support',
                'message':'This email was invited, but the invitation has expired. Ask your inviter or support@crucible.fail to renew it. You do not need to submit another join request.'}
        return {'status':'invitation_unavailable','next_action':'contact_support',
            'message':'This email already has an invitation or account that cannot currently be used. Contact your inviter or support@crucible.fail for help instead of submitting another request.'}
    if previous:
        if previous.status == 'approved':
            return {'status':'already_invited','next_action':'contact_support',
                'message':'Your request for this email was already approved. Contact support@crucible.fail to recover your invitation; another request is not needed.'}
        return {'status':'already_pending','next_action':'wait',
            'message':'A request for this email is already pending review. No duplicate request was created. We will email you when a reviewer makes a decision; you do not need to submit again.'}
    return None


def notification_recipients(session, settings):
    reviewers = getattr(settings, 'access_admin_ids', ())
    query = (select(beta.VerifiedMailbox.email).join(User, User.id == beta.VerifiedMailbox.user_id)
             .join(beta.BetaMembership, beta.BetaMembership.user_id == User.id)
             .outerjoin(beta.AccountState, beta.AccountState.user_id == User.id)
             .where(User.id.in_(reviewers), beta.BetaMembership.status == 'active', beta.AccountState.suspended_at.is_(None)))
    return sorted(set(session.scalars(query)) | set(getattr(settings, 'join_request_notify_emails', ('support@crucible.fail',))))


def enqueue(session, row, kind, recipients, now):
    for email in recipients:
        session.add(JoinNotification(id=str(uuid4()), request_id=row.id, kind=kind, recipient=email,
                                     status='pending', attempts=0, available_at=now))


def dispatch_one(db, settings, clock):
    """At-least-once notification delivery with bounded leases and retries."""
    now, lease = clock(), str(uuid4())
    with db.transaction(write=True) as session:
        session.execute(update(JoinNotification).where(JoinNotification.status == 'sending',
            JoinNotification.available_at <= now, JoinNotification.attempts >= 3).values(status='failed'))
        item = session.scalar(select(JoinNotification).where(
            or_(JoinNotification.status == 'pending', JoinNotification.status == 'sending'),
            JoinNotification.available_at <= now, JoinNotification.attempts < 3)
            .order_by(JoinNotification.available_at, JoinNotification.id).limit(1).with_for_update(skip_locked=True))
        if item is None:
            return False
        item.status, item.lease_id, item.attempted_at = 'sending', lease, now
        item.attempts += 1
        item.available_at = now + 120
        row = session.get(JoinRequest, item.request_id)
        if item.kind == 'reviewer' and item.recipient not in notification_recipients(session,settings):
            item.status = 'cancelled'
            return True
        identifier, recipient, kind = item.id, item.recipient, item.kind
        values = {key:getattr(row, key) for key in ('id','name','email','institution','role','about','invitation_id','reviewed_by')}
        if kind == 'approved':
            invitation = session.get(beta.BetaInvitation, row.invitation_id)
            if beta.invitation_status(invitation, now) != 'available':
                item.status = 'cancelled'
                return True
            inviter = session.get(User, row.reviewed_by)
            values.update(handle=inviter.handle, expires_at=invitation.expires_at,
                url=settings.origins[0] + '/#join?token=' + beta._signup_token(settings, 'reviewer-invitation', invitation.id, 'cri_'))
    outcome = 'sent'
    try:
        if kind == 'reviewer':
            send_join_notification(settings, recipient, values)
        elif kind == 'approved':
            send_invitation(settings, recipient, values['handle'], values['url'], values['expires_at'])
        else:
            send_join_decline(settings, recipient)
    except DeliveryUnavailable:
        outcome = 'failed'
    with db.transaction(write=True) as session:
        item = session.scalar(select(JoinNotification).where(JoinNotification.id == identifier).with_for_update())
        if item.lease_id == lease:
            item.status = 'pending' if outcome == 'failed' and item.attempts < 3 else outcome
            item.available_at = clock() + 60 * item.attempts
            if kind == 'approved':
                attempt = session.get(beta.BetaInvitationDelivery, values['invitation_id'])
                attempt.status = outcome
    return True


def install_worker(app, db, settings, clock):
    # No extra paid service. Retained rows recover after restarts; leases allow
    # old/new deployment overlap without two workers claiming one email at once.
    original = app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(application):
        async with original(application):
            async def run():
                while True:
                    try:
                        did_work = await asyncio.to_thread(dispatch_one, db, settings, clock)
                    except Exception:
                        # No recipients, form content or transport diagnostics in logs.
                        import logging
                        logging.getLogger(__name__).warning('Join-request notification worker could not complete a cycle.')
                        did_work = False
                    await asyncio.sleep(0.5 if did_work else 10)
            task = asyncio.create_task(run()) if settings.mail_backend != 'disabled' else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
    app.router.lifespan_context = lifespan
    return app


def register_routes(app, db, settings, clock, identity, account_for, throttle):
    def reviewer(session, request, mutation=False):
        user = account_for(request, session, mutation=mutation)
        beta.require_access(session, settings, user, clock(), mutation=mutation)
        if not beta.can_invite(settings, user):
            raise HTTPException(403, 'Admin permission is required.')
        return user

    def request_row(session, identifier, lock=False):
        query = select(JoinRequest).where(JoinRequest.id == identifier)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        row = session.scalar(query)
        if row is None:
            raise HTTPException(404, 'Request not found.')
        return row

    def verify_receipt(row):
        return {'status': 'verification_requested', 'request_id':row.id,
                'message':'Check your email for an eight-digit code. Verify it here to send your request to our reviewers.'}

    def send_code(identifier, recipient, code):
        try:
            send_join_code(settings, recipient, code)
        except DeliveryUnavailable:
            raise HTTPException(503, 'We could not confirm the verification email was sent. Wait a minute, then use Resend code.') from None

    @app.post('/api/access/join-requests')
    def create(body: ApplicationInput, request: Request):
        throttle(request, 'join-request-create', 5, 3600)
        throttle(request, 'join-request-email', 3, 3600, extra=body.email)
        identifier = str(body.request_id)
        with db.transaction(write=True) as session:
            identity(request, session, mutation=True)
            row = session.get(JoinRequest, identifier)
            if row:
                if any(getattr(row, key) != getattr(body, key) for key in ('name','email','institution','role','about')):
                    raise HTTPException(409, 'This request ID was already used. Retry the original request.')
                return verify_receipt(row)
            if settings.mail_backend == 'disabled':
                raise HTTPException(503, 'Email verification is unavailable. Contact support@crucible.fail.')
            now, code = clock(), f'{secrets.randbelow(100_000_000):08d}'
            row = JoinRequest(id=identifier, name=body.name, email=body.email, institution=body.institution, role=body.role, about=body.about,
                created_at=now, status='unverified', code_mac=code_mac(settings, identifier, code), code_expires_at=now+600,
                failed_attempts=0, send_count=1, last_send_key=identifier, last_sent_at=now)
            try:
                with session.begin_nested():
                    session.add(row)
                    session.flush()
            except IntegrityError:
                existing = session.get(JoinRequest,identifier)
                if existing and all(getattr(existing,key) == getattr(body,key) for key in ('name','email','institution','role','about')):
                    return verify_receipt(existing)
                raise HTTPException(409,'This request ID was already used. Retry the original request.') from None
        send_code(identifier, body.email, code)
        return verify_receipt(row)

    @app.post('/api/access/join-requests/{request_id}/resend')
    def resend(request_id: str, body: ResendInput, request: Request):
        throttle(request, 'join-request-resend', 10, 3600)
        with db.transaction(write=True) as session:
            identity(request, session, mutation=True)
            row = request_row(session, request_id, True)
            if row.last_send_key == str(body.request_id):
                return verify_receipt(row)
            if row.status != 'unverified' or row.failed_attempts >= 10:
                raise HTTPException(409, 'Start a new request if you still need to verify your email.')
            if clock() < row.last_sent_at + 60 or row.send_count >= 5:
                raise HTTPException(429, 'Wait before requesting another code, or contact support@crucible.fail.', headers={'Retry-After':'60'})
            code = f'{secrets.randbelow(100_000_000):08d}'
            row.code_mac, row.code_expires_at = code_mac(settings, row.id, code), clock()+600
            row.send_count += 1
            row.last_sent_at, row.last_send_key = clock(), str(body.request_id)
            recipient = row.email
        send_code(request_id, recipient, code)
        return verify_receipt(row)

    @app.post('/api/access/join-requests/{request_id}/verify')
    def verify(request_id: str, body: VerifyInput, request: Request):
        throttle(request, 'join-request-verify', 20, 3600)
        failure, result, verified_email = None, None, None
        try:
            with db.transaction(write=True) as session:
                identity(request, session, mutation=True)
                row = request_row(session, request_id, True)
                valid = row.failed_attempts < 10 and row.code_expires_at > clock() and hmac.compare_digest(row.code_mac, code_mac(settings, row.id, body.code))
                if not valid:
                    row.failed_attempts += 1
                    failure = HTTPException(403, 'The code is invalid or expired. Request another code if needed.')
                else:
                    verified_email = row.email
                    result = existing_email_result(session,settings,row.email,clock())
                    if row.verified_at is None and row.status == 'unverified':
                        if result:
                            row.status = 'duplicate'
                        else:
                            row.status, row.verified_at = 'pending', clock()
                            enqueue(session, row, 'reviewer', notification_recipients(session, settings), clock())
                    if result is None:
                        result = {'status':'received','next_action':'wait',
                            'message':f'Your request has been received. We will email you at {row.email} after review.'}
            if failure:
                raise failure
        except IntegrityError:
            # A concurrent verified request for this same mailbox won. No second
            # queue entry or notification exists; the original stays authoritative.
            if verified_email is None:
                raise
            with db.transaction() as session:
                result = existing_email_result(session,settings,verified_email,clock())
        return result or {'status':'already_pending','next_action':'wait',
            'message':'A request for this email is already pending review. We will email you after review; no duplicate request was created.'}

    def data(session, row):
        actor = session.get(User, row.reviewed_by) if row.reviewed_by else None
        invitation = session.get(beta.BetaInvitation, row.invitation_id) if row.invitation_id else None
        notifications = session.scalars(select(JoinNotification).where(JoinNotification.request_id == row.id)).all()
        return {key:getattr(row,key) for key in ('id','name','email','institution','role','about','created_at','verified_at','status','reviewed_at','invitation_id')} | {
            'reviewed_by':display_handle(actor.handle) if actor else None,
            'invitation_status':beta.invitation_status(invitation, clock()) if invitation else None,
            'joined_at':invitation.redeemed_at if invitation else None,
            'notifications':{'pending':sum(item.status in {'pending','sending'} for item in notifications),
                             'failed':sum(item.status == 'failed' for item in notifications),
                             'sent':sum(item.status == 'sent' for item in notifications)}}

    @app.get('/api/access/join-requests')
    def queue(request: Request, status: str = Query('pending', pattern=r'^(pending|approved|declined)$'),
              limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
        with db.transaction() as session:
            reviewer(session, request)
            rows = session.scalars(select(JoinRequest).where(JoinRequest.status == status, JoinRequest.verified_at.is_not(None))
                .order_by(JoinRequest.created_at, JoinRequest.id).offset(offset).limit(limit+1)).all()
            return {'requests':[data(session,row) for row in rows[:limit]], 'next_offset':offset+limit if len(rows)>limit else None}

    @app.post('/api/access/join-requests/{request_id}/decision')
    def decision(request_id: str, body: DecisionInput, request: Request):
        with db.transaction() as session:
            actor_id = reviewer(session, request, True).id
        throttle(request, 'join-request-decision', 100, 3600, account_id=actor_id)
        with db.transaction(write=True) as session:
            actor = reviewer(session, request, True)
            if actor.id != actor_id:
                raise HTTPException(403, 'Your session changed. Refresh and try again.')
            row = request_row(session, request_id, True)
            outcome = 'approved' if body.decision == 'approve' else 'declined'
            if row.status in {'approved','declined'}:
                if row.status != outcome:
                    raise HTTPException(409, 'Another reviewer has already decided this request. Refresh the queue.')
                return {'request':data(session,row), 'replayed':True}
            if row.status != 'pending' or row.verified_at is None:
                raise HTTPException(409, 'Only verified pending requests can be reviewed.')
            row.status, row.reviewed_by, row.reviewed_at = outcome, actor.id, clock()
            if outcome == 'approved':
                identifier = str(uuid5(NAMESPACE_URL, 'crucible/join-request/' + row.id))
                raw = beta._signup_token(settings, 'reviewer-invitation', identifier, 'cri_')
                invitation, _ = beta.create_invitation(session, settings, row.email, clock(), actor_id=actor.id,
                    _token=raw, _identifier=identifier)
                session.flush()
                row.invitation_id = invitation.id
                session.add(beta.BetaInvitationDelivery(id=identifier, invitation_id=identifier, status='sending', created_at=clock()))
            enqueue(session, row, outcome, [row.email], clock())
            session.flush()
            beta._event(session, None, actor.id, 'join_request_' + outcome, clock(), request_id=row.id)
            return {'request':data(session,row)}

    @app.post('/api/access/join-requests/{request_id}/retry-notifications')
    def retry_notifications(request_id: str, request: Request):
        with db.transaction(write=True) as session:
            reviewer(session, request, True)
            row = request_row(session, request_id, True)
            for notification in session.scalars(select(JoinNotification).where(
                    JoinNotification.request_id == row.id, JoinNotification.status == 'failed').with_for_update()):
                notification.status, notification.attempts, notification.available_at = 'pending', 0, clock()
            return {'request':data(session,row)}
