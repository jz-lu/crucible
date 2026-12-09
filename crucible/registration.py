"""Temporary mailbox proof followed by one atomic, browser-bound account creation.

Flows are not accounts. They reserve neither handles nor membership. Sensitive
pending material is encrypted and automatically removed; mail runs independently
of HTTP requests and AI screening. Every final join rechecks admission.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import hmac
import json
import secrets
from typing import Literal
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field, SecretStr, field_validator
from sqlalchemy import Float, ForeignKey, Integer, String, Text, delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from . import beta_access as beta
from .db import Base, LoginSession, User
from .schemas import Input
from .security import mac, passwords, token_hash

FLOW_SECONDS = 3600
PROOF_SECONDS = 1800
CODE_SECONDS = 600
RECEIPT_SECONDS = 600
PURGE_GRACE = 3600
RESEND_SECONDS = 60
MAX_GUESSES = 10
MAIL_LEASE_SECONDS = 60


class RegistrationFlow(Base):
    __tablename__ = "registration_flows"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    binding_hash: Mapped[str] = mapped_column(String(64))
    session_hash: Mapped[str] = mapped_column(String(64), index=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    mailbox_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(24))
    encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float, index=True)
    verified_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    code_expires_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    code_mac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    guesses: Mapped[int] = mapped_column(Integer, default=0)
    generation: Mapped[int] = mapped_column(Integer, default=0)
    last_sent_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_send_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    completed_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    completed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    completion_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    completion_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_receipt: Mapped[str | None] = mapped_column(Text, nullable=True)


class RegistrationMail(Base):
    __tablename__ = "registration_mail"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    flow_id: Mapped[str] = mapped_column(ForeignKey("registration_flows.id"), index=True)
    generation: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[float] = mapped_column(Float, index=True)
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_until: Mapped[float | None] = mapped_column(Float, nullable=True)


class RegistrationOAuth(Base):
    __tablename__ = "registration_oauth"
    state_hash: Mapped[str] = mapped_column(ForeignKey("github_flows.state_hash", ondelete="CASCADE"), primary_key=True)
    flow_id: Mapped[str] = mapped_column(ForeignKey("registration_flows.id", ondelete="CASCADE"), unique=True)


class FlowInput(Input):
    flow_id: UUID
    binding: SecretStr = Field(min_length=43, max_length=43)

    @field_validator("binding")
    @classmethod
    def valid_binding(cls, value):
        import re
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value.get_secret_value()):
            raise ValueError("Restart signup in this tab.")
        return value


class Start(FlowInput):
    email: str | None = Field(default=None, min_length=3, max_length=254)
    admission_token: SecretStr | None = Field(default=None, min_length=32, max_length=128)
    method: Literal["email", "github"] = "email"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return beta.normalize_email(value) if value is not None else None


class Verify(FlowInput):
    code: SecretStr = Field(min_length=8, max_length=8)

    @field_validator("code")
    @classmethod
    def valid_code(cls, value):
        raw = value.get_secret_value()
        if not raw.isascii() or not raw.isdigit():
            raise ValueError("Enter the eight-digit code.")
        return value


class Resend(FlowInput):
    request_id: UUID


class Contact(Resend):
    email: str = Field(min_length=3, max_length=254)
    _email = field_validator("email")(beta.normalize_email)


class Complete(FlowInput):
    request_id: UUID
    handle: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_]+$")
    password: SecretStr | None = Field(default=None, min_length=12, max_length=128)

    @field_validator("handle")
    @classmethod
    def normalize_handle(cls, value):
        return value.lower()


def _cipher(settings):
    return AESGCM(bytes.fromhex(mac(settings.secret, "registration-key-v1", b"")))


def seal(settings, identifier, purpose, values):
    nonce = secrets.token_bytes(12)
    payload = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    return (nonce + _cipher(settings).encrypt(nonce, payload, (purpose + ":" + identifier).encode())).hex()


def unseal(settings, flow, *, receipt=False):
    try:
        raw = bytes.fromhex(flow.session_receipt if receipt else flow.encrypted)
        value = json.loads(_cipher(settings).decrypt(raw[:12], raw[12:],
            (("receipt" if receipt else "flow") + ":" + flow.id).encode()))
        if type(value) is not dict:
            raise ValueError()
        return value
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise HTTPException(409, "This signup has expired. Start again; no account was created.") from None
    except Exception:
        # Includes authenticated-decryption failures, never cryptographic details.
        raise HTTPException(409, "Restart signup in this tab.") from None


def digest(settings, purpose, values):
    return mac(settings.secret, "registration-" + purpose + "-v1",
               json.dumps(values, sort_keys=True, separators=(",", ":")).encode())


def mailbox_key(settings, email):
    return mac(settings.secret, "registration-mailbox-v1", email.encode())


def _admission(session, settings, token, email, now, *, lock=False):
    """No recipient invitation is created until successful final Join."""
    if settings.access_mode != "beta":
        return None, email, now + FLOW_SECONDS
    if token and beta._INVITATION.fullmatch(token):
        invitation = beta.validate_registration_invitation(session, token, now, lock=lock)
        if email is not None and email != invitation.email:
            raise HTTPException(400, "Use the email address this invitation was sent to.")
        return invitation, invitation.email, invitation.expires_at
    link = beta.find_signup_link(session, token, now, lock=lock)
    if link.single_use:
        if email is not None and email != link.assigned_email:
            raise HTTPException(400, "Use the email address this invitation was sent to.")
        email = link.assigned_email
    return link, email, link.expires_at


def _read_flow(session, body, *, lock=False):
    query = select(RegistrationFlow).where(RegistrationFlow.id == str(body.flow_id))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    flow = session.scalar(query)
    if flow is None or not hmac.compare_digest(flow.binding_hash, token_hash(body.binding.get_secret_value())):
        raise HTTPException(404, "Signup not found. Start again in this tab.")
    return flow


def _pending(flow, now):
    if flow.state == "cancelled" or flow.expires_at <= now:
        raise HTTPException(409, "This signup has expired. Start again; no account was created.")
    if flow.state == "complete":
        raise HTTPException(409, "Your account was already created. Sign in to continue.")


def _existing(session, settings, email):
    mailbox = session.scalar(select(beta.VerifiedMailbox).where(beta.VerifiedMailbox.email == email))
    if not mailbox:
        return None
    user = session.get(User, mailbox.user_id)
    access = beta.access_payload(session, settings, user)
    return {"state": "existing_account" if access["allowed"] else "access_unavailable",
        "message": "This email already has an account. Sign in or reset your password." if access["allowed"]
        else "An account already uses this email. Contact support@crucible.fail about its access."}


def _email_verified(flow, values):
    # Email-first flows from the previous release already used our code. A
    # GitHub-only proof from that release must be verified again by Crucible.
    return flow.verified_at is not None and (values['method'] == 'email' or
                                             values.get('email_proof') == 'crucible-code-v1')


def github_start(session, settings, body, previous, now):
    flow = _read_flow(session, body, lock=True)
    _pending(flow, now)
    values = unseal(settings, flow)
    ready = flow.state == 'details' and _email_verified(flow, values)
    # Keep an already-open old form resumable, but the callback below always
    # asks for our code when that form started with GitHub.
    if previous.user_id or flow.session_hash != previous.token_hash or not (ready or flow.state == 'github'):
        raise HTTPException(409, "Verify your email before connecting GitHub.")
    _admission(session, settings, values["admission_token"], values.get("email"), now)
    return flow


def github_result(session, settings, flow, github_id, login, now):
    _pending(flow, now)
    values = unseal(settings, flow)
    verified = _email_verified(flow, values)
    if flow.state != "github" and not (flow.state == 'details' and verified):
        raise HTTPException(409, "Restart GitHub signup.")
    _, required_email, deadline = _admission(session, settings, values["admission_token"], values.get("email"), now)
    values.update(method='github', github_id=github_id, github_login=login)
    if verified:
        values['email_proof'] = 'crucible-code-v1'
        flow.state = "details"
        flow.expires_at = min(flow.expires_at, deadline, now + PROOF_SECONDS)
    else:
        values["email"] = required_email
        flow.state, flow.verified_at = "email", None
    flow.encrypted = seal(settings, flow.id, "flow", values)


def presentation(session, settings, flow, now):
    if flow.state == "complete":
        return {"flow_id": flow.id, "state": "complete"}
    if flow.state == "cancelled" or flow.expires_at <= now:
        return {"flow_id": flow.id, "state": "expired" if flow.state != "cancelled" else "cancelled"}
    values = unseal(settings, flow)
    email = values.get("email")
    result = {"flow_id": flow.id, "state": flow.state, "expires_at": flow.expires_at,
              "method": values["method"], "email": email, "code_expires_at": flow.code_expires_at,
              "resend_at": flow.last_sent_at + RESEND_SECONDS if flow.last_sent_at is not None else None}
    if flow.state == 'details' and not _email_verified(flow, values):
        result['state'] = 'email'
    if _email_verified(flow, values):
        result.update(_existing(session, settings, email) or {})
    if values.get("github_login"):
        result["github_login"] = values["github_login"]
        suggested = values["github_login"].lower().replace("-", "_")[:32]
        result["suggested_handle"] = suggested if len(suggested) >= 3 else "user_" + suggested
    if flow.last_send_id:
        mail = session.get(RegistrationMail, flow.last_send_id)
        result["delivery"] = mail.state if mail else "expired"
    return result


def _queue_code(session, settings, flow, values, request_id, now):
    if flow.code_expires_at is None or flow.code_expires_at <= now:
        values["code"] = f"{secrets.randbelow(100_000_000):08d}"
        flow.generation += 1
        flow.code_expires_at = min(now + CODE_SECONDS, flow.expires_at)
        flow.code_mac = digest(settings, "code", [flow.id, flow.generation, values["code"]])
        # Guess count deliberately survives new codes in the same flow.
    flow.encrypted = seal(settings, flow.id, "flow", values)
    flow.last_sent_at, flow.last_send_id = now, request_id
    session.add(RegistrationMail(id=request_id, flow_id=flow.id, generation=flow.generation,
                                state="queued", attempts=0, available_at=now))


def purge_expired(db, now):
    """Bounded cleanup; no account tables, mailbox counters or history affected."""
    with db.transaction(write=True) as session:
        rows = session.scalars(select(RegistrationFlow).where(
            RegistrationFlow.expires_at <= now, or_(RegistrationFlow.encrypted.is_not(None),
                RegistrationFlow.session_receipt.is_not(None), RegistrationFlow.expires_at + PURGE_GRACE <= now))
            .order_by(RegistrationFlow.expires_at).limit(100)
            .with_for_update(skip_locked=True)).all()
        for flow in rows:
            flow.encrypted = flow.code_mac = flow.session_receipt = flow.mailbox_key = None
            session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id == flow.id))
            if flow.expires_at + PURGE_GRACE <= now:
                session.delete(flow)
        return len(rows)


def dispatch_one(db, settings, clock):
    from .registration_mail import deliver
    from .mail_delivery import DeliveryUnavailable
    now, lease = clock(), str(uuid4())
    with db.transaction(write=True) as session:
        # Only this worker locks outbox rows. Endpoint/cleanup lock Flow first,
        # so claim in that order to avoid inversion with cancellation/purging.
        candidate = session.execute(select(RegistrationMail.id, RegistrationMail.flow_id).where(
            RegistrationMail.available_at <= now, or_(RegistrationMail.state.in_(("queued", "retry")),
                (RegistrationMail.state == "sending") & (RegistrationMail.lease_until <= now)))
            .order_by(RegistrationMail.available_at, RegistrationMail.id).limit(1)).first()
        if not candidate:
            return False
        flow = session.scalar(select(RegistrationFlow).where(RegistrationFlow.id == candidate.flow_id)
                              .with_for_update().execution_options(populate_existing=True))
        item = session.scalar(select(RegistrationMail).where(RegistrationMail.id == candidate.id)
                              .with_for_update().execution_options(populate_existing=True))
        if not item or item.available_at > now or (item.state not in {"queued", "retry"} and
                not (item.state == "sending" and item.lease_until <= now)):
            return True
        if (not flow or flow.state != "verify" or flow.expires_at <= now or
                flow.code_expires_at <= now + 20 or item.generation != flow.generation or item.attempts >= 3):
            item.state, item.lease_id = "expired", None
            return True
        values = unseal(settings, flow)
        recipient, code, expires_at = values["email"], values["code"], flow.code_expires_at
        reference = flow.id[:8]
        item.state, item.lease_id, item.lease_until = "sending", lease, now + MAIL_LEASE_SECONDS
        item.attempts += 1
        identifier = item.id
    # No database connection is checked out while the mail server responds.
    outcome = "accepted"
    try:
        deliver(settings, recipient, code, reference, expires_at)
    except DeliveryUnavailable:
        outcome = "unconfirmed"
    with db.transaction(write=True) as session:
        item = session.scalar(select(RegistrationMail).where(RegistrationMail.id == identifier)
                              .with_for_update())
        if item and item.lease_id == lease:
            item.state, item.lease_id, item.lease_until = outcome, None, None
            if outcome == "unconfirmed" and item.attempts < 3 and clock() + 60 < expires_at:
                item.state, item.available_at = "retry", clock() + 30
    return True


def install_worker(app, db, settings, clock):
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application):
            async def maintenance():
                # Legacy account sweeps must never queue ahead of a new code.
                # They use their own bounded transactions, outside delivery.
                last_legacy_cleanup = -float("inf")
                while True:
                    try:
                        await asyncio.to_thread(purge_expired, db, clock())
                        if clock() >= last_legacy_cleanup + 3600:
                            from .account_deletion import expire_legacy_registrations
                            await asyncio.to_thread(expire_legacy_registrations, db, settings, clock())
                            last_legacy_cleanup = clock()
                    except Exception:
                        import logging
                        logging.getLogger(__name__).warning("Registration cleanup could not complete a cycle.")
                    await asyncio.sleep(60)

            async def run():
                while True:
                    worked = False
                    try:
                        if settings.mail_backend != "disabled":
                            worked = await asyncio.to_thread(dispatch_one, db, settings, clock)
                    except Exception:
                        import logging
                        logging.getLogger(__name__).warning("Registration worker could not complete a cycle.")
                    await asyncio.sleep(0.1 if worked else 1)
            ready = settings.registration_flow_enabled or settings.registration_rollout_compatibility
            tasks = [asyncio.create_task(run()), asyncio.create_task(maintenance())] if ready else []
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                for task in tasks:
                    with suppress(asyncio.CancelledError):
                        await task
    app.router.lifespan_context = lifespan


def register_routes(app, db, settings, clock, identity, issue_session, session_payload, password_operation, throttle):
    def enabled(request):
        if not (settings.registration_flow_enabled or settings.registration_rollout_compatibility):
            raise HTTPException(404, "Not found.")
        if "authorization" in request.headers:
            raise HTTPException(403, "Use your browser to join.")

    def authorize(session, request, body, *, lock=False):
        enabled(request)
        record = identity(request, session, mutation=True)
        flow = _read_flow(session, body, lock=lock)
        if record.token_hash != flow.session_hash or record.user_id is not None:
            raise HTTPException(409, "Your session changed. Restart signup in this tab.")
        return flow

    def mail_budget(request, key):
        throttle(request, "registration-mail-ip", 30, 3600)
        throttle(request, "registration-mailbox-hour", 6, 3600, handle=key)
        throttle(request, "registration-mailbox-day", 20, 86400, handle=key)
        throttle(request, "registration-mail-global", 1000, 3600, handle="all")

    @app.post("/api/auth/registration/start")
    def start(body: Start, request: Request):
        enabled(request)
        token = body.admission_token.get_secret_value() if body.admission_token else None
        request_hash = digest(settings, "start", [body.email, token, body.method])
        with db.transaction() as session:
            previous = identity(request, session, mutation=True)
            if previous.user_id:
                raise HTTPException(409, "Sign out before creating another account.")
            existing = session.get(RegistrationFlow, str(body.flow_id))
            if existing:
                flow = authorize(session, request, body)
                if flow.request_hash != request_hash:
                    raise HTTPException(409, "This signup was started with different details. Start a new one.")
                return presentation(session, settings, flow, clock())
            _, email, deadline = _admission(session, settings, token, body.email, clock())
        if body.method == "email" and not email:
            raise HTTPException(422, "Enter your email address.")
        if body.method == "email" and settings.mail_backend == "disabled":
            raise HTTPException(503, "Email verification is unavailable. Please try later or contact support@crucible.fail.")
        throttle(request, "registration-start", 30, 3600)
        key = mailbox_key(settings, email) if email else None
        if body.method == "email":
            mail_budget(request, key)
        try:
            with db.transaction(write=True) as session:
                previous = identity(request, session, mutation=True)
                if previous.user_id:
                    raise HTTPException(409, "Your session changed. Start again.")
                _, email, deadline = _admission(session, settings, token, body.email, clock())
                flow = RegistrationFlow(id=str(body.flow_id), binding_hash=token_hash(body.binding.get_secret_value()),
                    session_hash=previous.token_hash, request_hash=request_hash, mailbox_key=key,
                    state="verify" if body.method == "email" else "github", created_at=clock(),
                    expires_at=min(clock() + FLOW_SECONDS, deadline), guesses=0, generation=0)
                values = {"email": email, "admission_token": token, "method": body.method}
                session.add(flow)
                session.flush()
                if body.method == "email":
                    _queue_code(session, settings, flow, values, str(uuid4()), clock())
                else:
                    flow.encrypted = seal(settings, flow.id, "flow", values)
                session.flush()
                result = presentation(session, settings, flow, clock())
        except IntegrityError:
            # The same start request may race itself; only a matching browser
            # and exact request may recover it. No invitation has been consumed.
            with db.transaction() as session:
                flow = authorize(session, request, body)
                if flow.request_hash != request_hash:
                    raise HTTPException(409, "This signup was started with different details.") from None
                result = presentation(session, settings, flow, clock())
        return result

    @app.post("/api/auth/registration/status")
    def status(body: FlowInput, request: Request):
        with db.transaction() as session:
            return presentation(session, settings, authorize(session, request, body), clock())

    @app.post("/api/auth/registration/email")
    def contact(body: Contact, request: Request):
        enabled(request)
        if settings.mail_backend == "disabled":
            raise HTTPException(503, "Email verification is unavailable. Please try later or contact support@crucible.fail.")
        with db.transaction() as session:
            flow = authorize(session, request, body)
            _pending(flow, clock())
            if flow.last_send_id == str(body.request_id):
                if unseal(settings, flow).get('email') != body.email:
                    raise HTTPException(409, 'This verification request was already used for another email.')
                return presentation(session, settings, flow, clock())
            if flow.state != "email" and not (flow.state == 'details' and not _email_verified(flow, unseal(settings, flow))):
                raise HTTPException(409, "Restart signup to change your email.")
        mail_budget(request, mailbox_key(settings, body.email))
        with db.transaction(write=True) as session:
            flow = authorize(session, request, body, lock=True)
            _pending(flow, clock())
            if flow.last_send_id == str(body.request_id):
                if unseal(settings, flow).get('email') != body.email:
                    raise HTTPException(409, 'This verification request was already used for another email.')
                return presentation(session, settings, flow, clock())
            if flow.state != "email" and not (flow.state == 'details' and not _email_verified(flow, unseal(settings, flow))):
                raise HTTPException(409, "Restart signup to change your email.")
            values = unseal(settings, flow)
            _, email, _ = _admission(session, settings, values["admission_token"], body.email, clock())
            # Older GitHub-first flows can retain an unexpired timestamp
            # after consuming their fallback code. Contact verification must
            # issue a fresh code, never enqueue that consumed generation.
            values.pop("code", None)
            values.pop("email_proof", None)
            values["email"] = email
            flow.mailbox_key, flow.state, flow.verified_at = mailbox_key(settings, email), "verify", None
            flow.code_mac = flow.code_expires_at = None
            session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id == flow.id))
            _queue_code(session, settings, flow, values, str(body.request_id), clock())
            session.flush()
            return presentation(session, settings, flow, clock())

    @app.post("/api/auth/registration/change-email")
    def change_contact(body: FlowInput, request: Request):
        with db.transaction(write=True) as session:
            flow = authorize(session, request, body, lock=True)
            _pending(flow, clock())
            values = unseal(settings, flow)
            if values["method"] != "github" or not values.get("github_id"):
                raise HTTPException(409, "Start a new signup to change this email.")
            _, required_email, _ = _admission(session, settings, values["admission_token"], None, clock())
            values.pop("code", None)
            values.pop('email_proof', None)
            values["email"] = required_email
            flow.state, flow.verified_at, flow.code_mac, flow.code_expires_at = "email", None, None, None
            flow.last_send_id, flow.last_sent_at = None, None
            flow.encrypted = seal(settings, flow.id, "flow", values)
            session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id == flow.id))
            return presentation(session, settings, flow, clock())

    @app.post("/api/auth/registration/cancel")
    def cancel(body: FlowInput, request: Request):
        with db.transaction(write=True) as session:
            flow = authorize(session, request, body, lock=True)
            if flow.state == "complete":
                raise HTTPException(409, "Your account was already created. Use account settings to delete it.")
            flow.state, flow.expires_at, flow.encrypted, flow.code_mac = "cancelled", clock(), None, None
            session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id == flow.id))
        return {"state": "cancelled"}

    @app.post("/api/auth/registration/resend")
    def resend(body: Resend, request: Request):
        with db.transaction() as session:
            flow = authorize(session, request, body)
            _pending(flow, clock())
            if flow.last_send_id == str(body.request_id):
                return presentation(session, settings, flow, clock())
            key = flow.mailbox_key
            if flow.state != "verify" or flow.guesses >= MAX_GUESSES:
                raise HTTPException(409, "Start again to verify this email address.")
            remaining = flow.last_sent_at + RESEND_SECONDS - clock()
            if remaining > 0:
                raise HTTPException(429, "Wait a moment before resending.", headers={"Retry-After": str(max(1, int(remaining)))})
        mail_budget(request, key)
        with db.transaction(write=True) as session:
            flow = authorize(session, request, body, lock=True)
            _pending(flow, clock())
            if flow.last_send_id == str(body.request_id):
                return presentation(session, settings, flow, clock())
            if session.get(RegistrationMail, str(body.request_id)) is not None:
                raise HTTPException(409, "This resend request was already used. Check your email before trying again.")
            if flow.state != "verify" or flow.guesses >= MAX_GUESSES:
                raise HTTPException(409, "Start again to verify this email address.")
            values = unseal(settings, flow)
            _admission(session, settings, values["admission_token"], values["email"], clock())
            remaining = flow.last_sent_at + RESEND_SECONDS - clock()
            if remaining > 0:
                raise HTTPException(429, "Wait a moment before resending.", headers={"Retry-After": str(max(1, int(remaining)))})
            _queue_code(session, settings, flow, values, str(body.request_id), clock())
            session.flush()
            return presentation(session, settings, flow, clock())

    @app.post("/api/auth/registration/verify")
    def verify(body: Verify, request: Request):
        with db.transaction() as session:
            flow = authorize(session, request, body)
            key = flow.mailbox_key
        throttle(request, "registration-guess", 30, 3600)
        throttle(request, "registration-guess-mailbox", 20, 3600, handle=key)
        failure = None
        with db.transaction(write=True) as session:
            flow = authorize(session, request, body, lock=True)
            _pending(flow, clock())
            if flow.state == "details":
                return presentation(session, settings, flow, clock())
            valid = (flow.state == "verify" and flow.guesses < MAX_GUESSES and flow.code_expires_at > clock()
                     and hmac.compare_digest(flow.code_mac, digest(settings, "code",
                         [flow.id, flow.generation, body.code.get_secret_value()])))
            if not valid:
                flow.guesses += 1
                failure = HTTPException(400, "That code is incorrect or has expired. Check the email or request another code."
                                        if flow.guesses < MAX_GUESSES else "Too many attempts. Start again to verify your email.")
            else:
                values = unseal(settings, flow)
                _admission(session, settings, values["admission_token"], values["email"], clock())
                values.pop("code", None)
                values['email_proof'] = 'crucible-code-v1'
                flow.encrypted = seal(settings, flow.id, "flow", values)
                flow.state, flow.verified_at, flow.code_mac = "details", clock(), None
                flow.expires_at = min(flow.expires_at, clock() + PROOF_SECONDS)
                session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id == flow.id))
                result = presentation(session, settings, flow, clock())
        if failure:
            raise failure
        return result

    def completion_fingerprint(body):
        return digest(settings, "completion", [body.handle,
            body.password.get_secret_value() if body.password else None])

    def recover(session, request, body, flow, response):
        # The original anonymous session was deleted by the completed Join.
        # Its CSRF proof plus the independent per-tab binding can replay only
        # this receipt, never restore a credential revoked since completion.
        raw = request.cookies.get(settings.cookie_name, "")
        supplied = request.headers.get("x-csrf-token", "")
        if not raw.isascii() or len(raw) > 128 or not supplied.isascii():
            raise HTTPException(403, "Your session changed. Sign in to continue.")
        if (flow.completion_id != str(body.request_id) or flow.completion_hash != completion_fingerprint(body)
                or flow.expires_at <= clock() or not flow.session_receipt):
            raise HTTPException(409, "Your account was already created. Sign in to continue.")
        receipt = unseal(settings, flow, receipt=True)
        if token_hash(raw) not in {flow.session_hash, token_hash(receipt["session"])}:
            raise HTTPException(403, "Use the tab where you created the account.")
        if not (hmac.compare_digest(supplied, mac(settings.secret, "csrf-v1", raw.encode("ascii"))) or
                hmac.compare_digest(token_hash(supplied), receipt["original_csrf_hash"])):
            raise HTTPException(403, "Your session changed. Sign in to continue.")
        user = beta.lock_user(session, flow.completed_user_id)
        beta.require_not_suspended(session, user)
        beta.require_access(session, settings, user, clock())
        credential = session.get(LoginSession, token_hash(receipt["session"]))
        if (credential is None or credential.user_id != user.id or credential.expires_at <= clock()
                or user.password_hash != receipt["password_hash"]):
            raise HTTPException(409, "Your account was created, but this sign-in has ended. Sign in again.")
        response.set_cookie(settings.cookie_name, receipt["session"],
            max_age=max(1, int(credential.expires_at - clock())), httponly=True,
            secure=settings.production, samesite="strict", path="/")
        response.body = json.dumps(session_payload(user, receipt["session"], session)).encode()
        response.headers["content-length"] = str(len(response.body))
        return response

    @app.post("/api/auth/registration/complete")
    def complete(body: Complete, request: Request):
        enabled(request)
        throttle(request, "registration-complete", 30, 3600)
        response = JSONResponse({})
        with db.transaction() as session:
            flow = _read_flow(session, body)
            if flow.state != "complete":
                authorize(session, request, body)
                _pending(flow, clock())
                values = unseal(settings, flow)
                if flow.state != "details" or not _email_verified(flow, values):
                    raise HTTPException(409, "Verify your email before joining.")
                if _existing(session, settings, values["email"]):
                    raise HTTPException(409, "This email already has an account. Sign in or reset your password.")
                if (values["method"] == "email") != (body.password is not None):
                    raise HTTPException(422, "Choose a password for email signup; GitHub signup uses your GitHub account.")
                _admission(session, settings, values["admission_token"], values["email"], clock())
                needs_password = body.password is not None
            else:
                needs_password = False
        encoded = password_operation(passwords.hash, body.password.get_secret_value()) if needs_password else None
        try:
            with db.transaction(write=True) as session:
                # A completed flow is immutable; hold User before any Flow
                # lock for replay so credential revocation has one lock order.
                flow = _read_flow(session, body)
                if flow.state == "complete":
                    return recover(session, request, body, flow, response)
                flow = _read_flow(session, body, lock=True)
                # A racing identical completion may have finished while waiting.
                # Release its row lock before taking User for receipt recovery.
                if flow.state == "complete":
                    raise _CompletionRace()
                authorize(session, request, body)
                _pending(flow, clock())
                values = unseal(settings, flow)
                if flow.state != "details" or not _email_verified(flow, values):
                    raise HTTPException(409, "Verify your email before joining.")
                # Hashing runs outside the transaction. A GitHub callback may
                # have changed the method since the initial request check.
                if (values["method"] == "email") != (body.password is not None):
                    raise HTTPException(422, "Choose a password for email signup; GitHub signup uses your GitHub account.")
                if _existing(session, settings, values["email"]):
                    raise HTTPException(409, "This email already has an account. Sign in or reset your password.")
                admission, email, _ = _admission(session, settings, values["admission_token"], values["email"], clock(), lock=True)
                user = User(id=str(uuid4()), handle=body.handle, password_hash=encoded, created_at=clock())
                session.add(user)
                session.flush()
                session.add(beta.VerifiedMailbox(user_id=user.id, email=email, verified_at=flow.verified_at))
                if values["method"] == "github":
                    from .github_auth import GitHubIdentity
                    if not values.get("github_id"):
                        raise HTTPException(409, "Restart GitHub signup.")
                    session.add(GitHubIdentity(github_user_id=values["github_id"], user_id=user.id,
                        github_login=values["github_login"], created_at=clock(), last_login_at=clock()))
                if settings.access_mode == "beta":
                    if isinstance(admission, beta.BetaSignupLink):
                        invitation, _ = beta.invitation_for_signup_link(session, settings, admission, email, clock())
                        if admission.single_use:
                            admission.redeemed_by, admission.redeemed_at = user.id, clock()
                    else:
                        invitation = admission
                        source = session.get(beta.BetaSignupInvitation, invitation.id)
                        if source:
                            link = session.get(beta.BetaSignupLink, source.signup_link_id)
                            if link.single_use:
                                link.redeemed_by, link.redeemed_at = user.id, clock()
                    invitation.redeemed_by, invitation.redeemed_at = user.id, clock()
                    beta.set_membership(session, user.id, "active", clock(), actor_id=user.id,
                                        reason="Verified signup")
                    beta._event(session, user.id, user.id, "invitation_redeemed", clock(), invitation_id=invitation.id)
                previous = identity(request, session, mutation=True)
                session.delete(previous)
                raw = issue_session(response, session, user.id)
                flow.state, flow.completed_user_id, flow.completed_at = "complete", user.id, clock()
                flow.completion_id, flow.completion_hash = str(body.request_id), completion_fingerprint(body)
                flow.expires_at = clock() + RECEIPT_SECONDS
                flow.session_receipt = seal(settings, flow.id, "receipt", {"session": raw, "password_hash": encoded,
                    "original_csrf_hash": token_hash(request.headers.get("x-csrf-token", ""))})
                flow.encrypted = flow.code_mac = None
                session.execute(delete(RegistrationMail).where(RegistrationMail.flow_id == flow.id))
                session.flush()
                response.body = json.dumps(session_payload(user, raw, session)).encode()
                response.headers["content-length"] = str(len(response.body))
        except IntegrityError:
            raise HTTPException(409, "That username, email or GitHub account is already in use. Choose another username or sign in to your existing account.") from None
        except _CompletionRace:
            with db.transaction(write=True) as session:
                return recover(session, request, body, _read_flow(session, body), response)
        return response


class _CompletionRace(Exception):
    """Restart receipt recovery without carrying a pending-flow row lock."""
