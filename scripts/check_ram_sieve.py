#!/usr/bin/env python3
"""Independent bit-execution witnesses for progression-sieve accounting."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.ram_sieve import (
    SieveShape, account, accumulate, aggregate_account,
)


def bits(value, width):
    if type(value) is not int or not 0 <= value < 1 << width:
        raise ValueError("Unrepresentable unsigned word")
    return [(value >> i) & 1 for i in range(width)]


def integer(word):
    # Interpretation of address/register bits; not a machine instruction.
    return sum(bit << i for i, bit in enumerate(word))


class TinySieve:
    """Execute gates, direct bit transfers and branch/jump instructions.

    Python's loops over fixed register lanes stand for public unrolled code.
    The choice of a step-specific body is made by charged branches. No host
    integer addition, comparison or dynamic array loop is an attacker primitive.
    """
    def __init__(self, shape, descriptors):
        self.shape = shape
        self.work = self.reads = self.writes = self.flips = 0
        self.banks = [
            [bits(row[0], shape.index_bits) for row in descriptors],
            [bits(row[1], shape.index_bits) for row in descriptors],
            [bits(row[2], shape.score_bits) for row in descriptors],
            [[None] * shape.score_bits for _ in range(shape.length)],
        ]

    def gate(self, kind, x, y=0):
        self.work += 1
        if kind == "xor":
            return x ^ y
        if kind == "and":
            return x & y
        if kind == "or":
            return x | y
        if kind == "not":
            return 1 - x
        raise AssertionError("Unknown gate")

    def branch(self, bit):
        self.work += 1
        return bool(bit)

    def jump(self):
        self.work += 1

    def load(self, bank, index, width):
        value = []
        for lane in range(width):
            self.work += 1
            self.reads += 1
            value.append(self.banks[bank][integer(index)][lane])
        return value

    def store(self, bank, index, word):
        for lane, bit in enumerate(word):
            self.work += 1
            self.writes += 1
            self.banks[bank][integer(index)][lane] = bit

    def add(self, left, right):
        # In-place full adder; old x, y and two temporary bits suffice.
        carry = 0
        for lane in range(len(left)):
            x, y = left[lane], right[lane]
            xor = self.gate("xor", x, y)
            left[lane] = self.gate("xor", xor, carry)
            carry = self.gate("or", self.gate("and", x, y),
                              self.gate("and", xor, carry))
        return carry

    def increment_short(self, word):
        # An unrolled chain of NOT, conditional branch, then the next lane.
        for lane in range(len(word)):
            word[lane] = self.gate("not", word[lane])
            self.flips += 1
            if self.branch(word[lane]):
                return
        raise AssertionError("Counter overflowed its public width")

    def increment_full(self, word):
        carry = 1
        for lane, value in enumerate(word):
            word[lane] = self.gate("xor", value, carry)
            carry = self.gate("and", value, carry)
        assert carry == 0

    def less(self, left, right):
        equal, smaller = 1, 0
        for x, y in zip(reversed(left), reversed(right)):
            local = self.gate("and", self.gate("not", x), y)
            smaller = self.gate("or", smaller, self.gate("and", equal, local))
            equal = self.gate("and", equal, self.gate("not", self.gate("xor", x, y)))
        return smaller

    def clear(self):
        index = bits(0, self.shape.index_bits)
        while not self.branch(index[-1]):
            self.store(3, index, bits(0, self.shape.score_bits))
            self.increment_short(index)
            self.jump()

    def run(self):
        self.clear()
        self.clearing_work = self.work
        shape = self.shape
        counter = bits(0, shape.counter_bits)
        end = bits(shape.progressions, shape.counter_bits)
        while self.branch(self.less(counter, end)):
            start = self.load(0, counter, shape.index_bits)
            step = self.load(1, counter, shape.index_bits)
            weight = self.load(2, counter, shape.score_bits)
            lower_nonzero = 0
            for lane in step[:-1]:
                lower_nonzero = self.gate("or", lower_nonzero, lane)
            if not self.branch(self.gate("or", lower_nonzero, step[-1])):
                return "invalid-step", None
            if self.branch(self.gate("and", lower_nonzero, step[-1])):
                return "invalid-step", None
            # Public decision tree selecting one of w fixed loop bodies.
            for delta in range(shape.index_bits, 0, -1):
                if self.branch(step[delta - 1]):
                    break
            index = start
            while not self.branch(index[-1]):
                score = self.load(3, index, shape.score_bits)
                if self.branch(self.add(score, weight)):
                    return "overflow", None
                self.store(3, index, score)
                low = index[:delta]
                carry = self.add(low, step[:delta])
                index[:delta] = low
                if self.branch(carry):
                    high = index[delta:]
                    self.increment_short(high)
                    index[delta:] = high
                    self.jump()
                self.jump()
            self.increment_full(counter)
            self.jump()
        return "ok", [integer(word) for word in self.banks[3]]


def check():
    rng = random.Random(20261130)
    maximum_fraction = 0.0
    single_cases = batch_cases = overflow_cases = rejected = 0
    for ell in range(6):
        length = 1 << ell
        for start in range(2 * length):
            for step in range(1, length + 1):
                h = (1, 7, 17)[(start + step) % 3]
                descriptors = [(start, step, (1 << h) - 1)]
                shape = SieveShape(ell, h, 1)
                predicted = account(ell, h, descriptors)
                ram = TinySieve(shape, descriptors)
                status, output = ram.run()
                expected = [(1 << h) - 1 if j >= start and (j - start) % step == 0 else 0
                            for j in range(length)]
                assert status == "ok" and output == expected
                assert output == accumulate(ell, h, descriptors)
                assert ram.clearing_work <= predicted["clearing_bound"]
                assert ram.work <= predicted["work_bound"]
                maximum_fraction = max(maximum_fraction, ram.work / predicted["work_bound"])
                single_cases += 1
    for ell in range(9):
        for k in (0, 1, 2, 7, 20):
            for repetition in range(4):
                h = 8 + repetition
                length = 1 << ell
                descriptors = [(rng.randrange(2 * length), rng.randrange(1, length + 1),
                                rng.randrange(4)) for _ in range(k)]
                predicted = account(ell, h, descriptors)
                ram = TinySieve(SieveShape(ell, h, k), descriptors)
                status, output = ram.run()
                expected = [sum(weight for start, step, weight in descriptors
                                if j >= start and (j - start) % step == 0)
                            for j in range(length)]
                assert status == "ok" and output == expected
                assert ram.clearing_work <= predicted["clearing_bound"]
                assert ram.work <= predicted["work_bound"]
                maximum_fraction = max(maximum_fraction, ram.work / predicted["work_bound"])
                batch_cases += 1
    for ell in range(7):
        descriptors = [(0, 1, 3), (0, 1, 1)]
        ram = TinySieve(SieveShape(ell, 2, 2), descriptors)
        assert ram.run()[0] == "overflow"
        assert ram.work <= account(ell, 2, descriptors)["work_bound"]
        try:
            accumulate(ell, 2, descriptors)
        except OverflowError:
            overflow_cases += 1
        else:
            raise AssertionError("Score overflow was silently accepted")
    for ell in range(6):
        for step in (0, (1 << ell) + 1):
            if step >= 1 << (ell + 1):
                continue
            shape = SieveShape(ell, 3, 1)
            ram = TinySieve(shape, [(0, step, 1)])
            assert ram.run()[0] == "invalid-step"
            # Early validation failure fits even a zero-hit valid allowance.
            bound = aggregate_account(shape, hits=0, weighted_step_bits=0)
            assert ram.work <= bound["work_bound"]
            rejected += 1

    # Independently exhaust the carry potential identity, including arbitrary
    # starting high counters. flips=2m+popcount(start)-popcount(start+m).
    potential_cases = 0
    for width in range(1, 9):
        for start in range(1 << width):
            for moves in {0, 1, ((1 << width) - 1 - start) // 2,
                          (1 << width) - 1 - start}:
                if start + moves >= 1 << width:
                    continue
                actual = sum((x ^ (x + 1)).bit_count() for x in range(start, start + moves))
                assert actual == 2 * moves + start.bit_count() - (start + moves).bit_count()
                assert actual <= 2 * moves + width
                potential_cases += 1
    for args in ((-1, 1, 0), (1, 0, 0), (1, 1, -1), (True, 1, 0)):
        try:
            SieveShape(*args)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid public shape accepted")
    symbolic = []
    for ell in (16, 32, 64, 128, 256):
        # A one-progression benchmark tests large address widths without
        # claiming the repeated weight is an NFS workload or a random input.
        shape = SieveShape(ell, 16, 1)
        result = account(ell, 16, [(0, 1, 1)])
        assert result["hits_bound"] == 1 << ell
        symbolic.append(result)
    files = ("crucible/attack_models/ram_sieve.py", "scripts/check_ram_sieve.py",
             "crucible/attack_models/common.py")
    return {
        "format": "crucible-resident-progression-sieve-v1",
        "model_id": symbolic[0]["model_id"],
        "checks": {"single_progression_cases": single_cases, "batched_cases": batch_cases,
                   "overflow_rejections": overflow_cases, "invalid_step_rejections": rejected,
                   "carry_potential_cases": potential_cases,
                   "maximum_measured_budget_fraction": maximum_fraction},
        "large_stride_one_substitutions": symbolic,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": [
            "No prime/root generation, smoothness distribution or relation yield is assumed or proved.",
            "Scores are exact only on successful non-overflow completion.",
            "Descriptors are resident caller inputs; this includes clearing the score array.",
            "Final threshold scanning, relation reconstruction and factoring are caller work.",
            "Small witnesses corroborate the general proof; they are not a machine-checked proof.",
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
            raise SystemExit("Sieve evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["checks"]))


if __name__ == "__main__":
    main()
