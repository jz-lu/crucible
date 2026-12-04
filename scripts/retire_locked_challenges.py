"""Preview or apply the approved five-family challenge reset.

Default: print counts and an exact-data fingerprint, without writing. After a
verified backup and a rehearsal on its restore, save that JSON and pass it to
--apply-plan. Run against the new policy release, not an older issuing server.
No resource publications, parameter definitions, notes, bounty awards or scheme
admission credits are removed. Recovery points are derived from submissions.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select, text, update
from crucible import challenge_safety
from crucible.config import load_settings
from crucible.db import Challenge, Database, Method, Submission
from crucible.method_sources import MethodSource, SourceArtifact
from crucible.research import ContributionRevision

# An explicit operator scope: future policy additions must not silently enlarge
# this previously approved destructive operation.
FAMILIES = frozenset({'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'ml-kem', 'sntrup'})


def targets(session):
    challenges = session.execute(select(Challenge.id, Challenge.scheme_id, Challenge.scheme_version)
        .where(Challenge.scheme_id.in_(FAMILIES)).order_by(Challenge.id)).all()
    selected = select(Challenge.id).where(Challenge.scheme_id.in_(FAMILIES))
    submissions = session.execute(select(Submission.id, Submission.method_id)
        .where(Submission.challenge_id.in_(selected)).order_by(Submission.id)).all()
    retired = select(Submission.id).where(Submission.challenge_id.in_(selected))
    refs = list(session.scalars(select(ContributionRevision.id)
        .where(ContributionRevision.verified_submission_id.in_(retired)).order_by(ContributionRevision.id)))
    candidates = select(Submission.method_id).where(Submission.challenge_id.in_(selected))
    still_used = select(Submission.method_id).where(Submission.challenge_id.not_in(selected))
    methods = list(session.scalars(select(Method.id).where(Method.id.in_(candidates), Method.id.not_in(still_used)).order_by(Method.id)))
    sources = list(session.scalars(select(MethodSource.method_id).where(MethodSource.method_id.in_(methods)).order_by(MethodSource.method_id)))
    orphan_sources = select(MethodSource.sha256).where(MethodSource.method_id.in_(methods))
    retained_sources = select(MethodSource.sha256).where(MethodSource.method_id.not_in(methods))
    artifacts = list(session.scalars(select(SourceArtifact.sha256).where(SourceArtifact.sha256.in_(orphan_sources),
        SourceArtifact.sha256.not_in(retained_sources)).order_by(SourceArtifact.sha256)))
    return {'challenges': [list(row) for row in challenges], 'submissions': [list(row) for row in submissions],
            'receipt_links': refs, 'orphan_methods': methods, 'orphan_sources': sources, 'orphan_artifacts': artifacts}


def plan(rows):
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {'format': 'crucible-five-family-retirement-v1', 'families': sorted(FAMILIES),
            'releases': sorted({family+'@'+version for _, family, version in rows['challenges']}),
            'counts': {name: len(values) for name, values in rows.items()}, 'fingerprint': digest}


def retire(db, expected=None):
    if expected is not None and (not isinstance(expected, dict) or expected.get('families') != sorted(FAMILIES)
                                 or expected.get('format') != 'crucible-five-family-retirement-v1'):
        raise ValueError('The supplied plan is not for the approved five-family reset.')
    if not FAMILIES <= challenge_safety.LOCKED_SCHEMES:
        raise ValueError('Deploy the five-family participation policy before retiring its records.')
    with db.transaction(write=expected is not None) as session:
        if expected is not None and not db.sqlite:
            # Block new references and writes while checking the exact plan and
            # deleting. Ordinary reads remain available until the atomic commit.
            session.execute(text('LOCK TABLE challenges, submissions, methods, method_sources, source_artifacts, contribution_revisions IN SHARE ROW EXCLUSIVE MODE'))
        rows = targets(session)
        current = plan(rows)
        if expected is None:
            return current
        if not any(current['counts'].values()):
            return {'status': 'already_empty', 'plan': current}
        if current != expected:
            raise ValueError('The affected records changed. Inspect a new dry-run plan before applying.')
        selected = select(Challenge.id).where(Challenge.scheme_id.in_(FAMILIES))
        retired = select(Submission.id).where(Submission.challenge_id.in_(selected))
        # Keep authored research; remove its now-retired verification link.
        session.execute(update(ContributionRevision).where(ContributionRevision.verified_submission_id.in_(retired))
                        .values(verified_submission_id=None))
        session.execute(delete(Submission).where(Submission.challenge_id.in_(selected)))
        session.execute(delete(Challenge).where(Challenge.scheme_id.in_(FAMILIES)))
        for start in range(0, len(rows['orphan_methods']), 500):
            batch = rows['orphan_methods'][start:start+500]
            session.execute(delete(MethodSource).where(MethodSource.method_id.in_(batch)))
            session.execute(delete(Method).where(Method.id.in_(batch)))
        for start in range(0, len(rows['orphan_artifacts']), 500):
            session.execute(delete(SourceArtifact).where(SourceArtifact.sha256.in_(rows['orphan_artifacts'][start:start+500])))
        if any(plan(targets(session))['counts'].values()):
            raise RuntimeError('Retirement did not clear the selected records; rolled back.')
        return {'status': 'retired', 'plan': current}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply-plan', type=Path, help='Apply this exact saved dry-run plan. Omit for a read-only preview.')
    args = parser.parse_args()
    expected = None
    if args.apply_plan:
        if args.apply_plan.stat().st_size > 65536:
            parser.error('Plan file is oversized.')
        expected = json.loads(args.apply_plan.read_text())
    db = Database(load_settings().database_url)
    try:
        result = retire(db, expected)
    finally:
        db.engine.dispose()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
