"""Shared integrity predicates for reading frozen recovery evidence."""
from sqlalchemy import select

from .db import Challenge, Method, Submission, User
from . import challenge_safety


def integrity_conditions():
    return (
        Challenge.scheme_id.not_in(challenge_safety.retired_schemes()),
        Submission.user_id == Challenge.user_id,
        Submission.user_id == Method.user_id,
        Submission.profile_id == Challenge.profile_id,
        Submission.scheme_version == Challenge.scheme_version,
        Submission.round_id == Challenge.round_id,
        Challenge.correctness_passed.is_(True),
        Submission.received_at >= Challenge.issued_at,
        Submission.received_at < Challenge.ends_at,
    )


def record_query(submission_id):
    return (select(Submission, Challenge, User, Method)
            .join(Challenge, Challenge.id == Submission.challenge_id)
            .join(User, User.id == Submission.user_id)
            .join(Method, Method.id == Submission.method_id)
            .where(Submission.id == submission_id, *integrity_conditions()))
