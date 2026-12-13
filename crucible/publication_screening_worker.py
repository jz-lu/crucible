"""Explicit publication-screening worker; importing it never reads an API key.

The database lease and provider call are separate. A passing result grants only
visibility of its exact requested revision, with automated provenance; it never
admits a scheme, executes an artifact, changes a bounty or awards points.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import re
import time

from sqlalchemy import func, select

# Register the notebook FK targets before the first claim flush. A standalone
# worker has not imported the web application, unlike in-process worker tests.
from . import notebook, publication_screening, publication_screening_jobs as jobs
from .publication_screening_models import ScreeningAttempt, ScreeningBudget, ScreeningControl, ScreeningJob
from .publication_screening_policy import (
    DEFAULT_MAX_INPUT_TOKENS, INPUT_FORMAT_VERSION, OUTPUT_SCHEMA_SHA256, POLICY_VERSION,
    PROMPT_SHA256, ScreeningCoverageError, ScreeningValidationError, canonical_json,
    prepare_input, validate_verdict,
)
from .publication_screening_provider import (
    ADMISSION_VERSION, OpenAIResponsesProvider, ProviderResult, ScreeningProviderError, validate_admission,
)

# Integer micro-USD per million tokens. Cached inputs are conservatively charged
# at the full input rate. Prices are a policy pin, not a live billing assertion.
RATES = {
    'gpt-6-luna': (100_000, 500_000, 'none'),
    'gpt-5.4-mini': (750_000, 4_500_000, 'none'),
    'gpt-6.1-sol': (2_000_000, 10_000_000, 'low'),
}
MAX_OUTPUT_TOKENS = 1500
PROVIDER_TIMEOUT_SECONDS = 45
LEASE_SECONDS = 120
AUTO_RETURN_CATEGORIES = frozenset({'spam', 'privacy_or_credentials'})
DATABASE_CONNECT_TIMEOUT_SECONDS = 5
DATABASE_STATEMENT_TIMEOUT_MS = 10_000
DATABASE_LOCK_TIMEOUT_MS = 5_000
DATABASE_IDLE_TRANSACTION_TIMEOUT_MS = 10_000


def worker_database(url):
    """Bound only this serial worker's PostgreSQL operations, never HTTP work.

    Claim, authorization and settlement transactions are short; no provider
    call spans a transaction. Lock waits stop before the statement deadline.
    Interrupted/uncertain transactions retain the durable lease and reserved
    budget for recovery instead of authorizing a new unaccounted call.
    """
    from .db import Database, DatabaseDeadlines
    return Database(url, deadlines=DatabaseDeadlines(
        DATABASE_CONNECT_TIMEOUT_SECONDS, DATABASE_STATEMENT_TIMEOUT_MS,
        DATABASE_LOCK_TIMEOUT_MS, DATABASE_IDLE_TRANSACTION_TIMEOUT_MS))


def _cost(inputs, outputs, rates):
    return (inputs * rates[0] + outputs * rates[1] + 999_999) // 1_000_000


def policy_for(settings):
    model, mode = settings.publication_screening_model, settings.publication_screening_mode
    if model not in RATES or mode not in ('disabled', 'shadow', 'automatic'):
        raise ValueError('Unsupported publication screening configuration.')
    rates = RATES[model]
    return jobs.ScreeningPolicy(
        policy_version=POLICY_VERSION, prompt_sha256=PROMPT_SHA256,
        input_format_version=INPUT_FORMAT_VERSION, model=model,
        max_input_tokens=DEFAULT_MAX_INPUT_TOKENS, max_output_tokens=MAX_OUTPUT_TOKENS,
        reserve_micro_usd=_cost(DEFAULT_MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS, rates),
        model_configuration={
            'publication_mode': mode, 'provider': 'openai-responses',
            'reasoning_effort': rates[2], 'store': False, 'stream': False,
            'tools': [], 'tool_choice': 'none', 'output_schema_sha256': OUTPUT_SCHEMA_SHA256,
            'timeout_seconds': PROVIDER_TIMEOUT_SECONDS,
            'input_micro_usd_per_million_tokens': rates[0],
            'output_micro_usd_per_million_tokens': rates[1],
            'cost_policy': 'full-input-rate-ceiling-v1',
            'input_admission': ADMISSION_VERSION,
            'review_routing': 'spam-disclosure-return-safety-human-v1',
        })


class _Unavailable(Exception):
    def __init__(self, code='publication_unavailable', *, actual_cost_micro_usd=None):
        self.code = code
        self.actual_cost_micro_usd = actual_cost_micro_usd
        super().__init__(code)


def _target(session, identity, settings):
    """Lock account → note → publication, as in normal notebook mutations."""
    from . import beta_access, notebook_moderation, notebook_trash, notebook_author_withdrawal
    user = beta_access.lock_user(session, identity.author_id)
    if user is None:
        raise _Unavailable()
    account = session.get(beta_access.AccountState, user.id, populate_existing=True)
    membership = session.get(beta_access.BetaMembership, user.id, populate_existing=True)
    if (account is not None and account.suspended_at is not None) or membership is None or membership.status != 'active':
        raise _Unavailable()
    revision = session.get(notebook.NotebookRevision, identity.revision_id, populate_existing=True)
    if revision is None:
        raise _Unavailable()
    note = session.scalar(select(notebook.NotebookNote).where(notebook.NotebookNote.id == revision.note_id)
                          .with_for_update().execution_options(populate_existing=True))
    publication = session.scalar(select(notebook.NotebookPublication).where(
        notebook.NotebookPublication.id == identity.publication_id).with_for_update()
        .execution_options(populate_existing=True))
    if (note is None or note.author_id != user.id or publication is None
            or publication.author_id != user.id or publication.revision_id != revision.id
            or revision.content_sha256 != identity.content_sha256 or publication.decision is not None
            or publication.decision_source is not None or publication.reviewer_id is not None
            or publication.review_key is not None or publication.review_sha256 is not None
            or publication.test_only_self_review
            or notebook_trash.active(session, note.id) is not None
            or notebook_author_withdrawal.get(session, note.id) is not None
            or session.get(notebook_moderation.PublicationWithdrawal, revision.id) is not None
            or publication_screening.superseded(session, revision, settings)):
        raise _Unavailable()
    try:
        actual_hash = hashlib.sha256(canonical_json(revision.content).encode()).hexdigest()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise _Unavailable('coverage_incomplete') from None
    if actual_hash != identity.content_sha256:
        raise _Unavailable('coverage_incomplete')
    return publication, revision


def _request_changes(session, job, attempt, now, settings):
    """Return a failed automatic screen to its author, with exact audit evidence."""
    try:
        publication, _revision = _target(session, job, settings)
    except _Unavailable:
        return False
    if job.policy.get('model_configuration', {}).get('publication_mode') != 'automatic':
        return False
    findings = attempt.result
    feedback = ['Automated publication screening requested changes. Edit the note and submit a new revision.']
    from .publication_screening import category_label
    for concern in findings.get('concerns', []):
        feedback.append(category_label(concern['category']) + ': ' + concern['explanation'] + ' ' + concern['next_step'])
    for limitation in findings.get('limitations', []):
        feedback.append(limitation['reason'])
    publication.decision, publication.decision_source = 'changes_requested', 'automated'
    publication.reviewer_id = publication.review_key = None
    publication.review_sha256 = attempt.result_sha256
    publication.reviewed_at, publication.reason = now, '\n\n'.join(feedback)
    return True


def _publish(session, job, receipt, now, settings):
    try:
        publication, _revision = _target(session, job, settings)
    except _Unavailable:
        return False
    if (receipt.revision_id != job.revision_id or receipt.content_sha256 != job.content_sha256
            or job.policy.get('model_configuration', {}).get('publication_mode') != 'automatic'):
        return False
    publication.decision, publication.decision_source = 'approved', 'automated'
    publication.reviewer_id = publication.review_key = publication.review_sha256 = None
    publication.reviewed_at = now
    publication.reason = None
    publication.test_only_self_review = False
    return True


def _usage(result, policy):
    if not isinstance(result, ProviderResult) or type(result.usage) is not dict:
        raise _Unavailable('usage_invalid')
    usage = result.usage
    expected = {'input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_tokens'}
    if set(usage) != expected or any(type(value) is not int or not 0 <= value <= 10_000_000 for value in usage.values()):
        raise _Unavailable('usage_invalid')
    if (usage['cached_input_tokens'] > usage['input_tokens']
            or usage['reasoning_tokens'] > usage['output_tokens']):
        raise _Unavailable('usage_invalid')
    if (type(result.model) is not str or not re.fullmatch(
            re.escape(policy.model) + r'(?:-\d{4}-\d{2}-\d{2})?', result.model)
            or type(result.response_id) is not str
            or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,200}', result.response_id)):
        raise _Unavailable('invalid_response')
    cost = _cost(usage['input_tokens'], usage['output_tokens'], RATES[policy.model])
    if usage['input_tokens'] > policy.max_input_tokens or usage['output_tokens'] > policy.max_output_tokens:
        # Refuse publication, but retain validated known overspend rather than
        # replacing it with the smaller maximum we originally reserved.
        raise _Unavailable('usage_invalid', actual_cost_micro_usd=cost)
    return dict(usage), cost


def _failure(db, lease, code, clock, *, retryable=False, actual_cost=None):
    status = jobs.fail(db, lease, code=code, retryable=retryable, now=clock(),
                       actual_cost_micro_usd=actual_cost, clock=clock)
    return {'status': status, 'job_id': lease.job_id, 'error_code': code}


def run_once(db, settings, provider, *, clock=time.time):
    """One durable attempt with an injected provider. Never enable operator control."""
    policy = policy_for(settings)
    enabled = settings.publication_screening_mode != 'disabled'
    lease = jobs.claim(db, policy=policy, enabled=enabled,
        monthly_budget_micro_usd=settings.publication_screening_monthly_budget_micro_usd,
        now=clock(), lease_seconds=LEASE_SECONDS, clock=clock)
    if lease is None:
        return {'status': 'idle'}

    def authorize_dispatch():
        # Repeat after counting: a token count grants no publication authority.
        with db.transaction(write=True) as session:
            _target(session, lease, settings)
            control = session.get(ScreeningControl, 1, populate_existing=True)
            now = clock()
            if (control is None or control.active_job_id != lease.job_id
                    or control.lease_token != lease.token or control.lease_expires_at is None
                    or now >= min(lease.expires_at, control.lease_expires_at)):
                raise _Unavailable()
            if control.mode == 'disabled':
                raise _Unavailable('disabled')
            if control.policy_id != policy.id:
                raise _Unavailable('policy_changed')

    def before_generation():
        try:
            authorize_dispatch()
        except _Unavailable as exc:
            raise ScreeningProviderError(exc.code, generation_started=False) from None
        except Exception:
            raise ScreeningProviderError('internal_error', generation_started=False) from None

    # All preflight failures precede transport, so zero cost is known.
    try:
        with db.transaction(write=True) as session:
            control = session.get(ScreeningControl, 1, populate_existing=True)
            if control is None or control.mode == 'disabled':
                raise _Unavailable('disabled')
            if control.policy_id != policy.id:
                raise _Unavailable('policy_changed')
            if control.active_job_id != lease.job_id or control.lease_token != lease.token:
                raise _Unavailable()
            _publication, revision = _target(session, lease, settings)
            content = revision.content
        prepared = prepare_input(content, max_input_tokens=policy.max_input_tokens, allow_token_count=True)
        if prepared.content_sha256 != lease.content_sha256:
            raise _Unavailable('coverage_incomplete')
        # Account/note locks and complete-input preparation can take time. Do
        # not knowingly dispatch an expired or superseded lease after that wait.
        # Read the clock AFTER this fresh query; no DB transaction spans send.
        authorize_dispatch()
    except ScreeningCoverageError as exc:
        code = {'input_budget_exceeded': 'input_token_limit', 'content_size_limit': 'input_content_size_limit',
                'input_structure_limit': 'input_structure_limit'}.get(exc.code, 'unsupported_input')
        return _failure(db, lease, code, clock, actual_cost=0)
    except _Unavailable as exc:
        return _failure(db, lease, exc.code, clock, actual_cost=0)
    except Exception:
        # Never print a DB/serialization exception, which might contain values.
        return _failure(db, lease, 'internal_error', clock, actual_cost=0)

    actual_cost = None
    try:
        # No database transaction spans either HTTP call. Small-note injected
        # providers retain their existing one-call interface.
        response = (provider.screen(prepared, before_generation=before_generation)
                    if prepared.input_budget_units > policy.max_input_tokens else provider.screen(prepared))
        usage, actual_cost = _usage(response, policy)
        admission = validate_admission(response.admission, prepared, model=policy.model,
            max_input_tokens=policy.max_input_tokens, max_output_tokens=policy.max_output_tokens,
            reasoning_effort=policy.configuration['model_configuration']['reasoning_effort'])
        verdict = validate_verdict(response.verdict, prepared)
        result = {**verdict, 'input_sha256': prepared.input_sha256,
            'input_format_version': prepared.input_format_version, 'full_coverage': True,
            'provider_response_id': response.response_id, 'usage': usage, 'input_admission': admission}
    except ScreeningProviderError as exc:
        if exc.code == 'provider_timeout':
            code, retryable = 'provider_timeout', exc.retryable
        elif exc.code in ('provider_transport_error', 'provider_http_error', 'provider_rate_limited') and exc.retryable:
            code, retryable = 'provider_unavailable', True
        elif exc.code in ('provider_authentication_failed', 'provider_access_denied',
                          'provider_quota_exhausted', 'provider_configuration_error',
                          'provider_safety_filter', 'provider_refusal'):
            code, retryable = exc.code, False
        elif exc.code == 'missing_or_invalid_api_key':
            return _failure(db, lease, 'provider_unconfigured', clock, actual_cost=0)
        elif exc.code in ('input_token_limit', 'provider_count_unavailable', 'disabled',
                          'policy_changed', 'publication_unavailable', 'coverage_incomplete', 'internal_error'):
            code, retryable = exc.code, False
        else:
            code, retryable = 'invalid_response', False
        return _failure(db, lease, code, clock, retryable=retryable,
                        actual_cost=0 if exc.generation_started is False else actual_cost)
    except ScreeningValidationError:
        return _failure(db, lease, 'invalid_response', clock, actual_cost=actual_cost)
    except _Unavailable as exc:
        return _failure(db, lease, exc.code, clock,
                        actual_cost=exc.actual_cost_micro_usd if exc.actual_cost_micro_usd is not None else actual_cost)
    except Exception:
        return _failure(db, lease, 'internal_error', clock, actual_cost=actual_cost)

    try:
        auto_return = (bool(verdict['concerns']) and not verdict['limitations'] and
            all(item['category'] in AUTO_RETURN_CATEGORIES for item in verdict['concerns']))
        def publish(session, job, receipt, now):
            from fastapi import HTTPException
            from .notebook_link_policy import validate
            try:
                _, revision = _target(session, job, settings)
                validate(session, settings, revision.content, author_id=job.author_id)
            except (_Unavailable, HTTPException):
                return False
            return _publish(session, job, receipt, now, settings)

        def request_changes(session, job, attempt, now):
            return _request_changes(session, job, attempt, now, settings)

        status = jobs.finish(db, lease, verdict=verdict['outcome'], result=result,
            model_id=response.model, actual_cost_micro_usd=actual_cost, policy=policy,
            enabled=enabled, automatic=(settings.publication_screening_mode == 'automatic'),
            now=clock(), publish=publish, content_sha256=prepared.content_sha256,
            full_coverage=True, clock=clock, request_changes=request_changes,
            manual_review=verdict['outcome'] == 'human_review_needed' and not auto_return)
        return {'status': status, 'job_id': lease.job_id}
    except Exception:
        # finish rolls back the entire receipt/publication transaction. A failed
        # callback never causes another provider call; settle it into human review.
        return _failure(db, lease, 'internal_error', clock, actual_cost=actual_cost)


def status(db):
    """Operational counts and cost only; no titles, content, findings or secrets."""
    with db.transaction() as session:
        control = session.get(ScreeningControl, 1)
        return {'control': None if control is None else {
            'mode': control.mode, 'policy_id': control.policy_id,
            'monthly_budget_micro_usd': control.monthly_budget_micro_usd,
            'call_leased': control.active_job_id is not None,
            'lease_expires_at': control.lease_expires_at},
            'jobs': dict(session.execute(select(ScreeningJob.status, func.count())
                .group_by(ScreeningJob.status)).all()),
            'attempt_count': session.scalar(select(func.count()).select_from(ScreeningAttempt)),
            'budgets': [{'month': row.month, 'spent_micro_usd': row.spent_micro_usd,
                         'reserved_micro_usd': row.reserved_micro_usd}
                        for row in session.scalars(select(ScreeningBudget).order_by(ScreeningBudget.month.desc()).limit(12))]}


class _EnvironmentProvider:
    """Resolve only the named team key, lazily when an eligible job reaches send."""
    def __init__(self, policy, key_env):
        self.policy, self.key_env = policy, key_env

    def screen(self, prepared, *, before_generation=None):
        provider = OpenAIResponsesProvider.from_env(model=self.policy.model, key_env=self.key_env,
            timeout_seconds=PROVIDER_TIMEOUT_SECONDS, max_output_tokens=self.policy.max_output_tokens,
            max_input_tokens=self.policy.max_input_tokens,
            reasoning_effort=self.policy.configuration['model_configuration']['reasoning_effort'])
        return (provider.screen(prepared, before_generation=before_generation)
                if before_generation is not None else provider.screen(prepared))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    configure = commands.add_parser('configure', help='Explicitly set durable mode, policy and monthly cap.')
    configure.add_argument('--mode', choices=('disabled', 'shadow', 'automatic'), required=True)
    configure.add_argument('--model', choices=tuple(RATES))
    configure.add_argument('--monthly-budget-micro-usd', type=int, required=True)
    commands.add_parser('status', help='Read safe operational counts; no API key needed.')
    run = commands.add_parser('run', help='Process explicitly submitted work; may send exact note content.')
    runs = run.add_mutually_exclusive_group(required=True)
    runs.add_argument('--once', action='store_true')
    runs.add_argument('--loop', action='store_true')
    run.add_argument('--poll-seconds', type=float, default=1)
    run.add_argument('--key-env', default='CRUCIBLE_PUBLICATION_SCREENING_API_KEY')
    args = parser.parse_args(argv)
    if args.command == 'run' and (not 1 <= args.poll_seconds <= 60
            or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}', args.key_env)):
        parser.error('Use a 1–60 second poll interval and a named uppercase key variable.')
    from .config import load_settings
    db = None
    try:
        settings = load_settings()
        db = worker_database(settings.database_url)
        if args.command == 'configure':
            settings = replace(settings, publication_screening_mode=args.mode,
                publication_screening_model=args.model or settings.publication_screening_model,
                publication_screening_monthly_budget_micro_usd=args.monthly_budget_micro_usd)
            result = jobs.configure(db, policy=policy_for(settings), mode=args.mode,
                monthly_budget_micro_usd=args.monthly_budget_micro_usd, now=time.time())
            print(json.dumps(result, sort_keys=True))
        elif args.command == 'status':
            print(json.dumps(status(db), sort_keys=True))
        else:
            provider = _EnvironmentProvider(policy_for(settings), args.key_env)
            while True:
                result = run_once(db, settings, provider)
                if args.once or result['status'] != 'idle':
                    print(json.dumps(result, sort_keys=True), flush=True)
                if args.once:
                    break
                # Drain eligible work immediately; idle polling is quiet and
                # bounded, and never causes a provider call while browsing.
                if result['status'] == 'idle':
                    time.sleep(args.poll_seconds)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:
        # Even connection exceptions can contain credentials. The private
        # operator can inspect configuration independently; never echo here.
        print(json.dumps({'status': 'error', 'error_code': 'screening_worker_failed'}))
        return 1
    finally:
        if db is not None:
            db.engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
