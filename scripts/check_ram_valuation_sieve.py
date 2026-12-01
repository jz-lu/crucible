#!/usr/bin/env python3
"""Exact valuation and projective-line witnesses for compact prime-power covers."""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from math import comb, gcd
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.ram_valuation_sieve import (
    build_cover, covered_valuation, line_descriptors, line_setup_account,
    setup_account, valuation,
)
from crucible.attack_models.ram_sieve import accumulate
from check_ram_sieve import TinySieve, bits, integer


class LineMeter(TinySieve):
    """Bit execution of one resident record's line preparation.

    Reuses independently executed gates, full adders and comparisons from the
    sieve witness. Field loads/stores charge each bit; fixed lanes and bank
    tags remain wiring. This is not a count of host integer instructions.
    """
    def __init__(self):
        self.work = self.reads = self.writes = self.flips = 0

    def read_word(self, value, width):
        self.work += width
        self.reads += width
        return bits(value, width)

    def write_word(self, word):
        self.work += len(word)
        self.writes += len(word)
        return integer(word)

    def choose(self, flag, yes, no):
        return [self.gate("xor", x, self.gate("and", flag, self.gate("xor", x, y)))
                for y, x in zip(yes, no)]

    def modular_add(self, left, right, modulus):
        width = len(left)
        total = left + [0]
        assert self.add(total, right + [0]) == 0
        difference, borrow = [], 0
        for x, y in zip(total, modulus + [0]):
            different = self.gate("xor", x, y)
            difference.append(self.gate("xor", different, borrow))
            borrow = self.gate("or", self.gate("and", self.gate("not", x), y),
                               self.gate("and", self.gate("not", different), borrow))
        return self.choose(borrow, total[:width], difference[:width])

    def prepare(self, p, bmodp, root, modulus, start, weight, w, h, u, k):
        # Existing-record bit and a width tag drive a fixed public decision
        # tree. Invalid/absent slots need no untrusted field read.
        present = self.read_word(1, 1)
        assert self.branch(present[0])
        tag = self.read_word(k, u)
        for bit in tag:
            self.branch(bit)
        pword, bword, rword, qword, sword = [
            self.read_word(value, k) for value in (p, bmodp, root, modulus, start)]
        weightword = self.read_word(weight, h)
        active = 0
        for bit in bword:
            active = self.gate("or", active, bit)
        v = max(w, k)
        limit = bits(1 << (w - 1), v)
        smallq = self.gate("not", self.less(limit, qword + [0] * (v - k)))
        smallstart = self.less(sword + [0] * (v - k), limit)
        valid = self.gate("and", active, self.gate("or", smallq, smallstart))
        truncatedq = (qword + [0] * w)[:w]
        truncatedstart = (sword + [0] * w)[:w]
        outputstart = self.choose(valid, truncatedstart, limit[:w])
        outputstep = self.choose(smallq, truncatedq, limit[:w])
        descriptor = tuple(self.write_word(value)
                           for value in (outputstart, outputstep, weightword))
        nextstart = self.write_word(self.modular_add(sword, rword, qword))
        nextb = self.write_word(self.modular_add(bword, bits(1, k), pword))
        # One actual outer counter increment/comparison and branch/jump.
        counter = bits(0, u)
        self.increment_full(counter)
        self.branch(self.less(counter, bits(1, u)))
        self.jump()
        return descriptor, nextstart, nextb


def all_roots(f, p):
    return [x for x in range(p) if sum(c * x ** i for i, c in enumerate(f)) % p == 0]


