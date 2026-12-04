"""One active submission for an author's proposal note.

The stable identity is the authored note and its proposal purpose, not its title.
Requests remain immutable exact-revision packets. Older source checks, third-
party nominations and ordinary notes are not silently converted into cases.
No historical packet or assessment is rewritten by this projection.
"""
from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased


def managed(record):
    from .research_reviews import PROPOSAL_PURPOSES
    source = record.sources[0]
    ext = source['content'].get('extensions')
    return (record.purpose in PROPOSAL_PURPOSES and source.get('origin') == 'account-note'
        and source.get('author_id') == record.author_id
        and isinstance(ext, dict) and ext.get('note_type') == 'proposal')


def managed_clause(record):
    from .research_reviews import PROPOSAL_PURPOSES
    source = record.sources[0]
    return and_(record.purpose.in_(PROPOSAL_PURPOSES),
        source['origin'].as_string() == 'account-note',
        source['author_id'].as_string() == record.author_id,
        source['content']['extensions']['note_type'].as_string() == 'proposal')


def same_case(candidate, record):
    return and_(candidate.author_id == record.author_id, candidate.purpose == record.purpose,
        candidate.sources[0]['note_id'].as_string() == record.sources[0]['note_id'].as_string(),
        managed_clause(candidate))


def current_clause(record):
    """Apply before pagination; a newer submitted intent supersedes the old one."""
    from . import research_reviews as rr, proposal_retractions as retractions
    from . import notebook_author_withdrawal
    other = aliased(rr.ResearchRequest)
    old_revision = record.sources[0]['revision'].as_integer()
    new_revision = other.sources[0]['revision'].as_integer()
    newer = select(other.id).where(same_case(other, record), or_(new_revision > old_revision,
        and_(new_revision == old_revision, or_(other.created_at < record.created_at,
            and_(other.created_at == record.created_at, other.id < record.id))))).exists()
    accepted = select(other.id).join(rr.ResearchAssessment,
        rr.ResearchAssessment.request_id == other.id).where(same_case(other, record),
        rr.ResearchAssessment.outcome == 'recommend',
        rr.ResearchAssessment.test_only_self_review.is_(False)).exists()
    withdrawn = select(other.id).where(same_case(other, record),
        other.id.in_(retractions.target_ids(retractions.RESEARCH))).exists()
    # COALESCE is needed for legacy packets with no note_type field.
    from sqlalchemy import func
    return and_(or_(record.purpose.not_in(rr.PROPOSAL_PURPOSES),
        record.sources[0]['note_id'].as_string().not_in(notebook_author_withdrawal.ids())),
        or_(~func.coalesce(managed_clause(record), False), and_(~newer, ~accepted, ~withdrawn)))


def rows(session, author_id, note_id, purpose):
    from . import research_reviews as rr, proposal_retractions as retractions
    withdrawn = retractions.ProposalRetraction
    return session.execute(select(rr.ResearchRequest.id,
        rr.ResearchRequest.sources[0]['revision'].as_integer().label('revision'),
        rr.ResearchAssessment.outcome, rr.ResearchAssessment.test_only_self_review,
        withdrawn.created_at.label('withdrawn_at'))
        .outerjoin(rr.ResearchAssessment, rr.ResearchAssessment.request_id == rr.ResearchRequest.id)
        .outerjoin(withdrawn, and_(withdrawn.target_kind == retractions.RESEARCH,
            withdrawn.target_id == rr.ResearchRequest.id))
        .where(rr.ResearchRequest.author_id == author_id, rr.ResearchRequest.purpose == purpose,
            rr.ResearchRequest.sources[0]['note_id'].as_string() == note_id,
            managed_clause(rr.ResearchRequest))
        .order_by(rr.ResearchRequest.sources[0]['revision'].as_integer().desc(),
            rr.ResearchRequest.created_at, rr.ResearchRequest.id)).all()


def state(session, record):
    if not managed(record):
        return None
    history = rows(session, record.author_id, record.sources[0]['note_id'], record.purpose)
    accepted = next((row for row in history if row.outcome == 'recommend' and not row.test_only_self_review), None)
    from . import notebook_author_withdrawal
    withdrawn = any(row.withdrawn_at is not None for row in history) or notebook_author_withdrawal.get(session, record.sources[0]['note_id']) is not None
    current = accepted or history[0]
    return {'note_id': record.sources[0]['note_id'], 'current_request_id': current.id,
        'is_current': current.id == record.id, 'closed': 'withdrawn' if withdrawn else 'accepted' if accepted else None}


def ensure_current(session, record):
    case = state(session, record)
    if case and (not case['is_current'] or case['closed']):
        raise HTTPException(409, 'This proposal submission is historical. Review the current case; accepted or withdrawn proposals require a new linked proposal.')


def submission(session, user, note, revision, purpose):
    """Caller holds the author and note locks. Return an exact existing packet."""
    from . import research_reviews as rr
    ext = revision.content.get('extensions')
    if not isinstance(ext, dict) or ext.get('note_type') != 'proposal':
        return None
    from .note_mutation_policy import ensure_identity, identity
    ensure_identity(session, note.id, revision.content)
    if identity(revision.content)[1] != purpose:
        raise HTTPException(409, 'Submit this proposal for its saved purpose. A different purpose needs a new linked proposal.')
    history = rows(session, user.id, note.id, purpose)
    existing = next((row for row in history if row.revision == revision.revision), None)
    if existing:
        return session.get(rr.ResearchRequest, existing.id)
    from .notebook_author_withdrawal import ensure_active
    ensure_active(session, note.id)
    if any(row.withdrawn_at is not None or row.outcome == 'recommend' and not row.test_only_self_review for row in history):
        raise HTTPException(409, 'This proposal is accepted or withdrawn. Create a new linked proposal for further changes.')
    if revision.revision != note.latest_revision:
        raise HTTPException(409, 'Submit the latest saved proposal revision. Earlier submissions remain in its history.')
    return None
