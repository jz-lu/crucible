"""Explicit reversible arithmetic for an intentionally conservative quantum bound.

The compiler emits X/CNOT/Toffoli gates, with clean temporary storage. It is a
small-instance verification witness, not a production quantum simulator. Bounds
apply to the same construction at arbitrary width without materializing a huge
circuit. See docs/quantum-attack-accounting.txt for the uniformity/cost argument.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math


def arithmetic_bounds(width):
    if type(width) is not int or width < 2:
        raise ValueError("Modulus width must be at least two")
    boolean = 40 * (width + 1) ** 2
    return {"boolean_operations": boolean,
            "controlled_multiply_gates": 36 * boolean + 15 * width,
            "controlled_toffoli_gates": 20 * boolean + 5 * width,
            "controlled_cnot_gates": 4 * boolean,
            "logical_qubits": boolean + 2 * width + 4}


@dataclass
class BooleanCircuit:
    """Fresh-wire straight-line circuit. Wire 0/1 are constants; 2..n+1 inputs."""
    width: int
    operations: list = field(default_factory=list)

    @property
    def wires(self):
        return self.width + 2 + len(self.operations)

    def op(self, kind, a, b=None):
        if kind == "not" and a in (0, 1):
            return 1 - a
        if kind != "not":
            if a == b:
                return 0 if kind == "xor" else a
            if a in (0, 1) and b in (0, 1):
                return {"xor": a ^ b, "and": a & b, "or": a | b}[kind]
            if kind == "xor" and 0 in (a, b):
                return b if a == 0 else a
            if kind == "and" and 0 in (a, b):
                return 0
            if kind == "and" and 1 in (a, b):
                return b if a == 1 else a
            if kind == "or" and 1 in (a, b):
                return 1
            if kind == "or" and 0 in (a, b):
                return b if a == 0 else a
        result = self.wires
        self.operations.append((kind, a, b))
        return result

    def const(self, value, width=None):
        width = self.width if width is None else width
        return [(value >> bit) & 1 for bit in range(width)]

    def add(self, a, b, carry=0):
        result = []
        for x, y in zip(a, b, strict=True):
            partial = self.op("xor", x, y)
            result.append(self.op("xor", partial, carry))
            carry = self.op("or", self.op("and", x, y), self.op("and", partial, carry))
        return result, carry

    def subtract(self, a, b):
        # Final carry is 1 exactly when a >= b; no extra borrow inversion.
        return self.add(a, [self.op("not", bit) for bit in b], 1)

    def select(self, control, yes, no):
        return [self.op("xor", y, self.op("and", control, self.op("xor", x, y)))
                for x, y in zip(yes, no, strict=True)]

    def mod_add(self, a, b, modulus):
        total, _ = self.add(a + [0], b + [0])
        difference, no_borrow = self.subtract(total, self.const(modulus, self.width + 1))
        return self.select(no_borrow, difference[:self.width], total[:self.width])

    def modular_permutation(self, multiplier, modulus):
        """f(x)=a*x mod N if x<N, and x otherwise, on all 2^n basis states."""
        if not 1 <= multiplier < modulus < 1 << self.width or math.gcd(multiplier, modulus) != 1:
            raise ValueError("Multiplier must be a unit modulo the declared modulus")
        inputs = list(range(2, self.width + 2))
        value = [0] * self.width
        for bit in reversed(inputs):
            doubled = self.mod_add(value, value, modulus)
            plus = self.mod_add(doubled, self.const(multiplier), modulus)
            value = self.select(bit, plus, doubled)
        _, outside = self.subtract(inputs, self.const(modulus))
        return self.select(outside, inputs, value)

    def evaluate(self, value, outputs):
        wires = [0, 1] + self.const(value)
        for kind, a, b in self.operations:
            x, y = wires[a], wires[b] if b is not None else 0
            wires.append({"not": 1 - x, "xor": x ^ y, "and": x & y, "or": x | y}[kind])
        return sum(wires[wire] << bit for bit, wire in enumerate(outputs))


def _xor_into(circuit, outputs, input_wires, target_wires, scratch_start, one, zero):
    mapping = {0: zero, 1: one, **{index + 2: wire for index, wire in enumerate(input_wires)}}
    gates = []
    for index, (kind, a, b) in enumerate(circuit.operations):
        out = scratch_start + index
        mapping[circuit.width + 2 + index] = out
        x = mapping[a]
        y = mapping[b] if b is not None else None
        if kind == "not":
            gates += [("x", out), ("cx", x, out)]
        elif kind == "xor":
            gates += [("cx", x, out), ("cx", y, out)]
        elif kind == "and":
            gates.append(("ccx", x, y, out))
        elif kind == "or":
            gates += [("cx", x, out), ("cx", y, out), ("ccx", x, y, out)]
        else:
            raise ValueError("Unknown Boolean instruction")
    copy = [("cx", mapping[source], target) for source, target in zip(outputs, target_wires, strict=True)]
    return gates + copy + gates[::-1]


def controlled_multiplier(multiplier, modulus):
    """Compile a tiny witness; returned storage includes a prepared |1> constant.

    The external control and scratch are zero initially, except input/control
    selected by the caller and constant_one=1. Gate counts exclude preparation,
    which the complete attack budget charges separately.
    """
    n = modulus.bit_length()
    if n > 12:
        raise ValueError("Materialized witness is restricted to at most 12 bits")
    forward, inverse = BooleanCircuit(n), BooleanCircuit(n)
    outputs = forward.modular_permutation(multiplier, modulus)
    reverse_outputs = inverse.modular_permutation(pow(multiplier, -1, modulus), modulus)
    x, y = list(range(n)), list(range(n, 2 * n))
    zero, one, control, temporary = 2 * n, 2 * n + 1, 2 * n + 2, 2 * n + 3
    scratch_start = 2 * n + 4
    gates = _xor_into(forward, outputs, x, y, scratch_start, one, zero)
    for a, b in zip(x, y):
        gates += [("cx", a, b), ("cx", b, a), ("cx", a, b)]
    gates += _xor_into(inverse, reverse_outputs, x, y, scratch_start, one, zero)
    controlled = []
    for kind, *wires in gates:
        if kind == "x":
            controlled.append(("cx", control, wires[0]))
        elif kind == "cx":
            controlled.append(("ccx", control, *wires))
        else:
            a, b, target = wires
            controlled += [("ccx", control, a, temporary),
                           ("ccx", temporary, b, target),
                           ("ccx", control, a, temporary)]
    return {"gates": controlled,
            "qubits": scratch_start + max(len(forward.operations), len(inverse.operations)),
            "input_wires": x, "control": control, "constant_one": one,
            "boolean_operations": max(len(forward.operations), len(inverse.operations))}


def apply_basis(circuit, value, control):
    """Classical basis-state evaluation of the emitted reversible gates."""
    state = [0] * circuit["qubits"]
    state[circuit["constant_one"]] = 1
    state[circuit["control"]] = control
    for bit, wire in enumerate(circuit["input_wires"]):
        state[wire] = (value >> bit) & 1
    for kind, *wires in circuit["gates"]:
        if len(set(wires)) != len(wires):
            raise ValueError("A reversible gate cannot repeat a wire")
        if kind == "x":
            state[wires[0]] ^= 1
        elif kind == "cx":
            state[wires[1]] ^= state[wires[0]]
        elif kind == "ccx":
            state[wires[2]] ^= state[wires[0]] & state[wires[1]]
        else:
            raise ValueError("Unknown reversible gate")
    return state
