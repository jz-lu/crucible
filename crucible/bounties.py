"""Reviewed research tasks, exact evidence, explicit spending and independent awards.

No submitted code is executed. All mutations reuse the app's membership, CSRF,
agent-scope and account-lock boundary. Task locks serialize reward boundaries;
allowance wallets are locked in account-ID order for multi-account refunds.
"""
from .account_identity import display_handle
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, case, delete, func, or_, select

from . import beta_access, bounty_allowance as allowance, notebook, notebook_moderation, notebook_numbers, notebook_trash, notebook_visibility, protocol_proposals, research_reviews
from .db import User
from .bounty_models import (BountyAllowanceEvent as Event, BountyAward, BountyDecision, BountyPolicy,
                           BountySubmission, BountyTask, BountyTerms, BountyWallet, BountyWriteReceipt)

PUBLIC_STATES = ('open', 'frozen', 'completed', 'closed', 'cancelled')
SUMMARY_MAX_LENGTH = 180


class NoteRef(research_reviews.SourceRef):
    pass


class TermsInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=160)
    # Retain the historical parse bound for exact idempotent retries. New terms
    # enforce the current card limit after receipt lookup, in new_terms().
    summary: str = Field(min_length=1, max_length=1200)
    background_tags: list[str] = Field(default_factory=list, max_length=8)
    scope: int = Field(ge=1, le=5, strict=True)
    completion_criteria: str = Field(min_length=1, max_length=6000)
    verification_plan: str = Field(min_length=1, max_length=6000)
    source_notes: list[NoteRef] = Field(default_factory=list, max_length=12)

    @field_validator('title', 'summary', 'completion_criteria', 'verification_plan')
    @classmethod
    def readable(cls, value):
        notebook._inspect(value)
        if not value.strip():
            raise ValueError('Supply the task and its completion and verification criteria.')
        return value.strip()

    @field_validator('background_tags')
    @classmethod
    def tags(cls, value):
        notebook._inspect(value)
        normalized = [tag.strip() for tag in value]
        if any(not tag or len(tag) > 50 for tag in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError('Use up to eight distinct short background tags.')
        return normalized

    @field_validator('source_notes')
    @classmethod
    def distinct_sources(cls, value):
        if len({(ref.note_id, ref.revision) for ref in value}) != len(value):
            raise ValueError('Cite each exact source once.')
        return value


class CreateInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    terms: TermsInput
    idempotency_key: UUID


class VersionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_version: int = Field(ge=1, strict=True)
    idempotency_key: UUID


class RevisionInput(CreateInput):
    expected_version: int = Field(ge=1, strict=True)


class TermsVersionInput(VersionInput):
    terms_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class AdmissionInput(TermsVersionInput):
    policy_id: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirm_cost_units: int = Field(ge=1, le=100, strict=True)


class ProposalInput(CreateInput):
    policy_id: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirm_cost_units: int = Field(ge=1, le=100, strict=True)


class RevisedProposalInput(ProposalInput):
    expected_version: int = Field(ge=1, strict=True)


class BoostInput(AdmissionInput):
    units: int = Field(default=1, ge=1, le=10, strict=True)


class ReasonInput(VersionInput):
    reason: str = Field(min_length=1, max_length=6000)

    @field_validator('reason')
    @classmethod
    def explanation(cls, value):
        notebook._inspect(value)
        if not value.strip(): raise ValueError('Record a reason.')
        return value.strip()


class WithdrawalInput(VersionInput):
    # Keep older clients' optional explanation without requiring one.
    reason: str = Field(default='', max_length=6000)

    @field_validator('reason')
    @classmethod
    def explanation(cls, value):
        notebook._inspect(value)
        return value.strip()


class AdmissionChecks(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: bool = Field(strict=True)
    # Accepted for older clients. Source accessibility is verified by the server,
    # not a reviewer attestation, and this input cannot waive that check.
    evidence: bool | None = Field(default=None, strict=True)
    verification: bool = Field(strict=True)
    duplicates: bool = Field(strict=True)
    ownership: bool = Field(strict=True)


class AdmissionDecisionInput(ReasonInput):
    terms_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    decision: Literal['approved', 'changes_requested', 'declined']
    checks: AdmissionChecks
    flag_author: bool = Field(default=False, strict=True)


class SubmissionInput(TermsVersionInput):
    contribution_note: NoteRef
    publish_private_solution: bool = Field(default=False, strict=True)
    # Parse historical partial receipts so exact retries remain readable. New
    # partial submissions are rejected after the idempotency lookup.
    claim: Literal['solution', 'partial']
    explanation: str = Field(min_length=1, max_length=6000)

    @field_validator('explanation')
    @classmethod
    def explain(cls, value):
        notebook._inspect(value)
        if not value.strip(): raise ValueError('Explain what this exact contribution establishes.')
        return value.strip()


class DecisionInput(ReasonInput):
    kind: Literal['poster', 'pipeline']
    decision: Literal['approved', 'declined']
    flag_author: bool = Field(default=False, strict=True)
    publish_private_solution: bool = Field(default=False, strict=True)


def source(session, user, ref, *, published=False, owned=False):
    """Resolve exact pins under notebook visibility; numbers never grant access."""
    if owned and ref.note_id.startswith('curated:'):
        raise HTTPException(422, 'Submit your own independently published contribution note.')
    if not ref.note_id.startswith('curated:'):
        note = session.get(notebook.NotebookNote, ref.note_id)
        revision = session.scalar(select(notebook.NotebookRevision).where(
            notebook.NotebookRevision.note_id == ref.note_id, notebook.NotebookRevision.revision == ref.revision))
        if note is None or revision is None or notebook_trash.active(session, ref.note_id):
            raise HTTPException(404, 'Exact note revision is unavailable.')
        if owned and note.author_id != user.id:
            raise HTTPException(403, 'A contribution must cite a note you authored.')
        if owned:
            from .notebook_author_withdrawal import ensure_active
            ensure_active(session, note.id)
        if published:
            publication = session.scalar(select(notebook.NotebookPublication).where(
                notebook.NotebookPublication.revision_id == revision.id,
                notebook.publication_screening.approved_clause()))
            if publication is None:
                raise HTTPException(409, 'This exact note revision must be published before it can be used here.')
    record = research_reviews.source_snapshot(session, user, ref)
    return {**ref.model_dump(), 'title': record['content'].get('title', ''), 'author_id': record['author_id']}


def terms_for(session, task):
    record = session.scalar(select(BountyTerms).where(BountyTerms.task_id == task.id, BountyTerms.revision == task.revision))
    if record is None or record.content_sha256 != task.terms_sha256 or allowance.digest(record.terms) != task.terms_sha256:
        raise HTTPException(409, 'The immutable task terms do not match their recorded identity.')
    return record


def require_sources(session, user, terms):
    for raw in terms.terms['source_notes']:
        source(session, user, NoteRef.model_validate(raw), published=True)


def current_decisions(session, submission):
    rows = session.scalars(select(BountyDecision).where(BountyDecision.submission_id == submission.id)
                          .order_by(BountyDecision.task_version, BountyDecision.id))
    return {row.kind: row for row in rows}


def unresolved_solutions():
    # Earlier clients could store a submission as partial work. All existing
    # submissions now enter the same human review queue, in original receipt
    # order. Keep stored evidence/receipts unchanged; reading never awards it.
    return and_(BountySubmission.claim.in_(('solution', 'partial')),
                BountySubmission.status.in_(('pending', 'qualified', 'partial')))


def submission_summary(row):
    if row is None:
        return None
    return {'id': row.id, 'claim': 'solution',
            'status': 'pending' if row.status == 'partial' else row.status,
            'created_at': row.created_at}


def next_solution(session, task):
    """The task lock serializes decisions in immutable submission order."""
    return session.scalar(select(BountySubmission.id).where(
        BountySubmission.task_id == task.id, unresolved_solutions())
        .order_by(BountySubmission.receipt_order).limit(1))


def live_boosts(session, task):
    refunded = select(Event.original_event_id).where(Event.kind == 'refund', Event.original_event_id.is_not(None))
    return list(session.scalars(select(Event).where(Event.task_id == task.id, Event.kind == 'boost',
                                Event.id.not_in(refunded)).order_by(Event.task_sequence, Event.id)))


def refund_many(session, task, events, now):
    # Never take another User lock while holding a task/wallet. Authenticated
    # mutations hold their own User first; account revocation only locks User.
    identifiers = sorted({event.user_id for event in events})
    if identifiers:
        list(session.scalars(select(BountyWallet).where(BountyWallet.user_id.in_(identifiers))
                             .order_by(BountyWallet.user_id).with_for_update()))
    return [allowance.refund(session, event, task, now) for event in events]


def refresh_outcome(session, task, settings, now):
    """Award the first approved solution atomically; preserve legacy receipts.

    New decisions must follow submission order, so an approval awards at once.
    Older out-of-order approvals retain their recorded priority and checks.
    """
    claims = list(session.scalars(select(BountySubmission).where(BountySubmission.task_id == task.id,
                  unresolved_solutions())
                  .order_by(BountySubmission.receipt_order)))
    qualified = next((claim for claim in claims if claim.status == 'qualified'), None)
    if qualified is None:
        task.qualified_submission_id = None
        if task.status == 'frozen': task.status = 'open'
        task.reward_points = task.base_reward_points + sum(e.reward_points for e in live_boosts(session, task))
        return
    task.status, task.qualified_submission_id = 'frozen', qualified.id
    # Qualification freezes spending, not the journal. An earlier claim may
    # still be rejected; keep funding intact until the final winner is selected.
    task.reward_points = task.base_reward_points + sum(e.reward_points for e in live_boosts(session, task)
                         if e.task_sequence <= qualified.reward_boundary and e.user_id != qualified.author_id)
    # A later approval never jumps an earlier unresolved solution claim.
    if claims[0].id != qualified.id:
        return
    # Historical poster decisions remain evidence in the journal, but neither
    # their presence nor their conclusion controls new settlement.
    pipeline = current_decisions(session, qualified).get('pipeline')
    if pipeline is None or pipeline.decision != 'approved':
        return
    self_award = pipeline.actor_id == qualified.author_id
    if self_award and (pipeline.checks.get('admin_self_review') is not True or
                       not beta_access.is_admin(settings, session.get(User, pipeline.actor_id))):
        raise HTTPException(409, 'Completion requires a reviewer other than the solution author.')
    if pipeline.actor_id not in beta_access.reviewer_ids(settings):
        raise HTTPException(409, 'An active configured reviewer must approve this exact contribution.')
    for identifier in (task.owner_id, qualified.author_id, pipeline.actor_id):
        if not allowance.eligible(session, settings, identifier, now):
            raise HTTPException(409, 'An approval participant no longer has active site access.')
    terms = terms_for(session, task)
    if pipeline.terms_id != terms.id or pipeline.evidence_sha256 != qualified.note_sha256:
        raise HTTPException(409, 'Reviewer approval must match the exact terms and contribution evidence.')
    # Lock every potentially refunded wallet as one set before note locks and
    # before applying any compensation. Oppositely ordered subsets can deadlock.
    funding_accounts = sorted({e.user_id for e in live_boosts(session, task)})
    if funding_accounts:
        list(session.scalars(select(BountyWallet).where(BountyWallet.user_id.in_(funding_accounts))
                             .order_by(BountyWallet.user_id).with_for_update()))
    # Moderation/trash also lock the note, so withdrawal cannot race past an
    # award's final exact-evidence check. Account locks precede these note locks.
    note_ids = {qualified.note_id} | {pin['note_id'] for pin in terms.terms['source_notes']
                                    if not pin['note_id'].startswith('curated:')}
    list(session.scalars(select(notebook.NotebookNote).where(notebook.NotebookNote.id.in_(sorted(note_ids)))
                         .order_by(notebook.NotebookNote.id).with_for_update().execution_options(populate_existing=True)))
    author = session.get(User, qualified.author_id)
    require_sources(session, author, terms)
    source(session, author, NoteRef(note_id=qualified.note_id, revision=qualified.note_revision,
                                    content_sha256=qualified.note_sha256), published=True, owned=True)
    refund_many(session, task, [e for e in live_boosts(session, task)
                               if self_award or e.task_sequence > qualified.reward_boundary or e.user_id == qualified.author_id], now)
    points = task.base_reward_points + sum(e.reward_points for e in live_boosts(session, task)
                                          if e.task_sequence <= qualified.reward_boundary)
    # A self-accepted solution closes the task, but cannot become a source
    # of leaderboard points, even if the admin later leaves the review team.
    if self_award:
        points = 0
    if session.get(BountyAward, task.id):
        raise HTTPException(409, 'This task already has its single recorded award.')
    session.add(BountyAward(task_id=task.id, submission_id=qualified.id, user_id=qualified.author_id,
                           policy_id=task.policy_id, terms_id=terms.id, poster_decision_id=None,
                           pipeline_decision_id=pipeline.id, reward_boundary=qualified.reward_boundary,
                           points=points, created_at=now))
    task.status, task.reward_points, qualified.status = 'completed', points, 'awarded'
    session.flush()


def register_routes(app, db, settings, clock, user_for, throttle):
    def account(request, session, mutation=False, *, human=False):
        if human and 'authorization' in request.headers:
            raise HTTPException(403, 'Bounty review requires a human browser account.')
        return user_for(request, session, mutation=mutation)

    def reviewer(user):
        if not protocol_proposals.is_reviewer(settings, user):
            raise HTTPException(403, 'A configured reviewer is required.')

    def task_for(session, user, identifier, *, lock=False, private_review=False, deleted_receipt=False):
        query = select(BountyTask).where(BountyTask.id == str(identifier))
        if lock: query = query.with_for_update().execution_options(populate_existing=True)
        task = session.scalar(query)
        visible = task and (task.owner_id == user.id or task.status in PUBLIC_STATES or
                  (private_review and protocol_proposals.is_reviewer(settings, user) and task.reservation_id is not None))
        if task and task.status == 'deleted':
            visible = deleted_receipt and task.owner_id == user.id
        if not visible: raise HTTPException(404, 'Bounty not found.')
        return task

    def version(task, body):
        if task.version != body.expected_version or (hasattr(body, 'terms_sha256') and task.terms_sha256 != body.terms_sha256):
            raise HTTPException(409, 'This bounty changed. Read its current terms and retry deliberately.')

    def tick(task, now):
        task.version += 1
        task.sequence += 1
        task.updated_at = now

    def identity(user):
        return {'id': user.id, 'handle': display_handle(user.handle)}

    def decisions_data(record):
        return {key: getattr(record, key) for key in ('id', 'kind', 'decision', 'actor_id', 'reason', 'checks', 'terms_id', 'evidence_sha256', 'created_at')}

    def boosted_tasks(session, user, identifiers):
        return set(session.scalars(select(Event.task_id).where(Event.user_id == user.id,
            Event.kind == 'boost', Event.task_id.in_(identifiers))))

    def task_data(session, user, task, *, detail=False, human=True, owners=None, pending_counts=None, pending_own=None, boosted=None, own_submissions=None):
        owner = owners[task.owner_id] if owners is not None else session.get(User, task.owner_id)
        if pending_counts is not None:
            pending, own_pending = pending_counts.get(task.id, 0), task.id in pending_own
        else:
            pending, own_pending = session.execute(select(func.count(),
                func.max(case((BountySubmission.author_id == user.id, 1), else_=0)))
                .select_from(BountySubmission).where(BountySubmission.task_id == task.id,
                    unresolved_solutions())).one()
        submit_blocked = 'awaiting_review' if own_pending and task.status in ('open', 'frozen') else None
        own = task.owner_id == user.id
        review_reader = human and protocol_proposals.is_reviewer(settings, user)
        already_boosted = task.id in (boosted if boosted is not None else boosted_tasks(session, user, [task.id]))
        capabilities = {'edit': own and task.status in ('draft', 'changes_requested'),
                        'request_admission': own and task.status in ('draft', 'changes_requested'),
                        'delete': own and task.status == 'draft' and task.reservation_id is None,
                        'withdraw': own and task.status in ('pending', 'changes_requested'),
                        'cancel': False,
                        'close': review_reader and task.status in ('open', 'frozen'),
                        'boost': task.status == 'open' and not own and not already_boosted,
                        'submit': task.status == 'open' and not own_pending,
                        'read_reviews': own or review_reader,
                        'review_admission': review_reader and (not own or beta_access.is_admin(settings, user))
                                            and task.status == 'pending'}
        result = {key: getattr(task, key) for key in ('id', 'title', 'summary', 'background_tags', 'scope', 'status', 'version',
                  'revision', 'terms_sha256', 'reward_points', 'created_at', 'updated_at')}
        if own and capabilities['review_admission']:
            capabilities['admin_self_review'] = True
        result.update(owner=identity(owner), pending_claim_count=pending if review_reader else None, capabilities=capabilities,
                      boosted_by_you=already_boosted, submit_blocked_reason=submit_blocked)
        if own_submissions is not None:
            result['your_submission'] = own_submissions.get(task.id)
        if not detail: return result
        closure = session.scalar(select(BountyDecision).where(BountyDecision.task_id == task.id,
                                                             BountyDecision.kind == 'closure'))
        # This deliberately public explanation is separate from private
        # admission/solution feedback. Do not publish the rest of that journal.
        result['closure'] = ({'id': closure.id, 'reason': closure.reason, 'created_at': closure.created_at}
                             if closure else None)
        terms = terms_for(session, task)
        result['terms'] = terms.terms
        result['base_reward_points'] = task.base_reward_points
        result['admission_policy_id'] = task.policy_id
        reservation = session.get(Event, task.reservation_id) if task.reservation_id else None
        result['reservation'] = ({'id': reservation.id, 'units': reservation.units, 'month': reservation.month,
            'status': 'consumed' if task.status in PUBLIC_STATES else 'released' if task.status in ('declined', 'withdrawn') else 'held'}
            if reservation else None)
        result['sources'] = []
        for pin in terms.terms['source_notes']:
            try:
                result['sources'].append(source(session, user, NoteRef.model_validate(pin), published=task.status in PUBLIC_STATES))
            except HTTPException:
                result['sources'].append({**pin, 'unavailable': True})
        submission_query = select(BountySubmission).where(BountySubmission.task_id == task.id)
        if not review_reader:
            submission_query = submission_query.where(BountySubmission.author_id == user.id)
        rows = list(session.scalars(submission_query.order_by(BountySubmission.receipt_order).limit(100)))
        latest_own = next((row for row in reversed(rows) if row.author_id == user.id), None)
        result['your_submission'] = submission_summary(latest_own)
        # The public outcome is not a grant to read a private review. Admission
        # feedback belongs to the bounty author; solution feedback belongs to
        # that solution's author. Reviewer tokens retain only author access.
        decision_query = select(BountyDecision).where(BountyDecision.task_id == task.id, BountyDecision.kind != 'closure')
        if not review_reader:
            authored = [row.id for row in rows if row.author_id == user.id]
            visible_decisions = BountyDecision.submission_id.in_(authored)
            if own:
                visible_decisions = or_(visible_decisions, BountyDecision.kind == 'admission')
            decision_query = decision_query.where(visible_decisions)
        decision_rows = list(session.scalars(decision_query
            .order_by(BountyDecision.task_version, BountyDecision.id).limit(200)))
        term_revisions = dict(session.execute(select(BountyTerms.id, BountyTerms.revision)
            .where(BountyTerms.id.in_({row.terms_id for row in decision_rows}))).all()) if decision_rows else {}
        journal = [{**decisions_data(row), 'terms_revision': term_revisions[row.terms_id]}
                   for row in decision_rows]
        submission_history = {}
        for record, serialized in zip(decision_rows, journal):
            if record.submission_id is not None:
                submission_history.setdefault(record.submission_id, []).append(serialized)
        result['decisions'] = [serialized for record, serialized in zip(decision_rows, journal)
                               if review_reader or record.kind == 'admission']
        result['submissions'] = []
        next_review = next_solution(session, task) if review_reader else None
        for row in rows:
            author = session.get(User, row.author_id)
            pin = {'note_id': row.note_id, 'revision': row.note_revision, 'content_sha256': row.note_sha256}
            note_title = None
            from . import bounty_solutions
            consented = bounty_solutions.consent_for(session, row)
            shared_for_review = bool(consented and review_reader and task.status in ('open', 'frozen')
                                    and row.status in ('pending', 'partial'))
            private_solution = False
            try:
                note_title = source(session, author if shared_for_review else user, NoteRef.model_validate(pin),
                                    published=not (shared_for_review or row.author_id == user.id))['title']
                if consented:
                    private_solution = not bounty_solutions.resolve(session, author, pin)[3]
            except HTTPException: pin = {**pin, 'unavailable': True}
            if latest_own is not None and latest_own.id == row.id:
                result['your_submission']['note_title'] = note_title
            read_feedback = review_reader or row.author_id == user.id
            decisions = current_decisions(session, row) if read_feedback else {}
            reviewable = (review_reader and task.status in ('open', 'frozen')
                          and row.claim in ('solution', 'partial') and row.status in ('pending', 'qualified', 'partial'))
            blocked = ('own_solution' if user.id == row.author_id and not beta_access.is_admin(settings, user) else
                       'earlier_submission' if row.id != next_review else None) if reviewable else None
            result['submissions'].append({'id': row.id, 'author': identity(author), 'contribution_note': pin,
                'contribution_note_title': note_title,
                'will_publish_on_acceptance': shared_for_review and private_solution and not pin.get('unavailable'),
                **submission_summary(row), 'explanation': row.explanation,
                'offered_reward_points': row.offered_reward_points, 'reward_boundary': row.reward_boundary,
                'poster_decision': decisions_data(decisions['poster']) if 'poster' in decisions else None,
                'pipeline_decision': decisions_data(decisions['pipeline']) if 'pipeline' in decisions else None,
                'review_history': submission_history.get(row.id, []) if read_feedback else [],
                'review_blocked_reason': blocked,
                'capabilities': {'accept': False, 'reject': False, 'read_reviews': read_feedback,
                                 'qualify': reviewable and blocked is None,
                                 **({'admin_self_review': True} if reviewable and blocked is None and user.id == row.author_id else {})}})
        award = session.get(BountyAward, task.id)
        result['award'] = ({'submission_id': award.submission_id, 'user_id': award.user_id,
                            'points': award.points, 'created_at': award.created_at} if award else None)
        if award:
            winner = session.get(BountySubmission, award.submission_id)
            pin = {'note_id': winner.note_id, 'revision': winner.note_revision, 'content_sha256': winner.note_sha256}
            try:
                pin = source(session, user, NoteRef.model_validate(pin), published=True)
            except HTTPException:
                pin = {**pin, 'unavailable': True}
            result['award'].update(solution_note=pin, author=identity(session.get(User, award.user_id)))
        return result

    def response(session, user, task, request, effect=None):
        if task.status == 'deleted':
            return {'deleted': True, 'bounty_id': task.id, 'receipt': effect}
        result = {'bounty': task_data(session, user, task, detail=True, human='authorization' not in request.headers),
                  'policy': allowance.policy_data(allowance.current_policy(session, clock())),
                  'allowance': allowance.summary(session, user, settings, clock())}
        if effect is not None: result['receipt'] = effect
        return result

    def mutation(request, body, identifier, action, apply, *, human=False):
        throttle(request, 'bounty-write', 120, 3600)
        wants_flag=getattr(body,'flag_author',False)
        if wants_flag and getattr(body,'decision',None) not in ('changes_requested','declined'):
            raise HTTPException(422,'An author flag requires a negative review decision.')
        excluded = {'idempotency_key'} | ({'flag_author'} if not wants_flag else set())
        if not getattr(body, 'publish_private_solution', False): excluded.add('publish_private_solution')
        commitment = allowance.digest({'action': action, 'task_id': str(identifier) if identifier else None,
                         'body': body.model_dump(mode='json', exclude=excluded)})
        with db.transaction(write=True) as session:
            if identifier is not None:
                # Every existing-task writer takes its actor and owner first:
                # PostgreSQL can recheck the owner's FK on a later task flush.
                # Taking that implicit lock after the task deadlocks with an
                # assessment holding the owner while waiting for this task.
                observed = account(request, session, human=human)
                if wants_flag: reviewer(observed)
                observed_task = task_for(session, observed, identifier, private_review=human,
                                        deleted_receipt=action == 'delete_draft')
                participants = {observed.id, observed_task.owner_id}
                if action.startswith('assess:') or wants_flag:
                    # Settlement can select a different historical winner when
                    # an earlier claim is rejected. Lock all eligible accounts.
                    active = select(BountySubmission.id).where(BountySubmission.task_id == observed_task.id,
                        unresolved_solutions())
                    if action.startswith('assess:'):
                        target=session.get(BountySubmission,action.partition(':')[2])
                        if target is not None and target.task_id==observed_task.id:
                            participants.add(target.author_id)
                    participants.update(session.scalars(select(BountySubmission.author_id).where(BountySubmission.id.in_(active))))
                    participants.update(session.scalars(select(BountyDecision.actor_id).where(BountyDecision.submission_id.in_(active))))
                if action == 'close' or action.startswith('assess:'):
                    # Refund journal inserts also reference their funding users.
                    participants.update(event.user_id for event in live_boosts(session, observed_task))
                # Use one stable User order before task, wallet and note locks.
                # The task/version check below rejects a changed snapshot.
                list(session.scalars(select(User).where(User.id.in_(sorted(participants))).order_by(User.id)
                                     .with_for_update().execution_options(populate_existing=True)))
            user = account(request, session, True, human=human)
            if getattr(body, 'publish_private_solution', False) and 'authorization' in request.headers:
                from . import machine_auth
                credential = machine_auth.request_identity(request, session, settings, clock, mutation=True)
                if 'notebook:publish' not in credential.scopes:
                    raise HTTPException(403, 'Submitting a private solution also requires notebook:publish permission.')
            if identifier is not None and user.id != observed.id:
                raise HTTPException(403,'Your session changed. Refresh and try again.')
            receipt = session.get(BountyWriteReceipt, (user.id, str(body.idempotency_key)))
            if receipt:
                if receipt.request_sha256 != commitment:
                    raise HTTPException(409, 'This identifier already belongs to a different bounty operation.')
                return response(session, user, task_for(session, user, receipt.task_id, private_review=human,
                                deleted_receipt=action == 'delete_draft'), request, receipt.effect)
            task = task_for(session, user, identifier, lock=True, private_review=human) if identifier else None
            if task: version(task, body)
            now = clock()
            task, effect = apply(session, user, task, now)
            session.flush()
            effect = {'action': action, 'task_id': task.id, 'version': task.version, 'created_at': now, **effect}
            session.add(BountyWriteReceipt(user_id=user.id, idempotency_key=str(body.idempotency_key),
                         request_sha256=commitment, task_id=task.id, effect=effect, created_at=now))
            session.flush()
            return response(session, user, task, request, effect)

    def owner_only(user, task):
        if task.owner_id != user.id: raise HTTPException(403, 'Only the bounty owner can change its draft or request.')

    def new_terms(session, user, task, body, now):
        value = body.terms.model_dump(mode='json')
        if len(value['summary']) > SUMMARY_MAX_LENGTH:
            raise HTTPException(422, f'Keep the short description within {SUMMARY_MAX_LENGTH} characters. Put longer explanations in the completion criteria or verification plan.')
        for pin in body.terms.source_notes: source(session, user, pin)
        task.terms_sha256 = allowance.digest(value)
        for key in ('title', 'summary', 'background_tags', 'scope'): setattr(task, key, value[key])
        session.flush()
        record = BountyTerms(id=str(uuid4()), task_id=task.id, revision=task.revision,
                             terms=value, content_sha256=task.terms_sha256, created_by=user.id, created_at=now)
        session.add(record)
        session.flush()

    @app.get('/api/me/bounty-allowance')
    def allowance_read(request: Request, offset: int = Query(default=0, ge=0, le=10000),
                       limit: int = Query(default=20, ge=1, le=50)):
        with db.transaction() as session:
            user = account(request, session)
            events = list(session.scalars(select(Event).where(Event.user_id == user.id)
                          .order_by(Event.wallet_version.desc()).offset(offset).limit(limit + 1)))
            return {'allowance': allowance.summary(session, user, settings, clock()),
                    'policy': allowance.policy_data(allowance.current_policy(session, clock())),
                    'ledger': [{key: getattr(e, key) for key in ('id', 'kind', 'month', 'wallet_version', 'units', 'available_delta',
                               'reward_points', 'task_id', 'original_event_id', 'created_at')} for e in events[:limit]],
                    'pagination': {'offset': offset, 'limit': limit, 'has_more': len(events) > limit}}

    def listing(request, status, sort, offset, limit, review=False, phase='all', review_kind='all', participation='all'):
        with db.transaction() as session:
            user = account(request, session, human=review)
            if review: reviewer(user)
            if participation != 'all' and (status != 'mine' or review):
                raise HTTPException(422, 'Participation filters apply to your bounty activity.')
            query = select(BountyTask).where(BountyTask.status != 'deleted')
            latest_own = None
            if review:
                pending = select(BountySubmission.task_id).where(unresolved_solutions())
                proposals = BountyTask.status == 'pending'
                solutions = and_(BountyTask.status.in_(('open', 'frozen')), BountyTask.id.in_(pending))
                query = query.where(proposals if review_kind == 'proposals' else solutions if review_kind == 'solutions' else
                                    BountyTask.status.in_(('open', 'frozen')) if review_kind == 'active' else or_(proposals, solutions))
            elif status == 'mine':
                own = select(BountySubmission.task_id, BountySubmission.id, BountySubmission.claim,
                    BountySubmission.status, BountySubmission.created_at, BountySubmission.note_id,
                    BountySubmission.note_revision, BountySubmission.note_sha256,
                    func.row_number().over(partition_by=BountySubmission.task_id,
                        order_by=BountySubmission.receipt_order.desc()).label('position'))\
                    .where(BountySubmission.author_id == user.id).subquery()
                latest_own = select(own).where(own.c.position == 1).subquery()
                query = query.outerjoin(latest_own, latest_own.c.task_id == BountyTask.id)
                contributions = select(BountySubmission.task_id).where(BountySubmission.author_id == user.id)
                submitted = and_(BountyTask.status.in_(PUBLIC_STATES), BountyTask.id.in_(contributions))
                query = query.where(BountyTask.owner_id == user.id if participation == 'proposed' else
                                    submitted if participation == 'solutions' else
                                    or_(BountyTask.owner_id == user.id, submitted))
            elif status == 'past': query = query.where(BountyTask.status.in_(('completed', 'closed', 'cancelled')))
            else: query = query.where(BountyTask.status.in_(('open', 'frozen')))
            phases = {'attention': ('draft', 'changes_requested'), 'pending': ('pending', 'qualified'),
                      'active': ('open', 'frozen'), 'closed': ('completed', 'closed', 'cancelled', 'withdrawn', 'declined', 'awarded', 'not_reviewed', 'approved_no_award'),
                      'closed_bounty': ('closed',),
                      **{value: (value,) for value in ('draft', 'changes_requested', 'completed', 'cancelled', 'withdrawn',
                          'declined', 'awarded', 'not_reviewed', 'approved_no_award')}}
            if phase != 'all':
                if status != 'mine' or review:
                    raise HTTPException(422, 'Status filters apply to your bounty activity.')
                own_state = case((latest_own.c.status == 'partial', 'pending'), else_=latest_own.c.status)
                if participation == 'proposed':
                    activity_status = BountyTask.status
                elif participation == 'solutions':
                    activity_status = case(
                        (own_state.in_(('declined', 'awarded', 'withdrawn')), own_state),
                        (BountyTask.status.in_(('completed', 'closed', 'cancelled')),
                            case((own_state == 'qualified', 'approved_no_award'), else_='not_reviewed')),
                        else_=own_state)
                else:
                    # Preserve the older mixed activity endpoint for clients.
                    activity_status = case((BountyTask.status.in_(('completed', 'closed', 'cancelled')), BountyTask.status),
                                           (latest_own.c.id.is_not(None), own_state), else_=BountyTask.status)
                query = query.where(activity_status.in_(phases[phase]))
            order = {'concrete': BountyTask.scope.desc(), 'open': BountyTask.scope.asc(),
                     'points-high': BountyTask.reward_points.desc(), 'points-low': BountyTask.reward_points.asc()}[sort]
            ordering = (BountyTask.updated_at.desc(), BountyTask.id) if status == 'mine' and not review else (order, BountyTask.created_at, BountyTask.id)
            rows = list(session.scalars(query.order_by(*ordering).offset(offset).limit(limit + 1)))
            displayed = rows[:limit]
            owners = {row.id: row for row in session.scalars(select(User).where(User.id.in_({t.owner_id for t in displayed})))}
            pending_rows = session.execute(select(BountySubmission.task_id, func.count(),
                func.max(case((BountySubmission.author_id == user.id, 1), else_=0))).where(
                BountySubmission.task_id.in_([t.id for t in displayed]), unresolved_solutions()).group_by(BountySubmission.task_id)).all()
            counts = {identifier: count for identifier, count, _ in pending_rows}
            pending_own = {identifier for identifier, _, own_pending in pending_rows if own_pending}
            boosted = boosted_tasks(session, user, [task.id for task in displayed])
            own_submissions = None
            if latest_own is not None:
                # One bounded query projects exact published titles, never the
                # author's newer private draft or a withdrawn/hidden source.
                titles = select(latest_own, notebook.NotebookRevision.content['title'].as_string().label('note_title')).outerjoin(
                    notebook.NotebookRevision, and_(
                        notebook.NotebookRevision.note_id == latest_own.c.note_id,
                        notebook.NotebookRevision.revision == latest_own.c.note_revision,
                        notebook.NotebookRevision.content_sha256 == latest_own.c.note_sha256,
                        notebook.NotebookRevision.note_id.not_in(notebook_trash.deleted_ids()),
                        notebook.NotebookRevision.id.not_in(notebook_moderation.withdrawn_ids()),
                        notebook.NotebookRevision.id.not_in(notebook_visibility.hidden_ids()),
                        notebook.NotebookRevision.id.in_(select(notebook.NotebookPublication.revision_id)
                            .where(notebook.publication_screening.approved_clause()))))
                own_submissions = {row.task_id: {**submission_summary(row), 'note_title':row.note_title}
                    for row in session.execute(titles.where(latest_own.c.task_id.in_([t.id for t in displayed])))}
            return {'bounties': [task_data(session, user, row, human='authorization' not in request.headers,
                                           owners=owners, pending_counts=counts, pending_own=pending_own,
                                           boosted=boosted, own_submissions=own_submissions) for row in displayed],
                    'pagination': {'offset': offset, 'limit': limit, 'has_more': len(rows) > limit},
                    'policy': allowance.policy_data(allowance.current_policy(session, clock()))}

    @app.get('/api/bounties')
    def board(request: Request, status: Literal['open', 'mine', 'past'] = 'open',
              sort: Literal['concrete', 'open', 'points-high', 'points-low'] = 'concrete',
              phase: Literal['all', 'attention', 'pending', 'active', 'closed', 'draft', 'changes_requested', 'completed',
                             'closed_bounty', 'cancelled', 'withdrawn', 'declined', 'awarded', 'not_reviewed', 'approved_no_award'] = 'all',
              participation: Literal['all', 'proposed', 'solutions'] = 'all',
              offset: int = Query(default=0, ge=0, le=10000), limit: int = Query(default=6, ge=1, le=25)):
        return listing(request, status, sort, offset, limit, phase=phase, participation=participation)

    @app.get('/api/bounties/review-queue')
    def review_queue(request: Request, offset: int = Query(default=0, ge=0, le=10000), limit: int = Query(default=25, ge=1, le=25),
                     kind: Literal['all', 'proposals', 'solutions', 'active'] = 'all'):
        return listing(request, 'open', 'concrete', offset, limit, True, review_kind=kind)

    @app.get('/api/bounties/{task_id}')
    def read_task(task_id: UUID, request: Request):
        with db.transaction() as session:
            user = account(request, session)
            return response(session, user, task_for(session, user, task_id,
                            private_review='authorization' not in request.headers), request)

    @app.post('/api/bounties')
    def create_task(body: CreateInput, request: Request):
        def apply(session, user, task, now):
            return create_with_terms(session, user, body, now), {}
        return mutation(request, body, None, 'create', apply)

    def create_with_terms(session, user, body, now):
        if session.scalar(select(func.count()).select_from(BountyTask).where(BountyTask.owner_id == user.id,
                                   BountyTask.status.in_(('draft', 'pending', 'changes_requested')))) >= 100:
            raise HTTPException(409, 'Finish or delete an existing draft before creating another.')
        task = BountyTask(id=str(uuid4()), owner_id=user.id, status='draft', version=1, revision=1,
                         terms_sha256='', title='', summary='', background_tags=[], scope=body.terms.scope,
                         reward_points=0, base_reward_points=0, sequence=0, created_at=now, updated_at=now)
        session.add(task)
        new_terms(session, user, task, body, now)
        return task

    def reserve_proposal(session, user, task, body, now):
        owner_only(user, task)
        if task.status not in ('draft', 'changes_requested'):
            raise HTTPException(409, 'This task is not awaiting an admission request.')
        require_sources(session, user, terms_for(session, task))
        wallet, policy = allowance.prepare_spending(session, user, settings, now, body.policy_id)
        cost = policy.configuration['proposal_cost_units']
        if body.confirm_cost_units != cost:
            raise HTTPException(409, 'Confirm the current proposal allowance cost.')
        tick(task, now)
        if task.reservation_id is None:
            event = allowance.append(session, wallet, policy, now, kind='reservation', event_key='reserve:' + task.id,
                     delta=-cost, units=cost, points=policy.configuration['proposal_reward_points'], task=task)
            task.reservation_id, task.policy_id = event.id, policy.id
        task.status = 'pending'
        return task, {'reservation_id': task.reservation_id}

    @app.post('/api/bounties/proposals')
    def propose_task(body: ProposalInput, request: Request):
        def apply(session, user, task, now):
            task = create_with_terms(session, user, body, now)
            return reserve_proposal(session, user, task, body, now)
        return mutation(request, body, None, 'propose', apply)

    @app.post('/api/bounties/{task_id}/proposals')
    def revise_proposal(task_id: UUID, body: RevisedProposalInput, request: Request):
        def apply(session, user, task, now):
            owner_only(user, task)
            if task.status not in ('draft', 'changes_requested'):
                raise HTTPException(409, 'Open or pending task terms cannot be rewritten.')
            task.revision += 1
            new_terms(session, user, task, body, now)
            return reserve_proposal(session, user, task, body, now)
        return mutation(request, body, task_id, 'revise_proposal', apply)

    @app.post('/api/bounties/{task_id}/revisions')
    def revise_task(task_id: UUID, body: RevisionInput, request: Request):
        def apply(session, user, task, now):
            owner_only(user, task)
            if task.status not in ('draft', 'changes_requested'):
                raise HTTPException(409, 'Open or pending task terms cannot be rewritten.')
            task.revision += 1
            tick(task, now)
            new_terms(session, user, task, body, now)
            return task, {}
        return mutation(request, body, task_id, 'revise', apply)

    @app.post('/api/bounties/{task_id}/admission-requests')
    def admission_request(task_id: UUID, body: AdmissionInput, request: Request):
        def apply(session, user, task, now):
            return reserve_proposal(session, user, task, body, now)
        return mutation(request, body, task_id, 'request_admission', apply)

    @app.post('/api/bounties/{task_id}/deletions')
    def delete_draft(task_id: UUID, body: VersionInput, request: Request):
        def apply(session, user, task, now):
            owner_only(user, task)
            # A private status alone never authorizes erasing submitted terms.
            # The account/task locks also serialize admission and draft edits.
            if (task.status != 'draft' or task.reservation_id is not None or task.policy_id is not None
                    or task.qualified_submission_id is not None or task.reward_points or task.base_reward_points
                    or any(session.scalar(select(model.task_id).where(model.task_id == task.id).limit(1))
                           for model in (Event, BountySubmission, BountyDecision, BountyAward))):
                raise HTTPException(409, 'Only a private bounty draft that has never been submitted can be deleted.')
            session.execute(delete(BountyTerms).where(BountyTerms.task_id == task.id))
            # Retain only the identity needed by idempotency receipts. No draft
            # text, source-note references or readable revision remains. Replaying
            # an old create/edit cannot recreate the removed draft.
            task.title = task.summary = ''
            task.background_tags = []
            task.terms_sha256 = allowance.digest({})
            task.scope = 1
            task.status = 'deleted'
            tick(task, now)
            return task, {}
        return mutation(request, body, task_id, 'delete_draft', apply)

    @app.post('/api/bounties/{task_id}/withdrawals')
    def withdraw_task(task_id: UUID, body: WithdrawalInput, request: Request):
        def apply(session, user, task, now):
            owner_only(user, task)
            if task.status not in ('draft', 'pending', 'changes_requested'):
                raise HTTPException(409, 'Only a draft or pending admission can be withdrawn.')
            tick(task, now)
            if task.reservation_id:
                allowance.refund(session, session.get(Event, task.reservation_id), task, now, kind='release')
            task.status = 'withdrawn'
            return task, {'reason': body.reason}
        return mutation(request, body, task_id, 'withdraw', apply)

    @app.post('/api/bounties/{task_id}/admission-decisions')
    def admission_decision(task_id: UUID, body: AdmissionDecisionInput, request: Request):
        def apply(session, user, task, now):
            reviewer(user)
            admin_self = beta_access.admin_reviewing_own(settings, user, task.owner_id)
            if task.owner_id == user.id and not admin_self:
                raise HTTPException(403, 'An independent reviewer must admit the bounty.')
            if admin_self and body.flag_author:
                raise HTTPException(403, 'A reviewer cannot flag their own account.')
            if task.status != 'pending': raise HTTPException(409, 'This bounty has no pending admission request.')
            terms = terms_for(session, task)
            checks = body.checks.model_dump(exclude={'evidence'})
            if admin_self:
                checks['admin_self_review'] = True
            if body.decision == 'approved':
                if not all(checks.values()):
                    raise HTTPException(422, 'Every reviewer check must pass before the task opens.')
                require_sources(session, user, terms)
                checks['evidence'] = True  # Recorded only after exact-source verification.
            tick(task, now)
            decision = BountyDecision(id=str(uuid4()), task_id=task.id, terms_id=terms.id, actor_id=user.id,
                       kind='admission', decision=body.decision, reason=body.reason, checks=checks,
                       task_version=task.version, created_at=now)
            session.add(decision)
            reservation = session.get(Event, task.reservation_id)
            if body.decision == 'approved':
                wallet = allowance.wallet(session, task.owner_id, now)
                allowance.append(session, wallet, session.get(BountyPolicy, reservation.policy_id), now,
                    kind='consumption', event_key='consume:' + reservation.id, delta=0, units=reservation.units,
                    points=reservation.reward_points, task=task, original=reservation, bucket=reservation.month)
                task.status = 'open'
                task.base_reward_points = task.reward_points = reservation.reward_points
            elif body.decision == 'declined':
                allowance.refund(session, reservation, task, now, kind='release')
                task.status = 'declined'
            else: task.status = 'changes_requested'
            if body.flag_author:
                from .account_moderation import record_review_flag
                record_review_flag(session,task.owner_id,user,now,kind='bounty_proposal',record_id=task.id,decision_id=decision.id)
            return task, {'decision_id': decision.id}
        return mutation(request, body, task_id, 'admission_decision', apply, human=True)

    @app.post('/api/bounties/{task_id}/boosts')
    def boost_task(task_id: UUID, body: BoostInput, request: Request):
        def apply(session, user, task, now):
            if task.status != 'open': raise HTTPException(409, 'Only an open bounty can receive a boost.')
            if task.owner_id == user.id: raise HTTPException(403, 'You cannot boost your own bounty.')
            if task.id in boosted_tasks(session, user, [task.id]):
                raise HTTPException(409, 'You have already boosted this bounty.')
            require_sources(session, user, terms_for(session, task))
            wallet, policy = allowance.prepare_spending(session, user, settings, now, body.policy_id)
            cost = body.units * policy.configuration['boost_cost_units']
            if body.confirm_cost_units != cost:
                raise HTTPException(409, 'Confirm the total monthly allowance used by this boost.')
            tick(task, now)
            points = body.units * policy.configuration['points_per_boost']
            event = allowance.append(session, wallet, policy, now, kind='boost', event_key='boost:' + str(body.idempotency_key),
                                     delta=-cost, units=cost, points=points, task=task)
            task.reward_points += points
            return task, {'boost_id': event.id, 'spent_units': cost, 'added_points': points}
        return mutation(request, body, task_id, 'boost', apply)

    @app.post('/api/bounties/{task_id}/submissions')
    def submit(task_id: UUID, body: SubmissionInput, request: Request):
        def apply(session, user, task, now):
            if body.claim != 'solution':
                raise HTTPException(422, 'Submit only a claimed complete solution to the bounty. Partial work can be published as a note.')
            if task.status != 'open': raise HTTPException(409, 'This bounty is not accepting new contributions.')
            terms = terms_for(session, task)
            require_sources(session, user, terms)
            from . import bounty_solutions
            consent = bounty_solutions.submission_consent(session, user, terms, body.contribution_note.model_dump(),
                                                         enabled=body.publish_private_solution)
            if session.scalar(select(BountySubmission.id).where(BountySubmission.task_id == task.id,
                    BountySubmission.author_id == user.id, BountySubmission.note_id == body.contribution_note.note_id,
                    BountySubmission.note_revision == body.contribution_note.revision)):
                raise HTTPException(409, 'This exact contribution has already been submitted to the bounty.')
            if session.scalar(select(func.count()).select_from(BountySubmission).where(BountySubmission.task_id == task.id)) >= 100:
                raise HTTPException(409, 'This pilot task has reached its contribution limit; contact its steward.')
            if session.scalar(select(BountySubmission.id).where(BountySubmission.task_id == task.id,
                    BountySubmission.author_id == user.id, unresolved_solutions())):
                raise HTTPException(409, 'Your solution is awaiting review. Wait for a decision before submitting another.')
            boundary = task.sequence
            tick(task, now)
            record = BountySubmission(id=str(uuid4()), task_id=task.id, terms_id=terms.id, author_id=user.id,
                     note_id=body.contribution_note.note_id, note_revision=body.contribution_note.revision,
                     note_sha256=body.contribution_note.content_sha256, claim='solution', explanation=body.explanation,
                     status='pending', receipt_order=task.sequence,
                     reward_boundary=boundary, offered_reward_points=task.reward_points, created_at=now)
            session.add(record)
            return task, {'submission_id': record.id, 'reward_boundary': boundary,
                          **({'solution_publication_consent':consent} if consent else {})}
        return mutation(request, body, task_id, 'submit', apply)

    @app.post('/api/bounties/{task_id}/submissions/{submission_id}/decisions')
    def assess(task_id: UUID, submission_id: UUID, body: DecisionInput, request: Request):
        def apply(session, user, task, now):
            if body.kind == 'poster':
                raise HTTPException(410, 'Poster completion decisions are retired. A reviewer evaluates the contribution.')
            if task.status not in ('open', 'frozen'): raise HTTPException(409, 'This bounty cannot receive completion decisions.')
            record = session.get(BountySubmission, str(submission_id), populate_existing=True)
            if record is None or record.task_id != task.id: raise HTTPException(404, 'Contribution not found.')
            if record.status == 'declined' and body.decision == 'approved':
                raise HTTPException(409, 'A declined contribution needs a new exact evidence submission.')
            reviewer(user)
            admin_self = beta_access.admin_reviewing_own(settings, user, record.author_id)
            if user.id == record.author_id and not admin_self:
                raise HTTPException(403, 'You cannot review your own solution.')
            if admin_self and body.flag_author:
                raise HTTPException(403, 'A reviewer cannot flag their own account.')
            if record.claim not in ('solution', 'partial') or record.status not in ('pending', 'qualified', 'partial'):
                raise HTTPException(409, 'This submission already has a decision. New evidence requires a new submission.')
            if next_solution(session, task) != record.id:
                raise HTTPException(409, 'Review the earlier solution submission first. The first approved solution receives the award immediately.')
            terms = terms_for(session, task)
            if terms.id != record.terms_id: raise HTTPException(409, 'The contribution refers to different task terms.')
            decision_id, published_solution = str(uuid4()), False
            if body.decision == 'approved':
                require_sources(session, user, terms)
                from . import bounty_solutions
                published_solution = bounty_solutions.approve(session, settings, session.get(User, record.author_id),
                    user, record, terms, decision_id, now, enabled=body.publish_private_solution)
            tick(task, now)
            decision = BountyDecision(id=decision_id, task_id=task.id, submission_id=record.id, terms_id=terms.id,
                       evidence_sha256=record.note_sha256, actor_id=user.id, kind=body.kind,
                       decision=body.decision, reason=body.reason, checks={'admin_self_review': True} if admin_self else {},
                       task_version=task.version, created_at=now)
            session.add(decision)
            if body.decision == 'declined': record.status = 'declined'
            else: record.status = 'qualified'
            if body.flag_author:
                from .account_moderation import record_review_flag
                record_review_flag(session,record.author_id,user,now,kind='bounty_solution',record_id=record.id,decision_id=decision.id)
            session.flush()
            refresh_outcome(session, task, settings, now)
            return task, {'decision_id': decision.id, 'submission_id': record.id,
                          **({'published_solution':bounty_solutions.pin(record)} if published_solution else {})}
        return mutation(request, body, task_id, 'assess:' + str(submission_id), apply, human=True)

    @app.post('/api/bounties/{task_id}/closures')
    def close_bounty(task_id: UUID, body: ReasonInput, request: Request):
        def apply(session, user, task, now):
            reviewer(user)
            if task.status not in ('open', 'frozen') or session.get(BountyAward, task.id) is not None:
                raise HTTPException(409, 'Only an active bounty can be closed. Existing awards are final.')
            terms = terms_for(session, task)
            tick(task, now)
            decision = BountyDecision(id=str(uuid4()), task_id=task.id, submission_id=None,
                terms_id=terms.id, evidence_sha256=terms.content_sha256, actor_id=user.id,
                kind='closure', decision='closed', reason=body.reason, checks={},
                task_version=task.version, created_at=now)
            session.add(decision)
            refunds = refund_many(session, task, live_boosts(session, task), now)
            task.status, task.qualified_submission_id = 'closed', None
            return task, {'closure_id': decision.id, 'refunds': [event.id for event in refunds]}
        return mutation(request, body, task_id, 'close', apply, human=True)

    @app.post('/api/bounties/{task_id}/cancellations')
    def cancel(task_id: UUID, body: ReasonInput, request: Request):
        def apply(session, user, task, now):
            owner_only(user, task)
            # An admitted brief is a commitment to participants, even before its
            # first boost or contribution. Keep this route for old clients and
            # exact historical receipt retries, without allowing a new effect.
            raise HTTPException(409, 'Bounties cannot be cancelled after admission. Only drafts or pending proposals can be withdrawn.')
        return mutation(request, body, task_id, 'cancel', apply)
