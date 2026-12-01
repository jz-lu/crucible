"""Bounded randomized extraction of all roots modulo a known prime.

Finite accounts use existing bit-RAM arithmetic, including a charged unbiased
random-bit tape as in the coding-attack samplers. This is not a heuristic about
number-field-sieve relation yield. A known prime and resident reduced monic
polynomial are caller preconditions; prime generation and input reduction are
not omitted from a full attack merely because they are outside this component.
"""
from __future__ import annotations

from fractions import Fraction

from . import common as ram


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid root-extraction parameter")
    return value


def _pow2_ceiling(value):
    return 1 << (value - 1).bit_length()


def account(degree, prime_bits, *, split_attempts=128, draw_attempts=128,
            calls=1):
    """A conservative finite budget; no root-density assumption is needed.

    Each call has degree <=degree and prime bit length <=prime_bits. Coefficient
    storage uses the capacity prime_bits, but rejection draws use the actual
    prime bit length, so their acceptance probability remains at least 1/2.
    The proof of the coefficient-action and bookkeeping envelopes is in the
    main RSA note. They are deliberately loose for this non-dominant setup.
    """
    for value in (degree, split_attempts, draw_attempts, calls):
        _integer(value)
    _integer(prime_bits, 2)
    d, k, t, r = degree, prime_bits, split_attempts, draw_attempts
    slots = _pow2_ceiling(d + 1)
    lanes = _pow2_ceiling(k)
    local_storage = 64 * slots * slots * lanes
    # Include the sentinel of the sequential storage-clearing loop.
    a = max(local_storage.bit_length(), t.bit_length(), r.bit_length())
    # One coefficient action includes up to one field inversion (which
    # dominates add/multiply for k>=2), or a zero test/transfer/control action.
    # 64(k+a+1) covers bit I/O, index arithmetic and bounded local control.
    coefficient_action = ram.pow_mod(k, k) + 64 * (k + a + 1)
    action_census = 256 * (d + 1) ** 3 * (k + d + 2)
    attempts = (d - 1) * t
    algebra = (1 + attempts) * action_census * coefficient_action
    one_sample = d * (r * (9 * k + 16 * (a + 1)) + 2 * k + 32 * (a + 1))
    one_sample += 32 * (a + 1)
    sampling = attempts * one_sample
    local_initialization = 8 * local_storage + 64 * (a + k + d + 1)
    one_call = algebra + sampling + local_initialization
    call_bits = max(1, calls.bit_length())
    call_control = 16 * calls * (call_bits + 1) + 8 * call_bits + 8
    work = calls * one_call + call_control
    memory = local_storage + 32 * a + 64 + call_bits
    split_failure = Fraction(calls * (d - 1), 1 << t)
    sampling_failure = Fraction(calls * attempts * d, 1 << r)
    failure = min(Fraction(1), split_failure + sampling_failure)
    return {
        "model_id": ram.MODEL_ID,
        "kind": "bounded-prime-field-root-extraction",
        "status": "derived-component-bound; not independently reviewed",
        "degree_capacity": d, "prime_bit_capacity": k, "calls": calls,
        "split_attempts": t, "draw_attempts": r,
        "coefficient_action_bound": coefficient_action,
        "actions_per_algebra_block": action_census,
        "maximum_split_trials_per_call": attempts,
        "algebra_bound_per_call": algebra,
        "sampling_bound_per_call": sampling,
        "initialization_bound_per_call": local_initialization,
        "work_bound": work, "log2_work": ram.log2_int(work),
        "local_memory_bits": memory,
        "split_failure_bound": str(split_failure),
        "sampling_failure_bound": str(sampling_failure),
        "failure_bound": str(failure),
        "log2_failure_bound": (ram.log2_int(failure.numerator) -
                               ram.log2_int(failure.denominator)) if failure else None,
        "heuristic_assumptions": [],
        "randomness_convention": "Independent uniform tape bits, each consumed bit charged one operation, as in the existing bounded coding-attack samplers.",
        "limits": [
            "Prime generation, primality certification and coefficient reduction are caller work.",
            "Local storage is reused; retention of all roots across calls is additional storage.",
            "No prime-power lifting, root-density or relation-yield claim is included.",
            "Random bits are independent uniform tape bits charged one operation each.",
        ],
    }


