#!/usr/bin/env python3
"""Check exact finite relation collection against independent integer factors."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from math import gcd, isqrt
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_relations import (
    account, collect, primitive_descriptors, primitive_filter_account,
    spf_table, verify_relation,
)
from crucible.attack_models.ram_sieve import accumulate, hit_count
from crucible.attack_models.rsa_nfs_polynomial import construct


def primes_through(bound):
    return [p for p in range(2, bound + 1)
            if all(p % j for j in range(2, isqrt(p) + 1))]


def smooth(value, primes):
    for p in primes:
        while value % p == 0:
            value //= p
    return value == 1


def column(relation):
    value = 1  # the negative rational sign
    for side in ("rational", "algebraic"):
        for label, multiplicity in relation[side]:
            if multiplicity % 2:
                value ^= 1 << label
    return value


def first_dependency(relations):
    """Independent small GF(2) witness, not the priced full attack's solver."""
    pivots = {}
    for index, relation in enumerate(relations):
        value, witness = column(relation), 1 << index
        while value:
            pivot = value.bit_length() - 1
            if pivot not in pivots:
                pivots[pivot] = value, witness
                break
            row, combination = pivots[pivot]
            value ^= row
            witness ^= combination
        if value == 0:
            return witness
    return None


def check():
    primitive_cases = spf_cases = 0
    for ell in range(1, 10):
        length = 1 << ell
        costs = primitive_filter_account(2, ell)
        table, visits = spf_table(costs["spf_length_log2"])
        assert visits <= len(table) * costs["spf_length_log2"]
        for value in range(2, len(table)):
            least = next(d for d in range(2, value + 1) if value % d == 0)
            assert table[value] == least
            spf_cases += 1
        hits = weighted = 0
        for b in range(length, 2 * length):
            descriptors = primitive_descriptors(b, ell, table)
            assert len(descriptors) <= costs["marker_descriptor_capacity"]
            marks = accumulate(ell, costs["marker_score_bits"], descriptors)
            for start, step, _ in descriptors:
                count = hit_count(ell, start, step)
                hits += count
                weighted += count * step.bit_length()
            for cell, mark in enumerate(marks):
                assert (mark == 0) == (gcd(length + cell, b) == 1)
                primitive_cases += 1
        assert hits <= costs["marker_hits_bound"]
        assert weighted <= costs["marker_weighted_step_bits_bound"]

    rng = random.Random(2026120107)
    profiles, checked_pairs, verified_relations, shortfalls, reached = [], 0, 0, 0, 0
    roots_failed = 0
    last_success = None
    cases = [
        (16, 2, 8, 1, None), (16, 2, 8, 2, None), (16, 2, 8, 2, 1),
        (28, 3, 8, 2, None), (28, 3, 9, 3, None),
        (40, 4, 9, 3, None), (64, 5, 10, 3, None),
        (28, 2, 8, 6, None), (34, 2, 9, 8, None), (34, 2, 12, 8, None),
    ]
    for n, d, beta, ell, limit in cases:
        modulus = (1 << (n - 1)) + 57
        while modulus % 3 == 0 or construct(modulus, d)["proper_factor"] is not None:
            modulus += 2
        costs = account(n, d, beta, ell, relation_limit=limit)
        result = collect(modulus, d, beta, ell, rng.getrandbits, relation_limit=limit)
        assert result["status"] in ("quota-reached", "quota-shortfall"), result
        length, primes = 1 << ell, primes_through(1 << beta)
        polynomial = result["polynomial"]
        f, m = polynomial["coefficients"], polynomial["m"]
        expected = []
        for b in range(length, 2 * length):
            for a in range(length, 2 * length):
                checked_pairs += 1
                if gcd(a, b) != 1:
                    continue
                rational = b * m - a
                algebraic = sum(c * a ** i * b ** (d - i) for i, c in enumerate(f))
                if smooth(rational, primes) and smooth(algebraic, primes):
                    expected.append((a, b))
        selected = [(r["a"], r["b"]) for r in result["relations"]]
        assert selected == expected[:result["quota"]]
        assert len(selected) == len(set(selected))
        assert result["quota"] <= costs["relation_quota_capacity"]
        assert len(result["labels"]) <= costs["factor_label_capacity"]
        census = result["census"]
        assert census["marker_hits"] <= costs["primitive_filter"]["marker_hits_bound"]
        assert census["marker_weighted_step_bits"] <= costs["primitive_filter"]["marker_weighted_step_bits_bound"]
        for side in ("rational", "algebraic"):
            assert census["trace_entries"][side] <= costs["traces"][side]["trace_entries_bound"]
            assert census["peak_line_nodes"][side] <= costs["traces"][side]["line_node_capacity"]
        if len(expected) >= result["quota"]:
            assert result["status"] == "quota-reached"
            reached += 1
        else:
            assert result["status"] == "quota-shortfall"
            shortfalls += 1
        verified_relations += len(selected)
        profiles.append({"modulus": modulus, "degree": d, "bound_log2": beta,
                         "side_log2": ell, "fixed_limit": limit,
                         "factor_labels": len(result["labels"]), "quota": result["quota"],
                         "all_primitive_smooth_pairs": len(expected),
                         "retained": len(selected), "status": result["status"]})
        if limit is None and result["status"] == "quota-reached":
            last_success = result, costs, ell

    assert last_success is not None, "Need an actual default-quota success witness"
    successful, costs, ell = last_success
    dependency = first_dependency(successful["relations"])
    assert dependency is not None
    product_r = product_a = 1
    parity = count = 0
    f, m = successful["polynomial"]["coefficients"], successful["polynomial"]["m"]
    degree = len(f) - 1
    for index, relation in enumerate(successful["relations"]):
        if dependency >> index & 1:
            count += 1
            parity ^= column(relation)
            a, b = relation["a"], relation["b"]
            product_r *= a - b * m
            product_a *= sum(c * a ** i * b ** (degree - i) for i, c in enumerate(f))
    assert parity == 0 and count > 0 and count % 2 == 0
    assert isqrt(product_r) ** 2 == product_r
    assert isqrt(product_a) ** 2 == product_a

    capacities = {side: total for side, total in (
        ("rational", (successful["polynomial"]["m"] * (2 << ell)).bit_length()),
        ("algebraic", (sum(f) * ((2 << ell) - 1) ** degree).bit_length()))}
    original = successful["relations"][0]
    assert verify_relation(successful["polynomial"], original, successful["labels"], ell, capacities)
    rejected = 0
    changes = []
    bad = deepcopy(original); bad["a"] = bad["b"]; changes.append(bad)
    bad = deepcopy(original); bad["rational"][0] = (0, 1); changes.append(bad)
    bad = deepcopy(original); label, exponent = bad["algebraic"][0]
    bad["algebraic"][0] = (label, exponent + 1); changes.append(bad)
    bad = deepcopy(original); bad["rational"][0] = (bad["rational"][0][0], 1 << 100); changes.append(bad)
    bad = deepcopy(original); bad["algebraic"][0] = (-1, 1); changes.append(bad)
    bad = deepcopy(original); bad["rational"] = []; changes.append(bad)
    for bad in changes:
        assert not verify_relation(successful["polynomial"], bad, successful["labels"], ell, capacities)
        rejected += 1

    factor_case = None
    for offset in range(1, 500, 2):
        modulus = (1 << 15) + offset
        if modulus % 3 == 0:
            continue
        polynomial = construct(modulus, 2)
        if polynomial["proper_factor"] is not None:
            result = collect(modulus, 2, 8, 2, rng.getrandbits)
            assert result["status"] == "factor" and 1 < result["factor"] < modulus
            assert modulus % result["factor"] == 0
            factor_case = {"modulus": modulus, "factor": result["factor"]}
            break
    assert factor_case is not None
    exhausted = collect((1 << 15) + 57, 2, 8, 2, lambda width: (1 << width) - 1,
                        split_attempts=1, draw_attempts=1)
    assert exhausted["status"] == "root-finding-exhausted"
    roots_failed += 1

    examples = [account(3072, d, beta, ell) for d, beta, ell in
                ((9, 70, 70), (9, 68, 68), (9, 68, 69), (8, 68, 68))]
    files = (
        "crucible/attack_models/rsa_nfs_relations.py", "scripts/check_rsa_nfs_relations.py",
        "crucible/attack_models/rsa_nfs_event_screen.py", "crucible/attack_models/rsa_nfs_screen.py",
        "crucible/attack_models/rsa_nfs_polynomial.py", "crucible/attack_models/rsa_nfs_sieve.py",
        "crucible/attack_models/ram_lattice_sieve.py", "crucible/attack_models/ram_valuation_sieve.py",
        "crucible/attack_models/ram_poly_roots.py", "crucible/attack_models/ram_sieve.py",
        "crucible/attack_models/common.py")
    return {
        "format": "crucible-verified-nfs-relation-collection-v1",
        "checks": {"spf_integers": spf_cases, "primitive_mask_pairs": primitive_cases,
                   "collector_boxes": len(profiles), "independently_checked_pairs": checked_pairs,
                   "verified_relations": verified_relations, "quota_reached": reached,
                   "quota_shortfalls": shortfalls, "corrupt_relations_rejected": rejected,
                   "root_exhaustions": roots_failed,
                   "dependency_relations": count, "integer_square_products_verified": 2},
        "profiles": profiles, "early_factor": factor_case,
        "illustrative_3072_bit_collectors": examples,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["No large-instance yield is inferred from the small boxes.",
                   "The toy dependency finder is a lemma witness, not a costed full solver.",
                   "Integer square norms do not establish a square in the number field.",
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
            raise SystemExit("Relation evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"], "examples": [
        {"parameters": p["parameters"], "log2_work": p["log2_work"],
         "log2_memory": p["log2_memory"]} for p in result["illustrative_3072_bit_collectors"]]}))


if __name__ == "__main__":
    main()
