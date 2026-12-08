"""Account-owned reviewer invitations; mail is never sent inside a transaction."""
from .account_identity import display_handle
from uuid import UUID, uuid4

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from . import beta_access as beta
from .db import User
from .mail_delivery import DeliveryUnavailable, send_invitation
from .security import token_hash


class SendInput(beta.InviteInput):
    request_id: UUID


class ResendInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class AssignInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    _email = field_validator('email')(beta.normalize_email)


def invitation_token(session, settings, row):
    source = session.get(beta.BetaSignupInvitation, row.id)
    if source:
        return beta.signup_invitation_token(settings, source.signup_link_id, row)
    return beta._signup_token(settings, 'reviewer-invitation', row.id, 'cri_')


def delivery_data(delivery, now):
    if delivery is None:
        return None
    return {"status": "unknown" if delivery.status == "sending" and now >= delivery.created_at + 60 else delivery.status,
            "attempted_at": delivery.created_at}


def invitation_data(session, invitation, delivery, now):
    joined = session.get(User, invitation.redeemed_by) if invitation.redeemed_by else None
    status = beta.invitation_status(invitation,now)
    source = session.get(beta.BetaSignupInvitation,invitation.id)
    if source and invitation.redeemed_at is None:
        parent = session.get(beta.BetaSignupLink,source.signup_link_id)
        if parent and beta.signup_link_status(parent,now) != 'available':
            status = beta.signup_link_status(parent,now)
    return {"id": invitation.id, "email": invitation.email, "created_at": invitation.created_at,
            "expires_at": invitation.expires_at, "status": status,
            "joined_at": invitation.redeemed_at, "joined_handle": display_handle(joined.handle if joined else None),
            "delivery": delivery_data(delivery, now)}


