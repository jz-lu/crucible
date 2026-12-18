"""Private solution consent, scoped review and publication with a bounty award."""
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import select

from .bounty_models import BountySubmission, BountyTask, BountyWriteReceipt


def pin(record):
    return {'note_id': record.note_id, 'revision': record.note_revision, 'content_sha256': record.note_sha256}


def consent_query():
    receipt = BountyWriteReceipt
    consent = receipt.effect['solution_publication_consent']
    return select(receipt.effect).where(
        receipt.task_id == BountySubmission.task_id, receipt.user_id == BountySubmission.author_id,
        receipt.effect['submission_id'].as_string() == BountySubmission.id,
        BountyTask.id == BountySubmission.task_id,
        consent['terms_sha256'].as_string() == BountyTask.terms_sha256,
        consent['note_id'].as_string() == BountySubmission.note_id,
        consent['revision'].as_integer() == BountySubmission.note_revision,
        consent['content_sha256'].as_string() == BountySubmission.note_sha256)


def consent_for(session, record):
    effect = session.scalar(consent_query().where(BountySubmission.id == record.id))
    return (effect or {}).get('solution_publication_consent')


def reviewable_clause(note_id, revision, digest, author_id):
    """A configured human reviewer may read only a pending, consented version."""
    return consent_query().where(BountyTask.status.in_(('open', 'frozen')),
        BountySubmission.status.in_(('pending', 'partial')),
        BountySubmission.note_id == note_id, BountySubmission.note_revision == revision,
        BountySubmission.note_sha256 == digest, BountySubmission.author_id == author_id
    ).correlate_except(BountySubmission, BountyTask, BountyWriteReceipt).exists()


def resolve(session, author, reference):
    from . import notebook as nb, notebook_moderation, research_reviews
    from .note_mutation_policy import ensure_editable, ensure_identity
    if reference['note_id'].startswith('curated:'):
        raise HTTPException(422, 'Submit a solution note you authored.')
    note = session.get(nb.NotebookNote, reference['note_id'])
    if note is None or note.author_id != author.id:
        raise HTTPException(404, 'Your exact solution note is unavailable.')
    research_reviews.source_snapshot(session, author, research_reviews.SourceRef.model_validate(reference))
    revision = session.scalar(select(nb.NotebookRevision).where(
        nb.NotebookRevision.note_id == note.id, nb.NotebookRevision.revision == reference['revision']))
    if note.latest_revision <= 0 or not revision.content:
        raise HTTPException(409, 'The solution note is no longer available.')
    from .notebook_author_withdrawal import ensure_active
    ensure_active(session, note.id)
    publication = session.scalar(select(nb.NotebookPublication).where(nb.NotebookPublication.revision_id == revision.id))
    published = bool(session.scalar(select(nb.NotebookPublication.id).where(
        nb.NotebookPublication.revision_id == revision.id, nb.publication_screening.approved_clause())))
    if not published:
        ensure_editable(session, note.id)
        ensure_identity(session, note.id, revision.content)
        if session.get(notebook_moderation.PublicationWithdrawal, revision.id):
            raise HTTPException(409, 'A moderator withdrew this note. Submit a revised solution.')
        if publication and publication.decision == 'approved' and not session.scalar(
                select(nb.NotebookPublication.id).where(nb.NotebookPublication.id == publication.id,
                    nb.publication_screening.published_history_clause())):
            raise HTTPException(409, 'This note has no trusted publication receipt. Submit a revised solution.')
        if publication and publication.decision in ('changes_requested', 'declined'):
            raise HTTPException(409, 'Address the note publication feedback in a revised solution.')
    return note, revision, publication, published


def submission_consent(session, author, terms, reference, *, enabled):
    from .notebook_visibility import RevisionVisibility
    _note, revision, publication, published = resolve(session, author, reference)
    if published:
        return None
    if not enabled:
        raise HTTPException(422, 'Submitting a private solution shares this exact version with reviewers '
                            'and publishes it if accepted. Confirm with publish_private_solution=true.')
    visibility = session.get(RevisionVisibility, revision.id)
    return {**reference, 'terms_sha256': terms.content_sha256,
            'visibility_change_id': visibility.change_id if visibility else None,
            'publication_id': publication.id if publication else None,
            'publication_decision': publication.decision if publication else None,
            'publication_review_key': publication.review_key if publication else None}


