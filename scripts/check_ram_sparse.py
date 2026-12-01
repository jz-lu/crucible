#!/usr/bin/env python3
"""Independent bit-execution witnesses for the resident sparse-kernel account."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.ram_sparse import CSRShape, account, multiply


def bits(value, width):
    if not 0 <= value < 1 << width:
        raise ValueError("Unrepresentable word")
    return [(value >> i) & 1 for i in range(width)]


def integer(word):
    # Interpreting an address/word bit pattern, not an arithmetic instruction.
    return sum(bit << i for i, bit in enumerate(word))


class TinyRAM:
    """Counts actual elementary gates/transfers, independently of budget().

    Banks are mathematical representations of padded bit-addressed arrays.
    All lane indices and bank tags are public fixed wiring. Host list/index
    operations implement abstract memory access, not uncharged RAM arithmetic.
    """
    def __init__(self, shape, offsets, columns, block):
        self.shape = shape
        self.work = 0
        self.reads = 0
        self.writes = 0
        self.banks = [
            [bits(v, shape.offset_bits) for v in offsets],
            [bits(v, shape.column_bits) for v in columns],
            [bits(v, shape.block_bits) for v in block],
            [[None] * shape.block_bits for _ in range(shape.rows)],
        ]

    def gate(self, kind, x, y=0):
        self.work += 1
        return {"xor": x ^ y, "and": x & y, "or": x | y, "not": 1 - x}[kind]

    def branch(self, flag):
        self.work += 1
        return bool(flag)

    def jump(self):
        self.work += 1

    def increment(self, word):
        carry = 1
        result = []
        for bit in word:
            result.append(self.gate("xor", bit, carry))
            carry = self.gate("and", bit, carry)
        if carry:
            raise AssertionError("Public counter width overflowed")
        return result

    def less(self, left, right):
        equal, smaller = 1, 0
        for x, y in zip(reversed(left), reversed(right)):
            local = self.gate("and", self.gate("not", x), y)
            smaller = self.gate("or", smaller, self.gate("and", equal, local))
            different = self.gate("xor", x, y)
            equal = self.gate("and", equal, self.gate("not", different))
        return smaller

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

    def validate(self):
        s, a = self.shape, self.shape.address_bits
        zero = bits(0, a)
        end_limit = bits(s.entries, a)
        first = self.load(0, zero, s.offset_bits) + [0] * (a - s.offset_bits)
        # Equality to zero follows from nonnegativity plus not(0<first).
        if self.branch(self.less(zero, first)):
            return False
        previous, row = first, zero
        while self.branch(self.less(row, bits(s.rows, a))):
            following = self.increment(row)
            end = self.load(0, following, s.offset_bits) + [0] * (a - s.offset_bits)
            if self.branch(self.less(end, previous)):
                return False
            if self.branch(self.less(end_limit, end)):
                return False
            previous, row = end, following
            self.jump()
        if self.branch(self.less(previous, end_limit)):
            return False
        cursor = zero
        while self.branch(self.less(cursor, end_limit)):
            col = self.load(1, cursor, s.column_bits) + [0] * (a - s.column_bits)
            if not self.branch(self.less(col, bits(s.columns, a))):
                return False
            cursor = self.increment(cursor)
            self.jump()
        return True

    def product(self):
        s, a = self.shape, self.shape.address_bits
        row = bits(0, a)
        cursor = bits(0, a)
        while self.branch(self.less(row, bits(s.rows, a))):
            following = self.increment(row)
            end = self.load(0, following, s.offset_bits) + [0] * (a - s.offset_bits)
            accumulator = [self.gate("and", 0, 0) for _ in range(s.block_bits)]
            while self.branch(self.less(cursor, end)):
                col = self.load(1, cursor, s.column_bits) + [0] * (a - s.column_bits)
                # One reusable temporary bit suffices in the real fixed-lane
                # program; the list here is only its interpreter representation.
                for lane in range(s.block_bits):
                    self.work += 1
                    self.reads += 1
                    value = self.banks[2][integer(col)][lane]
                    accumulator[lane] = self.gate("xor", accumulator[lane], value)
                cursor = self.increment(cursor)
                self.jump()
            self.store(3, row, accumulator)
            row = following
            self.jump()
        return [integer(word) for word in self.banks[3]]


def check():
    rng = random.Random(20261130)
    cases = 0
    maximum_fraction = 0.0
    for rows, columns in ((1, 1), (1, 3), (2, 2), (3, 5), (7, 3), (8, 8)):
        for block_bits in (1, 2, 7, 8, 17, 64, 65):
            for repetition in range(12):
                offsets, indices = [0], []
                dense = [[0] * columns for _ in range(rows)]
                for row in range(rows):
                    # Empty rows and duplicate entries are intentional.
                    for _ in range(rng.randrange(2 * columns + 1)):
                        col = rng.randrange(columns)
                        indices.append(col)
                        dense[row][col] ^= 1
                    offsets.append(len(indices))
                block = [rng.getrandbits(block_bits) for _ in range(columns)]
                expected = []
                for row in dense:
                    value = 0
                    for active, word in zip(row, block):
                        if active:
                            value ^= word
                    expected.append(value)
                shape = CSRShape(rows, columns, len(indices), block_bits)
                predicted = account(shape)
                ram = TinyRAM(shape, offsets, indices, block)
                assert ram.validate()
                measured_validation = ram.work
                assert measured_validation <= predicted["matrix_validation_bound"]
                output = ram.product()
                measured_product = ram.work - measured_validation
                assert measured_product <= predicted["one_product_bound"]
                assert output == expected == multiply(offsets, indices, block, block_bits)
                assert ram.work <= predicted["work_bound"]
                assert predicted["memory_bits"] == sum(shape.bank_bits.values()) + predicted["scratch_bits"]
                maximum_fraction = max(maximum_fraction, ram.work / predicted["work_bound"])
                cases += 1

    repeated_cases = 0
    for iterations in (2, 3, 8, 17):
        offsets, indices, block = [0, 2, 3, 5], [0, 2, 1, 0, 1], [3, 65, 91]
        shape = CSRShape(3, 3, len(indices), 7)
        predicted = account(shape, iterations=iterations)
        ram = TinyRAM(shape, offsets, indices, block)
        assert ram.validate()
        width = iterations.bit_length()
        counter = bits(0, width)
        expected = block
        while ram.branch(ram.less(counter, bits(iterations, width))):
            expected = multiply(offsets, indices, expected, 7)
            assert ram.product() == expected
            ram.banks[2], ram.banks[3] = ram.banks[3], ram.banks[2]
            counter = ram.increment(counter)
            ram.jump()
        assert ram.work <= predicted["work_bound"]
        assert [integer(word) for word in ram.banks[2]] == expected
        repeated_cases += 1

    # Malformed input must fail before an indexed access outside its bank.
    rejected = 0
    for offsets, indices in (
        ([1, 1, 1], [0]), ([0, 2, 1], [0, 0]),
        ([0, 0, 0], [0]), ([0, 1, 1], [3]), ([0, 3, 2], [0, 0]),
    ):
        shape = CSRShape(2, 3, len(indices), 2)
        ram = TinyRAM(shape, offsets, indices, [0, 0, 0])
        assert not ram.validate()
        assert ram.work <= account(shape)["matrix_validation_bound"]
        try:
            multiply(offsets, indices, [0, 0, 0], 2)
        except ValueError:
            rejected += 1
        else:
            raise AssertionError("Invalid CSR was accepted")

    # Shape and repetition validation is independent of numerical cost checks.
    for args in ((0, 1, 0, 1), (1, 0, 0, 1), (1, 1, -1, 1), (1, 1, 0, 0), (True, 1, 0, 1)):
        try:
            CSRShape(*args)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid public shape was accepted")
    try:
        account(CSRShape(2, 3, 1, 1), iterations=2)
    except ValueError:
        pass
    else:
        raise AssertionError("Rectangular matrix cannot be repeatedly squared")

    # Record-data substitution: this is only a product-kernel census. It does
    # not claim to reproduce CADO's padding, solver, correctness or full run.
    record_shape = CSRShape(1_482_375_753, 1_482_375_753, 296_475_150_709, 3584)
    record = account(record_shape, iterations=827_234)
    record_64 = account(CSRShape(record_shape.rows, record_shape.columns,
                                 record_shape.entries, 64), iterations=827_234 * 56)
    scales = []
    for exponent in (8, 16, 32, 64, 128, 256):
        n = 1 << exponent
        base = CSRShape(n, n, 200 * n, 1)
        b = 1 << (base.address_bits - 1).bit_length()
        # b >= address width ensures overhead is a constant factor relative
        # to the SAME uncached entry traversal, with no extra power of n.
        shape = CSRShape(n, n, 200 * n, b)
        assert shape.block_bits >= shape.address_bits
        result = account(shape)
        assert result["work_bound"] <= 128 * (shape.entries + shape.rows + 1) * b
        scales.append({"dimension_log2": exponent, "block_bits": b,
                       "address_bits": shape.address_bits,
                       "work_bound": str(result["work_bound"]),
                       "memory_bits": str(result["memory_bits"])})
    files = ("crucible/attack_models/ram_sparse.py", "scripts/check_ram_sparse.py",
             "crucible/attack_models/common.py")
    return {
        "format": "crucible-resident-sparse-kernel-v1",
        "model_id": record["model_id"],
        "checks": {"bit_executed_cases": cases, "rejected_malformed_inputs": rejected,
                   "repeated_product_cases": repeated_cases,
                   "maximum_measured_budget_fraction": maximum_fraction},
        "record_source": "https://saweis.net/posts/rsa-896.html",
        "record_interpretation": "Illustrative square-padded resident product census from reported dimensions, entries, block width and iterations; not a full linear-algebra or RSA account.",
        "record_wide_block": record, "record_64_bit_blocks": record_64,
        "large_symbolic_substitutions": scales,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": [
            "No relation-yield, rank, splitting or factoring-success premise is established.",
            "Matrix construction, vector generation and non-product solver phases are caller costs.",
            "The payload comparison concerns this uncached traversal, not an optimality lower bound.",
            "Small execution witnesses support the general proof but do not replace it.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = check()
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("Sparse-kernel evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"],
        "record_kernel_log2_work": result["record_wide_block"]["log2_work"],
        "record_payload_excess_bits": result["record_wide_block"]["excess_over_entry_payload_bits"]}))


if __name__ == "__main__":
    main()
