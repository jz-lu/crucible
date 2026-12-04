"""Offline general-parameter Classic McEliece reference, sections 5--6.

Explicit deterministic inputs, no live worker/admission or performance claim.
Uses the non-f, non-pc, narrowly decoded construction. Private keys are algebraic
objects here: canonical Benes-network private-key serialization is not supplied.
"""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import shake_256

from scripts.mceliece_goppa_reference import Field, GoppaCode


class GenerationExhausted(RuntimeError):
    """A bounded generation abort, distinct from honest decryption failure."""


@dataclass(frozen=True)
class Parameters:
    m: int
    n: int
    t: int
    field_modulus: int
    extension: tuple

    def __post_init__(self):
        if (any(type(v) is not int for v in (self.m, self.n, self.t)) or
                not 2 <= self.m <= 13 or not 2 <= self.t <= 128 or
                not self.m * self.t < self.n <= 1 << self.m or
                self.n % 8):
            raise ValueError('This offline reference requires byte-aligned valid dimensions')
        if not isinstance(self.extension, tuple) or len(self.extension) != self.t + 1:
            raise ValueError('Expected a fixed degree-t extension polynomial')
        field = Field(self.m, self.field_modulus)
        if not field.irreducible(self.extension):
            raise ValueError('Extension polynomial must be monic and irreducible')

    @property
    def r(self):
        return self.m * self.t


@dataclass(frozen=True)
class PrivateKey:
    params: Parameters
    seed: bytes
    fallback: bytes
    ordering: tuple
    code: GoppaCode
    attempts: int


@lru_cache(maxsize=128)
def proposed_extension(m, t, field_modulus):
    """Public representation choice for this proposal, never a private key.

    Preserve the published m=12,t=64 endpoint. Else choose the first irreducible
    polynomial from a domain-separated deterministic stream, with exact tests.
    The selected polynomial and counter must be pinned before any admission.
    """
    field = Field(m, field_modulus)
    if type(t) is not int or not 2 <= t <= 128:
        raise ValueError('Extension degree outside the bounded reference domain')
    if (m, t, field_modulus) == (12, 64, 0x1009):
        polynomial = tuple([2, 1, 0, 1] + [0] * 60 + [1])
        if not field.irreducible(polynomial):
            raise ArithmeticError('Published extension did not pass its exact check')
        return polynomial, None
    domain = f'Crucible McEliece extension proposal v1|{m}|{t}|{field_modulus}|'.encode()
    for counter in range(4096):
        data = shake_256(domain + str(counter).encode()).digest(2*t)
        polynomial = tuple([int.from_bytes(data[2*i:2*i+2], 'little') & (field.q-1)
                            for i in range(t)] + [1])
        if field.irreducible(polynomial):
            return polynomial, counter
    raise GenerationExhausted('Public extension-polynomial search bound reached')


def _limits(max_attempts):
    if type(max_attempts) is not int or not 1 <= max_attempts <= 4096:
        raise ValueError('Attempt bound must be an integer from 1 through 4096')


def _extension_multiply(field, a, b, modulus):
    degree = len(modulus) - 1
    product = [0] * (2 * degree - 1)
    for i, left in enumerate(a):
        for j, right in enumerate(b):
            product[i+j] ^= field.multiply(left, right)
    reduced = field.remainder(product, modulus)
    return reduced + [0] * (degree - len(reduced))


def minimal_polynomial(field, extension, beta):
    """Return the degree-t minimal polynomial or None for a proper subfield.

    Solve beta^t + sum g_i beta^i = 0 over the base field. Full rank of the
    first t powers is equivalent to beta having degree t in the extension.
    """
    t = len(extension) - 1
    if len(beta) != t or any(type(v) is not int or not 0 <= v < field.q for v in beta):
        raise ValueError('Noncanonical extension element')
    powers = [[1] + [0] * (t - 1)]
    for _ in range(t):
        powers.append(_extension_multiply(field, powers[-1], beta, extension))
    rows = [[powers[column][row] for column in range(t + 1)] for row in range(t)]
    for column in range(t):
        pivot = next((row for row in range(column, t) if rows[row][column]), None)
        if pivot is None:
            return None
        rows[column], rows[pivot] = rows[pivot], rows[column]
        scale = field.inverse(rows[column][column])
        rows[column] = [field.multiply(scale, value) for value in rows[column]]
        for row in range(t):
            if row == column:
                continue
            scale = rows[row][column]
            for j in range(column, t + 1):
                rows[row][j] ^= field.multiply(scale, rows[column][j])
    return [row[t] for row in rows] + [1]


