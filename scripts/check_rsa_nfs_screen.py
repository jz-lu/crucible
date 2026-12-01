#!/usr/bin/env python3
"""End-to-end small screening witnesses and finite large-instance census."""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from math import gcd, isqrt
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_screen import account, prime_bin_capacity
from crucible.attack_models.rsa_nfs_sieve import (
    base_m_polynomial, integer_log_weight, positive_box_norms, threshold_certificate,
)
from crucible.attack_models.ram_valuation_sieve import build_cover, line_descriptors
from crucible.attack_models.ram_sieve import accumulate, account as sieve_account


def primes_through(bound):
    return [p for p in range(2, bound + 1)
            if all(p % divisor for divisor in range(2, isqrt(p) + 1))]


def cap_for(prime, bits):
    cap, power = 0, 1
    while power * prime < 1 << bits:
        cap += 1
        power *= prime
    return cap


def is_smooth(value, primes):
    for p in primes:
        while value % p == 0:
            value //= p
    return value == 1


def check():
    rng = random.Random(20261201)
    boxes = primitive_pairs = nonprimitive_pairs = accepted = 0
    profiles = []
    for modulus, degree in ((77, 2), (221, 2), (2021, 3), (3599, 3)):
        for beta, ell in ((4, 3), (5, 3), (5, 4), (6, 4)):
            n = modulus.bit_length()
            bound, length, scale = 1 << beta, 1 << ell, 32
            budget = account(n, degree, beta, ell, scale=scale)
            m, polynomial = base_m_polynomial(modulus, degree)
            norm_intervals = positive_box_norms(m, polynomial, length)
            prime_list = primes_through(bound)
            certificates, records, polynomials = {}, {}, {
                "rational": [-m, 1], "algebraic": polynomial}
            for name in polynomials:
                interval = norm_intervals[name]
                certificates[name] = threshold_certificate(
                    interval["minimum"], interval["maximum"], bound, scale)
                assert certificates[name]["certified"]
                records[name] = []
                for p in prime_list:
                    cap = cap_for(p, budget["sides"][name]["norm_bit_capacity"])
                    if cap == 0:
                        continue
                    cover = build_cover(polynomials[name], p, cap, rng.getrandbits)
                    assert cover["status"] == "ok"
                    weight = integer_log_weight(p, scale)
                    records[name].append((p, weight, cover["records"]))
                assert sum(len(rows) for _, _, rows in records[name]) <= budget["sides"][name]["record_capacity"]
            for b in range(length, 2 * length):
                scores = {}
                for name in polynomials:
                    descriptors = []
                    for p, weight, rows in records[name]:
                        descriptors.extend(line_descriptors(rows, p, b, length, ell, weight))
                    scores[name] = accumulate(ell, budget["sides"][name]["score_bits"], descriptors)
                    actual_kernel = sieve_account(ell, budget["sides"][name]["score_bits"], descriptors)
                    assert actual_kernel["work_bound"] <= budget["sides"][name]["kernel_per_line_bound"]
                for j in range(length):
                    a = length + j
                    rational = abs(a - b * m)
                    algebraic = sum(c * a ** i * b ** (degree - i)
                                    for i, c in enumerate(polynomial))
                    truth = is_smooth(rational, prime_list) and is_smooth(algebraic, prime_list)
                    passed = all(scores[name][j] >= certificates[name]["threshold"] for name in scores)
                    if gcd(a, b) == 1:
                        assert passed == truth
                        primitive_pairs += 1
                    else:
                        assert not passed or truth
                        nonprimitive_pairs += 1
                    accepted += passed
            boxes += 1
            profiles.append({"modulus": modulus, "degree": degree,
                             "bound": bound, "side": length})
    bin_cases = 0
    for j in range(1, 15):
        actual = len([p for p in primes_through((1 << (j + 1)) - 1) if p >= 1 << j])
        assert actual <= prime_bin_capacity(j)
        bin_cases += 1
    example = account(3072, 9, 70, 70)
    assert Fraction(example["root_failure_bound"]) < Fraction(1, 1 << 40)
    variants = [account(3072, 9, beta, ell) for beta, ell in
                ((68, 69), (69, 69), (71, 70))]
    files = ("crucible/attack_models/rsa_nfs_screen.py", "scripts/check_rsa_nfs_screen.py",
             "crucible/attack_models/rsa_nfs_polynomial.py",
             "crucible/attack_models/ram_valuation_sieve.py",
             "crucible/attack_models/ram_poly_roots.py", "crucible/attack_models/ram_sieve.py",
             "crucible/attack_models/rsa_nfs_sieve.py", "crucible/attack_models/common.py")
    return {
        "format": "crucible-finite-nfs-smooth-pair-screen-v1",
        "checks": {"complete_small_boxes": boxes, "primitive_pairs": primitive_pairs,
                   "nonprimitive_pairs": nonprimitive_pairs, "accepted_pairs": accepted,
                   "prime_bin_checks": bin_cases},
        "small_profiles": profiles, "illustrative_3072_bit_screen": example,
        "other_stage_capacities": variants,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["No large-instance relation yield is inferred from small boxes.",
                   "All numerical examples are screening-stage budgets, not RSA security estimates.",
                   "The parameter variants are not ranked by factoring success.",
                   "Root failure bounds use explicitly charged independent uniform tape bits.",
                   "Relation reconstruction, gcd filtering, linear algebra and recovery remain outside."],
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
            raise SystemExit("NFS screen evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"],
        "screen_log2_work": result["illustrative_3072_bit_screen"]["log2_work"],
        "screen_log2_memory": result["illustrative_3072_bit_screen"]["log2_memory"],
        "screen_log2_failure": result["illustrative_3072_bit_screen"]["log2_root_failure_bound"]}))


if __name__ == "__main__":
    main()