class PolynomialOps:
    """Small arithmetic witness, not a Python timing or bit-interpreter model.

    Tracks field arithmetic and coefficient tests separately from the budget.
    The finite RAM translation is proved via the coefficient-action envelope.
    """
    def __init__(self, prime):
        self.p = prime
        self.actions = 0

    def add(self, x, y):
        self.actions += 1
        return (x + y) % self.p

    def sub(self, x, y):
        self.actions += 1
        return (x - y) % self.p

    def mul(self, x, y):
        self.actions += 1
        return x * y % self.p

    def inv(self, x):
        self.actions += 1
        if x % self.p == 0:
            raise ValueError("Zero has no inverse")
        return pow(x, self.p - 2, self.p)

    def trim(self, f):
        f = list(f)
        while f:
            self.actions += 1
            if f[-1] != 0:
                break
            f.pop()
        return f

    def monic(self, f):
        f = self.trim(f)
        if not f:
            return []
        inverse = self.inv(f[-1])
        return [self.mul(c, inverse) for c in f]

    def division(self, f, g):
        f, g = self.trim(f), self.trim(g)
        if not g:
            raise ValueError("Polynomial division by zero")
        quotient = [0] * max(0, len(f) - len(g) + 1)
        inverse = self.inv(g[-1])
        while f and len(f) >= len(g):
            offset = len(f) - len(g)
            value = self.mul(f[-1], inverse)
            quotient[offset] = value
            for i, c in enumerate(g):
                f[i + offset] = self.sub(f[i + offset], self.mul(value, c))
            f = self.trim(f)
        return self.trim(quotient), f

    def gcd(self, f, g):
        f, g = self.trim(f), self.trim(g)
        while g:
            _, remainder = self.division(f, g)
            f, g = g, remainder
        return self.monic(f)

    def product(self, f, g):
        if not f or not g:
            return []
        result = [0] * (len(f) + len(g) - 1)
        for i, x in enumerate(f):
            for j, y in enumerate(g):
                result[i + j] = self.add(result[i + j], self.mul(x, y))
        return self.trim(result)

    def power_mod(self, f, exponent, modulus):
        f = self.division(f, modulus)[1]
        result = [1]
        while exponent:
            if exponent & 1:
                result = self.division(self.product(result, f), modulus)[1]
            exponent >>= 1
            if exponent:
                f = self.division(self.product(f, f), modulus)[1]
        return result

    def minus_one(self, f):
        f = list(f) or [0]
        f[0] = self.sub(f[0], 1)
        return self.trim(f)

    def evaluate(self, f, x):
        value = 0
        for coefficient in reversed(f):
            value = self.add(self.mul(value, x), coefficient)
        return value


def extract_roots(coefficients, prime, getbits, *, split_attempts=128,
                  draw_attempts=128):
    """Return all distinct roots or an explicit bounded-randomness failure.

    prime must be a known prime; this function does not accept a primality
    heuristic as a substitute. getbits(k) must model k unbiased independent
    bits for the probability theorem. A deterministic PRNG may be used only
    as a reproducible test witness, not as proof of the distribution.
    """
    _integer(prime, 2)
    _integer(split_attempts)
    _integer(draw_attempts)
    if (len(coefficients) < 2 or coefficients[-1] != 1 or
            any(type(c) is not int or not 0 <= c < prime for c in coefficients)):
        raise ValueError("Expected a reduced monic polynomial")
    ops = PolynomialOps(prime)
    degree = len(coefficients) - 1
    random_bits = draws = split_trials = 0

    def result(status, roots=None):
        return {"status": status, "roots": sorted(roots) if roots is not None else None,
                "field_actions": ops.actions, "random_bits": random_bits,
                "draws": draws, "split_trials": split_trials}

    if prime == 2:
        return result("ok", [x for x in (0, 1) if ops.evaluate(coefficients, x) == 0])
    xp = ops.power_mod([0, 1], prime, coefficients)
    xp += [0] * max(0, 2 - len(xp))
    xp[1] = ops.sub(xp[1], 1)
    linear_part = ops.gcd(coefficients, xp)
    stack, roots = [linear_part], []
    while stack:
        current = stack.pop()
        count = len(current) - 1
        if count == 0:
            continue
        if count == 1:
            roots.append(ops.sub(0, current[0]))
            continue
        for _ in range(split_attempts):
            split_trials += 1
            random_poly = []
            for _ in range(degree):
                for _ in range(draw_attempts):
                    value = getbits(prime.bit_length())
                    if type(value) is not int or not 0 <= value < 1 << prime.bit_length():
                        raise ValueError("Random-bit source returned an invalid word")
                    draws += 1
                    random_bits += prime.bit_length()
                    if value < prime:
                        random_poly.append(value)
                        break
                else:
                    return result("sampling-exhausted")
            zero = ops.gcd(current, random_poly)
            rest, remainder = ops.division(current, zero)
            assert not remainder
            if len(rest) > 1:
                powered = ops.power_mod(random_poly, (prime - 1) // 2, rest)
                plus = ops.gcd(rest, ops.minus_one(powered))
                minus, remainder = ops.division(rest, plus)
                assert not remainder
            else:
                plus, minus = [1], [1]
            parts = [part for part in (zero, plus, minus) if len(part) > 1]
            if len(parts) > 1:
                stack.extend(parts)
                break
        else:
            return result("splitting-exhausted")
    # Final deterministic verification is included in the initial algebra
    # block's margin. Cardinality is also forced by exact polynomial splits.
    assert len(roots) == len(linear_part) - 1
    assert len(set(roots)) == len(roots)
    assert all(ops.evaluate(coefficients, root) == 0 for root in roots)
    return result("ok", roots)
