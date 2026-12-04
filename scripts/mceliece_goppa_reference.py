"""Offline binary-Goppa decoding reference for parameter research.

No live registration, key sampler, private-key wire format, timing claim or
constant-time claim. The input is an explicitly supplied algebraic private key.
See docs/mceliece-scaling-precedents-20261204.txt for the construction boundary.
"""
from __future__ import annotations

from scripts.mceliece_candidate_screen import irreducible_binary


def _prime_divisors(n):
    factors = []
    p = 2
    while p * p <= n:
        if n % p == 0:
            factors.append(p)
            while n % p == 0:
                n //= p
        p += 1
    if n > 1:
        factors.append(n)
    return factors


class Field:
    """Polynomial-basis GF(2^m); logarithm tables are reference arithmetic only."""

    def __init__(self, m, modulus):
        if (type(m) is not int or not 2 <= m <= 13 or
                type(modulus) is not int or modulus.bit_length() != m + 1 or
                not irreducible_binary(modulus)):
            raise ValueError("Expected an irreducible binary field, 2 <= m <= 13")
        self.m, self.modulus, self.q = m, modulus, 1 << m
        divisors = _prime_divisors(self.q - 1)
        generator = next(x for x in range(2, self.q)
                         if all(self._power_raw(x, (self.q - 1) // p) != 1
                                for p in divisors))
        self.log = [-1] * self.q
        self.exp = []
        x = 1
        for i in range(self.q - 1):
            self.log[x] = i
            self.exp.append(x)
            x = self._multiply_raw(x, generator)
        if x != 1 or any(v < 0 for v in self.log[1:]):
            raise ArithmeticError("Field table did not cover the multiplicative group")
        self.exp *= 2

    def _multiply_raw(self, a, b):
        result = 0
        while b:
            if b & 1:
                result ^= a
            b >>= 1
            a <<= 1
            if a & self.q:
                a ^= self.modulus
        return result

    def _power_raw(self, a, exponent):
        result = 1
        while exponent:
            if exponent & 1:
                result = self._multiply_raw(result, a)
            a = self._multiply_raw(a, a)
            exponent >>= 1
        return result

    def multiply(self, a, b):
        return self.exp[self.log[a] + self.log[b]] if a and b else 0

    def inverse(self, a):
        if not a:
            raise ValueError("Division by zero")
        return self.exp[self.q - 1 - self.log[a]]

    @staticmethod
    def trim(p):
        p = list(p)
        while p and not p[-1]:
            p.pop()
        return p

    def remainder(self, numerator, denominator):
        a, b = self.trim(numerator), self.trim(denominator)
        if not b:
            raise ValueError("Polynomial division by zero")
        inverse = self.inverse(b[-1])
        while len(a) >= len(b):
            shift = len(a) - len(b)
            coefficient = self.multiply(a[-1], inverse)
            for i, value in enumerate(b):
                a[i + shift] ^= self.multiply(coefficient, value)
            a = self.trim(a)
        return a

    def gcd(self, a, b):
        while b:
            a, b = b, self.remainder(a, b)
        return self.trim(a)

    def evaluate(self, polynomial, x):
        result = 0
        for coefficient in reversed(polynomial):
            result = self.multiply(result, x) ^ coefficient
        return result

    def irreducible(self, polynomial):
        """Exact Rabin test; no probable-prime or statistical assumption."""
        p = list(polynomial)
        if (len(p) < 3 or p[-1] != 1 or
                any(type(x) is not int or not 0 <= x < self.q for x in p)):
            return False
        degree = len(p) - 1
        checks = {degree // d for d in _prime_divisors(degree)}
        power = [0, 1]
        for i in range(1, degree + 1):
            for _ in range(self.m):
                square = [0] * max(0, 2 * len(power) - 1)
                for j, value in enumerate(power):
                    square[2 * j] = self.multiply(value, value)
                power = self.remainder(square, p)
            if i in checks:
                difference = power + [0] * max(0, 2 - len(power))
                difference[1] ^= 1
                if len(self.gcd(p, self.trim(difference))) != 1:
                    return False
        return power == [0, 1]


def _locator(field, syndrome):
    """Berlekamp--Massey recurrence, returned as the root-location polynomial.

    Retain the logical degree even when the recurrence's last coefficient is
    zero. Reversing a trimmed polynomial would lose an error at support value 0.
    """
    size = len(syndrome)
    current, previous = [1] + [0] * size, [1] + [0] * size
    degree, distance, last = 0, 1, 1
    for index, value in enumerate(syndrome):
        discrepancy = value
        for i in range(1, degree + 1):
            discrepancy ^= field.multiply(current[i], syndrome[index - i])
        if not discrepancy:
            distance += 1
            continue
        old = current[:]
        scale = field.multiply(discrepancy, field.inverse(last))
        for i in range(size + 1 - distance):
            current[i + distance] ^= field.multiply(scale, previous[i])
        if 2 * degree <= index:
            degree = index + 1 - degree
            previous, last, distance = old, discrepancy, 1
        else:
            distance += 1
    return list(reversed(current[:degree + 1]))


class GoppaCode:
    """Validated systematic binary Goppa code with an exact-weight decoder.

    MatGen uses (mu, nu) = (0, 0): reject a singular leading mt-column block;
    never silently permute support to obtain a more convenient distribution.
    """

    def __init__(self, field, polynomial, support):
        self.field = field
        self.polynomial, self.support = tuple(polynomial), tuple(support)
        self.n, self.t = len(self.support), len(self.polynomial) - 1
        self.r = field.m * self.t
        self.k = self.n - self.r
        if not 2 <= self.t <= 128 or not self.r < self.n <= field.q:
            raise ValueError("Invalid bounded Goppa dimensions")
        if (any(type(x) is not int or not 0 <= x < field.q for x in self.support) or
                len(set(self.support)) != self.n or not field.irreducible(self.polynomial)):
            raise ValueError("Expected distinct support and a monic irreducible polynomial")
        rows = [0] * self.r
        self.inverse_g = tuple(field.inverse(field.evaluate(self.polynomial, x))
                               for x in self.support)
        for column, (x, inverse) in enumerate(zip(self.support, self.inverse_g)):
            value = inverse
            for power in range(self.t):
                for bit in range(field.m):
                    rows[power * field.m + bit] |= ((value >> bit) & 1) << column
                value = field.multiply(value, x)
        self.secret_rows = tuple(rows)
        for column in range(self.r):
            pivot = next((i for i in range(column, self.r)
                          if (rows[i] >> column) & 1), None)
            if pivot is None:
                raise ValueError("MatGen: singular leading block")
            rows[column], rows[pivot] = rows[pivot], rows[column]
            for i in range(self.r):
                if i != column and (rows[i] >> column) & 1:
                    rows[i] ^= rows[column]
        self.rows = tuple(rows)

    @staticmethod
    def _vector(value, bits):
        if type(value) is not int or not 0 <= value < 1 << bits:
            raise ValueError("Noncanonical binary vector")

    def encode(self, error):
        self._vector(error, self.n)
        return sum(((row & error).bit_count() & 1) << i
                   for i, row in enumerate(self.rows))

    def public_bytes(self):
        """Specification 6.2: pad each matrix row separately."""
        width = (self.k + 7) // 8
        return b"".join((row >> self.r).to_bytes(width, "little") for row in self.rows)

    def expanded_syndrome(self, word):
        """2t power sums with multipliers 1/g(alpha)^2, for Gamma(g^2)."""
        self._vector(word, self.n)
        out = [0] * (2 * self.t)
        for i, (x, inverse) in enumerate(zip(self.support, self.inverse_g)):
            if not ((word >> i) & 1):
                continue
            value = self.field.multiply(inverse, inverse)
            for power in range(2 * self.t):
                out[power] ^= value
                value = self.field.multiply(value, x)
        return out

    def decode(self, syndrome):
        """Return the unique weight-t error, or None; no success-by-closeness."""
        self._vector(syndrome, self.r)
        # The systematic parity-check matrix makes v=(C,0,...,0) a lift of C.
        expanded = self.expanded_syndrome(syndrome)
        locator = _locator(self.field, expanded)
        if len(locator) - 1 > self.t:
            return None
        error = sum(1 << i for i, x in enumerate(self.support)
                    if self.field.evaluate(locator, x) == 0)
        if error.bit_count() != self.t or self.encode(error) != syndrome:
            return None
        return error
