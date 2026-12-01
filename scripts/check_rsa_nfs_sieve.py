#!/usr/bin/env python3
"""Exact small witnesses for the RSA note's norm/score lemmas."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_sieve import (
    base_m_polynomial, floor_root, integer_log_weight,
    positive_box_norms, threshold_certificate,
)


def factor(value):
    factors = {}
    prime = 2
    while prime * prime <= value:
        while value % prime == 0:
            factors[prime] = factors.get(prime, 0) + 1
            value //= prime
        prime += 1
    if value > 1:
        factors[value] = factors.get(value, 0) + 1
    return factors


def check():
    roots = polynomials = norm_pairs = certificates = classified = 0
    for value in range(1, 300):
        for degree in range(2, 8):
            root = floor_root(value, degree)
            assert root ** degree <= value < (root + 1) ** degree
            roots += 1
    for degree in (2, 3, 4):
        base = 1 << (degree * degree)
        for offset in range(1, 80):
            modulus = base + offset
            m, coefficients = base_m_polynomial(modulus, degree)
            assert sum(c * m ** i for i, c in enumerate(coefficients)) == modulus
            assert all(0 <= c < m for c in coefficients)
            assert coefficients[-1] == 1 and coefficients[-2] <= degree
            polynomials += 1
            for side in (1, 2, 4, 8):
                bounds = positive_box_norms(m, coefficients, side)
                for a in range(side, 2 * side):
                    for b in range(side, 2 * side):
                        rational = a - b * m
                        algebraic = sum(c * a ** i * b ** (degree - i)
                                        for i, c in enumerate(coefficients))
                        assert rational < 0 and algebraic > 0
                        assert bounds["rational"]["minimum"] <= -rational <= bounds["rational"]["maximum"]
                        assert bounds["algebraic"]["minimum"] <= algebraic <= bounds["algebraic"]["maximum"]
                        norm_pairs += 1
    factorizations = {value: factor(value) for value in range(1, 201)}
    for minimum in range(1, 80):
        for maximum in (minimum, min(200, 2 * minimum + 3)):
            for bound in (2, 3, 7, 13, 31):
                for scale in (1, 4, 16, 64):
                    cert = threshold_certificate(minimum, maximum, bound, scale)
                    if not cert["certified"]:
                        continue
                    assert 1 << (cert["threshold"] + cert["norm_bits"]) <= minimum ** scale
                    assert maximum ** scale <= (bound ** scale) << cert["threshold"]
                    certificates += 1
                    for value in range(minimum, maximum + 1):
                        factors = factorizations[value]
                        score = sum(exponent * integer_log_weight(p, scale)
                                    for p, exponent in factors.items() if p <= bound)
                        smooth = all(p <= bound for p in factors)
                        assert (score >= cert["threshold"]) == smooth
                        assert score < 1 << cert["score_bits"]
                        classified += 1
    # Concrete failure when multiplicities are omitted, so the precondition
    # cannot be silently weakened to one update per distinct prime.
    repeated = threshold_certificate(32, 63, 7, 32)
    assert repeated["certified"]
    once = integer_log_weight(2, 32)
    full = 5 * once
    assert once < repeated["threshold"] <= full

    # Uniform interval certificate for every 3072-bit N for which d=9 base-m
    # construction is used: m>=2^341 and all coefficients <2^342.
    # These intentionally loose powers of two avoid target-specific advice.
    # No relation yield, factorization success or full phase cost follows.
    side = 1 << 70
    lower_m, upper_m = 1 << 341, 1 << 342
    rational_min = (lower_m - 2) * side + 1
    rational_max = (2 * upper_m - 1) * side - upper_m
    # C=sum(c_i) is target-dependent, but is >=1 and <10*2^342.
    # Use C-dependent bounds to retain the small within-target norm ratio;
    # the example C upper envelope here illustrates score width only.
    c = 10 * upper_m
    algebraic_min = side ** 9 * c
    algebraic_max = (2 * side - 1) ** 9 * c
    examples = {
        "rational_all_3072_bit_targets": threshold_certificate(rational_min, rational_max, 1 << 70, 32),
        "algebraic_coefficient_envelope": threshold_certificate(algebraic_min, algebraic_max, 1 << 70, 32),
    }
    assert all(case["certified"] for case in examples.values())
    files = ("crucible/attack_models/rsa_nfs_sieve.py", "scripts/check_rsa_nfs_sieve.py")
    return {
        "format": "crucible-rsa-norm-score-certificates-v1",
        "checks": {"integer_roots": roots, "base_m_polynomials": polynomials,
                   "norm_pairs": norm_pairs, "certified_intervals": certificates,
                   "exact_smoothness_classifications": classified,
                   "missing_multiplicity_counterexample": {"integer": 32,
                       "bound": 7, "scale": 32, "threshold": repeated["threshold"],
                       "score_once": once, "score_full": full}},
        "illustrative_3072_bit_intervals": examples,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": [
            "These are deterministic norm/threshold certificates, not a complete GNFS cost.",
            "The polynomial may be reducible; number-field setup still needs an accounted treatment.",
            "Prime-power/root generation and exact multiplicity coverage remain caller obligations.",
            "The algebraic coefficient envelope illustrates width, not a uniform lower bound on all targets.",
            "No finite relation-yield or useful-dependency probability is established.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", type=Path)
    group.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = check()
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("RSA sieve evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["checks"]))


if __name__ == "__main__":
    main()
