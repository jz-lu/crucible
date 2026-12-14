"""Versioned scoring policy; points derive from validated receipts and ratings.

Only explicitly enrolled releases earn recovery points. Publishing a replacement
release cannot silently multiply points or reinterpret an archived raw tier.
Repeated hourly receipts and intermediate tiers never add cumulative points.
"""
from functools import lru_cache
import json
import time

from sqlalchemy import Boolean, Integer, JSON, String, and_, case, cast, column, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB

from .db import Challenge, Method, Submission, User
from . import challenge_safety
from .scoring_awards import ADMISSION_POLICY_ID, ADMISSION_POINTS, ACTIVE_WEEK_POINTS, admission_points_relation


POLICY_ID = "crucible-points-v16"
FRONTIER_POINTS = 100

# Frozen policy weights, indexed by the original configuration ordinal. These are
# policy data, not computed from the registry or the displayed stage count.
# Initial convention: floor(500 * ordinal / enrolled configuration count).
# New profiles/releases require an explicit policy decision; do not rescale an
# existing tuple when navigation or configuration availability changes.
_WEIGHTS_6 = (83, 166, 250, 333, 416, 500)
_WEIGHTS_10 = (50, 100, 150, 200, 250, 300, 350, 400, 450, 500)
_WEIGHTS_27 = (18, 37, 55, 74, 92, 111, 129, 148, 166, 185, 203, 222, 240, 259, 277, 296, 314, 333, 351, 370, 388, 407, 425, 444, 462, 481, 500)
_WEIGHTS_32 = (15, 31, 46, 62, 78, 93, 109, 125, 140, 156, 171, 187, 203, 218, 234, 250, 265, 281, 296, 312, 328, 343, 359, 375, 390, 406, 421, 437, 453, 468, 484, 500)
_WEIGHTS_50 = (10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150, 160, 170, 180, 190, 200, 210, 220, 230, 240, 250, 260, 270, 280, 290, 300, 310, 320, 330, 340, 350, 360, 370, 380, 390, 400, 410, 420, 430, 440, 450, 460, 470, 480, 490, 500)
_WEIGHTS_63 = (7, 15, 23, 31, 39, 47, 55, 63, 71, 79, 87, 95, 103, 111, 119, 126, 134, 142, 150, 158, 166, 174, 182, 190, 198, 206, 214, 222, 230, 238, 246, 253, 261, 269, 277, 285, 293, 301, 309, 317, 325, 333, 341, 349, 357, 365, 373, 380, 388, 396, 404, 412, 420, 428, 436, 444, 452, 460, 468, 476, 484, 492, 500)
_WEIGHTS_64 = (7, 15, 23, 31, 39, 46, 54, 62, 70, 78, 85, 93, 101, 109, 117, 125, 132, 140, 148, 156, 164, 171, 179, 187, 195, 203, 210, 218, 226, 234, 242, 250, 257, 265, 273, 281, 289, 296, 304, 312, 320, 328, 335, 343, 351, 359, 367, 375, 382, 390, 398, 406, 414, 421, 429, 437, 445, 453, 460, 468, 476, 484, 492, 500)
_WEIGHTS_66 = (7, 15, 22, 30, 37, 45, 53, 60, 68, 75, 83, 90, 98, 106, 113, 121, 128, 136, 143, 151, 159, 166, 174, 181, 189, 196, 204, 212, 219, 227, 234, 242, 250, 257, 265, 272, 280, 287, 295, 303, 310, 318, 325, 333, 340, 348, 356, 363, 371, 378, 386, 393, 401, 409, 416, 424, 431, 439, 446, 454, 462, 469, 477, 484, 492, 500)
_WEIGHTS_67 = (7, 14, 22, 29, 37, 44, 52, 59, 67, 74, 82, 89, 97, 104, 111, 119, 126, 134, 141, 149, 156, 164, 171, 179, 186, 194, 201, 208, 216, 223, 231, 238, 246, 253, 261, 268, 276, 283, 291, 298, 305, 313, 320, 328, 335, 343, 350, 358, 365, 373, 380, 388, 395, 402, 410, 417, 425, 432, 440, 447, 455, 462, 470, 477, 485, 492, 500)
_WEIGHTS_80 = (6, 12, 18, 25, 31, 37, 43, 50, 56, 62, 68, 75, 81, 87, 93, 100, 106, 112, 118, 125, 131, 137, 143, 150, 156, 162, 168, 175, 181, 187, 193, 200, 206, 212, 218, 225, 231, 237, 243, 250, 256, 262, 268, 275, 281, 287, 293, 300, 306, 312, 318, 325, 331, 337, 343, 350, 356, 362, 368, 375, 381, 387, 393, 400, 406, 412, 418, 425, 431, 437, 443, 450, 456, 462, 468, 475, 481, 487, 493, 500)
# Historical enrollment is retained for audit, never joined into current scores.
# v9 explicitly replaces HQC only; there is no receipt transfer or second award.
HISTORICAL_FAMILY_RELEASES = {
    "crucible-points-v8": {
        "hqc": {"version": "growth-research-v2", "profile_prefix": "hqc-growth-research-v2-tier-", "max_tier": 27, "progress_weights": _WEIGHTS_27, "record_inheritance": False},
    },
}
FAMILY_RELEASES = {
    "qfesta-kem": {"version": "qfesta-split-v1", "profile_prefix": "qfesta-t", "max_tier": 128,
                   "profile_sizes": (10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 22, 24, 26, 28, 30, 32,
                                     36, 40, 44, 48, 52, 56, 60, 64, 72, 80, 88, 96, 104, 112, 120, 128),
                   "progress_weights": _WEIGHTS_32, "record_inheritance": False},
    "csidh-kem": {"version": "csidh-action-v1", "profile_prefix": "csidh-n", "max_tier": 74,
                  "profile_sizes": tuple(range(11, 75)),
                  "progress_weights": _WEIGHTS_64, "record_inheritance": False},
    "mr39": {"version": "mr39-ladder-v1", "profile_prefix": "mr39-m", "max_tier": 81,
             "profile_sizes": (9, 11, 14, 18, 23, 30, 39, 50, 64, 81),
             "progress_weights": _WEIGHTS_10, "record_inheritance": False},
    "teaching-dh-kem": {"version": "7", "profile_prefix": "dh-v7-tier-", "max_tier": 50, "progress_weights": _WEIGHTS_50, "record_inheritance": True},
    "rsa-kem": {"version": "5", "profile_prefix": "rsa-v5-stage-", "max_tier": 50, "progress_weights": _WEIGHTS_50, "record_inheritance": True},
    "dhkem-x25519": {"version": "curve-compressed-v2", "profile_prefix": "ec-compressed-v2-tier-", "max_tier": 50, "progress_weights": _WEIGHTS_50, "record_inheritance": True},
    "ml-kem": {"version": "compressed-research-v4", "profile_prefix": "module-lwe-v4-tier-", "max_tier": 6, "progress_weights": _WEIGHTS_6, "record_inheritance": False},
    "frodokem": {"version": "anchor-research-v3", "profile_prefix": "frodo-lwe-v3-tier-", "max_tier": 80, "progress_weights": _WEIGHTS_80, "record_inheritance": False},
    "sntrup": {"version": "3", "profile_prefix": "sntrup-v3-tier-", "max_tier": 27, "progress_weights": _WEIGHTS_27, "record_inheritance": False},
    "hqc": {"version": "staged-v51-research-v4", "profile_prefix": "hqc-staged-v51-research-v4-tier-", "max_tier": 67, "progress_weights": _WEIGHTS_67, "record_inheritance": False},
    "classic-mceliece": {"version": "rate-research-v2", "profile_prefix": "classic-mceliece-rate-research-v2-tier-", "max_tier": 63, "progress_weights": _WEIGHTS_63, "record_inheritance": False},
}
# v13 explicitly retains RSA4's awards while enrolling RSA5 independently.
# v14 retains HQC v3/McEliece v1 awards and enrolls their new 67/63 configurations.
# Frontiers remain partitioned by scheme AND version; old tiers never transfer.
# These entries remain scored; HISTORICAL_FAMILY_RELEASES above is audit only.
# Retained releases are ordered oldest first for the compact record display.
RETAINED_FAMILY_RELEASES = {
    "rsa-kem": ({"version": "4", "profile_prefix": "rsa-v4-tier-", "max_tier": 50,
                 "progress_weights": _WEIGHTS_50, "record_inheritance": True},),
    "hqc": ({"version": "modeled-research-v3", "profile_prefix": "hqc-modeled-research-v3-tier-",
             "max_tier": 66, "progress_weights": _WEIGHTS_66, "record_inheritance": False},),
    "classic-mceliece": ({"version": "length-research-v1",
                         "profile_prefix": "classic-mceliece-length-research-v1-tier-", "max_tier": 50,
                         "progress_weights": _WEIGHTS_50, "record_inheritance": False},),
}
SCORING = {"status": "active", "policy_id": POLICY_ID, "ordering": "points_desc_handle",
           "eligibility_policy_id": "crucible-reviewer-exclusion-v1",
           "reviewers_eligible": False,
           "scheme_admissions": {"policy_id": ADMISSION_POLICY_ID, "admission_points": ADMISSION_POINTS,
                                 "completed_active_week_points": ACTIVE_WEEK_POINTS}}


