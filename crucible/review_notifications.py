"""Private reviewer alerts and a retryable email outbox.

Alerts are created in the submission transaction. Email contains only a task
type and a sign-in link; the existing review routes enforce access to evidence.
"""
import asyncio
from contextlib import suppress
from email.message import EmailMessage
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import Float, ForeignKey, Integer, String, UniqueConstraint, func, select, update
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, User

LABELS = {"scheme": "Scheme proposal", "research": "Research proposal",
          "publication": "Note publication", "bounty": "Bounty proposal",
          "bounty_solution": "Bounty contribution"}


class ReviewAlert(Base):
    __tablename__ = "review_alerts"
    __table_args__ = (UniqueConstraint("recipient_id", "event_key", name="uq_review_alert_event"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    recipient_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    event_key: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(24))
    route: Mapped[str] = mapped_column(String(240))
    created_at: Mapped[float] = mapped_column(Float)
    seen_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    emailed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    available_at: Mapped[float] = mapped_column(Float, index=True)
    lease_until: Mapped[float] = mapped_column(Float, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


def enqueue(session, settings, *, kind, event_key, route, author_id, now):
    if kind not in LABELS or not route.startswith("#reviews?"):
        raise ValueError("Invalid review alert.")
    for recipient in sorted(set(settings.reviewer_ids) - {author_id}):
        if not session.scalar(select(ReviewAlert.id).where(
                ReviewAlert.recipient_id == recipient, ReviewAlert.event_key == event_key)):
            session.add(ReviewAlert(id=str(uuid4()), recipient_id=recipient, event_key=event_key,
                kind=kind, route=route, created_at=now, available_at=now, lease_until=0, attempts=0))


def deliver_one(db, settings, now):
    """Claim one email without holding a transaction during network delivery."""
    from . import beta_access, mail_delivery
    if settings.mail_backend == "disabled" or not settings.reviewer_ids:
        return False
    with db.transaction(write=True) as session:
        row = session.scalar(select(ReviewAlert).where(ReviewAlert.emailed_at.is_(None),
            ReviewAlert.available_at <= now, ReviewAlert.lease_until <= now,
            ReviewAlert.recipient_id.in_(settings.reviewer_ids))
            .order_by(ReviewAlert.created_at, ReviewAlert.id).with_for_update(skip_locked=True).limit(1))
        if row is None:
            return False
        mailbox = session.get(beta_access.VerifiedMailbox, row.recipient_id)
        user = session.get(User, row.recipient_id)
        if mailbox is None or not beta_access.access_payload(session, settings, user)["allowed"]:
            row.available_at = now + 3600
            return True
        row.lease_until = now + 60
        row.attempts += 1
        alert_id, recipient, kind, route, attempt = row.id, mailbox.email, row.kind, row.route, row.attempts
    message = EmailMessage()
    message["From"], message["To"] = settings.mail_from, recipient
    message["Subject"] = "Crucible: new " + LABELS[kind].lower() + " to review"
    message["Message-ID"] = "<review-" + alert_id + "@crucible>"
    message.set_content("A new " + LABELS[kind].lower() + " was submitted for review.\n\n"
        "Sign in to your reviewer account:\n" + settings.origins[0] + "/" + route +
        "\n\nThis alert does not approve, publish or activate the submission.\n")
    delivered = False
    try:
        mail_delivery._deliver(settings, message)
        delivered = True
    except mail_delivery.DeliveryUnavailable:
        pass  # Keep the outbox item; never fail or duplicate the submission.
    with db.transaction(write=True) as session:
        row = session.get(ReviewAlert, alert_id)
        if row and row.emailed_at is None and row.attempts == attempt:
            row.lease_until = 0
            if delivered:
                row.emailed_at = now
            else:
                row.available_at = now + min(3600, 30 * 2 ** min(attempt, 7))
    return True


class ReadInput(BaseModel):
    ids: list[str] = Field(max_length=50)


def register_routes(app, db, settings, clock, user_for):
    def reviewer(request, session, mutation=False):
        user = user_for(request, session, mutation=mutation)
        if "authorization" in request.headers or user.id not in settings.reviewer_ids:
            raise HTTPException(403, "Reviewer browser access required.")
        return user

    @app.get("/api/reviewer/alerts")
    def alerts(request: Request):
        with db.transaction() as session:
            user = reviewer(request, session)
            query = select(ReviewAlert).where(ReviewAlert.recipient_id == user.id)
            count = session.scalar(select(func.count()).select_from(ReviewAlert).where(
                ReviewAlert.recipient_id == user.id, ReviewAlert.seen_at.is_(None)))
            rows = session.scalars(query.order_by(ReviewAlert.seen_at.is_not(None),
                ReviewAlert.created_at.desc(), ReviewAlert.id.desc()).limit(50))
            return {"unread": count, "alerts": [{"id": row.id, "label": LABELS[row.kind],
                "route": row.route, "created_at": row.created_at, "unread": row.seen_at is None} for row in rows]}

    @app.post("/api/reviewer/alerts/read")
    def read_alerts(body: ReadInput, request: Request):
        with db.transaction(write=True) as session:
            user = reviewer(request, session, True)
            session.execute(update(ReviewAlert).where(ReviewAlert.recipient_id == user.id,
                ReviewAlert.id.in_(body.ids), ReviewAlert.seen_at.is_(None)).values(seen_at=clock()))
            return {"recorded": True}

    async def sender():
        while True:
            try:
                # Bound each pass so one process cannot monopolize the outbox.
                for _ in range(20):
                    if not await asyncio.to_thread(deliver_one, db, settings, clock()):
                        break
            except Exception:
                # Delivery retries remain durable. Do not log recipient data.
                pass
            await asyncio.sleep(10)

    if settings.mail_backend != "disabled" and settings.reviewer_ids:
        @app.on_event("startup")
        async def start_sender():
            app.state.review_email_task = asyncio.create_task(sender())

        @app.on_event("shutdown")
        async def stop_sender():
            task = app.state.review_email_task
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
