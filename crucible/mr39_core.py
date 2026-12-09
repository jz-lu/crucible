"""MR39 shared-support KEM, adapted from revision 4 reference.py and ladder.py.

Only the ten seeded wire profiles belong to this release. The field, decoder,
sampling order and record encodings follow the published reference.
"""
from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property
import hashlib
import secrets


class SamplingAbort(Exception):
    pass


class DecodeFailure(Exception):
    pass


def binary_rank(rows):
    pivots = {}
    for row in rows:
        while row:
            p = row.bit_length() - 1
            if p in pivots:
                row ^= pivots[p]
            else:
                pivots[p] = row
                break
    return len(pivots)


def poly_mod(a, b):
    if not b:
        raise ZeroDivisionError
    while a.bit_length() >= b.bit_length():
        a ^= b << (a.bit_length() - b.bit_length())
    return a


def poly_gcd(a, b):
    while b:
        a, b = b, poly_mod(a, b)
    return a


def poly_square_mod(a, p):
    z = 0
    for i in range(a.bit_length()):
        z |= ((a >> i) & 1) << (2 * i)
    return poly_mod(z, p)


def is_irreducible(p):
    """Rabin: x^(2^n)=x and gcd(x^(2^(n/q))-x,p)=1 for primes q|n."""
    n = p.bit_length() - 1
    if n < 1:
        return False
    factors = {d for d in range(2, n + 1) if n % d == 0
               and all(d % j for j in range(2, int(d ** 0.5) + 1))}
    x = poly_mod(2, p)
    a = x
    for i in range(1, n + 1):
        a = poly_square_mod(a, p)
        if i in {n // q for q in factors} and poly_gcd(a ^ x, p) != 1:
            return False
    return a == x


class GF:
    def __init__(self, degree, modulus):
        if modulus.bit_length() != degree + 1 or not is_irreducible(modulus):
            raise ValueError("field modulus is not irreducible of required degree")
        self.degree, self.modulus = degree, modulus
        self.mask = (1 << degree) - 1

    def mul(self, a, b):
        z = 0
        while b:
            if b & 1:
                z ^= a
            b >>= 1
            a <<= 1
            if a >> self.degree:
                a ^= self.modulus
        return z

    def frob(self, a, times=1):
        for _ in range(times % self.degree):
            a = self.mul(a, a)
        return a

    def inv(self, a):
        if not a:
            raise ZeroDivisionError
        # a^(2^degree - 2), using a fixed public exponent.
        result, base, power = 1, a, (1 << self.degree) - 2
        while power:
            if power & 1:
                result = self.mul(result, base)
            base = self.mul(base, base)
            power >>= 1
        return result

    def evaluate(self, coefficients, x):
        value = 0
        for c in coefficients:
            value ^= self.mul(c, x)
            x = self.mul(x, x)
        return value


def solve(field, equations, unknowns):
    """RREF over GF(2^L); return one solution, setting all free variables to zero."""
    a = [row[:] for row in equations]
    pivot_cols, at = [], 0
    for col in range(unknowns):
        pivot = next((i for i in range(at, len(a)) if a[i][col]), None)
        if pivot is None:
            continue
        a[at], a[pivot] = a[pivot], a[at]
        scale = field.inv(a[at][col])
        a[at] = [field.mul(v, scale) for v in a[at]]
        for i in range(len(a)):
            if i != at and a[i][col]:
                scale = a[i][col]
                a[i] = [v ^ field.mul(scale, w) for v, w in zip(a[i], a[at])]
        pivot_cols.append(col)
        at += 1
        if at == len(a):
            break
    if any(not any(row[:unknowns]) and row[-1] for row in a):
        raise DecodeFailure("inconsistent interpolation")
    result = [0] * unknowns
    for i, col in enumerate(pivot_cols):
        result[col] = a[i][-1]
    return result


def gab_encode(field, coefficients, length):
    return [field.evaluate(coefficients, 1 << i) for i in range(length)]


def gab_decode(field, received, dimension, radius):
    """Linearized Welch-Berlekamp with monic error annihilator of degree radius."""
    length = len(received)
    if length > field.degree or dimension + 2 * radius > length:
        raise ValueError("invalid code parameters")
    if any(y < 0 or y > field.mask for y in received):
        raise DecodeFailure("noncanonical field element")
    unknowns = dimension + 2 * radius
    equations = []
    for i, y in enumerate(received):
        g_powers, y_powers = [1 << i], [y]
        for _ in range(dimension + radius - 1):
            g_powers.append(field.mul(g_powers[-1], g_powers[-1]))
        for _ in range(radius):
            y_powers.append(field.mul(y_powers[-1], y_powers[-1]))
        equations.append(g_powers + y_powers[:radius] + [y_powers[radius]])
    answer = solve(field, equations, unknowns)
    q = answer[:dimension + radius]
    lam = answer[dimension + radius:] + [1]
    message = [0] * dimension
    for i in reversed(range(dimension)):
        c = field.frob(q[i + radius], field.degree - radius)
        message[i] = c
        for j, coefficient in enumerate(lam):
            q[i + j] ^= field.mul(coefficient, field.frob(c, j))
    if any(q):
        raise DecodeFailure("nonzero division remainder")
    codeword = gab_encode(field, message, length)
    if binary_rank([x ^ y for x, y in zip(codeword, received)]) > radius:
        raise DecodeFailure("outside unique decoding radius")
    return message


def product_vector(left_columns, right_rows, m, n):
    """Row-major bit packing of an m*r by r*n binary matrix product."""
    result = 0
    for i in range(m):
        row = 0
        for column, coefficient_row in zip(left_columns, right_rows):
            if (column >> i) & 1:
                row ^= coefficient_row
        result |= row << (n * i)
    return result


def dot(a, b):
    return (a & b).bit_count() & 1


def pack(values, width):
    value = 0
    for i, x in enumerate(values):
        if not 0 <= x < 1 << width:
            raise ValueError("noncanonical value")
        value |= x << (i * width)
    return value.to_bytes((len(values) * width + 7) // 8, "little")


def unpack(data, count, width):
    if len(data) != (count * width + 7) // 8:
        raise ValueError("wrong payload length")
    value = int.from_bytes(data, "little")
    if value >> (count * width):
        raise ValueError("nonzero unused high bits")
    return [(value >> (i * width)) & ((1 << width) - 1) for i in range(count)]


DIMENSIONS = (9, 11, 14, 18, 23, 30, 39, 50, 64, 81)
WIRE_DIMENSIONS = {2 if m == 81 else 1000 + m: m for m in DIMENSIONS}
L, KAPPA, RANK = 39, 7, 4
FIELD = GF(L, (1 << L) | (1 << 4) | 1)


@dataclass(frozen=True)
class Configuration:
    m: int

    def __post_init__(self):
        if type(self.m) is not int or self.m not in DIMENSIONS:
            raise ValueError('unsupported dimension')

    @property
    def k(self): return 3201 * self.m**2 // 6561

    @property
    def h(self): return self.m**2 - self.k

    @property
    def profile(self): return 2 if self.m == 81 else 1000 + self.m

    @cached_property
    def attempts(self):
        for cap in range(1, 257):
            if self.abort_bound(cap) < Fraction(1, 2**149):
                return cap
        raise ArithmeticError('no admissible finite sampler cap')

    def abort_bound(self, cap=None):
        if cap is None: cap = self.attempts
        return 80 * sum(Fraction(1, 2**(cap * (self.m-i))) for i in range(RANK))


def configuration(profile):
    if type(profile) is not int or profile not in WIRE_DIMENSIONS:
        raise ValueError('unsupported wire profile')
    return Configuration(WIRE_DIMENSIONS[profile])


def header(kind, cfg):
    return kind + cfg.profile.to_bytes(4, 'little')


def read_header(data, kind):
    if not isinstance(data, bytes) or len(data) < 8 or data[:4] != kind:
        raise ValueError('invalid binary record header')
    cfg = configuration(int.from_bytes(data[4:8], 'little'))
    return cfg, data[8:]


def basis(cfg, randbits):
    result = []
    cap = cfg.attempts
    for i in range(RANK):
        for _ in range(cap):
            v = randbits(cfg.m)
            if type(v) is not int or not 0 <= v < 1 << cfg.m:
                raise ValueError('invalid random bits')
            if binary_rank(result + [v]) == i + 1:
                result.append(v)
                break
        else:
            raise SamplingAbort('dependent candidates exhausted finite cap')
    return result


def expand(cfg, seed):
    if len(seed) != 32:
        raise ValueError('invalid matrix seed')
    domain = b'CRUCIBLE-MR39-A-v1\0' if cfg.m == 81 else b'CRUCIBLE-MR39-A-v2\0'
    stream = hashlib.shake_256(domain + cfg.profile.to_bytes(4, 'little') + seed)
    data = stream.digest((cfg.k * cfg.h + 7) // 8)
    mask = (1 << cfg.h) - 1
    rows = []
    for start in range(0, cfg.k * cfg.h, cfg.h):
        chunk = data[start // 8:(start + cfg.h + 7) // 8]
        rows.append((int.from_bytes(chunk, 'little') >> (start % 8)) & mask)
    return rows


def parse_public(pk):
    cfg, payload = read_header(pk, b'MRPK')
    if len(payload) != 32 + (L*cfg.h+7)//8:
        raise ValueError('wrong public key length')
    # Reject malformed wire values before expanding the matrix.
    T = unpack(payload[32:], L, cfg.h)
    return cfg, expand(cfg, payload[:32]), T


def keygen(m=81, randbits=secrets.randbits):
    cfg = Configuration(m)
    seed = randbits(256).to_bytes(32, 'little')
    A = expand(cfg, seed)
    B = basis(cfg, randbits)
    S, T = [], []
    for _ in range(L):
        E = product_vector(B, basis(cfg, randbits), m, m)
        s, t = E & ((1 << cfg.k)-1), E >> cfg.k
        for j, row in enumerate(A):
            if s >> j & 1: t ^= row
        S.append(s); T.append(t)
    return (header(b'MRPK', cfg) + seed + pack(T, cfg.h),
            header(b'MRSK', cfg) + pack(S, cfg.k))


def encapsulate(pk, randbits=secrets.randbits):
    cfg, A, T = parse_public(pk)
    D = basis(cfg, randbits)
    message = randbits(L*KAPPA)
    coefficients = [(message >> (L*i)) & FIELD.mask for i in range(KAPPA)]
    C = gab_encode(FIELD, coefficients, L)
    rows = []
    for i in range(L):
        F = product_vector(basis(cfg, randbits), D, cfg.m, cfg.m)
        f0, f1 = F & ((1 << cfg.k)-1), F >> cfg.k
        u = f0 ^ sum(dot(f1, row) << j for j, row in enumerate(A))
        v = C[i] ^ sum(dot(f1, row) << j for j, row in enumerate(T))
        rows.append(u | (v << cfg.k))
    return (header(b'MRCT', cfg) + pack(rows, cfg.k+L),
            message.to_bytes(35, 'little')[:32])


def decapsulate(sk, ct):
    cfg, sp = read_header(sk, b'MRSK')
    other, cp = read_header(ct, b'MRCT')
    if cfg != other: raise ValueError('mismatched configurations')
    S = unpack(sp, L, cfg.k)
    rows = unpack(cp, L, cfg.k+L)
    W = []
    for row in rows:
        u, v = row & ((1 << cfg.k)-1), row >> cfg.k
        W.append(v ^ sum(dot(u, s) << j for j, s in enumerate(S)))
    message = gab_decode(FIELD, W, KAPPA, RANK**2)
    return pack(message, L)[:32]