def family_enrollments(scheme_id):
    current = FAMILY_RELEASES.get(scheme_id)
    if current is None:
        return ()
    return (*(release for release in RETAINED_FAMILY_RELEASES.get(scheme_id, ())
              if release["version"] != current["version"]), current)


def enrolled_release(scheme_id, version):
    return next((release for release in family_enrollments(scheme_id)
                 if release["version"] == version), None)


def enrollment_profiles(release):
    """Exact frozen profile/size pairs; matrix dimensions need not be ordinals."""
    sizes = release.get("profile_sizes", range(1, len(release["progress_weights"]) + 1))
    return tuple((f'{release["profile_prefix"]}{size}', size, weight)
                 for size, weight in zip(sizes, release["progress_weights"], strict=True))


def eligible_record(scheme_id, version, profile_id, tier):
    if scheme_id in challenge_safety.retired_schemes():
        return False
    release = enrolled_release(scheme_id, version)
    if release is None or type(tier) is not int:
        return False
    sizes = release.get("profile_sizes")
    return (1 <= tier <= release["max_tier"]
            and (tier in sizes if sizes is not None else tier <= len(release["progress_weights"]))
            and profile_id == f'{release["profile_prefix"]}{tier}')


def progress_weight(scheme_id, version, profile_id, tier):
    """Historical v8/v10 weight (not current points), or None if unenrolled."""
    if not eligible_record(scheme_id, version, profile_id, tier):
        return None
    release = enrolled_release(scheme_id, version)
    sizes = release.get("profile_sizes")
    return release["progress_weights"][sizes.index(tier) if sizes is not None else tier - 1]


