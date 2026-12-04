"""Identity and accepted-target rules shared by browser, API and imports."""
from fastapi import HTTPException
from sqlalchemy import String, and_, case, cast, func, literal, or_, select, union


def identity(content):
    from .research_reviews import PROPOSAL_PURPOSES
    ext = content.get('extensions')
    ext = ext if isinstance(ext, dict) else {}
    kind = ext.get('note_type')
    if kind not in ('research-note', 'proposal', 'scheme-proposal'):
        kind = 'scheme-proposal' if ext.get('kem_specification') else 'research-note'
    purpose = 'scheme_admission' if kind == 'scheme-proposal' else ext.get('proposal_kind', 'general_proposal')
    return kind, (purpose if isinstance(purpose, str) and purpose in PROPOSAL_PURPOSES else 'general_proposal') if kind == 'proposal' else 'scheme_admission' if kind == 'scheme-proposal' else None


def identity_columns(revision):
    """Two bounded labels; never materialize note bodies or specification JSON."""
    from .research_reviews import PROPOSAL_PURPOSES
    ext = revision.content['extensions']
    kind, purpose = ext['note_type'].as_string(), ext['proposal_kind'].as_string()
    # Preserve the legacy missing-type fallback, including JSON false/empty
    # values. Compare encoded JSON so a nonempty string such as "false" is not
    # confused with the boolean false. Only the CASE result crosses the DB API.
    spec = cast(ext['kem_specification'], String)
    has_spec = func.coalesce(spec.not_in(('null', 'false', '0', '0.0', '-0.0', '""', '{}', '[]')), False)
    normal_kind = case((kind.in_(('research-note', 'proposal', 'scheme-proposal')), kind),
        (has_spec, 'scheme-proposal'), else_='research-note')
    normal_purpose = case((normal_kind == 'scheme-proposal', 'scheme_admission'),
        (normal_kind == 'proposal', case((purpose.in_(tuple(PROPOSAL_PURPOSES)), purpose), else_='general_proposal')),
        else_=None)
    return normal_kind.label('document_kind'), normal_purpose.label('proposal_purpose')


def fixed_identity(session, note_id):
    from . import notebook as nb
    result = session.execute(select(*identity_columns(nb.NotebookRevision))
        .join(nb.NotebookPublication, nb.NotebookPublication.revision_id == nb.NotebookRevision.id)
        .where(nb.NotebookRevision.note_id == note_id)
        .order_by(nb.NotebookRevision.revision).limit(1)).first()
    # Lock from first submission, including while screening is in flight.
    # Otherwise two concurrently screened revisions could change document type
    # according to which worker finishes first. Visibility remains independent.
    return tuple(result) if result else None


def case_note_ids():
    from . import research_reviews as rr, research_proposal_cases as cases, proposal_notes as pn
    from . import protocol_proposals as pp, proposal_retractions as pr
    pn = pn.ProposalNoteLink
    primary = rr.ResearchRequest.sources[0]['note_id'].as_string()
    accepted_scheme = select(pn.note_id).join(pp.ProtocolProposalReview,
        pp.ProtocolProposalReview.proposal_id == pn.proposal_id).where(
        pp.ProtocolProposalReview.decision == 'approved',
        or_(pp.ProtocolProposalReview.checks['test_only_self_review'].as_boolean().is_(None),
            pp.ProtocolProposalReview.checks['test_only_self_review'].as_boolean().is_(False)))
    accepted_general = select(primary).join(rr.ResearchAssessment,
        rr.ResearchAssessment.request_id == rr.ResearchRequest.id).where(
        primary.is_not(None), cases.managed_clause(rr.ResearchRequest),
        rr.ResearchAssessment.outcome == 'recommend', rr.ResearchAssessment.test_only_self_review.is_(False))
    withdrawn_scheme = select(pn.note_id).where(
        pn.proposal_id.in_(pr.target_ids(pr.SCHEME)))
    withdrawn_general = select(primary).where(primary.is_not(None),
        cases.managed_clause(rr.ResearchRequest), rr.ResearchRequest.id.in_(pr.target_ids(pr.RESEARCH)))
    return union(accepted_scheme, accepted_general), union(withdrawn_scheme, withdrawn_general)


def editable_clause(note_id):
    from .notebook_author_withdrawal import ids
    accepted, withdrawn = case_note_ids()
    return and_(note_id.not_in(accepted), note_id.not_in(withdrawn), note_id.not_in(ids()))


def closed_reason(session, note_id):
    accepted, withdrawn = case_note_ids()
    closed, retracted = session.execute(select(literal(note_id).in_(accepted), literal(note_id).in_(withdrawn))).one()
    if closed:
        return 'accepted-proposal'
    if retracted:
        return 'withdrawn-proposal'
    return None


def ensure_editable(session, note_id):
    from .notebook_author_withdrawal import ensure_active
    ensure_active(session, note_id)
    if closed_reason(session, note_id):
        raise HTTPException(409, 'This proposal is accepted or withdrawn. Its exact record is fixed; create a new linked proposal for further changes.')


def ensure_identity(session, note_id, content):
    ensure_identity_value(session, note_id, identity(content))


def ensure_identity_value(session, note_id, value):
    fixed = fixed_identity(session, note_id)
    if fixed is not None and value != fixed:
        raise HTTPException(409, 'A submitted note keeps its document type and proposal purpose. Create a new linked proposal instead of changing this record.')


def ensure_revision(session, note_id, content):
    ensure_editable(session, note_id)
    ensure_identity(session, note_id, content)
