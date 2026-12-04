"""Complete finite experiments independent of the coefficient-DP oracle."""
from collections import Counter
from fractions import Fraction
from itertools import combinations, product
from math import comb

import pytest

from scripts.hqc_model2_reference import (
    error_weights, product_weights, truncated_weights, xor_kernel, xor_weights,
)
from scripts.hqc_module_structure_checks import fwht


def supports(n, w):
    return [sum(1 << j for j in indices) for indices in combinations(range(n), w)]


@pytest.mark.parametrize('n,w,wr', [(4, 2, 2), (5, 2, 3), (5, 4, 4), (6, 3, 2)])
def test_conditioned_law_matches_complete_integer_vector_enumeration(n, w, wr):
    h = {j:comb(w, j) * comb(n - w, wr - j)
         for j in range(max(0, wr - (n - w)), min(w, wr) + 1)}
    counts = Counter()
    for vector in product(h, repeat=n):
        if sum(vector) != w * wr:
            continue
        mass = 1
        for j in vector:
            mass *= h[j]
        counts[sum(j & 1 for j in vector)] += mass
    denominator = sum(counts.values())
    assert product_weights(n, w, wr) == tuple(Fraction(counts[k], denominator) for k in range(n+1))


def test_conditioning_restores_fixed_weight_for_one_term_product():
    # When one factor is a monomial, a true cyclic product is a uniformly
    # rotated fixed-weight support. Model 2 has exactly that law.
    for n, w in ((7, 0), (11, 3), (13, 8), (64, 1)):
        expected = tuple(Fraction(int(i == w)) for i in range(n + 1))
        assert product_weights(n, 1, w) == expected
        assert product_weights(n, w, 1) == expected


def test_xor_kernel_against_all_pairs_of_binary_vectors():
    n = 7
    for a in range(n + 1):
        for b in range(n + 1):
            left, right = supports(n, a), supports(n, b)
            counts = Counter((x ^ y).bit_count() for x in left for y in right)
            expected = tuple(Fraction(counts[k], len(left)*len(right)) for k in range(n + 1))
            assert xor_kernel(n, a, b) == expected


def test_truncation_against_all_binary_vectors_at_every_weight():
    n = 7
    for weight in range(n + 1):
        vectors = supports(n, weight)
        distribution = tuple(Fraction(int(i == weight)) for i in range(n + 1))
        for retained in range(n + 1):
            counts = Counter((v & ((1 << retained) - 1)).bit_count() for v in vectors)
            assert truncated_weights(distribution, retained) == tuple(
                Fraction(counts[k], len(vectors)) for k in range(retained + 1))


def actual_cyclic_error_distribution(n, w, wr, we):
    """Complete actual support experiment, not the radially symmetric model."""
    xs, rs, es = supports(n, w), supports(n, wr), supports(n, we)
    mask = (1 << n) - 1
    counts = [0] * (1 << n)
    for x in xs:
        for r in rs:
            v = 0
            for j in range(n):
                if x >> j & 1:
                    v ^= ((r << j) | (r >> (n - j))) & mask
            counts[v] += 1
    ef = fwht([int(i.bit_count() == we) for i in range(1 << n)])
    pf = fwht(counts)
    combined = fwht([p*p*e for p, e in zip(pf, ef)])
    denominator = (len(xs) * len(rs)) ** 2 * len(es)
    assert all(c % (1 << n) == 0 for c in combined)
    combined = [c // (1 << n) for c in combined]
    assert sum(combined) == denominator
    return tuple(Fraction(c, denominator) for c in combined)


def histogram(patterns):
    n = len(patterns).bit_length() - 1
    result = [Fraction(0)] * (n + 1)
    for pattern, p in enumerate(patterns):
        result[pattern.bit_count()] += p
    return tuple(result)


def test_entire_model_is_exact_for_one_term_products():
    actual = actual_cyclic_error_distribution(7, 1, 2, 3)
    assert error_weights(7, 1, 2, 3) == histogram(actual)


def test_model_is_not_a_silent_claim_of_exact_cyclic_noise():
    actual = actual_cyclic_error_distribution(11, 2, 3, 3)
    modeled = error_weights(11, 2, 3, 3)
    assert sum(modeled) == 1
    assert modeled != histogram(actual)
    assert any(len({p for pattern, p in enumerate(actual) if pattern.bit_count() == weight}) > 1
               for weight in range(12))
    assert all(not p or weight % 2 == 1 for weight, p in enumerate(modeled))
    assert all(not p or pattern.bit_count() % 2 == 1 for pattern, p in enumerate(actual))
    # Neither the finite difference nor non-radiality establishes a deployed
    # decoder failure rate, or refutes a particular conservative event bound.


def test_product_law_normalization_parity_and_factor_symmetry():
    for n, w, wr in ((11, 2, 3), (17, 4, 5), (21, 7, 6)):
        result = product_weights(n, w, wr)
        assert result == product_weights(n, wr, w)
        assert sum(result) == 1
        assert all(p >= 0 and (not p or (k - w*wr) % 2 == 0) for k, p in enumerate(result))


def test_oracle_bounds_and_invalid_histograms_fail_explicitly():
    product_weights(1, 0, 0)
    xor_kernel(1, 0, 0)
    for args in ((17669, 67, 76), (True, 0, 0), (10, 11, 1), (64, 12, 12)):
        with pytest.raises(ValueError):
            product_weights(*args)
    with pytest.raises(ValueError):
        xor_kernel(True, 0, 0)
    with pytest.raises(ValueError):
        xor_weights((0, Fraction(1, 2)), (0, 1))
    with pytest.raises(ValueError):
        xor_weights((-1, 2), (0, 1))
    with pytest.raises(ValueError):
        truncated_weights((0, 1), 2)
