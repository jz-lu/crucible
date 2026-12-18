"""Explicit beta membership, recipient-bound invitations, and mailbox proof.

An invitation never changes identity: it grants access to the authenticated
account only after separate mailbox verification. All stored credentials are
hashes; account IDs and existing contribution ownership remain unchanged.
"""
import base64
import hashlib
import hmac
import math
import logging
import re
import secrets
import time
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, JSON, String, UniqueConstraint, and_, delete, false, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, LoginSession, User
from .mail_delivery import DeliveryUnavailable, send_verification
from .security import token_hash
from .account_identity import DELETED_PREFIX, deleted_handle

INVITATION_SECONDS = 7 * 86400
VERIFICATION_SECONDS = 600
MAX_CODE_FAILURES = 10
MAX_CODE_SENDS = 10
RESEND_SECONDS = 60
# This deliberately public window is separate from every private invitation and
# launch link. Creating it requires the trusted operator command; reads never
# create, renew or reopen it.
PUBLIC_SIGNUP_ID = "6a38893a-bd65-45f6-8b44-80a3d7fc5bd7"
_INVITATION = re.compile(r"^cri_[A-Za-z0-9_-]{43}$")
_SIGNUP_LINK = re.compile(r"^crs_[A-Za-z0-9_-]{43}$")
# The maintained Uvicorn runtime emits this INFO stream; an unconfigured root
# logger would silently drop successful delivery diagnostics.
_mail_log = logging.getLogger('uvicorn.error.verification_mail')


class BetaMembership(Base):
    __tablename__ = "beta_memberships"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    updated_at: Mapped[float] = mapped_column(Float)


class AccountState(Base):
    __tablename__ = "account_states"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    suspended_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(String(500), default="")