def register_routes(app, db, settings, clock, account_for, throttle):
    def inviter(session, request, mutation=False):
        user = account_for(request, session, mutation=mutation)
        beta.require_access(session, settings, user, clock(), mutation=mutation)
        if not beta.can_invite(settings, user):
            raise HTTPException(403, "Admin permission is required to invite participants.")
        return user

    def owned(session, actor, identifier, lock=False):
        query = select(beta.BetaInvitation).where(beta.BetaInvitation.id == identifier)
        if not beta.is_admin(settings, actor):
            query = query.where(beta.BetaInvitation.created_by == actor.id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        invitation = session.scalar(query)
        if invitation is None:
            raise HTTPException(404, "Invitation not found.")
        return invitation

    def latest(session, identifier):
        return session.scalar(select(beta.BetaInvitationDelivery)
            .where(beta.BetaInvitationDelivery.invitation_id == identifier)
            .order_by(beta.BetaInvitationDelivery.created_at.desc(), beta.BetaInvitationDelivery.id.desc()).limit(1))

    @app.get("/api/access/invitations")
    def list_invitations(request: Request, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        with db.transaction() as session:
            actor = inviter(session, request)
            query = select(beta.BetaInvitation)
            if not beta.is_admin(settings, actor):
                query = query.where(beta.BetaInvitation.created_by == actor.id)
            rows = session.scalars(query.order_by(beta.BetaInvitation.created_at.desc(), beta.BetaInvitation.id.desc())
                                   .offset(offset).limit(limit + 1)).all()
            return {"invitations": [invitation_data(session, row, latest(session, row.id), clock()) for row in rows[:limit]],
                    "next_offset": offset + limit if len(rows) > limit else None}

    def deliver(identifier, attempt_id, recipient, handle, url, deadline):
        outcome = "sent"
        try:
            send_invitation(settings, recipient, handle, url, deadline)
        except DeliveryUnavailable:
            # The transport may have accepted mail before a connection failed.
            # An explicit resend is allowed; an idempotent retry never sends twice.
            outcome = "failed"
        with db.transaction(write=True) as session:
            attempt = session.get(beta.BetaInvitationDelivery, attempt_id)
            attempt.status = outcome
            row = session.get(beta.BetaInvitation, identifier)
            return {"invitation": invitation_data(session, row, attempt, clock())}

    @app.get('/api/access/invitation-links')
    def list_links(request: Request, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
        with db.transaction() as session:
            inviter(session, request)
            rows = session.scalars(select(beta.BetaSignupLink).where(beta.BetaSignupLink.single_use.is_(True))
                .order_by(beta.BetaSignupLink.created_at, beta.BetaSignupLink.label, beta.BetaSignupLink.id)
                .offset(offset).limit(limit + 1)).all()
            return {'links':[{'id':row.id, 'label':row.label, 'status':beta.signup_link_status(row, clock()),
                             'email':row.assigned_email, 'expires_at':row.expires_at} for row in rows[:limit]],
                    'next_offset':offset+limit if len(rows)>limit else None}

    @app.post('/api/access/invitation-links/{link_id}/assign')
    def assign(link_id: str, body: AssignInput, request: Request):
        with db.transaction() as session:
            account_id = inviter(session, request, True).id
        throttle(request, 'invite-assign', 100, 3600, account_id=account_id)
        with db.transaction(write=True) as session:
            actor = inviter(session, request, True)
            if actor.id != account_id:
                raise HTTPException(403, 'Your session changed. Refresh and try again.')
            link, row, url = beta.assign_signup_link(session, settings, link_id, body.email, clock(), actor_id=actor.id)
            previous = latest(session, row.id)
            if previous:
                return {'invitation':invitation_data(session,row,previous,clock())}
            row.created_by = actor.id
            attempt_id = str(uuid4())
            session.add(beta.BetaInvitationDelivery(id=attempt_id, invitation_id=row.id, status='sending', created_at=clock()))
            identifier, deadline, handle = row.id, link.expires_at, actor.handle
        return deliver(identifier, attempt_id, body.email, handle, url, deadline)

    @app.post("/api/access/invitations/send")
    def send(body: SendInput, request: Request):
        with db.transaction() as session:
            account_id = inviter(session, request, True).id
        throttle(request, "invite-create", 30, 3600, account_id=account_id)
        identifier = str(body.request_id)
        with db.transaction(write=True) as session:
            actor = inviter(session, request, True)
            if actor.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            existing = session.get(beta.BetaInvitation, identifier)
            if existing:
                original = session.get(beta.BetaInvitationDelivery,identifier)
                if (existing.created_by != actor.id or existing.email != body.email
                        or original is None or original.requested_expires_in_days != body.expires_in_days):
                    raise HTTPException(409, "This request was already used with different terms.")
                return {"invitation": invitation_data(session, existing, latest(session, identifier), clock())}
            if session.get(beta.BetaInvitationDelivery, identifier):
                raise HTTPException(409, "This request was already used. Start a new invitation.")
            if getattr(settings, "mail_backend", "disabled") == "disabled":
                raise HTTPException(503, "Invitation email is not configured. Contact the operator.")
            now = clock()
            link = None
            if body.expires_in_days == 7:
                # Claim one unused pool entry without blocking other reviewers.
                # SQLite write transactions serialize this selection instead.
                link = session.scalar(select(beta.BetaSignupLink).where(
                    beta.BetaSignupLink.single_use.is_(True), beta.BetaSignupLink.assigned_email.is_(None),
                    beta.BetaSignupLink.revoked_at.is_(None), beta.BetaSignupLink.redeemed_at.is_(None))
                    .order_by(beta.BetaSignupLink.created_at, beta.BetaSignupLink.label, beta.BetaSignupLink.id)
                    .limit(1).with_for_update(skip_locked=True))
            if link:
                _, row, url = beta.assign_signup_link(session, settings, link.id, body.email, now,
                    actor_id=actor.id, _invitation_id=identifier)
                row.created_by = actor.id
            else:
                raw = beta._signup_token(settings, "reviewer-invitation", identifier, "cri_")
                row, url = beta.create_invitation(session, settings, body.email, now, actor_id=actor.id,
                    expires_in_days=body.expires_in_days, _token=raw, _identifier=identifier)
            session.flush()
            session.add(beta.BetaInvitationDelivery(id=identifier, invitation_id=identifier, status="sending", created_at=clock(),
                                                   requested_expires_in_days=body.expires_in_days))
            handle, deadline = actor.handle, row.expires_at
        return deliver(identifier, identifier, body.email, handle, url, deadline)

    @app.post("/api/access/invitations/{invitation_id}/resend")
    def resend(invitation_id: str, body: ResendInput, request: Request):
        with db.transaction() as session:
            account_id = inviter(session, request, True).id
        throttle(request, "invite-resend", 10, 3600, account_id=account_id)
        attempt_id = str(body.request_id)
        with db.transaction(write=True) as session:
            actor = inviter(session, request, True)
            if actor.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            row = owned(session, actor, invitation_id)
            source = session.get(beta.BetaSignupInvitation,row.id)
            if source:
                parent = session.scalar(select(beta.BetaSignupLink).where(beta.BetaSignupLink.id == source.signup_link_id)
                    .with_for_update().execution_options(populate_existing=True))
                if beta.signup_link_status(parent,clock()) != 'available':
                    raise beta.invitation_error(beta.signup_link_status(parent,clock()))
            row = owned(session, actor, invitation_id, True)
            prior = session.get(beta.BetaInvitationDelivery, attempt_id)
            if prior:
                if prior.invitation_id != row.id:
                    raise HTTPException(409, "This resend request was already used for another invitation.")
                return {"invitation": invitation_data(session, row, prior, clock())}
            if beta.invitation_status(row, clock()) != "available":
                raise beta.invitation_error(beta.invitation_status(row, clock()))
            last = latest(session, row.id)
            raw = invitation_token(session, settings, row)
            # Legacy/operator invitations have random unrecoverable tokens.
            if not last or token_hash(raw) != row.token_hash:
                raise HTTPException(409, "This invitation cannot be resent here. Create a new invitation.")
            if clock() < last.created_at + 60:
                raise HTTPException(429, "Wait before resending this invitation.", headers={"Retry-After": "60"})
            count = session.scalar(select(func.count()).select_from(beta.BetaInvitationDelivery)
                                   .where(beta.BetaInvitationDelivery.invitation_id == row.id))
            if count >= 10:
                raise HTTPException(429, "This invitation has reached its email limit.")
            session.add(beta.BetaInvitationDelivery(id=attempt_id, invitation_id=row.id, status="sending", created_at=clock()))
            recipient, handle, deadline = row.email, actor.handle, row.expires_at
            url = settings.origins[0] + "/#join?token=" + raw
        return deliver(invitation_id, attempt_id, recipient, handle, url, deadline)

    @app.post('/api/access/invitations/{invitation_id}/renew')
    def renew(invitation_id: str, body: ResendInput, request: Request):
        with db.transaction() as session:
            account_id = inviter(session, request, True).id
        throttle(request, 'invite-renew', 30, 3600, account_id=account_id)
        attempt_id = str(body.request_id)
        with db.transaction(write=True) as session:
            actor = inviter(session, request, True)
            if actor.id != account_id:
                raise HTTPException(403, 'Your session changed. Refresh and try again.')
            row = owned(session, actor, invitation_id)
            # Match redemption's parent-before-child lock order.
            source = session.get(beta.BetaSignupInvitation, row.id)
            parent = None
            if source:
                parent = session.scalar(select(beta.BetaSignupLink).where(beta.BetaSignupLink.id == source.signup_link_id)
                    .with_for_update().execution_options(populate_existing=True))
            row = owned(session, actor, invitation_id, True)
            previous = session.get(beta.BetaInvitationRenewal, attempt_id)
            if previous:
                if previous.invitation_id != row.id or previous.actor_id != actor.id:
                    raise HTTPException(409, 'This renewal request was already used.')
                return {'invitation':invitation_data(session,row,latest(session,row.id),clock()), 'replayed':True}
            if session.get(beta.BetaInvitationDelivery, attempt_id):
                raise HTTPException(409, 'This request ID was already used.')
            if row.redeemed_at is not None or row.revoked_at is not None or row.failed_attempts >= beta.MAX_CODE_FAILURES:
                raise HTTPException(409, 'Used, revoked or verification-locked invitations cannot be renewed.')
            if parent and (not parent.single_use or parent.revoked_at is not None or parent.redeemed_at is not None):
                raise HTTPException(409, 'This signup campaign cannot be renewed as an individual invitation.')
            raw = invitation_token(session, settings, row)
            if token_hash(raw) != row.token_hash or latest(session,row.id) is None:
                raise HTTPException(409, 'Create a new invitation for this older link.')
            now, deadline = clock(), clock()+beta.INVITATION_SECONDS
            # Do not reset failed guesses, verification codes or send budgets.
            row.expires_at = deadline
            if parent:
                parent.expires_at = deadline
            session.add(beta.BetaInvitationRenewal(id=attempt_id, invitation_id=row.id, actor_id=actor.id, created_at=now, expires_at=deadline))
            session.add(beta.BetaInvitationDelivery(id=attempt_id, invitation_id=row.id, status='sending', created_at=now))
            beta._event(session,None,actor.id,'invitation_renewed',now,invitation_id=row.id,expires_at=deadline)
            recipient, handle = row.email, actor.handle
            url = settings.origins[0] + '/#join?token=' + raw
        return deliver(invitation_id,attempt_id,recipient,handle,url,deadline)
