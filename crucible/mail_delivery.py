"""Small explicit mail transport; secrets are never returned to HTTP callers."""
from email.message import EmailMessage
import os
from pathlib import Path
import smtplib
import ssl
from datetime import datetime, timezone
from uuid import uuid4


class DeliveryUnavailable(RuntimeError):
    pass


def send_invitation(settings, recipient, inviter, url, expires_at):
    message = EmailMessage()
    message["From"], message["To"] = settings.mail_from, recipient
    message["Subject"] = "You're invited to Crucible"
    deadline = datetime.fromtimestamp(expires_at, timezone.utc).strftime("%d %B %Y at %H:%M UTC")
    message.set_content(
        "You have been invited to join Crucible, an invitation-only cryptography research beta.\n\n"
        f"Create an account or sign in, then verify this email address:\n{url}\n\n"
        f"This invitation works once and expires on {deadline}. "
        "Invitations are valid for seven days from issue or renewal; resending does not extend the deadline. "
        "Joining grants participant access; it does not grant reviewer permissions.\n\n"
        "If you weren't expecting this invitation, you can ignore it.\n"
    )
    _deliver(settings, message)


def send_join_code(settings, recipient, code):
    message = EmailMessage()
    message['From'], message['To'] = settings.mail_from, recipient
    message['Subject'] = 'Verify your Crucible join request'
    message.set_content(f'Your Crucible join-request verification code is: {code}\n\n'
        'Enter this code in the Request to join form. It expires in 10 minutes. '
        'Your request reaches our reviewers only after you verify this address.\n\n'
        'If you did not request to join Crucible, ignore this email.\n')
    _deliver(settings, message)


def send_join_notification(settings, recipient, application):
    message = EmailMessage()
    message['From'], message['To'] = settings.mail_from, recipient
    message['Subject'] = 'New verified request to join Crucible'
    message.set_content('A new applicant has verified their email address and requested beta access.\n\n'
        f"Name: {application['name']}\nEmail: {application['email']}\n"
        f"Institution: {application['institution'] or 'Not supplied'}\nRole: {application['role'] or 'Not supplied'}\n\n"
        f"About the applicant and why they want to join:\n{application.get('about') or 'Not supplied'}\n\n"
        'Review requests while signed in to your admin account:\n' + settings.origins[0] + '/#reviews?section=requests\n\n'
        'An approval issues an invitation; it does not grant access before signup and verification.\n')
    _deliver(settings, message)


def send_join_decline(settings, recipient):
    message = EmailMessage()
    message['From'], message['To'] = settings.mail_from, recipient
    message['Subject'] = 'Your Crucible beta request'
    message.set_content('Thank you for your interest in Crucible. We are unable to offer beta access at this time.\n\n'
        'If you have a question, contact support@crucible.fail.\n')
    _deliver(settings, message)


def send_verification(settings, recipient, code):
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = recipient
    message["Subject"] = "Your Crucible invitation verification code"
    message.set_content(
        f"Your Crucible verification code is: {code}\n\n"
        "This code expires in 10 minutes and confirms the email address on your invitation. "
        "Enter it only in the Crucible page where you requested it. "
        "If you did not request this code, ignore this message.\n\n"
        "Already have beta access? Sign in: " + settings.origins[0] + "/#auth\n"
    )
    _deliver(settings, message)


def send_password_reset(settings, recipient, url):
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = recipient
    message["Subject"] = "Reset your Crucible password"
    message.set_content(
        "Use this link to reset your Crucible password:\n\n" + url + "\n\n"
        "This link expires in 30 minutes and works once. Resetting your password "
        "signs out your browsers and connected agents. Your contributions and "
        "linked sign-in accounts are preserved.\n\n"
        "If you did not request a reset, ignore this message. Your password has not changed.\n"
    )
    _deliver(settings, message)


def send_feedback(settings, handle, text, reply_to=None):
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = "support@crucible.fail"
    message["Subject"] = "Crucible participant feedback"
    if reply_to:
        message["Reply-To"] = reply_to
    message.set_content(f"From Crucible participant: {handle}\n\n{text}\n")
    _deliver(settings, message)


def _deliver(settings, message):
    backend = getattr(settings, "mail_backend", "disabled")
    try:
        if backend == "local" and not settings.production:
            directory = Path(settings.mail_outbox_dir).expanduser()
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            # O_EXCL prevents replacing files or following a pre-existing symlink.
            path = directory / (str(uuid4()) + ".eml")
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(message.as_bytes())
            return
        if backend == "smtp" and settings.smtp_starttls:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
                client.ehlo()
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
                if settings.smtp_username:
                    client.login(settings.smtp_username, settings.smtp_password)
                client.send_message(message)
            return
    except (OSError, ValueError, smtplib.SMTPException):
        # SMTP diagnostics can contain recipients or authentication material.
        raise DeliveryUnavailable("Verification email could not be delivered. Please contact the operator.") from None
    raise DeliveryUnavailable("Verification email is not configured. Please contact the operator.")
