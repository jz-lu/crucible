"""Member feedback to one support mailbox; no arbitrary recipients or uploads."""
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import beta_access, generation, mail_delivery


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=8000)


def register_routes(app, db, settings, user_for, throttle):
    limiter = generation.GenerationLimiter(2, max_per_account=1)
    app.state.feedback_limiter = limiter

    @app.post("/api/feedback")
    def send_feedback(body: FeedbackInput, request: Request):
        if "authorization" in request.headers:
            raise HTTPException(403, "Use your signed-in browser to send feedback.")
        with db.transaction() as session:
            account_id = user_for(request, session).id
        throttle(request, "feedback-account", 5, 3600, account_id=account_id)
        throttle(request, "feedback-ip", 30, 3600)
        # One fixed shared bucket, independent of IP or participant identity.
        throttle(request, "feedback-service", 100, 3600, account_id="support-mailbox")
        try:
            with limiter.slot(account_id):
                with db.transaction(write=True) as session:
                    user = user_for(request, session, mutation=True)
                    mailbox = session.get(beta_access.VerifiedMailbox, user.id)
                    handle, reply_to = user.handle, mailbox.email if mailbox else None
                # SMTP is bounded by the existing transport and never holds a DB
                # transaction. No background task falsely acknowledges delivery.
                mail_delivery.send_feedback(settings, handle, body.message, reply_to)
        except generation.GenerationBusy:
            raise HTTPException(429, "Feedback delivery is busy. Please try again shortly.",
                                headers={"Retry-After": "5"}) from None
        except mail_delivery.DeliveryUnavailable:
            raise HTTPException(503, "We couldn't confirm delivery. Your message is still here; "
                                "try again later or email support@crucible.fail.") from None
        return {"status": "sent"}
