#!/usr/bin/env python3
"""Check numerical enclosures and report explicitly conditional yield cases."""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from math import gcd, log
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_heuristics import (
    dickman_bounds, primitive_count_lower, yield_model,
)


def check():
    exact_segment = enclosure_cases = primitive_cases = 0
    for i in range(257):
        lo, hi = dickman_bounds(i, 128)
        expected = 1 if i <= 128 else 1 - log(i / 128)
        assert float(lo) - 1e-15 <= expected <= float(hi) + 1e-15
        exact_segment += 1
    for i in range(4, 81):
        coarse = dickman_bounds(i, 4, mesh=128)
        fine = dickman_bounds(i, 4, mesh=1024)
        assert 0 < fine[0] <= fine[1] <= 1
        assert coarse[0] <= fine[0] <= fine[1] <= coarse[1]
        enclosure_cases += 1
    for ell in range(1, 9):
        length = 1 << ell
        actual = sum(gcd(a, b) == 1 for b in range(length, 2 * length)
                     for a in range(length, 2 * length))
        for cutoff in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31):
            assert 0 <= primitive_count_lower(ell, cutoff=cutoff) <= actual
            primitive_cases += 1
    examples = [
        yield_model(3072, d, beta, ell, discount_bits=discount)
        for d, beta, ell in ((9, 70, 70), (9, 68, 68), (9, 68, 69),
                             (8, 68, 68), (8, 69, 69))
        for discount in (0, 2, 4)
    ]
    for item in examples:
        density = Fraction(item["joint_density_lower_in_model"])
        mean = Fraction(item["mean_lower_in_model"])
        assert 0 < density < 1
        assert mean == item["primitive_trials_lower"] * density
        assert 0 < Fraction(item["conditional_shortage_bound"]) <= 1
    files = ("crucible/attack_models/rsa_nfs_heuristics.py", "scripts/check_rsa_nfs_heuristics.py",
             "crucible/attack_models/rsa_nfs_relations.py", "crucible/attack_models/rsa_nfs_polynomial.py",
             "crucible/attack_models/rsa_nfs_event_screen.py", "crucible/attack_models/rsa_nfs_screen.py",
             "crucible/attack_models/ram_sieve.py", "crucible/attack_models/ram_valuation_sieve.py",
             "crucible/attack_models/ram_lattice_sieve.py", "crucible/attack_models/ram_poly_roots.py",
             "crucible/attack_models/rsa_nfs_sieve.py", "crucible/attack_models/common.py")
    return {
        "format": "crucible-finite-gnfs-smoothness-hypothesis-v1",
        "checks": {"exact_dickman_segment_points": exact_segment,
                   "positive_refined_enclosures": enclosure_cases,
                   "primitive_lower_bounds": primitive_cases},
        "examples": examples,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "source": {
            "title": "Buhler, Lenstra and Pomerance, Factoring integers with the number field sieve",
            "url": "https://pub.math.leidenuniv.nl/~lenstrahw/PUBLICATIONS/1993e/art.pdf",
            "scope": "Sections 8 and 11 motivate conventional character/smoothness/useful-dependency heuristics; they do not assert the finite RSA-3072 hypotheses here.",
        },
        "assumptions_are_proved": False, "full_attack_bound": None,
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
            raise SystemExit("Heuristic-model evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"], "examples": [
        {"parameters": p["parameters"], "mean_margin_bits": p["log2_mean_over_quota"],
         "shortage_log2": p["log2_conditional_shortage_bound"],
         "collection_work_log2": p["base_collection_log2_work"]} for p in result["examples"]]}))


if __name__ == "__main__":
    main()