def approve(session, settings, author, reviewer, record, terms, decision_id, now, *, enabled):
    """Call under account/task locks; the caller awards in this same transaction."""
    from . import beta_access, notebook as nb, notebook_link_policy, notebook_visibility
    reference = pin(record)
    # Match settlement's stable source+solution lock order before publication.
    identifiers = sorted({record.note_id} | {p['note_id'] for p in terms.terms['source_notes']
                                            if not p['note_id'].startswith('curated:')})
    list(session.scalars(select(nb.NotebookNote).where(nb.NotebookNote.id.in_(identifiers))
        .order_by(nb.NotebookNote.id).with_for_update().execution_options(populate_existing=True)))
    note, revision, publication, published = resolve(session, author, reference)
    if published:
        return False
    original = consent_for(session, record)
    if original is None:
        raise HTTPException(409, 'This solution is now private. Its author must submit with publication consent.')
    if not enabled:
        raise HTTPException(422, 'Acceptance also publishes this private solution. Review the note for '
                            'publication and confirm with publish_private_solution=true.')
    admin_self = beta_access.admin_reviewing_own(settings, reviewer, note.author_id)
    if note.author_id == reviewer.id and not admin_self:
        raise HTTPException(403, 'An independent reviewer must approve the solution.')
    visibility = session.get(notebook_visibility.RevisionVisibility, revision.id)
    if visibility and visibility.private and visibility.change_id != original['visibility_change_id']:
        raise HTTPException(409, 'The author made this solution private after submission.')
    if publication is not None:
        publication = session.scalar(select(nb.NotebookPublication).where(
            nb.NotebookPublication.id == publication.id).with_for_update().execution_options(populate_existing=True))
        if publication.decision == 'cancelled' and (
                publication.id, publication.decision, publication.review_key) != (
                original['publication_id'], original['publication_decision'], original['publication_review_key']):
            raise HTTPException(409, 'The author cancelled publication after submitting this solution.')
    notebook_link_policy.validate(session, settings, revision.content, author_id=author.id)
    request_key = str(uuid5(NAMESPACE_URL, 'crucible:bounty-solution:' + record.id))
    commitment = nb._hash({'submission_id': record.id, 'terms_sha256': terms.content_sha256, **reference})
    if publication is None:
        publication = nb.NotebookPublication(id=str(uuid4()), revision_id=revision.id, author_id=author.id,
            requested_at=record.created_at, idempotency_key=request_key, request_sha256=commitment,
            test_only_self_review=False)
        session.add(publication)
    else:
        notebook_visibility.record(session, note, [publication], private=False, key=request_key,
            commitment=commitment, now=now)
    trusted = bool(session.scalar(select(nb.NotebookPublication.id).where(
        nb.NotebookPublication.id == publication.id, nb.publication_screening.published_history_clause())))
    if not trusted:
        publication.decision = 'approved'
        publication.decision_source = 'admin_self' if admin_self else 'human'
        publication.reviewer_id, publication.reviewed_at = reviewer.id, now
        publication.reason = 'Published with accepted bounty solution ' + record.id + '.'
        publication.review_key = str(uuid5(NAMESPACE_URL, 'crucible:bounty-solution-review:' + decision_id))
        publication.review_sha256 = nb._hash({'bounty_decision_id': decision_id, **reference})
        publication.test_only_self_review = False
    session.flush()
    return True


def erase_private_submissions(session, note, revision_ids):
    """Under the author's account/note locks, withdraw erased private evidence.

    No task lock is taken after a note lock. Decisions already lock the solver's
    account before their task, so they serialize with this deletion. A stale
    decision then sees the withdrawn status and cannot award it.
    """
    from . import notebook as nb
    from .bounty_models import BountyAward, BountyDecision
    revisions = session.execute(select(nb.NotebookRevision.revision, nb.NotebookRevision.content_sha256)
        .where(nb.NotebookRevision.id.in_(revision_ids))).all()
    erased = set(revisions)
    for record in session.scalars(select(BountySubmission).where(BountySubmission.note_id == note.id,
            BountySubmission.status != 'awarded').order_by(BountySubmission.id).with_for_update()):
        if (record.note_revision, record.note_sha256) not in erased or not consent_for(session, record):
            continue
        if session.scalar(select(BountyAward.task_id).where(BountyAward.submission_id == record.id)):
            continue
        record.status, record.explanation = 'withdrawn', ''
        for decision in session.scalars(select(BountyDecision).where(BountyDecision.submission_id == record.id)):
            decision.reason = ''
