"""A separate fixed-register multiplication lemma for crucible-bit-ram-v1.

The circuit uses ordinary one/two-input Boolean instructions and fixed wiring.
It is an execution account, not a compiler cost, an attack or a replacement for
the frozen schoolbook budgets. Python generates and tests the circuit; Python
integer multiplication is never used to implement its multiplication gates.
"""
from __future__ import annotations

from functools import lru_cache

ALGORITHM_ID = "fixed-register-karatsuba-v1"
MODEL_ID = "crucible-bit-ram-v1"
LEAF_WIDTH = 16
MAX_MATERIALIZED_WIDTH = 256


def padded_width(width):
    if type(width) is not int or width < 1:
        raise ValueError("Expected a positive integer width")
    return 1 << (width - 1).bit_length()


@lru_cache(maxsize=64)
def _gates(n):
    if n <= LEAF_WIDTH:
        return 6 * n * n + 5 * n
    return 3 * _gates(n // 2) + 32 * n + 29


def account(width):
    n = padded_width(width)
    gates = _gates(n)
    # Store every gate output once; no liveness or allocator claim is needed.
    data_bits = 2 + 2 * width + gates
    address_bits = (data_bits - 1).bit_length()
    # Optional serialized program: two opcode bits, two input wire addresses;
    # output address is implicit in instruction order. Output map is separate.
    program_bits = gates * (2 + 2 * address_bits) + 2 * width * address_bits
    return {
        "algorithm_id": ALGORITHM_ID, "model_id": MODEL_ID,
        "input_bits_each": width, "padded_bits_each": n,
        "boolean_operations": gates,
        "external_bit_transfers": 4 * width,
        "execution_with_external_transfers": gates + 4 * width,
        "retained_wire_bits": data_bits,
        "serialized_program_bits": program_bits,
        "compiler_and_interpreter_work": None,
        "scope": "fixed public register program; execution only; no attack-curve adoption",
    }


class Circuit:
    """A concrete acyclic Boolean program, capped for offline verification.

    Wires 0 and 1 are constants, then come the two little-endian input vectors.
    Each instruction creates one new wire. Retaining every wire implements the
    explicit space account. Host lists/integers are only the circuit generator
    and verification mechanism, not uncharged primitives of the algorithm.
    """
    def __init__(self, width):
        n = padded_width(width)
        if width > MAX_MATERIALIZED_WIDTH:
            raise ValueError("Materialize only small witnesses; use account for larger widths")
        self.width = width
        self.instructions = []
        a = list(range(2, 2 + width)) + [0] * (n - width)
        b = list(range(2 + width, 2 + 2 * width)) + [0] * (n - width)
        self.outputs = self._multiply(a, b)[:2 * width]
        assert len(self.instructions) == _gates(n)

    def emit(self, op, a, b=0):
        out = 2 + 2 * self.width + len(self.instructions)
        assert op in ("xor", "and", "or", "not") and 0 <= a < out and 0 <= b < out
        self.instructions.append((op, a, b))
        return out

    def add(self, a, b, carry=0):
        assert len(a) == len(b)
        out = []
        for x, y in zip(a, b):
            t = self.emit("xor", x, y)
            out.append(self.emit("xor", t, carry))
            xy = self.emit("and", x, y)
            tc = self.emit("and", t, carry)
            carry = self.emit("or", xy, tc)
        return out, carry

    def subtract(self, a, b):
        out, carry = self.add(a, [self.emit("not", y) for y in b], 1)
        return out, self.emit("not", carry)

    def conditional_negate(self, a, sign):
        complemented = [self.emit("xor", x, sign) for x in a]
        out, carry = [], sign
        for x in complemented:
            out.append(self.emit("xor", x, carry))
            carry = self.emit("and", x, carry)
        return out

    def absolute_difference(self, a, b):
        difference, sign = self.subtract(a, b)
        return self.conditional_negate(difference, sign), sign

    def schoolbook(self, a, b):
        n = len(a)
        product = [0] * (2 * n)
        for bit in a:
            selected = [self.emit("and", bit, x) for x in b] + [0]
            upper, _ = self.add(product[n:] + [0], selected)
            product = (product[:n] + upper)[1:]
        return product

    def _multiply(self, a, b):
        n = len(a)
        assert n == len(b)
        if n <= LEAF_WIDTH:
            return self.schoolbook(a, b)
        m = n // 2
        x0, x1, y0, y1 = a[:m], a[m:], b[:m], b[m:]
        dx, sx = self.absolute_difference(x1, x0)
        dy, sy = self.absolute_difference(y0, y1)
        sign = self.emit("xor", sx, sy)
        low = self._multiply(x0, y0)
        high = self._multiply(x1, y1)
        magnitude = self._multiply(dx, dy)
        total, _ = self.add(low + [0, 0], high + [0, 0])
        signed = self.conditional_negate(magnitude + [0, 0], sign)
        middle, _ = self.add(total, signed)
        shifted = [0] * m + middle + [0] * (2 * n - m - len(middle))
        product, _ = self.add(low + high, shifted)
        return product

    def evaluate_cases(self, cases):
        """Bit-sliced verification only; packed host arithmetic is not the model.

        The kth bit of each host integer holds one wire for test case k.
        Products used as correctness oracles live in the independent checker.
        """
        if not cases or any(type(x) is not int or not 0 <= x < 1 << self.width
                            for case in cases for x in case):
            raise ValueError("Expected nonempty pairs of fitting unsigned integers")
        if any(len(case) != 2 for case in cases):
            raise ValueError("Expected operand pairs")
        mask = (1 << len(cases)) - 1
        wires = [0, mask]
        for operand in (0, 1):
            for bit in range(self.width):
                wires.append(sum(((case[operand] >> bit) & 1) << j
                                 for j, case in enumerate(cases)))
        for op, a, b in self.instructions:
            if op == "xor":
                value = wires[a] ^ wires[b]
            elif op == "and":
                value = wires[a] & wires[b]
            elif op == "or":
                value = wires[a] | wires[b]
            else:
                value = wires[a] ^ mask
            wires.append(value)
        return [sum(((wires[wire] >> j) & 1) << bit
                    for bit, wire in enumerate(self.outputs))
                for j in range(len(cases))]
