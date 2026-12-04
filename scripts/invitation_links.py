"""Prepare private single-use link batches offline; activate on the intended host.

Preparation creates no accounts, sends no email and requires no server secret.
Activation is a separate, atomic, idempotent database operation after migration.
"""
import argparse
import csv
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import secrets
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select

from crucible import beta_access as beta
from crucible.config import load_settings
from crucible.db import Database, User

FORMAT = "crucible.single-use-invitations.v1"


def origin_value(value):
    parts = urlsplit(value)
    if (parts.scheme not in {"https", "http"} or not parts.netloc or parts.username or parts.password
            or parts.path not in {"", "/"} or parts.query or parts.fragment
            or (parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"})):
        raise ValueError("Use an HTTPS origin, or an HTTP loopback origin for local testing.")
    return value.rstrip("/")


def private_write(path, content):
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="") as file:
        file.write(content)


def prepare(directory, count, origin, label):
    if not 1 <= count <= 1000 or not 1 <= len(label.strip()) <= 90:
        raise ValueError("Choose 1..1000 links and a label of 1..90 characters.")
    origin = origin_value(origin)
    manifest = {"format": FORMAT, "batch_id": str(uuid4()), "origin": origin, "label": label.strip(),
                "prepared_at": datetime.now(timezone.utc).isoformat(),
                "links": [{"id": str(uuid4()), "token": "crs_" + secrets.token_urlsafe(32)} for _ in range(count)]}
    # Never overwrite a previous batch or an operator's distribution annotations.
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    private_write(directory / "manifest.json", json.dumps(manifest, indent=2) + "\n")
    csv_text = io.StringIO(newline="")
    writer = csv.writer(csv_text)
    writer.writerow(["number", "id", "url", "assigned_to", "shared_at", "notes"])
    for index, link in enumerate(manifest["links"], 1):
        writer.writerow([index, link["id"], origin + "/#signup?token=" + link["token"], "", "", ""])
    private_write(directory / "links.csv", csv_text.getvalue())
    private_write(directory / "README.txt",
        f"{label.strip()} — {count} individually issued, single-use invitations\n"
        f"Batch: {manifest['batch_id']}\nOrigin: {origin}\n\n"
        "PREPARED, NOT YET REGISTERED. Register this batch on the intended host after release.\n"
        "An unassigned link cannot be used and has no expiry clock. A reviewer assigns\n"
        "an email in Invitations & access → Prepared links. That sends the invitation\n"
        "and starts its seven-day deadline. The email includes the exact UTC expiry.\n"
        "Keep this directory private and outside version control. URLs are bearer credentials.\n"
        "Use links.csv to assign one row per recipient; keep your distribution annotations there.\n"
        "Do not edit manifest.json. Back it up privately; the server stores token hashes only.\n"
        "Opening a link or entering an email does not consume it. The first successful\n"
        "email verification and admission consumes it; existing members keep access.\n\n"
        "After the reviewed schema/code release, run on the intended service host with its existing configuration:\n"
        "  python -B -m scripts.invitation_links activate --manifest PATH/manifest.json\n"
        "Retain the JSON registration receipt. Retrying the same manifest never resets a deadline.\n"
        f"  python -B -m scripts.invitation_links status --batch-id {manifest['batch_id']}\n"
        "Status lists IDs and joined handles without tokens. It does not overwrite your CSV.\n")
    return {"status": "prepared_not_active", "batch_id": manifest["batch_id"], "count": count,
            "directory": str(directory.resolve()), "origin": origin}


def read_manifest(path):
    with path.open("rb") as file:
        content = file.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise ValueError("The invitation manifest is too large.")
    value = json.loads(content)
    if not isinstance(value, dict) or value.get("format") != FORMAT:
        raise ValueError("Unsupported invitation manifest.")
    UUID(value["batch_id"])
    origin_value(value["origin"])
    if not isinstance(value.get("label"), str) or not 1 <= len(value["label"]) <= 90:
        raise ValueError("Invalid batch label.")
    links = value.get("links")
    if not isinstance(links, list) or not 1 <= len(links) <= 1000:
        raise ValueError("A batch must contain 1..1000 links.")
    identifiers, tokens = set(), set()
    for link in links:
        identifier = str(UUID(link["id"]))
        token = link["token"]
        if identifier != link["id"] or not beta._SIGNUP_LINK.fullmatch(token) or identifier in identifiers or token in tokens:
            raise ValueError("Invalid or duplicated invitation entry.")
        identifiers.add(identifier)
        tokens.add(token)
    return value


def activate(session, settings, manifest, now):
    if manifest["origin"] != settings.origins[0]:
        raise ValueError("The batch origin does not match the configured server. No links were activated.")
    existing = session.scalars(select(beta.BetaSignupLink).where(beta.BetaSignupLink.batch_id == manifest["batch_id"])).all()
    if existing and {row.id for row in existing} != {item["id"] for item in manifest["links"]}:
        raise ValueError("This batch ID already exists with different entries.")
    for index, item in enumerate(manifest["links"], 1):
        beta.create_signup_link(session, settings, f"{manifest['label']} {index:03d}", now,
            request_id=item["id"], single_use=True,
            batch_id=manifest["batch_id"], _token=item["token"])
    session.flush()
    return {"status": "registered" if not existing else "already_registered", "batch_id": manifest["batch_id"],
            "origin": manifest["origin"], "count": len(manifest["links"]), "expiry_starts": "email_assignment"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare_parser = sub.add_parser("prepare", help="Save private CSV and activation manifest; no database or email")
    prepare_parser.add_argument("--count", type=int, default=100)
    prepare_parser.add_argument("--origin", required=True)
    prepare_parser.add_argument("--label", required=True)
    prepare_parser.add_argument("--output-dir", type=Path, required=True)
    activate_parser = sub.add_parser("activate", help="Atomically activate a prepared batch on the configured server")
    activate_parser.add_argument("--manifest", type=Path, required=True)
    for action in ("status", "revoke"):
        command = sub.add_parser(action)
        command.add_argument("--batch-id", required=True)
        if action == "revoke":
            command.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            result = prepare(args.output_dir, args.count, args.origin, args.label)
        else:
            manifest = None
            if args.action == "activate":
                manifest = read_manifest(args.manifest)
            else:
                UUID(args.batch_id)
            if args.action == "revoke" and not 1 <= len(args.reason.strip()) <= 500:
                raise ValueError("Supply a reason of 1..500 characters.")
            settings = load_settings()
            db = Database(settings.database_url)
            try:
                with db.transaction(write=args.action != "status") as session:
                    now = time.time()
                    if args.action == "activate":
                        result = activate(session, settings, manifest, now)
                    else:
                        rows = session.scalars(select(beta.BetaSignupLink).where(beta.BetaSignupLink.batch_id == args.batch_id)
                                               .order_by(beta.BetaSignupLink.label)).all()
                        if not rows:
                            raise ValueError("Batch not found.")
                        if args.action == "revoke":
                            for row in rows:
                                beta.revoke_signup_link(session, row.id, now, reason="Operator: " + args.reason)
                        result = {"batch_id": args.batch_id, "links": [
                            {"id": row.id, "label": row.label, "status": beta.signup_link_status(row, now),
                             "expires_at": row.expires_at, "joined_at": row.redeemed_at,
                             "assigned_email": row.assigned_email, "assigned_at": row.assigned_at,
                             "joined_handle": session.get(User, row.redeemed_by).handle if row.redeemed_by else None}
                            for row in rows]}
            finally:
                db.engine.dispose()
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, KeyError, TypeError, OSError, HTTPException) as error:
        # Never echo malformed manifest contents, URLs or database credentials.
        import sys
        message = error.detail if isinstance(error, HTTPException) else "Invalid input or private output path; check arguments and manifest."
        print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
