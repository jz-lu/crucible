#!/usr/bin/env python3
"""Direct finite-box checks for sparse ordered long-congruence enumeration."""
from __future__ import annotations
import argparse
import hashlib
import json
from math import gcd
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.ram_lattice_sieve import (
    OrderedHits, floor_sum, hit_bound, iterator_account, selected_count, short_direction,
)


def check():
    rng = random.Random(2026120101)
    floor_cases = congruences = primitive_hits = interval_cases = 0
    max_round_fraction = max_hit_fraction = 0
    for n in range(12):
        for m in range(1, 19):
            for a, b in ((0, 0), (m - 1, 4 * m), (rng.randrange(200), rng.randrange(300))):
                trace = []
                assert floor_sum(n, m, a, b, trace=trace) == sum((a * i + b) // m for i in range(n))
                assert max(trace) <= 2 * m.bit_length() + 2
                floor_cases += 1
    for ell in range(5):
        length = 1 << ell
        for q in range(length + 1, length + 70):
            for residue in range(q):
                direction_trace = []
                direction = short_direction(residue, q, trace=direction_trace)
                assert max(direction_trace) <= 2 * q.bit_length() + 2
                r, t = direction
                assert r * r <= q and t * t <= q
                expected = []
                all_primitive = []
                for b in range(length, 2 * length):
                    for a in range(length, 2 * length):
                        if (a - residue * b) % q:
                            continue
                        if gcd(a, b) == 1:
                            all_primitive.append((a, b))
                        collinear = r * b == t * a
                        if not collinear or (a, b) == direction and gcd(a, b) == 1:
                            expected.append((a, b))
                iterator = OrderedHits(residue, q, ell)
                actual = list(iterator)
                assert actual == expected
                assert all(pair in actual for pair in all_primitive)
                primitive_hits += len(all_primitive)
                bound = hit_bound(length, q)
                assert len(actual) <= bound
                max_hit_fraction = max(max_hit_fraction, len(actual) / bound)
                for lo, hi in ((length, 2 * length), (length, length),
                               (length + length // 2, 2 * length)):
                    truth = len([pair for pair in actual if lo <= pair[1] < hi])
                    assert selected_count(residue, q, length, direction, lo, hi) == truth
                    interval_cases += 1
                if iterator.floor_rounds:
                    maximum = max(iterator.floor_rounds)
                    assert maximum <= 2 * q.bit_length() + 2
                    max_round_fraction = max(max_round_fraction, maximum / (2 * q.bit_length() + 2))
                congruences += 1
    # A dense line of nonprimitive multiples must not force L output events.
    length = 1 << 70
    q = (1 << 200) + 1
    assert list(OrderedHits(1, q, 70)) == []
    # Long public capacities are substituted without materializing a giant box.
    examples = [iterator_account(k, 70) for k in (71, 141, 985)]
    files = ("crucible/attack_models/ram_lattice_sieve.py",
             "scripts/check_ram_lattice_sieve.py", "crucible/attack_models/common.py")
    return {
        "format": "crucible-ordered-long-congruence-hits-v1",
        "checks": {"floor_sums": floor_cases, "congruences": congruences,
                   "primitive_hits": primitive_hits, "subinterval_counts": interval_cases,
                   "maximum_euclidean_round_fraction": max_round_fraction,
                   "maximum_output_fraction": max_hit_fraction,
                   "huge_collinear_box_skipped": True},
        "capacity_examples": examples,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["No smoothness or root-distribution hypothesis.",
                   "Only primitive hits are guaranteed complete; omitted hits are nonprimitive.",
                   "Checks validate arithmetic and ordering; written proof expands finite bit costs."],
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
            raise SystemExit("Lattice-sieve evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["checks"]))


if __name__ == "__main__":
    main()
