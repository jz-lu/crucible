"""Finite, linear-space residue arithmetic modulo a radix power.

Karatsuba convolves bounded integer digits; short carry divisions normalize
them. This avoids division at the enormous total precision needed by NFS
square-root lifting. Python implements small witnesses, not a timing model.
"""
from __future__ import annotations

from collections import Counter
from . import common as ram

LEAF = 16


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid radix-arithmetic capacity")
    return value


def account(digits, radix_bits, *, address_bits=None):
    e, k = _integer(digits), _integer(radix_bits, 2)
    n = 1 << (e - 1).bit_length()
    depth = n.bit_length() - 1
    v, u = k + depth + 1, 2 * (k + depth + 1) + 2
    stride = 1 << (u - 1).bit_length()
    pool = 32 * n * stride
    minimum_address = 8 + (pool + 8192 * (depth + 1) * (u + 256)).bit_length()
    a = minimum_address if address_bits is None else _integer(address_bits)
    if a < minimum_address:
        raise ValueError("Address width does not cover the declared multiplication pool")
    scratch = 512 * (depth + 1) * (a + u + 1)
    memory = pool + scratch
    if memory.bit_length() + 5 > a:
        raise ValueError("Address width does not cover frame storage")
    leaf_width = min(n, LEAF)
    leaf_action = ram.mul_bits(v) + ram.add_bits(u) + 4 * u + 64 * (a + u + 1)
    convolution = leaf_width ** 2 * leaf_action + 128 * leaf_width * (a + u + 1)
    size = leaf_width
    while size < n:
        size *= 2
        convolution = 3 * convolution + 128 * size * (a + u + v + 1)
        convolution += 256 * (a + depth + 1)
    normalization = e * (ram.divmod_bits(u) + ram.add_bits(u) + 64 * (a + u + 1))
    validation = 64 * e * (k + a + 1) + 64 * (a + k + depth + 1)
    cold = 8 * memory + 128 * n * (a + u + 1)
    work = convolution + normalization + validation + cold
    linear = e * (64 * (k + 1) + 32 * (a + 1)) + 64 * (a + k + 1)
    return {'model_id': ram.MODEL_ID, 'kind': 'radix-power-residue-arithmetic',
        'digits': e, 'radix_bit_capacity': k, 'padded_digits': n,
        'input_coefficient_bits': v, 'convolution_coefficient_bits': u,
        'address_bits': a, 'coefficient_stride_bits': stride,
        'convolution_work_bound': convolution, 'carry_normalization_bound': normalization,
        'validation_bound': validation, 'cold_initialization_bound': cold,
        'multiply_work_bound': work, 'log2_multiply_work': ram.log2_int(work),
        'add_work_bound': linear, 'subtract_work_bound': linear, 'halve_work_bound': linear,
        'memory_bits': memory, 'log2_memory': ram.log2_int(memory),
        'heuristic_assumptions': [],
        'limits': ['Inputs/outputs are e least-significant-first digits in [0,q).',
            'The radix q has at most k bits and is at least two; halving requires odd q.',
            'Caller conversion to/from another representation is additional work.',
            'A fixed public layout and depth-first scratch reuse implement the space bound.']}


class _Arena:
    """Count actually retained coefficient slots in the small witness."""
    def __init__(self):
        self.sizes, self.live, self.peak = {}, 0, 0
        self.counts = Counter()
        self.maximum_input = self.maximum_coefficient = 0

    def allocate(self, values):
        values = list(values)
        self.sizes[id(values)] = len(values)
        self.live += len(values)
        self.peak = max(self.peak, self.live)
        return values

    def release(self, *arrays):
        for array in arrays:
            self.live -= self.sizes.pop(id(array))


