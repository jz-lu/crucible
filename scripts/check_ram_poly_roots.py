#!/usr/bin/env python3
"""Arithmetic witnesses and exact probability checks for root extraction."""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import itertools
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.ram_poly_roots import PolynomialOps, account, extract_roots


def check():
    rng = random.Random(20261130)
    cases = 0
    maximum_fraction = 0.0
    # Exact root sets, including repeated and inseparable polynomials; the
    # gcd with X^p-X always extracts the distinct linear part.
    for prime in (2, 3, 5, 7, 11, 17, 31, 101):
        for degree in range(1, 10):
            for repetition in range(12):
                coefficients = [rng.randrange(prime) for _ in range(degree)] + [1]
                expected = [x for x in range(prime)
                            if sum(c * x ** i for i, c in enumerate(coefficients)) % prime == 0]
                result = extract_roots(coefficients, prime, rng.getrandbits,
                                       split_attempts=32, draw_attempts=32)
                assert result["status"] == "ok"
                assert result["roots"] == expected
                bound = account(degree, prime.bit_length(), split_attempts=32, draw_attempts=32)
                action_bound = ((1 + bound["maximum_split_trials_per_call"])
                                * bound["actions_per_algebra_block"])
                assert result["field_actions"] <= action_bound
                assert result["split_trials"] <= (degree - 1) * 32
                assert result["draws"] <= (degree - 1) * 32 * degree * 32
                maximum_fraction = max(maximum_fraction, result["field_actions"] / action_bound)
                cases += 1
    # Full coefficient enumeration verifies the pair-evaluation bijection and
    # 3-way split probability for small odd fields, not merely random samples.
    probabilities = []
    for prime in (3, 5, 7, 11, 17):
        split = 0
        evaluations = set()
        for a0, a1 in itertools.product(range(prime), repeat=2):
            left, right = a0, (a0 + a1) % prime
            evaluations.add((left, right))
            kind_left = pow(left, (prime - 1) // 2, prime)
            kind_right = pow(right, (prime - 1) // 2, prime)
            split += kind_left != kind_right
        probability = Fraction(split, prime * prime)
        expected = Fraction(prime * prime + 2 * prime - 3, 2 * prime * prime)
        assert len(evaluations) == prime * prime
        assert probability == expected >= Fraction(1, 2)
        probabilities.append({"prime": prime, "split_probability": str(probability)})
    # Every fully splitting polynomial of degree 2 or 3 in these small fields.
    splitting_cases = 0
    for prime in (3, 5, 7):
        for degree in (2, 3):
            for roots in itertools.combinations(range(prime), degree):
                ops = PolynomialOps(prime)
                polynomial = [1]
                for root in roots:
                    polynomial = ops.product(polynomial, [-root % prime, 1])
                result = extract_roots(polynomial, prime, rng.getrandbits)
                assert result["status"] == "ok" and result["roots"] == list(roots)
                splitting_cases += 1
    assert extract_roots([0, 2, 1], 3, lambda width: 0,
                         split_attempts=2, draw_attempts=2)["status"] == "splitting-exhausted"
    assert extract_roots([0, 2, 1], 3, lambda width: (1 << width) - 1,
                         split_attempts=2, draw_attempts=2)["status"] == "sampling-exhausted"
    # Saturating rejection need not bias accepted residues: enumerate all
    # two-draw tapes and count the first accepted value.
    rejection_cases = []
    for prime in (3, 5, 7, 11):
        size = 1 << prime.bit_length()
        counts = [0] * prime
        rejected = 0
        for first, second in itertools.product(range(size), repeat=2):
            if first < prime:
                counts[first] += 1
            elif second < prime:
                counts[second] += 1
            else:
                rejected += 1
        assert len(set(counts)) == 1
        assert Fraction(rejected, size * size) <= Fraction(1, 4)
        rejection_cases.append({"prime": prime, "accepted_tapes_per_residue": counts[0],
                                "failure": str(Fraction(rejected, size * size))})
    example = account(9, 71, calls=1 << 70)
    assert Fraction(example["failure_bound"]) < Fraction(1, 1 << 40)
    files = ("crucible/attack_models/ram_poly_roots.py", "scripts/check_ram_poly_roots.py",
             "crucible/attack_models/common.py", "crucible/attack_models/codes.py")
    return {
        "format": "crucible-bounded-prime-field-roots-v1",
        "checks": {"polynomial_cases": cases, "fully_split_cases": splitting_cases,
                   "explicit_exhaustion_cases": 2,
                   "maximum_field_action_budget_fraction": maximum_fraction},
        "pair_split_probabilities": probabilities,
        "bounded_uniform_sampling": rejection_cases,
        "illustrative_root_setup_capacity": example,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": [
            "This checker executes finite-field arithmetic, not an independent bit-level interpreter.",
            "The mathematical coefficient-action translation supplies the finite RAM account.",
            "Reproducible PRNG witnesses do not establish the random-bit distribution used by the theorem.",
            "Prime generation, input reduction, lifting and relation yield remain separate obligations.",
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
            raise SystemExit("Root-extraction evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"],
        "setup_log2_work": result["illustrative_root_setup_capacity"]["log2_work"],
        "setup_log2_failure": result["illustrative_root_setup_capacity"]["log2_failure_bound"]}))


if __name__ == "__main__":
    main()