class BetaInvitation(Base):
    __tablename__ = "beta_invitations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(254))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float, index=True)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    redeemed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    redeemed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    send_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_sent_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class MailboxVerification(Base):
    __tablename__ = "mailbox_verifications"
    invitation_id: Mapped[str] = mapped_column(ForeignKey("beta_invitations.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    code_mac: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[float] = mapped_column(Float)
    consumed_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class BetaSignupLink(Base):
    __tablename__ = "beta_signup_links"
    __table_args__ = (CheckConstraint("(redeemed_at IS NULL) = (redeemed_by IS NULL)", name="ck_signup_redemption"),
                     CheckConstraint("(assigned_email IS NULL) = (assigned_at IS NULL)", name="ck_signup_assignment"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float | None] = mapped_column(Float, index=True, nullable=True)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    single_use: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    redeemed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    redeemed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    assigned_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    assigned_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    assigned_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class BetaInvitationDelivery(Base):
    __tablename__ = "beta_invitation_deliveries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invitation_id: Mapped[str] = mapped_column(ForeignKey("beta_invitations.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[float] = mapped_column(Float)
    requested_expires_in_days: Mapped[int | None] = mapped_column(Integer, nullable=True)


class BetaInvitationRenewal(Base):
    __tablename__ = 'beta_invitation_renewals'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invitation_id: Mapped[str] = mapped_column(ForeignKey('beta_invitations.id'), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)


class BetaSignupInvitation(Base):
    __tablename__ = "beta_signup_invitations"
    __table_args__ = (UniqueConstraint("signup_link_id", "email", name="uq_signup_link_email"),)
    invitation_id: Mapped[str] = mapped_column(ForeignKey("beta_invitations.id"), primary_key=True)
    signup_link_id: Mapped[str] = mapped_column(ForeignKey("beta_signup_links.id"), index=True)
    email: Mapped[str] = mapped_column(String(254))


class VerifiedMailbox(Base):
    __tablename__ = "verified_mailboxes"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    verified_at: Mapped[float] = mapped_column(Float)


class AccessEvent(Base):
    __tablename__ = "access_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[float] = mapped_column(Float)
    details: Mapped[dict] = mapped_column(JSON)


def participant_visible_clause(settings):
    """Unfinished registrations are not public profiles. Retain past members' history."""
    return and_(~User.handle.startswith(DELETED_PREFIX, autoescape=True),
                User.id.in_(select(BetaMembership.user_id)) if settings.access_mode == 'beta' else true())


def leaderboard_eligible_clause(settings):
    """Rank active participants, without erasing anyone's earned receipts."""
    admitted = (User.id.in_(select(BetaMembership.user_id).where(BetaMembership.status == 'active'))
                if settings.access_mode == 'beta' else true())
    return and_(~User.handle.startswith(DELETED_PREFIX, autoescape=True), admitted, User.id.not_in(select(AccountState.user_id)
                .where(AccountState.suspended_at.is_not(None))))


def normalize_email(value):
    # A conservative ASCII mailbox subset keeps identity comparison predictable.
    # Do not strip dots, +suffixes, or otherwise apply provider-specific aliases.
    if not isinstance(value, str):
        raise ValueError("Enter a valid email address.")
    value = value.strip()
    if (len(value) > 254 or not value.isascii() or value.count("@") != 1
            or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", value)):
        raise ValueError("Enter a valid email address.")
    local, domain = value.rsplit("@", 1)
    if len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in value or "." not in domain:
        raise ValueError("Enter a valid email address.")
    # SMTP local parts can be case-sensitive. Domain names are not.
    return local + "@" + domain.lower()


def masked_email(value):
    local, domain = value.rsplit("@", 1)
    return local[:1] + "***@" + domain


def is_admin(settings, user):
    return bool(user and user.id in getattr(settings, "access_admin_ids", ()))


def admin_reviewing_own(settings, user, author_id):
    """Only the signed-in account admin can review their own submission.

    The route also checks active membership and a human browser session.
    Citing someone else's work does not make them the submitting author.
    """
    return is_admin(settings, user) and user.id == author_id


def reviewer_ids(settings):
    """Effective review authority; admins inherit review access without a second grant."""
    return tuple(sorted(set(getattr(settings, "reviewer_ids", ())) | set(getattr(settings, "access_admin_ids", ()))))


def can_invite(settings, user):
    return is_admin(settings, user)


def lock_user(session, user_id):
    return session.scalar(select(User).where(User.id == user_id).with_for_update()
                          .execution_options(populate_existing=True))


def browser_account(session, raw, clock, *, require_membership=False):
    """Read browser identity and access state together, without caching rights.

    Each call queries the caller's transaction. Write handlers still use their
    account lock and credential/CSRF rechecks; this is only their outer admission
    check, or a read handler's fresh lookup.
    """
    if not raw or not raw.isascii() or len(raw) > 128:
        raise HTTPException(401, "Sign in to continue.")
    row = session.execute(
        select(User, LoginSession.expires_at, AccountState.suspended_at, BetaMembership.status)
        .select_from(LoginSession).join(User, User.id == LoginSession.user_id)
        .outerjoin(AccountState, AccountState.user_id == User.id)
        .outerjoin(BetaMembership, BetaMembership.user_id == User.id)
        .where(LoginSession.token_hash == token_hash(raw))
        .execution_options(populate_existing=True)
    ).one_or_none()
    # Check the time after the database read, including a possibly slow checkout.
    if row is None or not row.expires_at > clock():
        raise HTTPException(401, "Sign in to continue.")
    if row.suspended_at is not None:
        raise HTTPException(403, "This account is suspended. Contact the operator.")
    if require_membership and row.status != "active":
        message = ("Beta access was revoked. Contact the operator." if row.status == "revoked"
                   else "An approved invitation is required for beta access.")
        raise HTTPException(403, message)
    return row.User


def require_not_suspended(session, user, *, mutation=False):
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    if deleted_handle(user.handle):
        raise HTTPException(401, "This account was deleted.")
    if mutation:
        user = lock_user(session, user.id)
        if user is None:
            raise HTTPException(401, "Sign in to continue.")
    state = session.get(AccountState, user.id, populate_existing=True)
    if state and state.suspended_at is not None:
        raise HTTPException(403, "This account is suspended. Contact the operator.")
    return user


def require_access(session, settings, user, now, mutation=False):
    user = require_not_suspended(session, user, mutation=mutation)
    if getattr(settings, "access_mode", "open") == "beta":
        membership = session.get(BetaMembership, user.id, populate_existing=True)
        if membership is None or membership.status != "active":
            message = "Beta access was revoked. Contact the operator." if membership and membership.status == "revoked" else "An approved invitation is required for beta access."
            raise HTTPException(403, message)
    return user


def access_payload(session, settings, user):
    membership = session.get(BetaMembership, user.id) if user else None
    account = session.get(AccountState, user.id) if user else None
    return access_summary(settings, user, membership, account)


def access_summary(settings, user, membership, account):
    """Describe freshly read rows; this function does not cache permission state."""
    mode = getattr(settings, "access_mode", "open")
    status = membership.status if membership else "pending"
    suspended = bool(account and account.suspended_at is not None)
    allowed = not suspended and (mode == "open" or bool(user and status == "active"))
    return {"mode": mode, "allowed": allowed,
            "status": "suspended" if suspended else status if user else "anonymous"}


def _event(session, user_id, actor_id, action, now, **details):
    session.add(AccessEvent(id=str(uuid4()), user_id=user_id, actor_id=actor_id,
                            action=action, created_at=now, details=details))


def invitation_error(status="unavailable"):
    messages = {
        "redeemed": "This invitation has already been used. Sign in to your existing account.",
        "expired": "This invitation has expired. Sign in if you have already joined, or contact your inviter for a new link.",
    }
    code = status if status in messages else "unavailable"
    return HTTPException(403, {"code": "invitation_" + code,
        "message": messages.get(code, "This invitation is unavailable. Sign in if you have already joined, or contact your inviter for a new link.")})


def _find_invitation(session, token, *, lock=False):
    if not isinstance(token, str) or not _INVITATION.fullmatch(token):
        raise invitation_error()
    query = select(BetaInvitation).where(BetaInvitation.token_hash == token_hash(token))
    invitation = session.scalar(query)
    if invitation is None:
        raise invitation_error()
    if lock:
        # Shared-link issuance/revocation and redemption use the same order:
        # link, then its recipient invitation. Never invert these row locks.
        source = session.get(BetaSignupInvitation, invitation.id)
        if source:
            session.scalar(select(BetaSignupLink).where(BetaSignupLink.id == source.signup_link_id)
                           .with_for_update().execution_options(populate_existing=True))
        invitation = session.scalar(query.with_for_update().execution_options(populate_existing=True))
    return invitation


def validate_registration_invitation(session, token, now, *, lock=False):
    invitation = _find_invitation(session, token, lock=lock)
    status = invitation_status(invitation, now)
    if status != "available":
        raise invitation_error(status)
    source = session.get(BetaSignupInvitation, invitation.id)
    if source:
        link = session.get(BetaSignupLink, source.signup_link_id, populate_existing=True)
        if link is None or signup_link_status(link, now) != "available":
            raise invitation_error(signup_link_status(link, now) if link else "unavailable")
    return invitation


def create_invitation(session, settings, email, now, *, actor_id=None, expires_in_days=7, _token=None, _identifier=None):
    email = normalize_email(email)
    if type(expires_in_days) is not int or not 1 <= expires_in_days <= 7:
        raise ValueError("Invitation expiry must be between one and seven days.")
    raw = _token or "cri_" + secrets.token_urlsafe(32)
    if not _INVITATION.fullmatch(raw):
        raise ValueError("Invalid invitation token.")
    invitation = BetaInvitation(id=_identifier or str(uuid4()), token_hash=token_hash(raw), email=email,
        created_by=actor_id, created_at=now, expires_at=now + expires_in_days * 86400,
        send_count=0, failed_attempts=0)
    session.add(invitation)
    _event(session, None, actor_id, "invitation_created", now, invitation_id=invitation.id)
    return invitation, settings.origins[0] + "/#join?token=" + raw


def _signup_token(settings, context, value, prefix):
    # Separate domains for reusable links and recipient invitations. Only
    # digests are stored; an authorized operator can recover a link to copy it.
    digest = hmac.new(settings.secret, ("crucible/" + context + "/v1\0" + value).encode(), hashlib.sha256).digest()
    return prefix + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def signup_link_status(link, now):
    return ("redeemed" if link.redeemed_at is not None else "revoked" if link.revoked_at is not None
            else "unassigned" if link.single_use and link.assigned_email is None
            else "expired" if link.expires_at is None or link.expires_at <= now else "available")


def signup_link_data(settings, link, now):
    raw = _signup_token(settings, "signup-link", link.id, "crs_")
    return {"id": link.id, "label": link.label, "created_at": link.created_at,
            "expires_at": link.expires_at, "status": signup_link_status(link, now),
            "url": settings.origins[0] + "/#signup?token=" + raw
                   if hmac.compare_digest(token_hash(raw), link.token_hash) else None}


def public_signup_data(session, settings, now):
    if getattr(settings, "access_mode", "open") != "beta":
        return None
    link = session.get(BetaSignupLink, PUBLIC_SIGNUP_ID)
    if link is None or link.single_use or signup_link_status(link, now) != "available":
        return None
    data = signup_link_data(settings, link, now)
    return {"url": data["url"], "expires_at": data["expires_at"]} if data["url"] else None


def create_signup_link(session, settings, label, now, *, actor_id=None, expires_in_days=7, request_id=None,
                       expires_at=None, single_use=False, batch_id=None, _token=None):
    label = label.strip()
    if not 1 <= len(label) <= 100 or type(expires_in_days) is not int or not 1 <= expires_in_days <= 7:
        raise ValueError("Use a label and an expiry between one and seven days.")
    if expires_at is not None and (type(expires_at) not in (int, float) or not math.isfinite(expires_at)):
        raise ValueError("Supply a finite signup deadline.")
    identifier = str(UUID(str(request_id))) if request_id is not None else str(uuid4())
    existing = session.get(BetaSignupLink, identifier)
    if existing:
        same_deadline = True if single_use else (existing.expires_at == expires_at if expires_at is not None else
                         existing.expires_at - existing.created_at == expires_in_days * 86400)
        if (existing.created_by != actor_id or existing.label != label or not same_deadline
                or existing.single_use != single_use or existing.batch_id != batch_id
                or (_token is not None and not hmac.compare_digest(existing.token_hash, token_hash(_token)))):
            raise HTTPException(409, "This creation request was already used with different terms.")
        return existing
    if single_use and expires_at is not None:
        raise ValueError("Single-use expiry starts when a reviewer assigns an email.")
    deadline = None if single_use else expires_at if expires_at is not None else now + expires_in_days * 86400
    if deadline is not None and not now < deadline <= now + INVITATION_SECONDS:
        raise ValueError("The signup deadline must be in the next seven days.")
    raw = _token or _signup_token(settings, "signup-link", identifier, "crs_")
    if not _SIGNUP_LINK.fullmatch(raw):
        raise ValueError("Invalid signup token.")
    link = BetaSignupLink(id=identifier, token_hash=token_hash(raw), label=label,
        created_by=actor_id, created_at=now, expires_at=deadline, single_use=single_use, batch_id=batch_id)
    session.add(link)
    _event(session, None, actor_id, "signup_link_created", now, signup_link_id=link.id)
    return link


def find_signup_link(session, token, now, *, lock=False):
    if not isinstance(token, str) or not _SIGNUP_LINK.fullmatch(token):
        raise invitation_error()
    query = select(BetaSignupLink).where(BetaSignupLink.token_hash == token_hash(token))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    link = session.scalar(query)
    if link is None or signup_link_status(link, now) != "available":
        raise invitation_error(signup_link_status(link, now) if link else "unavailable")
    return link


def signup_invitation(session, settings, token, email, now):
    email = normalize_email(email)
    link = find_signup_link(session, token, now, lock=True)
    if link.single_use and email != link.assigned_email:
        raise invitation_error()
    return invitation_for_signup_link(session, settings, link, email, now)


def assign_signup_link(session, settings, identifier, email, now, *, actor_id=None, _invitation_id=None):
    email = normalize_email(email)
    link = session.scalar(select(BetaSignupLink).where(BetaSignupLink.id == identifier)
                          .with_for_update().execution_options(populate_existing=True))
    if link is None or not link.single_use:
        raise HTTPException(404, "Single-use link not found.")
    if link.assigned_email is not None:
        if link.assigned_email != email:
            raise HTTPException(409, "This link is already assigned to another email. Use a different link.")
        if signup_link_status(link, now) != "available":
            raise invitation_error(signup_link_status(link, now))
    else:
        if link.revoked_at is not None:
            raise invitation_error()
        link.assigned_email, link.assigned_at, link.assigned_by = email, now, actor_id
        link.expires_at = now + INVITATION_SECONDS
        _event(session, None, actor_id, "signup_link_assigned", now, signup_link_id=link.id)
    invitation, url = invitation_for_signup_link(session, settings, link, email, now, _identifier=_invitation_id)
    return link, invitation, url


def signup_invitation_token(settings, link_id, invitation):
    """New recipient credentials include their immutable invitation identity.

    Keep old invitations readable without ever reissuing their token after an
    account deletion frees the same address under the same public signup link.
    """
    raw = _signup_token(settings, "signup-recipient-v2", link_id + "\0" + invitation.id + "\0" + invitation.email, "cri_")
    if hmac.compare_digest(invitation.token_hash, token_hash(raw)):
        return raw
    legacy = _signup_token(settings, "signup-recipient", link_id + "\0" + invitation.email, "cri_")
    return legacy if hmac.compare_digest(invitation.token_hash, token_hash(legacy)) else raw


def invitation_for_signup_link(session, settings, link, email, now, *, _identifier=None):
    source = session.scalar(select(BetaSignupInvitation).where(
        BetaSignupInvitation.signup_link_id == link.id, BetaSignupInvitation.email == email))
    if source:
        invitation = session.get(BetaInvitation, source.invitation_id)
        raw = signup_invitation_token(settings, link.id, invitation)
        if not hmac.compare_digest(invitation.token_hash, token_hash(raw)):
            raise invitation_error()
        # Retries never reset email/guess limits or extend the deadline.
        if invitation_status(invitation, now) != "available":
            raise invitation_error(invitation_status(invitation, now))
        return invitation, settings.origins[0] + "/#join?token=" + raw
    # The caller requests this invitation; the parent records its administrator.
    # Avoid taking an administrator User FK lock after the parent link lock.
    identifier = _identifier or str(uuid4())
    raw = _signup_token(settings, "signup-recipient-v2", link.id + "\0" + identifier + "\0" + email, "cri_")
    invitation, url = create_invitation(session, settings, email, now, _token=raw, _identifier=identifier)
    invitation.expires_at = link.expires_at
    session.flush()
    session.add(BetaSignupInvitation(invitation_id=invitation.id, signup_link_id=link.id, email=email))
    return invitation, url


def revoke_signup_link(session, identifier, now, *, actor_id=None, reason=""):
    link = session.scalar(select(BetaSignupLink).where(BetaSignupLink.id == identifier)
                          .with_for_update().execution_options(populate_existing=True))
    if link is None:
        raise HTTPException(404, "Signup link not found.")
    if link.revoked_at is None:
        link.revoked_at = now
        _event(session, None, actor_id, "signup_link_revoked", now, signup_link_id=link.id, reason=reason[:500])
    return link


def invitation_status(invitation, now):
    if invitation.revoked_at is not None:
        return "revoked"
    if invitation.redeemed_at is not None:
        return "redeemed"
    if invitation.expires_at <= now:
        return "expired"
    if invitation.failed_attempts >= MAX_CODE_FAILURES:
        return "locked"
    return "available"


def invalidate_invitation(session, invitation_id, now, *, actor_id=None, reason=""):
    source = session.get(BetaSignupInvitation,invitation_id)
    parent = None
    if source:
        parent = session.scalar(select(BetaSignupLink).where(BetaSignupLink.id == source.signup_link_id)
            .with_for_update().execution_options(populate_existing=True))
    invitation = session.scalar(select(BetaInvitation).where(BetaInvitation.id == invitation_id)
                                .with_for_update().execution_options(populate_existing=True))
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    if invitation.revoked_at is None:
        invitation.revoked_at = now
        if parent and parent.single_use and parent.revoked_at is None:
            parent.revoked_at = now
        _event(session, None, actor_id, "invitation_revoked", now,
               invitation_id=invitation.id, reason=reason[:500])
    return invitation


def revoke_credentials(session, user_id, now):
    # All callers hold User first. Machine auth must use the same lock order.
    from .machine_auth import DeviceConnection, MachineToken
    session.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
    session.execute(update(MachineToken).where(MachineToken.user_id == user_id,
        MachineToken.revoked_at.is_(None)).values(revoked_at=now))
    session.execute(update(DeviceConnection).where(DeviceConnection.approved_user_id == user_id,
        DeviceConnection.denied_at.is_(None)).values(denied_at=now))


def set_membership(session, user_id, status, now, *, actor_id=None, reason=""):
    if status not in {"active", "revoked"}:
        raise ValueError("Unsupported membership status.")
    user = lock_user(session, user_id)
    if user is None or deleted_handle(user.handle):
        raise HTTPException(404, "Account not found.")
    membership = session.get(BetaMembership, user_id, populate_existing=True)
    if membership is None:
        membership = BetaMembership(user_id=user_id, status=status, updated_at=now)
        session.add(membership)
    else:
        membership.status, membership.updated_at = status, now
    if status == "revoked":
        revoke_credentials(session, user_id, now)
    _event(session, user_id, actor_id, "membership_" + ("granted" if status == "active" else "revoked"), now, reason=reason[:500])


def set_suspension(session, user_id, suspended, now, *, actor_id=None, reason=""):
    user = lock_user(session, user_id)
    if user is None or deleted_handle(user.handle):
        raise HTTPException(404, "Account not found.")
    state = session.get(AccountState, user_id, populate_existing=True)
    if state is None:
        state = AccountState(user_id=user_id)
        session.add(state)
    state.suspended_at, state.reason = (now if suspended else None), reason[:500]
    if suspended:
        revoke_credentials(session, user_id, now)
    _event(session, user_id, actor_id, "account_suspended" if suspended else "account_restored", now, reason=reason[:500])


def _code_mac(settings, invitation_id, user_id, code):
    message = "crucible/mailbox-v1\0" + invitation_id + "\0" + user_id + "\0" + code
    return hmac.new(settings.secret, message.encode("ascii"), hashlib.sha256).hexdigest()


def _check_regrant(session, user, invitation):
    membership = session.get(BetaMembership, user.id, populate_existing=True)
    if membership and membership.status == "revoked" and session.get(BetaSignupInvitation, invitation.id):
        raise HTTPException(403, "This signup link cannot restore revoked access. Contact the operator.")
    if membership and membership.status == "revoked" and invitation.created_at <= membership.updated_at:
        raise HTTPException(403, "Access was revoked after this invitation was created. Request a new invitation.")


class InviteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    expires_in_days: int = Field(default=7, ge=1, le=7, strict=True)
    _email = field_validator("email")(normalize_email)


class SignupTokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^crs_[A-Za-z0-9_-]{43}$", min_length=47, max_length=47)


class SignupEmailInput(SignupTokenInput):
    email: str = Field(min_length=3, max_length=254)
    _email = field_validator("email")(normalize_email)


class TokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^cri_[A-Za-z0-9_-]{43}$", min_length=47, max_length=47)


class RedeemInput(TokenInput):
    code: str = Field(pattern=r"^[0-9]{8}$", min_length=8, max_length=8)


class ReasonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="", max_length=500)


def register_routes(app, db, settings, clock, account_for, throttle, issue_session=None, session_payload=None, identity=None):
    @app.post("/api/access/signup-links/inspect")
    def inspect_signup_link(body: SignupTokenInput, request: Request):
        throttle(request, "signup-inspect", 120, 900)
        with db.transaction() as session:
            (identity or account_for)(request, session, mutation=True)
            link = find_signup_link(session, body.token, clock())
            return {"status": "available", "label": link.label, "expires_at": link.expires_at, "single_use": link.single_use}

    @app.post("/api/access/signup-links/invitations")
    def request_signup_invitation(body: SignupEmailInput, request: Request):
        # Issuance sends no mail and creates no account or membership. The
        # existing mailbox flow keeps its own per-account resend/guess limits.
        throttle(request, "signup-invitation", 200, 3600)
        with db.transaction(write=True) as session:
            (identity or account_for)(request, session, mutation=True)
            invitation, url = signup_invitation(session, settings, body.token, body.email, clock())
            return {"invitation": {"url": url, "expires_at": invitation.expires_at}}

    @app.post("/api/access/invitations/inspect")
    def inspect_invitation(body: TokenInput, request: Request):
        throttle(request, "invite-inspect", 120, 900)
        with db.transaction() as session:
            # A browser can inspect its bearer invitation before creating an
            # account. Inspection neither claims nor extends the invitation,
            # and returns no recipient or account information.
            (identity or account_for)(request, session, mutation=True)
            invitation = validate_registration_invitation(session, body.token, clock())
            return {"status": "available", "expires_at": invitation.expires_at}

    @app.get("/api/access/status")
    def status(request: Request):
        with db.transaction() as session:
            user = account_for(request, session)
            mailbox = session.get(VerifiedMailbox, user.id)
            return {"access": access_payload(session, settings, user),
                    "verified_email": mailbox.email if mailbox else None}

    @app.post("/api/access/invitations/verify/start")
    def begin_verification(body: TokenInput, request: Request):
        with db.transaction() as session:
            account_id = account_for(request, session, mutation=True).id
        # Share the quota across this account's sessions without penalizing a
        # campus or office whose participants share a public IP address.
        throttle(request, "invite-send", 10, 3600, account_id=account_id)
        if getattr(settings, "mail_backend", "disabled") == "disabled":
            raise HTTPException(503, "Verification email is not configured. Please contact the operator.")
        with db.transaction(write=True) as session:
            user = account_for(request, session, mutation=True)
            if user.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            now = clock()
            invitation = validate_registration_invitation(session, body.token, now, lock=True)
            _check_regrant(session, user, invitation)
            if invitation.send_count >= MAX_CODE_SENDS:
                raise HTTPException(429, "This invitation has reached its email limit. Contact the operator.")
            if invitation.last_sent_at is not None and now < invitation.last_sent_at + RESEND_SECONDS:
                raise HTTPException(429, "Wait before requesting another verification code.",
                                    headers={"Retry-After": str(max(1, int(invitation.last_sent_at + RESEND_SECONDS - now)))})
            code = f"{secrets.randbelow(100_000_000):08d}"
            verification = session.get(MailboxVerification, invitation.id)
            if verification is None:
                verification = MailboxVerification(invitation_id=invitation.id, user_id=user.id,
                    code_mac="", expires_at=now)
                session.add(verification)
            verification.user_id = user.id
            verification.code_mac = _code_mac(settings, invitation.id, user.id, code)
            verification.expires_at = min(now + VERIFICATION_SECONDS, invitation.expires_at)
            verification.consumed_at = None
            invitation.send_count += 1
            invitation.last_sent_at = now
            recipient, expiry = invitation.email, verification.expires_at
            _event(session, user.id, user.id, "mailbox_code_requested", now, invitation_id=invitation.id)
        # Deliver only after the committed challenge exists. Delivery failures do
        # not leak SMTP diagnostics or undo send/guess budgets.
        started = time.monotonic()
        try:
            send_verification(settings, recipient, code)
        except DeliveryUnavailable as error:
            _mail_log.warning('verification_mail invitation_id=%s outcome=unconfirmed duration_ms=%d',
                              invitation.id, round((time.monotonic() - started) * 1000))
            raise HTTPException(503, str(error)) from None
        _mail_log.info('verification_mail invitation_id=%s outcome=transport_accepted duration_ms=%d',
                       invitation.id, round((time.monotonic() - started) * 1000))
        return {"status": "verification_sent", "masked_recipient": masked_email(recipient),
                "expires_at": expiry, "resend_after_seconds": RESEND_SECONDS}

    @app.post("/api/access/invitations/redeem")
    def redeem(body: RedeemInput, request: Request):
        with db.transaction() as session:
            account_id = account_for(request, session, mutation=True).id
        throttle(request, "invite-redeem", 30, 3600, account_id=account_id)
        try:
            return redeem_committed(body, request, account_id)
        except IntegrityError:
            # Simultaneous invitations for the same mailbox may both observe no
            # owner before the unique insert. Roll back the entire losing grant.
            raise HTTPException(409, "This mailbox is already associated with an account. Sign in to that account or contact the operator.") from None

    def redeem_committed(body, request, account_id):
        failure = None
        with db.transaction(write=True) as session:
            user = account_for(request, session, mutation=True)
            if user.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            now = clock()
            invitation = _find_invitation(session, body.token, lock=True)
            verification = session.get(MailboxVerification, invitation.id)
            if invitation.redeemed_at is not None:
                # Recover a lost success response during the original code's
                # lifetime. This only returns the receipt; it cannot regrant,
                # extend or revive revoked access, and creates no second event.
                membership = session.get(BetaMembership, user.id, populate_existing=True)
                if (invitation.redeemed_by == user.id and invitation.revoked_at is None
                        and invitation.expires_at > now and membership and membership.status == "active"
                        and verification and verification.user_id == user.id
                        and verification.consumed_at == invitation.redeemed_at
                        and verification.expires_at > now and hmac.compare_digest(
                            verification.code_mac, _code_mac(settings, invitation.id, user.id, body.code))):
                    return {"status": "accepted", "replayed": True,
                            "access": access_payload(session, settings, user)}
                raise invitation_error(invitation_status(invitation, now))
            invitation = validate_registration_invitation(session, body.token, now, lock=True)
            _check_regrant(session, user, invitation)
            valid = (verification is not None and verification.user_id == user.id
                     and verification.expires_at > now and verification.consumed_at is None
                     and hmac.compare_digest(verification.code_mac, _code_mac(settings, invitation.id, user.id, body.code)))
            if not valid:
                invitation.failed_attempts += 1
                failure = HTTPException(403, "The verification code is invalid or expired. Request a new code if needed.")
            else:
                # The invitation row serializes redemption. A mailbox may belong
                # to only one stable account; possession never merges identities.
                other = session.scalar(select(VerifiedMailbox).where(VerifiedMailbox.email == invitation.email))
                mailbox = session.get(VerifiedMailbox, user.id)
                if (other and other.user_id != user.id) or (mailbox and mailbox.email != invitation.email):
                    failure = HTTPException(409, "This mailbox is already associated with an account. Sign in to that account or contact the operator.")
                else:
                    if mailbox is None:
                        session.add(VerifiedMailbox(user_id=user.id, email=invitation.email, verified_at=now))
                    verification.consumed_at = invitation.redeemed_at = now
                    invitation.redeemed_by = user.id
                    source = session.get(BetaSignupInvitation, invitation.id)
                    if source:
                        # _find_invitation already holds this parent row before
                        # the child lock. Different verified recipients compete
                        # for one admission; neither opening nor email entry uses it.
                        link = session.get(BetaSignupLink, source.signup_link_id)
                        if link.single_use:
                            link.redeemed_at, link.redeemed_by = now, user.id
                    set_membership(session, user.id, "active", now, actor_id=user.id, reason="Verified invitation " + invitation.id)
                    _event(session, user.id, user.id, "invitation_redeemed", now, invitation_id=invitation.id)
                    session.flush()
                    result = {"status": "accepted", "access": access_payload(session, settings, user)}
        # Rejected guesses must commit their counters before returning an error.
        if failure:
            raise failure
        return result

    def admin(session, request, *, mutation=False):
        user = account_for(request, session, mutation=mutation)
        require_access(session, settings, user, clock(), mutation=mutation)
        if not is_admin(settings, user):
            raise HTTPException(403, "Beta administration permission is required.")
        return user

    @app.post("/api/access/invitations")
    def invite(body: InviteInput, request: Request):
        with db.transaction() as session:
            account_id = admin(session, request, mutation=True).id
        throttle(request, "invite-create", 30, 3600, account_id=account_id)
        with db.transaction(write=True) as session:
            actor = admin(session, request, mutation=True)
            if actor.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            invitation, link = create_invitation(session, settings, body.email, clock(), actor_id=actor.id,
                                                  expires_in_days=body.expires_in_days)
            return {"invitation": {"id": invitation.id, "email": invitation.email,
                    "expires_at": invitation.expires_at, "url": link}}

    @app.post("/api/access/invitations/{invitation_id}/revoke")
    def revoke_invitation(invitation_id: str, body: ReasonInput, request: Request):
        with db.transaction(write=True) as session:
            actor = account_for(request, session, mutation=True)
            require_access(session, settings, actor, clock(), mutation=True)
            if not can_invite(settings, actor):
                raise HTTPException(403, "Invitation permission is required.")
            query = select(BetaInvitation).where(BetaInvitation.id == invitation_id)
            if not is_admin(settings, actor):
                query = query.where(BetaInvitation.created_by == actor.id)
            if session.scalar(query) is None:
                raise HTTPException(404, "Invitation not found.")
            invalidate_invitation(session, invitation_id, clock(), actor_id=actor.id, reason=body.reason)
        return {"status": "revoked"}

    def manage_member(user_id, body, request, action):
        # Establish the actor read-only, then lock all involved User rows in a
        # stable order before rechecking CSRF/admin authority. This avoids the
        # reciprocal administrator-revocation lock inversion.
        with db.transaction() as session:
            actor_id = admin(session, request).id
        with db.transaction(write=True) as session:
            for identifier in sorted({actor_id, user_id}):
                lock_user(session, identifier)
            actor = admin(session, request, mutation=True)
            if actor.id != actor_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            if action == "revoke":
                set_membership(session, user_id, "revoked", clock(), actor_id=actor.id, reason=body.reason)
            else:
                set_suspension(session, user_id, action == "suspend", clock(), actor_id=actor.id, reason=body.reason)
        return {"status": action}

    @app.post("/api/access/members/{user_id}/revoke")
    def revoke_member(user_id: str, body: ReasonInput, request: Request):
        return manage_member(user_id, body, request, "revoke")

    @app.post("/api/access/members/{user_id}/suspend")
    def suspend_member(user_id: str, body: ReasonInput, request: Request):
        return manage_member(user_id, body, request, "suspend")

    @app.post("/api/access/members/{user_id}/restore")
    def restore_member(user_id: str, body: ReasonInput, request: Request):
        return manage_member(user_id, body, request, "restore")
