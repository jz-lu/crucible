"""Exact, deliberately small oracle for HQC v5.1 section 6.1.4.

Model 2 is a surrogate for actual cyclic products, not a theorem about them.
This module verifies the coefficient, XOR and truncation arithmetic with
integers/rationals. It has no decoder, DFR certificate or full-size estimator.
"""
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from math import comb

MAX_N = 64
MAX_PRODUCT_SUM = 128


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Outside the bounded exact-oracle domain')


def _distribution(values):
    values = tuple(Fraction(v) for v in values)
    if not values or any(v < 0 for v in values) or sum(values) != 1:
        raise ValueError('Expected a complete nonnegative probability distribution')
    return values


@lru_cache(maxsize=64, typed=True)
def product_weights(n, w, wr):
    """Equation (8), exactly: IID hypergeometrics conditioned on sum w*wr.

    The common hypergeometric denominator cancels under conditioning. A
    bivariate coefficient DP records integer sum and number of odd entries.
    This is independent of the upstream MPFR even/odd convolution algorithm.
    """
    _integer(n, 1, MAX_N)
    _integer(w, 0, n)
    _integer(wr, 0, n)
    target = w * wr
    _integer(target, 0, MAX_PRODUCT_SUM)
    low, high = max(0, wr - (n - w)), min(w, wr)
    coefficients = [(j, comb(w, j) * comb(n - w, wr - j))
                    for j in range(low, high + 1)]
    state = {(0, 0): 1}
    for coordinate in range(n):
        remaining = n - coordinate - 1
        following = defaultdict(int)
        for (total, odd), count in state.items():
            for j, factor in coefficients:
                new_total = total + j
                if new_total + remaining * low <= target <= new_total + remaining * high:
                    following[new_total, odd + (j & 1)] += count * factor
        state = following
    counts = [state.get((target, odd), 0) for odd in range(n + 1)]
    denominator = sum(counts)
    if not denominator:
        raise ArithmeticError('The conditioning event unexpectedly has zero mass')
    return tuple(Fraction(count, denominator) for count in counts)


@lru_cache(maxsize=512, typed=True)
def xor_kernel(n, a, b):
    """XOR weights of two independent uniform fixed-weight supports."""
    _integer(n, 1, MAX_N)
    _integer(a, 0, n)
    _integer(b, 0, n)
    result = [Fraction(0)] * (n + 1)
    denominator = comb(n, b)
    for overlap in range(max(0, a + b - n), min(a, b) + 1):
        result[a + b - 2 * overlap] += Fraction(
            comb(a, overlap) * comb(n - a, b - overlap), denominator)
    return tuple(result)


def xor_weights(left, right):
    """Requires independent RADIALLY SYMMETRIC vector laws, not just weights.

    Equal length and normalized histograms cannot establish those premises.
    In particular, passing actual cyclic-product histograms here is unjustified.
    """
    left, right = _distribution(left), _distribution(right)
    if len(left) != len(right):
        raise ValueError('Different vector lengths')
    n = len(left) - 1
    _integer(n, 1, MAX_N)
    result = [Fraction(0)] * (n + 1)
    for a, pa in enumerate(left):
        if not pa:
            continue
        for b, pb in enumerate(right):
            if pb:
                for weight, p in enumerate(xor_kernel(n, a, b)):
                    result[weight] += pa * pb * p
    return tuple(result)


def truncated_weights(weights, retained):
    """Hypergeometric truncation of a radially symmetric vector."""
    weights = _distribution(weights)
    n = len(weights) - 1
    _integer(n, 1, MAX_N)
    _integer(retained, 0, n)
    result = [Fraction(0)] * (retained + 1)
    for weight, p in enumerate(weights):
        if not p:
            continue
        denominator = comb(n, weight)
        for kept in range(max(0, weight - (n - retained)), min(retained, weight) + 1):
            result[kept] += p * Fraction(comb(retained, kept) * comb(n - retained, weight - kept),
                                       denominator)
    return tuple(result)


def error_weights(n, w, wr, we, *, retained=None):
    """Model-2 weight law for two independent products plus fixed-weight noise."""
    _integer(n, 1, MAX_N)
    _integer(we, 0, n)
    product = product_weights(n, w, wr)
    extra = tuple(Fraction(int(i == we)) for i in range(n + 1))
    result = xor_weights(xor_weights(product, product), extra)
    return result if retained is None else truncated_weights(result, retained)