def _convolve(left, right, arena):
    n = len(left)
    assert n == len(right) and n & (n - 1) == 0
    arena.maximum_input = max(arena.maximum_input, max(left), max(right))
    if n <= LEAF:
        result = arena.allocate([0] * (2 * n))
        for i, a in enumerate(left):
            for j, b in enumerate(right):
                result[i + j] += a * b
                arena.counts['coefficient_multiply'] += 1
                arena.counts['coefficient_add'] += 1
        arena.maximum_coefficient = max(arena.maximum_coefficient, max(result))
        return result
    half = n // 2
    a0, a1 = arena.allocate(left[:half]), arena.allocate(left[half:])
    b0, b1 = arena.allocate(right[:half]), arena.allocate(right[half:])
    sa = arena.allocate(a + b for a, b in zip(a0, a1))
    sb = arena.allocate(a + b for a, b in zip(b0, b1))
    arena.counts['coefficient_add'] += n
    low = _convolve(a0, b0, arena)
    high = _convolve(a1, b1, arena)
    middle = _convolve(sa, sb, arena)
    for i in range(n):
        middle[i] -= low[i]
        assert middle[i] >= high[i]
        middle[i] -= high[i]
        arena.counts['coefficient_subtract'] += 2
    result = arena.allocate([0] * (2 * n))
    for offset, part in ((0, low), (half, middle), (n, high)):
        for i, value in enumerate(part):
            result[offset + i] += value
            arena.counts['coefficient_add'] += 1
    arena.maximum_coefficient = max(arena.maximum_coefficient, max(result))
    arena.release(a0, a1, b0, b1, sa, sb, low, high, middle)
    return result


def _validate(radix, *arrays):
    _integer(radix, 2)
    if not arrays or not arrays[0] or any(len(x) != len(arrays[0]) for x in arrays):
        raise ValueError("Expected nonempty equal-length digit arrays")
    if any(type(x) is not int or not 0 <= x < radix for array in arrays for x in array):
        raise ValueError("A digit is outside the radix")


def multiply(left, right, radix, *, inspect=False):
    _validate(radix, left, right)
    e = len(left)
    budget = account(e, radix.bit_length())
    n = budget['padded_digits']
    arena = _Arena()
    a = arena.allocate(list(left) + [0] * (n - e))
    b = arena.allocate(list(right) + [0] * (n - e))
    convolution = _convolve(a, b, arena)
    output = arena.allocate([0] * e)
    carry = 0
    maximum_normalization = 0
    for i in range(e):
        value = convolution[i] + carry
        maximum_normalization = max(maximum_normalization, value)
        carry, output[i] = divmod(value, radix)
        arena.counts['short_carry_division'] += 1
    assert arena.maximum_input.bit_length() <= budget['input_coefficient_bits']
    assert arena.maximum_coefficient.bit_length() <= budget['convolution_coefficient_bits']
    assert maximum_normalization.bit_length() <= budget['convolution_coefficient_bits']
    assert arena.peak <= 32 * n
    census = {'peak_coefficient_slots': arena.peak, 'slot_capacity': 32 * n,
        'maximum_input_bits': arena.maximum_input.bit_length(),
        'maximum_convolution_bits': arena.maximum_coefficient.bit_length(),
        'maximum_normalization_bits': maximum_normalization.bit_length(),
        'operations': dict(arena.counts)}
    arena.release(a, b, convolution, output)
    assert not arena.live and not arena.sizes
    return (output, census) if inspect else output


def add(left, right, radix):
    _validate(radix, left, right)
    carry, result = 0, []
    for a, b in zip(left, right):
        value = a + b + carry
        carry = int(value >= radix)
        result.append(value - carry * radix)
    return result


def subtract(left, right, radix):
    _validate(radix, left, right)
    borrow, result = 0, []
    for a, b in zip(left, right):
        value = a - b - borrow
        borrow = int(value < 0)
        result.append(value + borrow * radix)
    return result


def halve(value, radix):
    """Division by two modulo odd q^e, using only short digit operations."""
    _validate(radix, value)
    if radix % 2 == 0:
        raise ValueError("Halving modulo a radix power requires odd radix")
    parity = 0
    for digit in value:
        parity ^= digit & 1  # q is odd, so q^i=1 modulo two.
    carry, result = parity, [0] * len(value)
    for i in range(len(value) - 1, -1, -1):
        current = carry * radix + value[i]
        result[i], carry = current // 2, current & 1
    assert carry == 0
    return result
