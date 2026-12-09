"""Actual loopback ASGI app with disposable data and a portable test catalogue.

This entry point is development-only: never installed in the runtime image, never
reads Settings.from_env, and never connects to PostgreSQL, SMTP or GitHub.
The default test catalogue is portable. --presentation-preview explicitly uses
the complete verified registry and the same note presentation as the website.
"""
from pathlib import Path
import argparse
import json
import os
import secrets
import sys
import tempfile
import time
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from crucible import beta_access, bounty_allowance, dh_v3, dh_v4, github_auth, kem, notebook, registry
from crucible.bounty_models import BountyPolicy
from crucible.app import create_app, current_round
from crucible.config import HOSTED_NOTE_PRESENTATIONS, Settings
from crucible.db import LoginSession, User
from crucible.security import passwords, token_hash
import uvicorn

ORIGIN = "http://127.0.0.1:8029"
PASSWORD = "Synthetic browser fixture password"


class PresentationPreviewSettings(Settings):
    @property
    def cookie_name(self):
        # Independent manual previews must not overwrite each other's sessions.
        return f"crucible_preview_{urlsplit(self.origins[0]).port}"


def stable_round_clock(*, wall_time=None, monotonic=time.monotonic):
    """Start automated journeys one minute into a round; keep time advancing.

    Browser shards are capped at 18 minutes, well before the remaining 59-minute
    deadline. Frontend time still comes from the real API's server_time offset.
    This avoids a journey expiring solely because CI started near the hour.
    """
    start = monotonic()
    base = current_round(time.time() if wall_time is None else wall_time)["starts_at"] + 60
    return lambda: base + monotonic() - start


def use_participation_catalogue():
    # The code-family releases can display their reviewed profiles on any host.
    # Generating an instance still requires the release's pinned native worker.
    families = {'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'ml-kem',
                'frodokem', 'hqc', 'classic-mceliece', 'mr39'}
    registry.CURRENT = {key: value for key, value in registry.CURRENT.items() if key in families}
    registry.ADAPTERS = {key: value for key, value in registry.ADAPTERS.items()
                         if key[0] in {'rsa-kem', 'teaching-dh-kem'} or registry.CURRENT.get(key[0]) == key[1]}


