"""A bounded mail process: no database, provider token or captured mail logs.

SMTP's per-socket timeout does not bound DNS or the entire dialogue. Production
registration mail therefore runs in a short-lived child with a total deadline.
Credentials and code travel through stdin, never command arguments/environment.
"""
from email.message import EmailMessage
import json
import os
import subprocess
import sys
from types import SimpleNamespace

from .mail_delivery import DeliveryUnavailable, _deliver

DEADLINE_SECONDS = 20


def _message(settings, recipient, code, reference, expires_at):
    from datetime import datetime, timezone
    message = EmailMessage()
    message["From"], message["To"] = settings.mail_from, recipient
    message["Subject"] = "Your Crucible verification code"
    # Stable across retries/resends of the same still-valid code.
    from .security import mac
    message["Message-ID"] = "<" + mac(settings.secret, "signup-mail-id-v1",
        (reference + ":" + str(expires_at)).encode()) + "@crucible.fail>"
    expiry = datetime.fromtimestamp(expires_at, timezone.utc).strftime("%H:%M UTC")
    message.set_content(f"Your Crucible verification code is: {code}\n\n"
        f"Enter it in the tab where you started joining Crucible (signup {reference}). "
        f"It expires at {expiry}. Resending does not extend its expiry.\n\n"
        "No account is created until you finish and click Join. "
        "If you did not request this code, you can ignore this email.\n")
    return message


def deliver(settings, recipient, code, reference, expires_at):
    if settings.mail_backend == "local" and not settings.production:
        _deliver(settings, _message(settings, recipient, code, reference, expires_at))
        return
    if settings.mail_backend != "smtp":
        raise DeliveryUnavailable("Email verification is currently unavailable.")
    names = ("mail_backend", "production", "mail_from", "smtp_host", "smtp_port",
             "smtp_username", "smtp_password", "smtp_starttls")
    values = {name: getattr(settings, name) for name in names}
    values["secret"] = settings.secret.hex()
    payload = json.dumps({"settings": values, "recipient": recipient, "code": code,
                          "reference": reference, "expires_at": expires_at}).encode()
    try:
        result = subprocess.run([sys.executable, "-m", "crucible.registration_mail"],
            input=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=os.path.dirname(os.path.dirname(__file__)),
            env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
            timeout=DEADLINE_SECONDS, check=False, close_fds=True)
        if result.returncode != 0:
            raise DeliveryUnavailable("Email delivery could not be confirmed.")
    except (OSError, subprocess.TimeoutExpired):
        raise DeliveryUnavailable("Email delivery could not be confirmed.") from None


def main():
    try:
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            return 1
        values = json.loads(raw)
        settings = SimpleNamespace(**values["settings"])
        settings.secret = bytes.fromhex(settings.secret)
        _deliver(settings, _message(settings, values["recipient"], values["code"],
                                    values["reference"], values["expires_at"]))
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