def manifest_eligible(manifest):
    """Current score policy, separate from the frozen protocol manifest."""
    return eligible_record(manifest.get("scheme_id"), manifest.get("version"), manifest.get("id"),
                           manifest.get("instance_size", manifest.get("parameter_bits")))


def correct_receipts(user_ids=None):
    """Select only public receipt identifiers and their original frozen tier."""
    tier = func.coalesce(Challenge.manifest["instance_size"].as_integer(),
                         Challenge.manifest["parameter_bits"].as_integer())
    query = (select(Submission.user_id.label("user_id"),
                    Submission.id.label("submission_id"),
                    Submission.received_at.label("received_at"),
                    Challenge.scheme_id.label("scheme_id"),
                    Challenge.scheme_version.label("scheme_version"),
                    Challenge.profile_id.label("profile_id"), tier.label("tier"),
                    Challenge.manifest["profile_kind"].as_string().label("profile_kind"),
                    Challenge.manifest["record_inheritance"].as_boolean().label("record_inheritance"),
                    Challenge.manifest["profile_label"].as_string().label("profile_label"))
             .join(Challenge, Challenge.id == Submission.challenge_id)
             .join(Method, Method.id == Submission.method_id)
             .where(Submission.correct.is_(True), Challenge.correctness_passed.is_(True),
                    Challenge.scheme_id.not_in(challenge_safety.retired_schemes()),
                    Submission.user_id == Challenge.user_id,
                    Submission.user_id == Method.user_id,
                    Submission.profile_id == Challenge.profile_id,
                    Submission.scheme_version == Challenge.scheme_version,
                    Submission.round_id == Challenge.round_id,
                    Submission.received_at >= Challenge.issued_at,
                    Submission.received_at < Challenge.ends_at))
    return query.where(Submission.user_id.in_(user_ids)) if user_ids is not None else query


