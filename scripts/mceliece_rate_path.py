#!/usr/bin/env python3
"""Offline rate-anchored McEliece parameter proposal, without attack estimates.

No live admission or key generation. The weight is the progression variable;
field size and code length follow an explicit rule independent of cryptanalysis.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.mceliece_candidate_screen import Candidate, fixed_weight_work

ANCHOR = Candidate(12, 3488, 64)


def at_weight(t):
    """Smallest field supporting the anchor rate, rounded up to whole bytes."""
    if type(t) is not int or not 2 <= t <= ANCHOR.t:
        raise ValueError("This proposal covers integer weights 2 through 64")
    for m in range(2, ANCHOR.m + 1):
        # n >= m*t / (1-R_anchor); byte alignment is a declared design choice.
        n = 8 * ((ANCHOR.n * m * t + 8 * ANCHOR.r - 1) // (8 * ANCHOR.r))
        if m * t < n <= 1 << m:
            return Candidate(m, n, t)
    raise ValueError("No field in the declared proposal domain")


def proposed_path():
    return tuple(at_weight(t) for t in range(2, ANCHOR.t + 1))


def study():
    rows = []
    for candidate in proposed_path():
        rows.append({**candidate.row(),
                     "rate": {"numerator": candidate.k, "denominator": candidate.n},
                     "ideal_fixed_weight": fixed_weight_work(candidate)})
    return {
        "format": "crucible-mceliece-rate-path-proposal-v1",
        "status": "offline-proposal-not-admitted",
        "anchor": ANCHOR.row(),
        "rule": "t=2..64; least m>=2 with n=8*ceil(3488*m*t/(768*8))<=2^m",
        "parameter_selection_uses_attack_estimates": False,
        "cryptanalytic_security_claim": None,
        "rows": rows,
        "limitations": [
            "The rule is project-proposed, not a standardized parameter family.",
            "Field transitions and byte rounding are visible; attack cost is not asserted monotone.",
            "Low-degree structural attacks need review independently of generic decoding.",
            "Explicit-key decoding checks do not qualify seeded key generation or a new native KEM.",
            "Sampler values describe the ideal specified distribution, not measured worker cost.",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(study(), sort_keys=True, indent=2))
