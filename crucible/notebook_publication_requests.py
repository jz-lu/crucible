"""One publication transaction for note and scheme-proposal entry points.

Call with the author and note locked. Consent, exact revision pins and retries
are identical whether the author uses the notebook, a specification or an agent.
"""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import defer


def request_revision(session, settings, note, user, body, now, *, summary=False):
    from . import notebook as nb, notebook_moderation, notebook_visibility
    from .publication_screening_models import ScreeningJob

    publication_query = select(nb.NotebookPublication)
    if summary:
        publication_query = publication_query.options(defer(nb.NotebookPublication.reason, raiseload=True))
    commitment = nb._hash({"note_id": note.id, "revision": body.revision,
                           "content_sha256": body.content_sha256})
    if notebook_visibility.replay(session, user.id, body.idempotency_key, commitment):
        return session.scalar(publication_query.join(nb.NotebookRevision,
            nb.NotebookRevision.id == nb.NotebookPublication.revision_id).where(
            nb.NotebookRevision.note_id == note.id, nb.NotebookRevision.revision == body.revision))
    replay = session.scalar(publication_query.where(
        nb.NotebookPublication.author_id == user.id,
        nb.NotebookPublication.idempotency_key == str(body.idempotency_key)))
    if replay:
        if replay.request_sha256 != commitment:
            raise HTTPException(409, "This publication identifier was already used for another request.")
        return replay
    from .note_mutation_policy import ensure_editable, ensure_identity_value, identity_columns
    ensure_editable(session, note.id)
    target = session.execute(select(nb.NotebookRevision.id, nb.NotebookRevision.revision,
        nb.NotebookRevision.content_sha256, *identity_columns(nb.NotebookRevision)).where(nb.NotebookRevision.note_id == note.id)
        .order_by(nb.NotebookRevision.revision.desc()).limit(1)).one()
    if target.revision != body.revision or target.content_sha256 != body.content_sha256:
        raise HTTPException(409, "Request publication of the exact latest revision. Refresh before trying again.")
    ensure_identity_value(session, note.id, (target.document_kind, target.proposal_purpose))
    from .notebook_link_policy import require_published
    from .notebook_graph import NotebookReference
    # Keep bulk/request/retry paths metadata-only. Every authored save validates
    # the full source; human and automated approval repeat that check before
    # granting visibility, including for older drafts with unindexed links.
    require_published(session, settings, session.execute(select(
        NotebookReference.target_note_id, NotebookReference.target_revision, NotebookReference.target_sha256)
        .where(NotebookReference.source_revision_id == target.id,
               # Local statements/passages are indexed against their own
               # revision. They are internal anchors, not cross-note citations.
               or_(NotebookReference.target_note_id != note.id,
                   NotebookReference.target_revision != target.revision,
                   NotebookReference.target_sha256 != target.content_sha256))).all(), author_id=user.id)
    existing = session.scalar(publication_query.where(
        nb.NotebookPublication.revision_id == target.id))
    if existing and session.get(notebook_moderation.PublicationWithdrawal, target.id) is not None:
        raise HTTPException(409, "A moderator withdrew this revision. Address the feedback before publishing a changed note.")
    if existing and existing.decision in {"changes_requested", "declined"}:
        raise HTTPException(409, "Address the publication review feedback in a revised note before submitting again.")
    screening = session.execute(select(ScreeningJob.id, ScreeningJob.status, ScreeningJob.error_code,
        ScreeningJob.attempt_count).where(ScreeningJob.publication_id == existing.id)
        .order_by(ScreeningJob.created_at.desc(), ScreeningJob.id).limit(1)).first() if existing else None
    retry_failed = False
    if screening and screening.status == 'human_review' and screening.error_code and existing.decision is None and settings.publication_screening_mode == 'automatic':
        from .publication_screening_worker import policy_for
        retry_failed = screening.attempt_count < policy_for(settings).max_attempts
    if existing and existing.decision != "cancelled" and (
            existing.decision is not None or settings.publication_screening_mode == "disabled" or screening and not retry_failed):
        notebook_visibility.record(session, note, [existing], private=False, key=body.idempotency_key,
            commitment=commitment, now=now)
        return existing
    policy = None
    if settings.publication_screening_mode != "disabled":
        from .publication_screening_worker import policy_for
        policy = policy_for(settings)
        if not body.screening_consent or body.screening_policy_id != policy.id:
            raise HTTPException(422, "Confirm the current automated-screening notice before publication. "
                "Read /api/notebook/publication-policy and submit screening_consent=true "
                "with its policy_id as screening_policy_id.")
    if existing:
        notebook_visibility.record(session, note, [existing], private=False, key=body.idempotency_key,
            commitment=commitment, now=now)
        existing.decision = existing.decision_source = existing.reviewed_at = None
        existing.review_key = existing.review_sha256 = None
        publication = existing
    else:
        publication = nb.NotebookPublication(id=str(uuid4()), revision_id=target.id, author_id=user.id,
            requested_at=now, idempotency_key=str(body.idempotency_key), request_sha256=commitment,
            test_only_self_review=False)
        session.add(publication)
        session.flush()
    if policy is not None:
        from .publication_screening_jobs import enqueue
        job = enqueue(session, publication, policy=policy, now=now)
        if job.status == "cancelled" or retry_failed and job.status == 'human_review' and job.error_code:
            job.status, job.available_at, job.finished_at, job.error_code = "queued", now, None, None
    session.flush()
    return publication