@lru_cache(maxsize=16)
def _metadata_json(names, rows):
    """Serialize immutable, trusted profile metadata, never receipts or rights."""
    return json.dumps([dict(zip(names, row, strict=True)) for row in rows],
                      separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def metadata_relation(name, columns, rows, dialect):
    """A typed static relation using one JSON bind instead of thousands of cells.

    The resulting statement remains SQLAlchemy-cacheable. Bound metadata is
    refreshed from the supplied immutable tuples; database results are never
    cached. Only the existing SQLite and PostgreSQL backends are supported.
    """
    payload = literal(_metadata_json(tuple(field.name for field in columns), tuple(rows)))
    if dialect == "postgresql":
        source = func.jsonb_to_recordset(cast(payload, JSONB)).table_valued(*columns).render_derived(
            name=name + "_rows", with_types=True)
        return select(*source.c).cte(name).prefix_with("MATERIALIZED")
    if dialect == "sqlite":
        source = func.json_each(payload).table_valued(column("value", JSON))
        fields = []
        for field in columns:
            value = source.c.value[field.name]
            if isinstance(field.type, Boolean):
                value = value.as_boolean()
            elif isinstance(field.type, Integer):
                value = value.as_integer()
            elif isinstance(field.type, String):
                value = value.as_string()
            else:
                raise TypeError("Unsupported trusted metadata column")
            fields.append(value.label(field.name))
        # Materialize once so JSON extraction is not repeated per receipt and
        # SQLite can index the typed columns for the subsequent profile joins.
        return select(*fields).select_from(source).cte(name).prefix_with("MATERIALIZED")
    raise ValueError("Unsupported metadata database dialect")


def frontier_relations(dialect="sqlite", *, as_of=None):
    """Exact eligible achievements and global advances, shared by scores and history."""
    as_of = time.time() if as_of is None else as_of
    profile_rows = []
    for family in FAMILY_RELEASES:
        for priority, release in enumerate(family_enrollments(family)):
            profile_rows.extend((family, release["version"], identifier, tier,
                                 release["record_inheritance"], weight, priority)
                                for identifier, tier, weight in enrollment_profiles(release))
    profiles = metadata_relation("score_profiles", (column("scheme_id", String), column("scheme_version", String),
                      column("profile_id", String), column("tier", Integer),
                      column("record_inheritance", Boolean),
                      column("progress_points", Integer), column("release_priority", Integer)), profile_rows, dialect)
    receipts = correct_receipts()
    fields = [field for field in receipts.selected_columns if field.key not in {"tier", "record_inheritance"}]
    # Validate the original JSON scalar before ranking. In particular strings,
    # floats and JSON true must not become an apparently valid integer tier.
    declared_tier = func.coalesce(
        func.nullif(cast(Challenge.manifest["instance_size"], String), "null"),
        func.nullif(cast(Challenge.manifest["parameter_bits"], String), "null"))
    valid = (receipts.with_only_columns(*fields, profiles.c.tier, profiles.c.record_inheritance, profiles.c.progress_points,
                                       profiles.c.release_priority,
                                       maintain_column_froms=True)
             .join(profiles, and_(profiles.c.scheme_id == Challenge.scheme_id,
                                 profiles.c.scheme_version == Challenge.scheme_version,
                                 profiles.c.profile_id == Challenge.profile_id))
             .where(declared_tier == cast(profiles.c.tier, String)))
    if dialect == "sqlite":
        size_type = func.json_type(Challenge.manifest, "$.instance_size")
        parameter_type = func.json_type(Challenge.manifest, "$.parameter_bits")
        valid = valid.where(or_(size_type == "integer", and_(
            or_(size_type.is_(None), size_type == "null"), parameter_type == "integer")))
    enrolled = valid.where(Submission.received_at <= as_of).cte("score_enrolled")
    # Repeated hourly successes cannot establish a new frontier. Retain the
    # first actual receipt per account/configuration before the window scan.
    attempts = select(enrolled, func.row_number().over(
        partition_by=(enrolled.c.user_id, enrolled.c.scheme_id, enrolled.c.scheme_version, enrolled.c.tier),
        order_by=(enrolled.c.received_at, enrolled.c.submission_id),
    ).label("attempt_position")).cte("score_attempts")
    achievements = select(attempts).where(attempts.c.attempt_position == 1).cte("score_achievements")
    ordered = select(achievements, func.max(achievements.c.tier).over(
        partition_by=(achievements.c.scheme_id, achievements.c.scheme_version),
        order_by=(achievements.c.received_at, achievements.c.submission_id),
        rows=(None, -1),
    ).label("previous_frontier")).cte("score_frontiers")
    advances = select(ordered).where(ordered.c.tier > func.coalesce(ordered.c.previous_frontier, 0)).cte("score_advances")
    ranked = select(advances, func.row_number().over(
        partition_by=(advances.c.user_id, advances.c.scheme_id),
        order_by=(advances.c.received_at, advances.c.submission_id),
    ).label("award_position"), func.count().over(
        partition_by=(advances.c.user_id, advances.c.scheme_id),
    ).label("advance_count"), func.row_number().over(
        partition_by=(advances.c.user_id, advances.c.scheme_id),
        # Prefer the latest explicitly enrolled release, then its highest
        # actual advance. Never compare tier numbers across release boundaries.
        order_by=(advances.c.release_priority.desc(), advances.c.tier.desc(),
                  advances.c.received_at, advances.c.submission_id),
    ).label("record_position")).cte("score_advance_positions")
    return achievements, ranked


def score_relations(dialect="sqlite", *, as_of=None, reviewer_ids=(), rank_eligible=None):
    """Each strict global frontier advance earns 100; repeat successes earn zero.

    Receipt ordering is server time, then ID. Reviewers establish factual
    frontiers but receive no points. Original enrolled ordinals are immutable.
    """
    as_of = time.time() if as_of is None else as_of
    reviewer_ids = tuple(sorted(set(reviewer_ids)))
    achievements, ranked = frontier_relations(dialect, as_of=as_of)
    first = select(ranked).where(ranked.c.award_position == 1).cte("score_first_advance")
    highest = select(ranked).where(ranked.c.record_position == 1).cte("score_highest_advance")
    participants_by_family = select(achievements.c.user_id, achievements.c.scheme_id).distinct().cte("score_family_participants")
    # Keep reviewers' actual recoveries in the frontier scan. Excluding them
    # earlier would turn a later copy of an existing result into a new advance.
    earning = and_(first.c.submission_id.is_not(None),
                   participants_by_family.c.user_id.not_in(reviewer_ids))
    families = select(participants_by_family, literal(0).label("progress"),
                      case((earning, FRONTIER_POINTS * first.c.advance_count), else_=0).label("early_recovery"),
                      case((earning, first.c.tier), else_=None).label("early_recovery_tier"),
                      case((earning, 1), else_=None).label("early_recovery_rank"),
                      case((earning, first.c.submission_id), else_=None).label("early_recovery_submission_id"),
                      case((earning, first.c.scheme_version), else_=None).label("early_recovery_scheme_version"),
                      highest.c.submission_id.label("highest_frontier_submission_id")).outerjoin(
                          first, and_(participants_by_family.c.user_id == first.c.user_id,
                                      participants_by_family.c.scheme_id == first.c.scheme_id)).outerjoin(
                          highest, and_(participants_by_family.c.user_id == highest.c.user_id,
                                        participants_by_family.c.scheme_id == highest.c.scheme_id)).cte("score_families")
    recoveries = select(families.c.user_id, func.sum(families.c.progress).label("progress"),
                        func.sum(families.c.early_recovery).label("early_recovery")).group_by(
                            families.c.user_id).cte("score_recoveries")
    admissions = admission_points_relation(as_of).cte("score_admissions")
    is_reviewer = User.id.in_(reviewer_ids)
    ranked_participant = ~is_reviewer if rank_eligible is None else and_(~is_reviewer, rank_eligible)
    def eligible_points(value):
        return case((is_reviewer, 0), else_=func.coalesce(value, 0))
    progress_total = eligible_points(recoveries.c.progress)
    early_total = eligible_points(recoveries.c.early_recovery)
    scheme_total = eligible_points(admissions.c.scheme_contributions)
    from .note_ratings import author_points
    notes = author_points().cte("score_notes")
    note_total = eligible_points(notes.c.note_contributions)
    from .bounty_allowance import bounty_points_relation
    bounties = bounty_points_relation().cte("score_bounties")
    bounty_total = eligible_points(bounties.c.bounty_points)
    points = progress_total + early_total + scheme_total + note_total + bounty_total
    participants = (select(User.id.label("id"), User.handle, User.created_at,
                           is_reviewer.label("is_reviewer"),
                           progress_total.label("progress"), early_total.label("early_recovery"),
                           scheme_total.label("scheme_contributions"),
                           eligible_points(admissions.c.admission_points).label("admission_points"),
                           func.coalesce(admissions.c.active_weeks, 0).label("admission_active_weeks"),
                           eligible_points(admissions.c.weekly_points).label("admission_weekly_points"),
                           note_total.label("note_contributions"), bounty_total.label("bounty_points"), points.label("points"),
                           case((ranked_participant, func.rank().over(
                               partition_by=ranked_participant, order_by=points.desc())), else_=None).label("rank"))
                    .outerjoin(recoveries, recoveries.c.user_id == User.id)
                    .outerjoin(admissions, admissions.c.user_id == User.id)
                    .outerjoin(notes, notes.c.user_id == User.id)
                    .outerjoin(bounties, bounties.c.user_id == User.id)).cte("score_participants")
    return participants, families