def main(*, presentation_preview=False, port=8029, review_queue_fixtures=False, participation_policy_fixtures=False,
         stable_round=False, public_signup=False, registration_flow=False, public_preview_fixtures=False):
    if presentation_preview and stable_round:
        raise ValueError("Manual previews retain the real clock.")
    clock = stable_round_clock() if stable_round else time.time
    # Keep the current portable release and its declared record-comparison
    # sources together. Record pages must be able to resolve v2/v3 receipts.
    # Native pin checks are not bypassed or altered in application code.
    if participation_policy_fixtures:
        use_participation_catalogue()
    elif not presentation_preview:
        registry.ADAPTERS = {(adapter.SCHEME_ID, adapter.SCHEME_VERSION): adapter
                             for adapter in (kem, dh_v3, dh_v4, registry.lattice_frodo_v3)}
        registry.CURRENT = {adapter.SCHEME_ID: adapter.SCHEME_VERSION for adapter in (dh_v4, registry.lattice_frodo_v3)}
        # Historical synthetic browser journeys still exercise issuance. This
        # fixture-only override is not used by previews or participation tests.
        from crucible import challenge_safety
        challenge_safety.LOCKED_SCHEMES = frozenset()
    with tempfile.TemporaryDirectory(prefix="crucible-browser-checks-") as tmp:
        queue_reviewer_id = str(uuid4())
        review_only_id = str(uuid4())
        outbox = Path(os.environ.get("CRUCIBLE_BROWSER_OUTBOX", tmp + "/outbox"))
        outbox.mkdir(parents=True, exist_ok=True, mode=0o700)
        settings_type = PresentationPreviewSettings if presentation_preview else Settings
        settings = settings_type("sqlite:///" + tmp + "/fixture.db", secrets.token_bytes(32),
                            origins=(f"http://127.0.0.1:{port}",), access_mode="beta", rate_limits=False,
                            note_presentation_bindings_path=str(HOSTED_NOTE_PRESENTATIONS)
                                if presentation_preview or participation_policy_fixtures else None,
                            reviewer_ids=(review_only_id,), access_admin_ids=(queue_reviewer_id,),
                            mail_backend="local", mail_outbox_dir=str(outbox),
                            mail_from="Crucible preview <preview@example.invalid>",
                            registration_flow_enabled=registration_flow,
                            github_login_enabled=True, github_client_id="synthetic-browser-client",
                            github_client_secret="synthetic-browser-provider-secret")
        app = create_app(settings, clock=clock, initialize=True)
        # Browser tests intercept the provider navigation. The application still
        # performs its real state/binding/session checks; no external token call.
        def fixture_identity(_settings, code, _verifier):
            if code.startswith("synthetic-new-"):
                suffix = code.rsplit("-", 1)[-1]
                return "9000" + suffix, "new-" + suffix
            return "123456", "browser-alice"
        github_auth.fetch_identity = fixture_identity
        now = clock()
        encoded = passwords.hash(PASSWORD)
        with app.state.db.transaction(write=True) as session:
            # create_all is test-only and does not execute migration policy seeds.
            # Use the reviewed initial policy, never illustrative tasks or awards.
            session.add(BountyPolicy(id=bounty_allowance.INITIAL_ID,
                effective_month=bounty_allowance.INITIAL_MONTH,
                configuration=dict(bounty_allowance.INITIAL_CONFIGURATION), created_at=now))
            for actor in ("alice", "bob", "revoked", "bulkdesktop", "bulkmobile", "queueauthor", "queuereviewer", "reviewonly", "numbers",
                          "discoverydesktop", "discoverymobile", "formsdesktop", "formsmobile", "pagingwarm", "pagingserver"):
                user = User(id=queue_reviewer_id if actor == "queuereviewer" else review_only_id if actor == "reviewonly" else str(uuid4()), handle="browser_" + actor,
                            password_hash=encoded, created_at=now)
                session.add(user)
                session.flush()
                beta_access.set_membership(session, user.id,
                                           "revoked" if actor == "revoked" else "active", now)
                if actor == "alice":
                    alice_id = user.id
                    session.add(github_auth.GitHubIdentity(github_user_id="123456", user_id=user.id,
                        github_login="browser-alice", created_at=now, last_login_at=now))
                if actor == "revoked":
                    session.add(LoginSession(token_hash=token_hash("synthetic-revoked-browser-cookie"),
                                             user_id=user.id, expires_at=now + 3600))
                    continue
                if actor == "queueauthor" and not review_queue_fixtures:
                    continue
                content = {"title": actor.title() + " browser-only private note",
                           "claim": "Synthetic browser fixture, not research.",
                           "conditions": "Private to this disposable test account.",
                           "body": actor.upper() + "_PRIVATE_BROWSER_BODY", "tags": ["fixture"]}
                note = notebook.NotebookNote(id=str(uuid4()), author_id=user.id, created_at=now,
                    latest_revision=1, idempotency_key=str(uuid4()), request_sha256="0" * 64)
                session.add(note)
                session.flush()
                revision = notebook.NotebookRevision(id=str(uuid4()), note_id=note.id, revision=1,
                    created_at=now, content=content, content_sha256=notebook._hash(content),
                    idempotency_key=str(uuid4()), request_sha256="1" * 64)
                session.add(revision)
                if actor in {"pagingwarm", "pagingserver"}:
                    # Paging coverage must not depend on the editorial catalogue's size.
                    # Only these disposable accounts can see these private fixtures.
                    for index in range(20):
                        page_content = {**content, "title": f"Private paging fixture {index:02d}"}
                        page_note = notebook.NotebookNote(id=str(uuid4()), author_id=user.id,
                            created_at=now + index / 1000, latest_revision=1,
                            idempotency_key=str(uuid4()), request_sha256="6" * 64)
                        session.add(page_note)
                        session.flush()
                        session.add(notebook.NotebookRevision(id=str(uuid4()), note_id=page_note.id,
                            revision=1, created_at=page_note.created_at, content=page_content,
                            content_sha256=notebook._hash(page_content), idempotency_key=str(uuid4()),
                            request_sha256="7" * 64))
                if actor == "queueauthor":
                    session.flush()
                    session.add(notebook.NotebookPublication(id=str(uuid4()), revision_id=revision.id,
                        author_id=user.id, requested_at=now, idempotency_key=str(uuid4()),
                        request_sha256="2" * 64, test_only_self_review=False))
                    # Three queue pages exercise real authorized cursor reads.
                    # Keep the named reader fixture first in the oldest-first queue.
                    for index in range(1, 52):
                        queued_content = {**content, "title": f"Later publication fixture {index:02d}"}
                        queued_note = notebook.NotebookNote(id=str(uuid4()), author_id=user.id,
                            created_at=now + index / 1000, latest_revision=1, idempotency_key=str(uuid4()),
                            request_sha256="3" * 64)
                        session.add(queued_note)
                        session.flush()
                        queued_revision = notebook.NotebookRevision(id=str(uuid4()), note_id=queued_note.id,
                            revision=1, created_at=now + index / 1000, content=queued_content,
                            content_sha256=notebook._hash(queued_content), idempotency_key=str(uuid4()),
                            request_sha256="4" * 64)
                        session.add(queued_revision)
                        session.flush()
                        session.add(notebook.NotebookPublication(id=str(uuid4()), revision_id=queued_revision.id,
                            author_id=user.id, requested_at=now + index / 1000, idempotency_key=str(uuid4()),
                            request_sha256="5" * 64, test_only_self_review=False))
            if public_preview_fixtures:
                from preview_fixtures import seed
                seed(session, alice_id, queue_reviewer_id, now)
            # Publicly known tokens belong only to this disposable database.
            # Real production invitations and provider credentials are not used.
            for kind, letter in [("used", "r"), ("used_expired", "o"), ("expired", "e"), ("valid", "v"), ("verification", "m"), ("password-desktop", "p"), ("password-mobile", "q"), ("github-desktop", "g"), ("github-mobile", "h")]:
                expired, used = kind in {"expired", "used_expired"}, kind.startswith("used")
                session.add(beta_access.BetaInvitation(id=str(uuid4()), token_hash=token_hash("cri_" + letter * 43),
                    email="invite-" + kind + "@example.invalid", created_at=now - 8 * 86400 if expired else now - 60,
                    expires_at=now - 1 if expired else now + 7 * 86400, send_count=0, failed_attempts=0,
                    redeemed_at=now - 30 if used else None, redeemed_by=alice_id if used else None))
            preview_invitation, preview_link = beta_access.create_invitation(session, settings, "preview@example.invalid", now)
            signup = beta_access.create_signup_link(session, settings, "Browser signup fixture", now)
            session.flush()
            signup_url = beta_access.signup_link_data(settings, signup, now)["url"]
            if public_signup:
                beta_access.create_signup_link(session, settings, "Public signup", now,
                                               request_id=beta_access.PUBLIC_SIGNUP_ID)
            prepared_links = []
            for width in (1440,390):
                prepared = beta_access.create_signup_link(session,settings,f'Browser prepared link {width}',now,single_use=True)
                session.flush()
                prepared_links.append({'width':width,'url':beta_access.signup_link_data(settings,prepared,now)['url']})
        (outbox / "invitation.json").write_text(json.dumps({"invitation_url": preview_link,
            "email": preview_invitation.email, "expires_at": preview_invitation.expires_at}))
        (outbox / "signup.json").write_text(json.dumps({"url": signup_url}))
        (outbox / 'prepared-links.json').write_text(json.dumps(prepared_links))
        print("Disposable browser fixture ready; " + ("full current catalogue and hosted note presentation." if presentation_preview else
              "current portable catalogue with real participation policy." if participation_policy_fixtures else
              "synthetic DH/Frodo lifecycle catalogue."), flush=True)
        print("Local test invitation and verification emails: " + str(outbox), flush=True)
        try:
            uvicorn.run(app, host="127.0.0.1", port=port, access_log=False, log_level="warning", proxy_headers=False)
        finally:
            app.state.db.engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presentation-preview", action="store_true")
    parser.add_argument("--port", type=int, default=8029)
    parser.add_argument("--review-queue-fixtures", action="store_true",
                        help="Seed synthetic publication requests for automated pagination checks.")
    parser.add_argument("--participation-policy-fixtures", action="store_true",
                        help="Use current portable adapters and the real participation locks.")
    parser.add_argument("--stable-round-clock", action="store_true",
                        help="Start automated journeys inside a round with a progressing synthetic clock.")
    parser.add_argument("--public-signup", action="store_true", help="Open a disposable public signup window.")
    parser.add_argument("--registration-flow", action="store_true", help="Test verification-first signup on disposable data.")
    parser.add_argument("--public-preview-fixtures", action="store_true", help="Seed public listing pages in the disposable database.")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose an unprivileged loopback port.")
    main(presentation_preview=args.presentation_preview, port=args.port,
         review_queue_fixtures=args.review_queue_fixtures, participation_policy_fixtures=args.participation_policy_fixtures,
         stable_round=args.stable_round_clock, public_signup=args.public_signup, registration_flow=args.registration_flow,
         public_preview_fixtures=args.public_preview_fixtures)
