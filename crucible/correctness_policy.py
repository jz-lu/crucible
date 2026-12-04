"""Default correctness target and narrowly recorded, manually reviewed exceptions.

Nothing in an author-supplied document grants an exception. Decisions are trusted
release source, pinned to the entire canonical specification.
"""

from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import json
import re

POLICY_ID = "crucible-honest-agreement-128-v2"
FAILURE_EXPONENT = 128
REQUIREMENT = (
    "The usual correctness target for every admitted configuration is honest decapsulation to the same "
    "shared secret with failure probability at most 2^-128, or perfect correctness. "
    "Occasional exceptions require a separate documented manual review of the exact "
    "specification and configurations. Keep the actual bound, assumptions and "
    "reliability/security tradeoff visible; an exception does not establish the "
    "usual target or waive normal review. Unknown correctness remains draft-only. "
    "The guarantee may depend on explicit conjectural or modeling assumptions; "
    "their proof is not an admission prerequisite. Explain the conditional "
    "reasoning and its unproved steps. Research review does not turn assumptions "
    "or conjectures into proven guarantees."
)
SCOPE = (
    "Probability is over the specified honest key-generation and encapsulation "
    "randomness. Honest decapsulation rejection counts as failure. Any excluded "
    "generation/resource aborts and their conditioning must be explicit and "
    "reported separately; failures cannot be silently retried. Stronger claimed "
    "bounds remain visible. This is a common claimed reliability goal, not a "
    "security-bit claim, per-key guarantee or NIST-mandated numerical cutoff. "
    "A security reduction or usage requirement may demand a stricter bound. "
    "A proof gap alone does not refute a conditional claim; rigorous evidence "
    "that its claimed bound is violated is grounds for rejection or invalidation "
    "after substantive review."
)


@dataclass(frozen=True)
class CorrectnessException:
    """A maintainer-reviewed decision, never a participant-selectable option.

    The pinned specification carries the actual bound, probability space,
    configurations, assumptions and implementation identity. Evidence must locate
    the substantive review, including security consequences and alternatives.
    """

    decision_id: str
    specification_sha256: str
    reviewed_by: str
    reviewed_on: str
    rationale: str
    evidence: str

    def __post_init__(self):
        if not all(isinstance(value, str) and value.strip() == value and value
                   for value in asdict(self).values()):
            raise ValueError("A correctness exception requires a complete recorded decision.")
        if not re.fullmatch(r"[0-9a-f]{64}", self.specification_sha256):
            raise ValueError("A correctness exception must pin the exact specification SHA-256.")
        if date.fromisoformat(self.reviewed_on).isoformat() != self.reviewed_on:
            raise ValueError("Use a complete ISO date for a correctness exception.")


# Add a decision only through substantive manual review and the maintained code
# review/release workflow. No environment switch, author field or general margin.
# Decisions do not rewrite historical specifications or grant a general margin.
REVIEWED_EXCEPTIONS: tuple[CorrectnessException, ...] = (
    CorrectnessException(
        decision_id="hqc-v4-published-endpoint-20261204",
        specification_sha256="72f60aad332be30ea6f5e87f8307265a4262aab794e7f59a833639467126c866",
        reviewed_by="Akshar (project owner)",
        reviewed_on="2026-12-04",
        rationale=(
            "The owner explicitly chose to retain the published HQC-1 v5.1 endpoint "
            "for this exact research comparison. Its approximately 2^-127.9 Model-2 "
            "report is conservatively declared as Pr[completion AND (honest rejection "
            "OR unequal keys)] <=2^-127, not the usual 2^-128 target. The decision "
            "accepts the disclosed model/calculation and finite-seed-transfer premises, "
            "completion conditioning and unfinished independent full-size numerical "
            "reproduction. It does not certify a statistical tail, attack security "
            "or deployment suitability, or waive implementation and release checks."
        ),
        evidence="docs/hqc-v4-correctness-decision-20261204.txt",
    ),
)


def exception_for(specification: dict) -> dict | None:
    """Return a decision only for this exact canonical, known statistical claim."""
    correctness = specification.get("correctness", {})
    exponent = correctness.get("failure_bound_exponent")
    if (correctness.get("kind") != "statistical" or type(exponent) is not int
            or not 0 <= exponent < FAILURE_EXPONENT):
        return None
    # An exception cannot be carried to an unspecified/new implementation.
    source = (specification.get("implementation") or {}).get("sha256")
    if not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source):
        return None
    digest = hashlib.sha256(json.dumps(specification, sort_keys=True,
        separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    matches = [decision for decision in REVIEWED_EXCEPTIONS
               if decision.specification_sha256 == digest]
    if len(matches) > 1:
        raise ValueError("Multiple correctness exceptions for the same specification.")
    return asdict(matches[0]) if matches else None


def review_gaps(specification: dict) -> list[str]:
    """Check a statistical target declaration, never parse or prove its bound."""
    correctness = specification.get("correctness", {})
    if correctness.get("kind") != "statistical":
        return []  # Perfect/unknown label requirements are checked by their callers.
    exponent = correctness.get("failure_bound_exponent")
    if type(exponent) is not int or not 0 <= exponent <= 1_000_000:
        return ["Statistical correctness requires a conservative integer failure_bound_exponent, "
                "consistent with the stated bound; a missing declaration cannot receive an exception."]
    if exponent < FAILURE_EXPONENT and exception_for(specification) is None:
        return [
            "Statistical correctness normally requires failure_bound_exponent >=128 for "
            "approval/admission, declaring the usual failure target of at most "
            "2^-128 under explicit dependencies. A weaker bound requires a separately "
            "recorded manual exception for this exact specification; none matches. "
            "Conjectural or modeled dependencies are allowed. "
            "The reviewer must check consistency with the bound text and reasoning."
        ]
    return []
