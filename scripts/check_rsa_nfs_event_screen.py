#!/usr/bin/env python3
"""Compare streamed long-modulus scoring against exact small-box smoothness."""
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
from crucible.attack_models.rsa_nfs_event_screen import account
from crucible.attack_models.ram_lattice_sieve import OrderedHits, hit_bound
from crucible.attack_models.rsa_nfs_sieve import (
    base_m_polynomial, integer_log_weight, positive_box_norms, threshold_certificate,
)
from crucible.attack_models.ram_valuation_sieve import build_cover, line_descriptors
from crucible.attack_models.ram_sieve import accumulate
from check_rsa_nfs_screen import cap_for, is_smooth, primes_through


def check():
    rng = random.Random(2026120102)
    boxes = primitive_pairs = nonprimitive_pairs = accepted = events = long_records = 0
    for modulus, degree in ((77, 2), (221, 2), (2021, 3), (3599, 3)):
        for beta, ell in ((4, 3), (5, 3), (5, 4), (6, 4)):
            length, bound = 1 << ell, 1 << beta
            budget = account(modulus.bit_length(), degree, beta, ell)
            m, polynomial = base_m_polynomial(modulus, degree)
            intervals = positive_box_norms(m, polynomial, length)
            prime_list = primes_through(bound)
            sides, certificates = {}, {}
            for name, f in (("rational", [-m, 1]), ("algebraic", polynomial)):
                certificates[name] = threshold_certificate(
                    intervals[name]["minimum"], intervals[name]["maximum"], bound, 32)
                assert certificates[name]["certified"]
                small, large, heap = [], [], []
                for p in prime_list:
                    cap = cap_for(p, budget["sides"][name]["norm_bit_capacity"])
                    if not cap:
                        continue
                    cover = build_cover(f, p, cap, rng.getrandbits)
                    assert cover["status"] == "ok"
                    weight = integer_log_weight(p, 32)
                    small.append((p, weight, [r for r in cover["records"] if r["modulus"] <= length]))
                    for row in cover["records"]:
                        if row["modulus"] <= length:
                            continue
                        iterator = OrderedHits(row["residue"], row["modulus"], ell)
                        index = len(large)
                        large.append([p, row["multiplicity"] * weight, iterator, 0, row["modulus"]])
                        next_hit = next(iterator, None)
                        if next_hit:
                            a, b = next_hit
                            heapq.heappush(heap, (b, index, a))
                assert sum(len(rows) for _, _, rows in small) <= budget["sides"][name]["small_record_capacity"]
                assert len(large) <= budget["sides"][name]["long_record_capacity"]
                long_records += len(large)
                sides[name] = (small, large, heap)
            for b in range(length, 2 * length):
                scores = {}
                for name, (small, large, heap) in sides.items():
                    descriptors = []
                    for p, weight, rows in small:
                        descriptors.extend(line_descriptors(rows, p, b, length, ell, weight))
                    scores[name] = accumulate(ell, budget["sides"][name]["score_bits"], descriptors)
                    while heap and heap[0][0] == b:
                        _, index, a = heapq.heappop(heap)
                        p, weight, iterator, count, q = large[index]
                        large[index][3] += 1
                        events += 1
                        if b % p:
                            scores[name][a - length] += weight
                        next_hit = next(iterator, None)
                        if next_hit:
                            next_a, next_b = next_hit
                            assert next_b > b
                            heapq.heappush(heap, (next_b, index, next_a))
                    assert not heap or heap[0][0] > b
                for a in range(length, 2 * length):
                    rational = abs(a - b * m)
                    algebraic = sum(c * a ** i * b ** (degree - i) for i, c in enumerate(polynomial))
                    truth = is_smooth(rational, prime_list) and is_smooth(algebraic, prime_list)
                    passed = all(scores[name][a - length] >= certificates[name]["threshold"] for name in scores)
                    if gcd(a, b) == 1:
                        assert passed == truth
                        primitive_pairs += 1
                    else:
                        assert not passed or truth
                        nonprimitive_pairs += 1
                    accepted += passed
            for name, (_, large, heap) in sides.items():
                assert not heap
                assert sum(row[3] for row in large) <= budget["sides"][name]["long_event_bound"]
                for _, _, _, count, q in large:
                    assert count <= hit_bound(length, q)
            boxes += 1
    example = account(3072, 9, 70, 70)
    assert example["saved_work_bits"] > 2
    files = ("crucible/attack_models/rsa_nfs_event_screen.py", "scripts/check_rsa_nfs_event_screen.py",
             "crucible/attack_models/rsa_nfs_polynomial.py",
             "crucible/attack_models/ram_lattice_sieve.py", "crucible/attack_models/rsa_nfs_screen.py",
             "scripts/check_rsa_nfs_screen.py", "crucible/attack_models/rsa_nfs_sieve.py",
             "crucible/attack_models/ram_poly_roots.py",
             "crucible/attack_models/ram_valuation_sieve.py", "crucible/attack_models/ram_sieve.py",
             "crucible/attack_models/common.py")
    return {
        "format": "crucible-finite-nfs-smooth-pair-event-screen-v1",
        "checks": {"complete_small_boxes": boxes, "primitive_pairs": primitive_pairs,
                   "nonprimitive_pairs": nonprimitive_pairs, "accepted_pairs": accepted,
                   "long_records": long_records, "streamed_events": events},
        "illustrative_3072_bit_screen": example,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["No large-instance yield inferred from small boxes.",
                   "Stage budgets only; no RSA security estimate or curve adoption.",
                   "The arithmetic witnesses do not execute every bit instruction."],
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
            raise SystemExit("NFS event-screen evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"],
        "log2_work": result["illustrative_3072_bit_screen"]["log2_work"],
        "log2_memory": result["illustrative_3072_bit_screen"]["log2_memory"],
        "saved_work_bits": result["illustrative_3072_bit_screen"]["saved_work_bits"]}))


if __name__ == "__main__":
    main()