def field_ordering(m, data):
    q = 1 << m
    if type(data) is not bytes or len(data) != 4 * q:
        raise ValueError('Expected exactly q little-endian 32-bit ordering tickets')
    tickets = [int.from_bytes(data[4*i:4*i+4], 'little') for i in range(q)]
    if len(set(tickets)) != q:
        return None
    permutation = sorted(range(q), key=tickets.__getitem__)
    return tuple(int(f'{i:0{m}b}'[::-1], 2) for i in permutation)


def seeded_keygen(params, seed, *, max_attempts=256):
    _limits(max_attempts)
    if type(seed) is not bytes or len(seed) != 32:
        raise ValueError('Expected a 32-byte generation seed')
    field = Field(params.m, params.field_modulus)
    nbytes = params.n // 8
    length = nbytes + 4 * field.q + 2 * params.t + 32
    for attempt in range(1, max_attempts + 1):
        current = seed
        expanded = shake_256(b'\x40' + current).digest(length)
        seed = expanded[-32:]
        fallback = expanded[:nbytes]
        ordering = field_ordering(params.m, expanded[nbytes:nbytes + 4*field.q])
        if ordering is None:
            continue
        offset = nbytes + 4 * field.q
        beta = [int.from_bytes(expanded[offset+2*i:offset+2*i+2], 'little') & (field.q-1)
                for i in range(params.t)]
        polynomial = minimal_polynomial(field, params.extension, beta)
        if polynomial is None:
            continue
        try:
            code = GoppaCode(field, polynomial, ordering[:params.n])
        except ValueError as error:
            if str(error) != 'MatGen: singular leading block':
                raise
            continue
        return PrivateKey(params, current, fallback, ordering, code, attempt)
    raise GenerationExhausted('SeededKeyGen attempt bound reached')


def fixed_weight(params, random_bytes, *, max_attempts=256):
    _limits(max_attempts)
    q, tau, threshold = 1 << params.m, params.t, 1 << params.m
    while params.n < threshold:
        tau *= 2
        threshold //= 2
    for _ in range(max_attempts):
        data = random_bytes(2*tau)
        if type(data) is not bytes or len(data) != 2*tau:
            raise ValueError('Randomness callback returned the wrong byte string')
        positions = [int.from_bytes(data[2*i:2*i+2], 'little') & (q-1) for i in range(tau)]
        selected = [p for p in positions if p < params.n][:params.t]
        if len(selected) == params.t and len(set(selected)) == params.t:
            return sum(1 << p for p in selected)
    raise GenerationExhausted('FixedWeight attempt bound reached')


def encapsulate(params, public, random_bytes, *, max_attempts=256):
    """Uses only serialized public T and caller-provided random bytes."""
    k, r = params.n - params.r, params.r
    width = (k + 7) // 8
    if type(public) is not bytes or len(public) != r * width:
        raise ValueError('Wrong public-key size')
    rows = [int.from_bytes(public[i*width:(i+1)*width], 'little') for i in range(r)]
    if any(row >> k for row in rows):
        raise ValueError('Nonzero public-key padding')
    error = fixed_weight(params, random_bytes, max_attempts=max_attempts)
    high = error >> r
    syndrome = (error & ((1 << r) - 1)) ^ sum(((row & high).bit_count() & 1) << i
                                             for i, row in enumerate(rows))
    ciphertext = syndrome.to_bytes((r + 7) // 8, 'little')
    shared = shake_256(b'\x01' + error.to_bytes(params.n // 8, 'little') + ciphertext).digest(32)
    return ciphertext, shared


def decapsulate(private, ciphertext):
    """Malformed encoding rejects; canonical undecodable input uses H(0,s,C)."""
    r = private.params.r
    if type(ciphertext) is not bytes or len(ciphertext) != (r + 7) // 8:
        raise ValueError('Wrong ciphertext size')
    syndrome = int.from_bytes(ciphertext, 'little')
    if syndrome >> r:
        raise ValueError('Nonzero ciphertext padding')
    error = private.code.decode(syndrome)
    encoded = private.fallback if error is None else error.to_bytes(private.params.n // 8, 'little')
    return shake_256(bytes([int(error is not None)]) + encoded + ciphertext).digest(32)
