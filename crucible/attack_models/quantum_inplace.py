"""Clean in-place arithmetic witnesses for the tighter quantum account.

The modular routines promise clean workspace on valid residues. Their gate
circuits are unitary on all inputs; no unspecified oracle is primitive.
"""
from __future__ import annotations

import math


def bounds(n):
    if type(n) is not int or n < 2:
        raise ValueError("Expected at least two arithmetic bits")
    return {"toffoli": 16 * n * n + 9 * n, "cnot": 32 * n * n + 6 * n,
            "pauli_x": 16 * n * n, "qubits_with_control": 4 * n + 4}


class Circuit:
    def __init__(self, gate_sink=None):
        self.gates = []
        self.qubits = 0
        self.gate_sink = gate_sink

    def allocate(self, count=1):
        result = list(range(self.qubits, self.qubits + count))
        self.qubits += count
        return result

    def emit(self, kind, *wires):
        if len(wires) != len(set(wires)):
            raise ValueError("A gate cannot alias its own wires")
        gate = (kind, *wires)
        if self.gate_sink is None:
            self.gates.append(gate)
        else:
            self.gate_sink(gate)

    def add_constant(self, x, value, control, constant, carry):
        """Controlled addition mod 2^n; clean constant register and carry."""
        n = len(x)
        value %= 1 << n
        for i in range(n):
            if (value >> i) & 1:
                self.emit("cx", control, constant[i])
        # Cuccaro MAJ then UMA, omitting the overflow output (modular sum).
        for i in range(n):
            a, b, c = constant[i], x[i], constant[i - 1] if i else carry
            self.emit("cx", a, b)
            self.emit("cx", a, c)
            self.emit("ccx", b, c, a)
        for i in reversed(range(n)):
            a, b, c = constant[i], x[i], constant[i - 1] if i else carry
            self.emit("ccx", b, c, a)
            self.emit("cx", a, c)
            self.emit("cx", c, b)
        for i in range(n):
            if (value >> i) & 1:
                self.emit("cx", control, constant[i])

    def compare_constant(self, x, value, control, target, borrow, zero, *, ge=False):
        """Xor control*[x<value] (or >=value) into target; clean borrows."""
        if not 0 <= value < 1 << len(x):
            raise ValueError("Comparator constant outside its register")
        # Only the O(n) comparator is retained for reversal. Multipliers and
        # complete attacks can emit instructions without retaining their gates.
        computation = []
        for i, bit in enumerate(x):
            previous = borrow[i - 1] if i else zero
            if (value >> i) & 1:
                # Borrow = (not x_i) or previous.
                computation.extend((("x", borrow[i]), ("cx", bit, borrow[i]),
                                    ("ccx", bit, previous, borrow[i])))
            else:
                computation.extend((("x", bit), ("ccx", bit, previous, borrow[i]), ("x", bit)))
        for gate in computation:
            self.emit(*gate)
        if ge:
            self.emit("cx", control, target)
        self.emit("ccx", control, borrow[-1], target)
        for gate in reversed(computation):
            self.emit(*gate)

    def add_mod(self, x, value, modulus, control, constant, borrow, carry, wrap):
        """Controlled modular addition, for 0<=x<modulus."""
        value %= modulus
        if not value:
            return
        self.compare_constant(x, modulus - value, control, wrap, borrow, carry, ge=True)
        self.add_constant(x, value, control, constant, carry)
        self.add_constant(x, -modulus, wrap, constant, carry)
        self.compare_constant(x, value, control, wrap, borrow, carry)


def controlled_multiplier(multiplier, modulus, *, gate_sink=None, inverse=None):
    n = modulus.bit_length()
    if (not 3 <= modulus or n > 4096 or (gate_sink is None and n > 10)
            or not 0 < multiplier < modulus):
        raise ValueError("Valid unit/modulus required; materialized witnesses are limited to ten bits")
    if inverse is None:
        if math.gcd(multiplier, modulus) != 1:
            raise ValueError("The multiplier must be a unit")
        inverse = pow(multiplier, -1, modulus)
    elif not 0 < inverse < modulus or multiplier * inverse % modulus != 1:
        raise ValueError("Incorrect supplied multiplier inverse")
    c = Circuit(gate_sink)
    control, = c.allocate()
    x, y, constant, borrow = (c.allocate(n) for _ in range(4))
    carry, wrap, conjunction = c.allocate(3)
    weight = multiplier
    for bit in x:
        c.emit("ccx", control, bit, conjunction)
        c.add_mod(y, weight, modulus, conjunction, constant, borrow, carry, wrap)
        c.emit("ccx", control, bit, conjunction)
        weight *= 2
        if weight >= modulus:
            weight -= modulus
    for a, b in zip(x, y):
        c.emit("cx", a, b)
        c.emit("ccx", control, b, a)
        c.emit("cx", a, b)
    weight = (-inverse) % modulus
    for bit in x:
        c.emit("ccx", control, bit, conjunction)
        c.add_mod(y, weight, modulus, conjunction, constant, borrow, carry, wrap)
        c.emit("ccx", control, bit, conjunction)
        weight *= 2
        if weight >= modulus:
            weight -= modulus
    return {"gates": c.gates, "qubits": c.qubits, "control": control, "input": x,
            "scratch": y + constant + borrow + [carry, wrap, conjunction]}


def simulate(gates, state):
    """Classical basis permutation witness; does not simulate a large quantum attack."""
    for kind, *wires in gates:
        if kind == "x" or all((state >> wire) & 1 for wire in wires[:-1]):
            state ^= 1 << wires[-1]
    return state


def inverse_qft_schedule(width, phase_bits):
    """Standard inverse QFT, omitting angles below 2pi/2^phase_bits.

Controlled phases are instructions for compiled phase kickback, not primitive
rotations. Register bit 0 is least significant in the phase-estimation input.
"""
    gates = [("swap", i, width - i - 1) for i in range(width // 2)]
    for target in range(width):
        for control in range(target):
            denominator_bits = target - control + 1
            if denominator_bits <= phase_bits:
                gates.append(("phase", control, target, denominator_bits))
        gates.append(("h", target))
    return gates
