"""Explicit publication + proposal submission in one database transaction.

The existing proposal records retain the intent across restarts. Their existing
publication gates keep them out of scientific review until the pinned source
passes screening; no browser polling or model callback creates the proposal.
Ordinary publication and saving a note still do not submit a proposal.
"""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from starlette.responses import JSONResponse


def submit(session, settings, user, note, body, now):
    from . import notebook as nb, proposal_notes, proposal_retractions, protocol_proposals, research_reviews as rr, research_proposal_cases
    from .notebook_publication_requests import request_revision

    revision = session.scalar(select(nb.NotebookRevision).where(
        nb.NotebookRevision.note_id == note.id, nb.NotebookRevision.revision == body.revision))
    if revision is None or revision.content_sha256 != body.content_sha256:
        raise HTTPException(409, 'Read the exact saved proposal before publishing and submitting it.')
    ext = revision.content.get('extensions') or {}
    kind = ext.get('proposal_kind', 'general_proposal') if isinstance(ext, dict) else None
    note_type = ext.get('note_type') if isinstance(ext, dict) else None
    if note_type is None and isinstance(ext, dict) and isinstance(ext.get(proposal_notes.SPEC_FIELD), dict):
        note_type = 'scheme-proposal'  # Same retained-specification fallback as the note reader.
    if note_type not in ('proposal', 'scheme-proposal'):
        raise HTTPException(422, 'Mark this note as a proposal before submitting it for review.')
    scheme = note_type == 'scheme-proposal' or kind == 'scheme_admission'
    if scheme:
        specification = ext.get(proposal_notes.SPEC_FIELD)
        if not isinstance(specification, dict):
            raise HTTPException(422, 'Attach a KEM specification before publishing and submitting the proposal.')
        validated = protocol_proposals._validated(specification)
        if isinstance(validated, JSONResponse):
            return validated  # No publication or proposal has been written.
    elif kind not in rr.PROPOSAL_PURPOSES:
        raise HTTPException(422, 'Choose a supported proposal type.')

    publication = request_revision(session, settings, note, user, body, now)
    if scheme:
        return proposal_notes.submit_note(session, user, note, revision, body, now, publication=publication)

    ref = rr.SourceRef(note_id=note.id, revision=revision.revision, content_sha256=revision.content_sha256)
    request = rr.RequestInput(purpose=kind, title=revision.content['title'],
        question='Please assess the proposal and supporting evidence in this exact note revision.',
        sources=[ref], idempotency_key=body.idempotency_key)
    commitment = nb._hash(request.model_dump(mode='json', exclude={'idempotency_key'}))
    replay = session.scalar(select(rr.ResearchRequest).where(rr.ResearchRequest.author_id == user.id,
        rr.ResearchRequest.idempotency_key == str(body.idempotency_key)))
    if replay and replay.request_sha256 != commitment:
        raise HTTPException(409, 'This identifier was used for a different proposal submission.')
    # Account + note locks serialize concurrent clicks, including different
    # retry keys. Keep existing feedback; never create a fresh decision slot.
    record = replay or session.scalar(select(rr.ResearchRequest).where(
        rr.ResearchRequest.author_id == user.id, rr.ResearchRequest.purpose == kind,
        rr.ResearchRequest.sources[0]['note_id'].as_string() == note.id,
        rr.ResearchRequest.sources[0]['revision'].as_integer() == revision.revision,
        rr.ResearchRequest.sources[0]['content_sha256'].as_string() == revision.content_sha256)
        .order_by(rr.ResearchRequest.created_at, rr.ResearchRequest.id).limit(1))
    if record:
        proposal_retractions.ensure_active(session, proposal_retractions.RESEARCH, record.id)
        return {'request_id': record.id}
    research_proposal_cases.submission(session, user, note, revision, kind)
    count = session.scalar(select(func.count()).select_from(rr.ResearchRequest).where(rr.ResearchRequest.author_id == user.id))
    if count >= 200:
        raise HTTPException(409, 'Research request capacity reached; existing records are preserved.')
    sources = [rr.source_snapshot(session, user, ref)]
    if len(nb._bytes(sources)) > 256 * 1024:
        raise HTTPException(422, 'Choose a smaller review packet; the source note remains unchanged.')
    record = rr.ResearchRequest(id=str(uuid4()), author_id=user.id, created_at=now,
        purpose=kind, title=request.title, question=request.question, sources=sources,
        idempotency_key=str(body.idempotency_key), request_sha256=commitment)
    session.add(record)
    session.flush()
    return {'request_id': record.id}
