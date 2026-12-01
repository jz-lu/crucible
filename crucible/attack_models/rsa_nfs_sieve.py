"""Exact preliminary certificates for one simple NFS relation-search design.

This is RSA-specific analysis, kept in the main RSA research note. It proves
norm bounds and a sufficient integer-log threshold, not a relation yield or
a complete cost account. Python big integers are reference computations.
"""
from __future__ import annotations


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid exact sieve parameter")
    return value


def floor_root(value, degree):
    _integer(value)
    _integer(degree, 2)
    low, high = 0, 1 << ((value.bit_length() + degree - 1) // degree)
    while high - low > 1:
        middle = (low + high) // 2
        if middle ** degree <= value:
            low = middle
        else:
            high = middle
    return low


def base_m_polynomial(modulus, degree):
    _integer(modulus)
    _integer(degree, 2)
    if modulus <= 1 << (degree * degree):
        raise ValueError("This monic base-m lemma requires N > 2^(d^2)")
    m = floor_root(modulus, degree)
    coefficients = []
    remaining = modulus
    while remaining:
        remaining, digit = divmod(remaining, m)
        coefficients.append(digit)
    assert len(coefficients) == degree + 1 and coefficients[-1] == 1
    return m, coefficients


def positive_box_norms(m, coefficients, side):
    """For side <= a,b < 2*side: |a-bm| and Norm(a-b*alpha).

    With nonnegative coefficients the latter is sum c_i*a^i*b^(d-i).
    Irreducibility is needed to interpret a number field, not for these
    polynomial inequalities. This routine does not establish irreducibility.
    """
    _integer(m, 3)
    _integer(side)
    if (len(coefficients) < 3 or coefficients[-1] != 1
            or any(type(c) is not int or c < 0 for c in coefficients)):
        raise ValueError("Expected a nonnegative monic polynomial of degree >=2")
    degree = len(coefficients) - 1
    total = sum(coefficients)
    return {
        "rational": {"minimum": (m - 2) * side + 1,
                     "maximum": (2 * m - 1) * side - m,
                     "sign": -1},
        "algebraic": {"minimum": side ** degree * total,
                      "maximum": (2 * side - 1) ** degree * total,
                      "sign": 1},
    }


def integer_log_weight(prime, scale):
    """floor(scale*log2(prime)), with an exact integer computation.

    Primality is a caller obligation. This is a correctness specification,
    not an assertion that exponentiation is a unit-cost RAM instruction.
    """
    _integer(prime, 2)
    _integer(scale)
    return (prime ** scale).bit_length() - 1


def threshold_certificate(minimum, maximum, smoothness_bound, scale):
    """Sufficient, wholly integer certificate for exact smoothness scoring.

    Scores must include ALL prime multiplicities <=B, each weighted by
    floor(G log2 p). With T=bit_length(M), certify
      2^(threshold+T) <= A^G,  M^G <= B^G * 2^threshold.
    Then score>=threshold iff the represented integer in [A,M] is B-smooth.
    Failed certification asserts nothing about smoothness or algorithm success.
    """
    _integer(minimum)
    _integer(maximum)
    _integer(smoothness_bound, 2)
    _integer(scale)
    if minimum > maximum:
        raise ValueError("Empty norm interval")
    width = maximum.bit_length()
    low_power = minimum ** scale
    threshold = low_power.bit_length() - 1 - width
    certified = (threshold >= 0 and
                 maximum ** scale <= (smoothness_bound ** scale) << threshold)
    if certified:
        assert (1 << (threshold + width)) <= low_power
    return {
        "minimum": minimum, "maximum": maximum, "smoothness_bound": smoothness_bound,
        "scale": scale, "norm_bits": width, "threshold": threshold,
        "score_bits": (scale * width).bit_length(),
        "certified": certified,
        "hypothesis": "Exact prime multiplicities for every prime <=B are accumulated",
        "heuristic_assumptions": [],
        "relation_yield_claim": None, "complete_sieve_budget": False,
    }
