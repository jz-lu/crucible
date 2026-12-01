#!/usr/bin/env python3
"""End-to-end finite scores with the irreducible small-coefficient construction."""
from __future__ import annotations
import argparse
import hashlib
import heapq
import json
from math import gcd
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_polynomial import (
    construct, exceptional_bonus, norm_intervals,
)
from crucible.attack_models.rsa_nfs_event_screen import account
from crucible.attack_models.ram_lattice_sieve import OrderedHits
from crucible.attack_models.rsa_nfs_sieve import integer_log_weight, threshold_certificate
from crucible.attack_models.ram_valuation_sieve import build_cover, line_descriptors
from crucible.attack_models.ram_sieve import accumulate, account as kernel_account
from check_rsa_nfs_screen import cap_for, primes_through


def exact_score(value, primes):
    score = 0
    for p in primes:
        while value % p == 0:
            value //= p
            score += integer_log_weight(p, 32)
    return score, value == 1


def check():
    rng = random.Random(2026120202)
    boxes = primitive_pairs = nonprimitive_pairs = accepted = events = 0
    three_lines = even_lines = 0
    for n, d in ((16, 2), (28, 3), (40, 4), (64, 5)):
        modulus = (1 << (n - 1)) + 57
        if modulus % 3 == 0:
            modulus += 2
        polynomial = construct(modulus, d)
        m, f = polynomial["m"], polynomial["coefficients"]
        for ell in range(1, min(4, polynomial["leading_exponent"])):
            for beta in (d + 2, d + 3):
                length, bound = 1 << ell, 1 << beta
                budget = account(n, d, beta, ell, polynomial_strategy="eisenstein")
                intervals = norm_intervals(polynomial, length)
                primes = primes_through(bound)
                sides, certificates = {}, {}
                for name, coefficients in (("rational", [-m, 1]), ("algebraic", f)):
                    certificates[name] = threshold_certificate(
                        intervals[name]["minimum"], intervals[name]["maximum"], bound, 32)
                    assert certificates[name]["certified"]
                    small, large, heap = [], [], []
                    for p in primes:
                        cap = cap_for(p, budget["sides"][name]["norm_bit_capacity"])
                        if not cap:
                            continue
                        cover = build_cover(coefficients, p, cap, rng.getrandbits)
                        assert cover["status"] == "ok"
                        if name == "algebraic" and p == 3:
                            assert cover["records"] == []
                        weight = integer_log_weight(p, 32)
                        small.append((p, weight, [r for r in cover["records"] if r["modulus"] <= length]))
                        for row in cover["records"]:
                            if row["modulus"] <= length:
                                continue
                            iterator = OrderedHits(row["residue"], row["modulus"], ell)
                            index = len(large)
                            large.append((p, row["multiplicity"] * weight, iterator))
                            next_hit = next(iterator, None)
                            if next_hit:
                                a, b = next_hit
                                heapq.heappush(heap, (b, index, a))
                    assert sum(len(rows) for _, _, rows in small) <= budget["sides"][name]["small_record_capacity"]
                    assert len(large) <= budget["sides"][name]["long_record_capacity"]
                    sides[name] = (small, large, heap)
                for b in range(length, 2 * length):
                    even_lines += b % 2 == 0
                    three_lines += b % 3 == 0
                    scores = {}
                    for name, (small, large, heap) in sides.items():
                        descriptors = []
                        for p, weight, rows in small:
                            descriptors.extend(line_descriptors(rows, p, b, length, ell, weight))
                        if name == "algebraic":
                            descriptors.append((0, 1, exceptional_bonus(b, 32)))
                        scores[name] = accumulate(ell, budget["sides"][name]["score_bits"], descriptors)
                        actual_kernel = kernel_account(ell, budget["sides"][name]["score_bits"], descriptors)
                        assert actual_kernel["work_bound"] <= budget["sides"][name]["small_kernel_per_line_bound"]
                        while heap and heap[0][0] == b:
                            _, index, a = heapq.heappop(heap)
                            p, weight, iterator = large[index]
                            events += 1
                            if b % p:
                                scores[name][a - length] += weight
                            next_hit = next(iterator, None)
                            if next_hit:
                                next_a, next_b = next_hit
                                assert next_b > b
                                heapq.heappush(heap, (next_b, index, next_a))
                        assert all(score < 1 << budget["sides"][name]["score_bits"] for score in scores[name])
                    for a in range(length, 2 * length):
                        values = {"rational": b * m - a,
                                  "algebraic": sum(c * a ** i * b ** (d - i) for i, c in enumerate(f))}
                        truths = {}
                        primitive = gcd(a, b) == 1
                        for name, value in values.items():
                            exact, smooth = exact_score(value, primes)
                            truths[name] = smooth
                            if primitive:
                                assert scores[name][a - length] == exact
                            else:
                                assert scores[name][a - length] <= exact
                        passed = all(scores[name][a - length] >= certificates[name]["threshold"] for name in scores)
                        if primitive:
                            assert passed == all(truths.values())
                            primitive_pairs += 1
                        else:
                            assert not passed or all(truths.values())
                            nonprimitive_pairs += 1
                        accepted += passed
                assert all(not side[2] for side in sides.values())
                boxes += 1
    examples = [account(3072, 9, beta, ell, polynomial_strategy="eisenstein")
                for beta, ell in ((70, 70), (68, 68), (68, 69))]
    files = (
        "crucible/attack_models/rsa_nfs_polynomial.py",
        "crucible/attack_models/rsa_nfs_screen.py", "crucible/attack_models/rsa_nfs_event_screen.py",
        "crucible/attack_models/rsa_nfs_sieve.py", "crucible/attack_models/ram_lattice_sieve.py",
        "crucible/attack_models/ram_valuation_sieve.py", "crucible/attack_models/ram_poly_roots.py",
        "crucible/attack_models/ram_sieve.py", "crucible/attack_models/common.py",
        "scripts/check_rsa_nfs_small_polynomial_screen.py", "scripts/check_rsa_nfs_screen.py")
    return {
        "format": "crucible-small-polynomial-smooth-pair-screen-v1",
        "checks": {"complete_small_boxes": boxes, "primitive_pairs": primitive_pairs,
                   "nonprimitive_pairs": nonprimitive_pairs, "accepted_pairs": accepted,
                   "streamed_events": events, "even_lines": even_lines, "lines_divisible_by_three": three_lines,
                   "primitive_scores_exact": True, "nonprimitive_scores_undercount": True},
        "illustrative_3072_bit_screens": examples,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["Shrinking the box changes its budget but does not establish enough relations.",
                   "No smoothness or dependence heuristic is used in score correctness.",
                   "Only the supplied exact irreducibility/exceptional-prime construction is covered.",
                   "No complete RSA security estimate or curve adoption."],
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
            raise SystemExit("Small-polynomial screen evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"], "examples": [
        {"parameters": p["parameters"], "log2_work": p["log2_work"], "log2_memory": p["log2_memory"]}
        for p in result["illustrative_3072_bit_screens"]]}))


if __name__ == "__main__":
    main()