def check():
    rng = random.Random(20261130)
    polynomial_cases = integer_points = rational_points = line_cases = 0
    largest_action_fraction = 0
    for p in (2, 3, 5):
        for d in (1, 2, 3):
            for coefficients in itertools.product(range(p + 1), repeat=d):
                f = list(coefficients) + [1]
                for cap in (1, 2, 3, 4):
                    cover = build_cover(f, p, cap, rng.getrandbits, root_oracle=all_roots)
                    randomized = build_cover(f, p, cap, rng.getrandbits)
                    assert cover["status"] == randomized["status"] == "ok"
                    key = lambda row: (row["modulus"], row["residue"], row["multiplicity"])
                    assert sorted(map(key, cover["records"])) == sorted(map(key, randomized["records"]))
                    bound = setup_account(d, p.bit_length(),
                                          max(1, max(abs(c).bit_length() for c in f)), cap)
                    assert cover["maximum_integer_bits"] <= bound["integer_bits"]
                    integer_allowance = ((1 + d * cap) * (d + 1)
                                         + d * cap * bound["actions_per_edge_bound"])
                    assert cover["integer_actions"] <= integer_allowance
                    largest_action_fraction = max(largest_action_fraction,
                                                   cover["integer_actions"] / integer_allowance)
                    for x in range(p ** cap):
                        actual = valuation(sum(c * x ** i for i, c in enumerate(f)), p, cap)
                        assert covered_valuation(cover["records"], x) == actual
                        integer_points += 1
                    # Rational p-adic arguments (a/b), using exact modular
                    # inverses; the sieve itself never computes these inverses.
                    for b in range(1, 8):
                        if b % p == 0:
                            continue
                        for a in range(1, 8):
                            homogeneous = sum(c * a ** i * b ** (d - i)
                                              for i, c in enumerate(f))
                            actual = valuation(homogeneous, p, cap)
                            found = sum(row["multiplicity"] for row in cover["records"]
                                        if (a - b * row["residue"]) % row["modulus"] == 0)
                            assert found == actual
                            rational_points += 1
                    polynomial_cases += 1
    for f in ([0, 0, 1], [1, -2, 1], [-27, 0, 0, 1], [64, 0, 0, 0, 1]):
        for p in (2, 3, 5):
            cap = 12
            cover = build_cover(f, p, cap, rng.getrandbits)
            assert cover["status"] == "ok"
            degree = len(f) - 1
            for ell in range(1, 5):
                length = 1 << ell
                for b in range(length, 2 * length):
                    descriptors = line_descriptors(cover["records"], p, b, length, ell, 1)
                    scores = accumulate(ell, (cap + 1).bit_length(), descriptors)
                    for j, score in enumerate(scores):
                        a = length + j
                        value = sum(c * a ** i * b ** (degree - i) for i, c in enumerate(f))
                        expected = valuation(value, p, cap)
                        if b % p:
                            assert score == expected
                        else:
                            assert score == 0 <= expected
                            if gcd(a, b) == 1:
                                assert expected == 0
                    line_cases += 1
    compressed = build_cover([0, 0, 1], 2, 40, rng.getrandbits)
    assert len(compressed["records"]) == 20
    example = {
        "polynomial": "X^2", "prime": 2, "cap": 40,
        "roots_modulo_p_to_cap": 1 << 20,
        "weighted_records": len(compressed["records"]),
        "record_bound": 80,
    }
    # Explicit failure is propagated rather than accepting incomplete roots.
    failed = build_cover([0, 2, 1], 3, 3, lambda bits: 0, split_attempts=1)
    assert failed["status"] == "root-finding-exhausted" and failed["records"] is None
    # Local degree-budget argument, checked independently for all small
    # primitive polynomials, including nonmonic and negative coefficients.
    degree_cases = 0
    for p in (2, 3, 5):
        for f in itertools.product(range(-2, 3), repeat=4):
            reduced = [c % p for c in f]
            if not any(reduced):
                continue
            degree = max(i for i, c in enumerate(reduced) if c)
            total_child_degree = 0
            for root in all_roots(reduced, p):
                multiplicity = next(i for i in range(1, degree + 1)
                                    if sum(reduced[j] * comb(j, i) * root ** (j - i)
                                           for j in range(i, degree + 1)) % p)
                translated = [p ** i * sum(f[j] * comb(j, i) * root ** (j - i)
                                           for j in range(i, 4)) for i in range(4)]
                content = min(valuation(c, p, 100) for c in translated)
                child = [c // p ** content for c in translated]
                child_degree = max(i for i, c in enumerate(child) if c % p)
                assert child_degree <= content <= multiplicity
                total_child_degree += child_degree
                degree_cases += 1
            assert total_child_degree <= degree
    bit_line_cases = 0
    maximum_line_fraction = 0
    for p in (2, 3, 5, 7):
        for exponent in range(1, 9):
            q = p ** exponent
            for ell in range(9):
                for repetition in range(5):
                    length, k, h, u = 1 << ell, q.bit_length(), 15, 16
                    b = rng.randrange(1, 1000)
                    root = rng.randrange(q)
                    start = (b * root - length) % q
                    weight = rng.randrange(1 << h)
                    meter = LineMeter()
                    actual, nextstart, nextb = meter.prepare(
                        p, b % p, root, q, start, weight, ell + 1, h, u, k)
                    expected = line_descriptors(
                        [{"residue": root, "modulus": q, "multiplicity": 1}],
                        p, b, length, ell, weight)[0]
                    assert actual == expected
                    assert nextstart == ((b + 1) * root - length) % q
                    assert nextb == (b + 1) % p
                    budget = line_setup_account(ell + 1, h, u, k)
                    assert meter.work <= budget
                    maximum_line_fraction = max(maximum_line_fraction, meter.work / budget)
                    bit_line_cases += 1
    files = ("crucible/attack_models/ram_valuation_sieve.py",
             "scripts/check_ram_valuation_sieve.py", "scripts/check_ram_sieve.py",
             "crucible/attack_models/ram_poly_roots.py",
             "crucible/attack_models/ram_sieve.py", "crucible/attack_models/common.py")
    return {
        "format": "crucible-compact-valuation-sieve-v1",
        "checks": {"polynomial_cases": polynomial_cases, "integer_valuations": integer_points,
                   "homogeneous_valuations": rational_points, "line_cases": line_cases,
                   "explicit_root_failure": True,
                   "largest_integer_action_fraction": largest_action_fraction,
                   "local_multiplicity_degree_cases": degree_cases,
                   "bit_executed_line_records": bit_line_cases,
                   "maximum_line_budget_fraction": maximum_line_fraction},
        "compressed_example": example,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["Exact arithmetic witnesses corroborate, rather than replace, the proof.",
                   "No smoothness or relation-count assumption is used.",
                   "Prime generation and complete relation-search accounting are separate.",
                   "A separate bit interpreter checks the per-line normalization cost."],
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
            raise SystemExit("Valuation-sieve evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["checks"]))


if __name__ == "__main__":
    main()
