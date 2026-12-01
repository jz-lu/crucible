"""Sparse ordered hits of a long polynomial-sieve congruence.

For q>L, enumerate a subset of a=R*b (mod q) in [L,2L)^2 that contains
every primitive pair. A short lattice direction permits discarding a dense
line of nonprimitive multiples. Floor sums then give ordered rank selection.
The host-integer routines are specifications, not unit-cost RAM primitives.
"""
from __future__ import annotations

from math import gcd
from . import common as ram


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid sparse lattice-sieve parameter")
    return value


def _stride(value):
    return 1 << (value - 1).bit_length()


def floor_sum(n, modulus, slope, offset, *, trace=None):
    """Sum floor((slope*i+offset)/modulus), with nonnegative arguments."""
    _integer(n, 0)
    _integer(modulus)
    _integer(slope, 0)
    _integer(offset, 0)
    total = 0
    rounds = 0
    while True:
        rounds += 1
        quotient, slope = divmod(slope, modulus)
        total += n * (n - 1) // 2 * quotient
        quotient, offset = divmod(offset, modulus)
        total += n * quotient
        height = slope * n + offset
        if height < modulus:
            if trace is not None:
                trace.append(rounds)
            return total
        n, offset = divmod(height, modulus)
        modulus, slope = slope, modulus


def short_direction(residue, modulus, *, trace=None):
    """A lattice basis vector (r,t) with r^2<=q and |t|<=sqrt(q).

    The accompanying previous vector shows that this is a basis direction,
    not merely a vector in the lattice. Euclidean remainders halve every two
    steps. No real square root or lattice-reduction oracle is executed.
    """
    _integer(modulus, 2)
    _integer(residue, 0)
    if residue >= modulus:
        raise ValueError("Residue must be reduced")
    previous_r, r, previous_t, t = modulus, residue, 0, 1
    rounds = 0
    while r * r > modulus:
        quotient, following_r = divmod(previous_r, r)
        previous_r, r = r, following_r
        previous_t, t = t, previous_t - quotient * t
        rounds += 1
    assert abs(previous_r * t - r * previous_t) == modulus
    assert r * r <= modulus and t * t <= modulus
    assert (r - residue * t) % modulus == 0
    if trace is not None:
        trace.append(rounds)
    return r, t


def _ceil_div(numerator, denominator):
    return (numerator + denominator - 1) // denominator


def rectangle_count(residue, modulus, length, lower_b, upper_b, *, trace=None):
    """All congruence hits, with b in the half-open supplied subinterval."""
    n = upper_b - lower_b
    offset = residue * lower_b + 2 * modulus - length
    assert 0 <= n <= length and offset >= length
    return (floor_sum(n, modulus, residue, offset, trace=trace)
            - floor_sum(n, modulus, residue, offset - length, trace=trace))


