"""Author cancellation of a pending exact revision, shared with draft erasure."""
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from sqlalchemy import select

from . import publication_screening_jobs as jobs


def lock_author_mutation(request, session, account):
    # Reject anonymous/ineligible callers before taking the global worker lock.
    # Full mutation authorization (including CSRF/revocation) is repeated after
    # it; otherwise account→control would deadlock finish's control→account path.
    account(request, session)
    control = jobs.lock_for_cancellation(session)
    return account(request, session, True), control


def cancel(session, publication, *, now, key, commitment):
    """Caller holds control→author→note→publication; this is not a review."""
    if publication.decision is not None:
        raise HTTPException(409, "This publication request already has a decision. Its recorded history is preserved.")
    publication.decision = 'cancelled'
    publication.decision_source = 'author'
    # Existing decision metadata records the author's terminal action. The
    # reviewer remains NULL: cancellation is never represented as human review.
    publication.reviewed_at = now
    publication.review_key, publication.review_sha256 = key, commitment
    publication.reason = None


def register_routes(app, db, clock, account, throttle):
    from . import notebook, notebook_trash, notebook_visibility, notebook_author_withdrawal as withdrawal

    @app.post('/api/notebook/notes/{note_id}/author-withdrawals')
    def withdraw_note(note_id: UUID, body: notebook.PublicationInput, request: Request):
        throttle(request, 'notebook-publication', 60, 3600)
        commitment = notebook._hash({'note_id': str(note_id), 'revision': body.revision,
            'content_sha256': body.content_sha256, 'action': 'withdraw-published-note'})
        with db.transaction(write=True) as session:
            user, control = lock_author_mutation(request, session, account)
            note = session.scalar(select(notebook.NotebookNote).where(
                notebook.NotebookNote.id == str(note_id), notebook.NotebookNote.author_id == user.id).with_for_update())
            if note is None:
                raise HTTPException(404, 'Note not found.')
            replay = session.scalar(select(withdrawal.AuthorWithdrawal).where(
                withdrawal.AuthorWithdrawal.author_id == user.id,
                withdrawal.AuthorWithdrawal.idempotency_key == str(body.idempotency_key)))
            if replay:
                if replay.request_sha256 != commitment:
                    raise HTTPException(409, 'This identifier was used for a different withdrawal.')
                return {'note_id': note.id, 'withdrawn': True, 'created_at': replay.created_at}
            notebook_trash.require_active(session, note.id)
            withdrawal.ensure_active(session, note.id)
            latest = session.scalar(select(notebook.NotebookRevision).where(
                notebook.NotebookRevision.note_id == note.id, notebook.NotebookRevision.revision == note.latest_revision))
            if latest is None or (latest.revision, latest.content_sha256) != (body.revision, body.content_sha256):
                raise HTTPException(409, 'The note changed. Read its latest saved revision before withdrawing it.')
            publications = session.scalars(select(notebook.NotebookPublication).join(notebook.NotebookRevision,
                notebook.NotebookRevision.id == notebook.NotebookPublication.revision_id)
                .where(notebook.NotebookRevision.note_id == note.id)
                .order_by(notebook.NotebookRevision.revision).with_for_update(of=notebook.NotebookPublication)).all()
            if not any(row.decision == 'approved' for row in publications):
                raise HTTPException(409, 'This note has not been published. Cancel its pending request or delete the private draft instead.')
            now = clock()
            pending = [row for row in publications if row.decision is None]
            for row in pending:
                cancel(session, row, now=now, key=str(uuid4()), commitment=commitment)
            jobs.cancel_publications(session, [row.id for row in pending], control=control, now=now)
            session.add(withdrawal.AuthorWithdrawal(note_id=note.id, author_id=user.id,
                revision=latest.revision, content_sha256=latest.content_sha256, created_at=now,
                idempotency_key=str(body.idempotency_key), request_sha256=commitment))
            session.flush()
            # No publication/visibility/body is changed. In particular old
            # make-private retractions and all unsubmitted drafts stay private.
            return {'note_id': note.id, 'withdrawn': True, 'created_at': now}

    @app.post('/api/notebook/notes/{note_id}/publication-retractions')
    def retract_note(note_id: UUID, body: notebook.PublicationInput, request: Request):
        throttle(request, 'notebook-publication', 60, 3600)
        commitment = notebook._hash({'note_id': str(note_id), 'revision': body.revision,
            'content_sha256': body.content_sha256, 'action': 'retract-note-publications'})
        with db.transaction(write=True) as session:
            user, _ = lock_author_mutation(request, session, account)
            note = session.scalar(select(notebook.NotebookNote).where(
                notebook.NotebookNote.id == str(note_id), notebook.NotebookNote.author_id == user.id).with_for_update())
            if note is None:
                raise HTTPException(404, 'Note not found.')
            if notebook_visibility.replay(session, user.id, body.idempotency_key, commitment):
                return {'note_id': note.id, 'retracted': True}
            raise HTTPException(409, 'Making a published note private is no longer supported. Use author withdrawal to keep published revisions citable, or cancel an unpublished request. Earlier private retractions remain private.')

    @app.post('/api/notebook/notes/{note_id}/publication-cancellations')
    def cancel_publication(note_id: UUID, body: notebook.PublicationInput, request: Request):
        throttle(request, 'notebook-publication', 60, 3600)
        commitment = notebook._hash({'note_id': str(note_id), 'revision': body.revision,
            'content_sha256': body.content_sha256, 'action': 'cancel-publication'})
        with db.transaction(write=True) as session:
            user, control = lock_author_mutation(request, session, account)
            note = session.scalar(select(notebook.NotebookNote).where(
                notebook.NotebookNote.id == str(note_id), notebook.NotebookNote.author_id == user.id)
                .with_for_update())
            if note is None:
                raise HTTPException(404, 'Note not found.')
            target = session.scalar(select(notebook.NotebookRevision).where(
                notebook.NotebookRevision.note_id == note.id, notebook.NotebookRevision.revision == body.revision))
            publication = session.scalar(select(notebook.NotebookPublication).where(
                notebook.NotebookPublication.revision_id == target.id).with_for_update()) if target else None
            if publication is None or publication.author_id != user.id:
                raise HTTPException(404, 'Publication request not found.')
            if target.content_sha256 != body.content_sha256:
                raise HTTPException(409, 'Read the exact submitted revision before cancelling publication.')
            prior = notebook_visibility.cancellation_receipt(session, user.id, note.id, body.idempotency_key)
            if prior:
                if prior['review_sha256'] != commitment:
                    raise HTTPException(409, 'This identifier was used for another cancellation.')
                return {'publication': {'id': publication.id, 'note_id': note.id,
                    'revision': target.revision, 'content_sha256': target.content_sha256,
                    'status': 'cancelled', 'cancelled_at': prior['reviewed_at']}}
            if publication.decision == 'cancelled':
                if publication.review_key != str(body.idempotency_key) or publication.review_sha256 != commitment:
                    raise HTTPException(409, 'This publication request was already cancelled.')
            else:
                notebook_trash.require_active(session, note.id)
                now = clock()
                cancel(session, publication, now=now, key=str(body.idempotency_key), commitment=commitment)
                jobs.cancel_publications(session, [publication.id], control=control, now=now)
                session.flush()
            return {'publication': {'id': publication.id, 'note_id': note.id,
                'revision': target.revision, 'content_sha256': target.content_sha256,
                'status': 'cancelled', 'cancelled_at': publication.reviewed_at}}
