"""Private reviewer drafts and private explanations for internal author flags."""
from uuid import UUID
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, User
from . import protocol_proposals


class PublicationReviewDraft(Base):
    __tablename__ = 'notebook_publication_review_drafts'
    __table_args__ = (UniqueConstraint('reviewer_id', 'save_key', name='uq_review_draft_save_key'),)
    publication_id: Mapped[str] = mapped_column(ForeignKey('notebook_publications.id'), primary_key=True)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey('users.id'), primary_key=True)
    requested_at: Mapped[float] = mapped_column(Float)
    content_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(Text)
    flag_author: Mapped[bool] = mapped_column(Boolean, default=False)
    flag_reason: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[float] = mapped_column(Float)
    save_key: Mapped[str] = mapped_column(String(36))
    save_sha256: Mapped[str] = mapped_column(String(64))


class AuthorFlagReason(Base):
    __tablename__ = 'notebook_author_flag_reasons'
    event_id: Mapped[str] = mapped_column(ForeignKey('access_events.id'), primary_key=True)
    publication_id: Mapped[str] = mapped_column(ForeignKey('notebook_publications.id'), index=True)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class ReviewDraftInput(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    revision: int = Field(ge=1, strict=True)
    content_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    requested_at: float = Field(ge=0)
    expected_version: int = Field(ge=0, strict=True)
    idempotency_key: UUID
    decision: Literal['approved', 'changes_requested', 'declined'] | None = None
    reason: str = Field(default='', max_length=10000)
    flag_author: bool = Field(default=False, strict=True)
    flag_reason: str = Field(default='', max_length=4000)


def draft_data(session, publication, reviewer_id, content_sha256=None):
    if publication is None:
        return {'review_draft': None, 'review_draft_version': 0}
    row = session.get(PublicationReviewDraft, (publication.id, reviewer_id))
    version = row.version if row else 0
    current = row is not None and row.requested_at == publication.requested_at and publication.decision is None and (content_sha256 is None or row.content_sha256 == content_sha256)
    return {'review_draft': ({'decision': row.decision, 'reason': row.reason,
        'flag_author': row.flag_author, 'flag_reason': row.flag_reason,
        'updated_at': row.updated_at} if current else None), 'review_draft_version': version}


def register_routes(app, db, settings, clock, account, visible, throttle):
    from . import notebook as nb, publication_screening

    @app.put('/api/notebook/notes/{note_id}/publication-review-draft')
    def save_review_draft(note_id: UUID, body: ReviewDraftInput, request: Request):
        throttle(request, 'notebook-review-draft', 120, 3600)
        if body.decision not in {None, 'approved', 'changes_requested', 'declined'}:
            raise HTTPException(422, 'Choose a valid publication decision.')
        if body.flag_author and body.decision not in {'changes_requested', 'declined'}:
            raise HTTPException(422, 'An author flag requires Request changes or Decline publication.')
        nb._inspect(body.reason); nb._inspect(body.flag_reason)
        commitment = nb._hash({'note_id': str(note_id), **body.model_dump(mode='json', exclude={'idempotency_key'})})
        with db.transaction() as session:
            actor = account(request, session)
            if not protocol_proposals.is_reviewer(settings, actor):
                raise HTTPException(403, 'A configured reviewer is required.')
            actor_id = actor.id
            author_id = session.scalar(select(nb.NotebookNote.author_id).where(nb.NotebookNote.id == str(note_id)))
            if author_id is None:
                raise HTTPException(404, 'Submitted note revision not found.')
        with db.transaction(write=True) as session:
            for identifier in sorted({actor_id, author_id}):
                session.execute(select(User.id).where(User.id == identifier).with_for_update())
            user = account(request, session, True)
            if user.id != actor_id or not protocol_proposals.is_reviewer(settings, user):
                raise HTTPException(403, 'Refresh your reviewer session before saving.')
            note = session.scalar(select(nb.NotebookNote).where(nb.NotebookNote.id == str(note_id)).with_for_update())
            target = session.scalar(visible(session, user, str(note_id), review=True).where(
                nb.NotebookRevision.revision == body.revision)) if note else None
            publication = session.scalar(select(nb.NotebookPublication).where(
                nb.NotebookPublication.revision_id == target.id).with_for_update()) if target else None
            if publication is None:
                raise HTTPException(404, 'Submitted note revision not found.')
            if publication.decision is not None or target.content_sha256 != body.content_sha256 or publication.requested_at != body.requested_at:
                raise HTTPException(409, 'This publication request changed or already has a decision. Refresh before saving.')
            if user.id == author_id and (body.flag_author or not protocol_proposals.can_self_review(settings, user)):
                raise HTTPException(403, 'Ask a different configured reviewer to review this note.')
            replay = session.scalar(select(PublicationReviewDraft).where(
                PublicationReviewDraft.reviewer_id == user.id, PublicationReviewDraft.save_key == str(body.idempotency_key)))
            if replay:
                if replay.save_sha256 != commitment:
                    raise HTTPException(409, 'This draft identifier was already used for another save.')
                return draft_data(session, publication, user.id, body.content_sha256)
            if publication_screening.superseded(session, target, settings):
                raise HTTPException(409, 'A newer revision is already published. Refresh the review queue.')
            row = session.get(PublicationReviewDraft, (publication.id, user.id))
            if body.expected_version != (row.version if row else 0):
                raise HTTPException(409, 'Your saved review draft changed in another session. Reload the note to restore the latest saved draft.')
            if row is None:
                row = PublicationReviewDraft(publication_id=publication.id, reviewer_id=user.id)
                session.add(row)
            row.requested_at, row.content_sha256 = publication.requested_at, target.content_sha256
            row.decision, row.reason = body.decision, body.reason
            row.flag_author, row.flag_reason = body.flag_author, body.flag_reason
            row.version, row.updated_at = body.expected_version + 1, clock()
            row.save_key, row.save_sha256 = str(body.idempotency_key), commitment
            session.flush()
            return draft_data(session, publication, user.id, body.content_sha256)


def matching_rows(session, query, selections, *, attention, completed, limit):
    """Filter compact metadata against the same validated tags shown to reviewers."""
    from . import notebook as nb, publication_screening as screening
    if len(selections) > 24 or any(len(value) > 180 or ':' not in value or value.split(':', 1)[0] not in
            {'concern', 'process', 'content', 'author', 'status'} for value in selections):
        raise HTTPException(422, 'Choose valid note tags.')
    wanted = set(selections)
    matches = []
    scan = query.with_only_columns(nb.NotebookPublication.id, nb.NotebookRevision.content['tags'], nb.NotebookNote.author_id, nb.NotebookPublication.decision)
    for batch in session.execute(scan.execution_options(yield_per=200)).partitions(200):
        summaries = screening.queue_summaries(session, [row[0] for row in batch], attention=attention, reviewed=completed)
        flagged = screening.flagged_authors(session, {row[2] for row in batch})
        for identifier, content_tags, author, decision in batch:
            data = summaries.get(identifier, {})
            tags = {'content:'+value for value in (content_tags or []) if isinstance(value, str)}
            tags.update('concern:'+item['code'] for item in data.get('categories', []) if item.get('count', 0) > 0)
            if data.get('reason_code'):
                tags.add('process:'+data['reason_code'])
            if data.get('limitation_count', 0):
                tags.add('process:screening_limitation')
            tags.add('status:'+(decision or 'submitted'))
            if author in flagged:
                tags.add('author:flagged')
            if wanted & tags:
                matches.append(identifier)
                if len(matches) >= limit:
                    return matches
    return matches