def selected_count(residue, modulus, length, direction, lower_b, upper_b, *, trace=None):
    """Delete multiples of direction, restoring it only if primitive."""
    count = rectangle_count(residue, modulus, length, lower_b, upper_b, trace=trace)
    r, t = direction
    if r <= 0 or t <= 0 or lower_b == upper_b:
        return count
    lower = max(_ceil_div(length, r), _ceil_div(lower_b, t))
    upper = min((2 * length - 1) // r, (upper_b - 1) // t)
    count -= max(0, upper - lower + 1)
    if (gcd(r, t) == 1 and length <= r < 2 * length
            and lower_b <= t < upper_b):
        count += 1
    assert 0 <= count <= upper_b - lower_b
    return count


class OrderedHits:
    """Ordered iterator with one retained next event, never a materialized box."""
    def __init__(self, residue, modulus, side_log2, *, trace=None):
        _integer(side_log2, 0)
        _integer(residue, 0)
        _integer(modulus, 2)
        self.length = 1 << side_log2
        if not self.length < modulus or residue >= modulus:
            raise ValueError("Expected reduced residue and modulus longer than the line")
        self.residue, self.modulus = residue, modulus
        self.direction = short_direction(residue, modulus, trace=trace)
        # This flag is computed once by a charged Euclidean gcd in the account.
        self.primitive_direction = gcd(*self.direction) == 1
        self.lower = self.length
        self.floor_rounds = []
        self.selections = 0

    def count(self, lower, upper):
        count = rectangle_count(self.residue, self.modulus, self.length,
                                lower, upper, trace=self.floor_rounds)
        r, t = self.direction
        if r > 0 and t > 0 and lower < upper:
            low = max(_ceil_div(self.length, r), _ceil_div(lower, t))
            high = min((2 * self.length - 1) // r, (upper - 1) // t)
            count -= max(0, high - low + 1)
            if (self.primitive_direction and self.length <= r < 2 * self.length
                    and lower <= t < upper):
                count += 1
        return count

    def __iter__(self):
        return self

    def __next__(self):
        self.selections += 1
        end = 2 * self.length
        if self.lower == end or self.count(self.lower, end) == 0:
            raise StopIteration
        low, high = self.lower, end - 1
        while low < high:
            middle = (low + high) // 2
            if self.count(self.lower, middle + 1):
                high = middle
            else:
                low = middle + 1
        b = low
        a = self.residue * b % self.modulus
        if a < self.length:
            a += self.modulus
        assert self.length <= a < 2 * self.length
        self.lower = b + 1
        return a, b


def hit_bound(length, modulus_lower):
    """Finite output envelope after deleting nonprimitive collinear multiples."""
    _integer(length)
    _integer(modulus_lower, length + 1)
    return min(length, 12 * length * length // modulus_lower + 5)


def iterator_account(modulus_bits, side_log2):
    """One record's finite setup and each bounded next-event selection.

    Input q<2^k, L=2^ell<q, 0<=R<q. Values in the specialized floor sums fit
    W=2k+4 signed working bits. Euclidean loops take <=2k+2 iterations.
    No heuristic assumption. The output bound is supplied from actual q or a
    proven lower bound for it.
    """
    k, ell = _integer(modulus_bits, 2), _integer(side_log2, 0)
    if k < ell + 1:
        raise ValueError("Modulus capacity cannot contain a value greater than L")
    w = 2 * k + 4
    iterations = 2 * k + 2
    # At most 3 divisions, 4 multiplications and linear control per floor-sum
    # iteration. DIVMOD dominates four MUL envelopes at equal bit capacity.
    floor_work = iterations * (8 * ram.divmod_bits(w) + 512 * (w + 1))
    floor_work += 64 * (w + 1)
    count_work = 2 * floor_work + 8 * ram.divmod_bits(w) + 512 * (w + ell + 1)
    select_work = (ell + 2) * count_work + 4 * ram.divmod_bits(w) + 512 * (w + ell + 1)
    direction_work = iterations * (4 * ram.divmod_bits(w) + 512 * (w + 1))
    # A separate Euclidean gcd decides whether the direction itself is primitive.
    gcd_work = iterations * (ram.divmod_bits(w) + 128 * (w + 1))
    setup_work = direction_work + gcd_work + 128 * (w + ell + 1)
    return {
        "model_id": ram.MODEL_ID, "kind": "ordered-long-congruence-hits",
        "modulus_bits": k, "side_log2": ell, "working_bits": w,
        "floor_sum_work_bound": floor_work, "count_work_bound": count_work,
        "selection_work_bound": select_work, "setup_work_bound": setup_work,
        "local_memory_bits": 64 * _stride(w) + 128 * (k + ell + 1),
        "heuristic_assumptions": [],
        "limits": ["Contains every primitive hit, but may omit nonprimitive hits.",
                   "Known congruence construction, heap merging and score updates are caller costs.",
                   "Includes one bounded exhaustion selection after the last output.",
                   "Arithmetic specification plus written bit-RAM translation; not a full bit interpreter."],
    }


def heap_operation_bound(index_bits, key_bits):
    """One monotone replacement/sift, or one conservative build insertion."""
    u, v = _integer(index_bits), _integer(key_bits)
    return (u + 1) * 128 * (v + u + 1) + 32 * u + 32
