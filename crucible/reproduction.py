"""Frozen public inputs for replay; never a participant-code execution service.

Only consistent successful recoveries become replayable, after their round.
Beta membership and agent scopes still apply. Candidate checks are stateless:
they do not create submissions, change records, award points or certify a run.
"""
import hashlib
import hmac
import json
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from .method_sources import source_descriptor
from .schemas import Input
from .security import target_mac
from .submission_records import record_query


class CheckInput(Input):
    challenge_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate: str = Field(min_length=2, max_length=8192, pattern=r"^(?:[0-9a-fA-F]{2})+$")


def canonical_sha256(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def replay_record(session, identifier, now):
    record = session.execute(record_query(str(identifier))).first()
    if record is None or not record.Submission.correct:
        raise HTTPException(404, "Reproduction not found.")
    if now < record.Challenge.ends_at:
        raise HTTPException(409, "Reproduction becomes available when the original round closes.")
    return record


def challenge_package(challenge):
    # Preserve the original manifest and public input, never reconstruct them
    # from today's registry, progression, implementation or random generator.
    return {
        "format": "crucible-challenge-v1",
        "objective": "Recover the complete encapsulated shared secret.",
        "challenge": {
            "id": challenge.id, "scheme_id": challenge.scheme_id,
            "scheme_version": challenge.scheme_version, "profile_id": challenge.profile_id,
            "round_id": challenge.round_id, "issued_at": challenge.issued_at,
            "starts_at": challenge.starts_at, "ends_at": challenge.ends_at,
            "public": challenge.public_data, "status": "solved",
        },
        "scheme_manifest": challenge.manifest,
        "deadline_rule": "Historical replay only; this does not open another scored attempt.",
    }


def register_routes(app, db, settings, user_for, clock, throttle):
    @app.get("/api/submissions/{submission_id}/reproduction")
    def export(submission_id: UUID, request: Request):
        throttle(request, "reproduction-download", 120, 60)
        with db.transaction() as session:
            result, challenge, user, method = replay_record(session, submission_id, clock())
            package = challenge_package(challenge)
            compute = result.compute if isinstance(result.compute, dict) else {}
            value = {
                "format": "crucible-reproduction-v1",
                "submission": {
                    "id": result.id, "handle": user.handle, "status": "correct",
                    "received_at": result.received_at, "ai_model": result.ai_model or "",
                    "method": {"id": method.id, "name": method.name, "pseudocode": method.pseudocode},
                    "reported_compute": {key: compute[key] for key in (
                        "hardware", "workers", "wall_seconds", "precomputation", "peak_memory", "notes") if key in compute},
                },
                "challenge_package": package,
                "challenge_sha256": canonical_sha256(package),
                "source": source_descriptor(session, method.id),
                "verification": {"original_key_verified": True,
                                 "solver_execution_verified": False, "compute_verified": False},
            }
        return JSONResponse(value, headers={"Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="crucible-reproduction-{submission_id}.json"'})

    @app.post("/api/submissions/{submission_id}/reproduction/check")
    def check(submission_id: UUID, body: CheckInput, request: Request):
        throttle(request, "reproduction-check-ip", 300, 3600)
        with db.transaction() as session:
            account_id = user_for(request, session, mutation=True).id
        throttle(request, "reproduction-check-account", 60, 3600, account_id=account_id)
        with db.transaction() as session:
            user = user_for(request, session, mutation=True)
            if user.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            result, challenge, _, _ = replay_record(session, submission_id, clock())
            digest = canonical_sha256(challenge_package(challenge))
            if not hmac.compare_digest(body.challenge_sha256, digest):
                raise HTTPException(409, "The supplied input fingerprint does not match this frozen challenge.")
            manifest = challenge.manifest if isinstance(challenge.manifest, dict) else {}
            size = manifest.get("shared_secret_bytes")
            candidate = bytes.fromhex(body.candidate)
            if type(size) is not int or not 1 <= size <= 4096:
                raise HTTPException(409, "The historical shared-secret length is unavailable.")
            if len(candidate) != size:
                raise HTTPException(422, "Supply the complete shared secret of the declared length.")
            matched = hmac.compare_digest(target_mac(settings.secret, challenge.id, candidate), challenge.target_mac)
            return {"format": "crucible-reproduction-check-v1", "submission_id": result.id,
                    "challenge_sha256": digest, "candidate_matches": matched, "checked_at": clock(),
                    "solver_execution_verified": False, "compute_verified": False,
                    "scoring_effect": "none"}
