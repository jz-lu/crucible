"""A deterministic small-coefficient RSA polynomial with explicit bad primes.

The reversed polynomial is Eisenstein at 3. A parity adjustment makes its
penultimate coefficient odd; when h>ell this gives exact 2-adic valuations
on the other projective chart in the selected box. No irreducibility or
exceptional-prime heuristic is used. Relation yield is still not asserted.
"""
from __future__ import annotations

from math import gcd
from . import common as ram
from .rsa_nfs_sieve import floor_root, integer_log_weight, threshold_certificate


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid NFS polynomial parameter")
    return value


def leading_exponent(modulus_bits, degree):
    n, d = _integer(modulus_bits), _integer(degree, 2)
    exponent = (n - 1) // (d + 1) - 2
    if exponent < 2:
        raise ValueError("This polynomial construction requires a larger modulus")
    return exponent


def construct(modulus, degree):
    _integer(modulus)
    _integer(degree, 2)
    if modulus % 2 == 0 or modulus % 3 == 0:
        raise ValueError("Known factors 2 or 3 must be handled before this construction")
    h = leading_exponent(modulus.bit_length(), degree)
    leading = 3 << h
    root = floor_root(modulus // leading, degree)
    m = 2 * ((root - 1) // 2)  # largest even integer STRICTLY below the root
    if m < 6 * degree:
        raise ValueError("The coefficient envelope requires m>=6d")
    remaining = modulus - leading * m ** degree
    quotient, constant = divmod(remaining, 3 * m)
    coefficients = [constant]
    for _ in range(1, degree - 1):
        quotient, digit = divmod(quotient, m)
        coefficients.append(3 * digit)
    coefficients.extend([3 * quotient, leading])
    adjusted = coefficients[-2] % 2 == 0
    if adjusted:
        coefficients[-2] -= 3
        coefficients[-3] += 3 * m
    assert len(coefficients) == degree + 1 and min(coefficients) >= 0
    assert sum(c * m ** i for i, c in enumerate(coefficients)) == modulus
    assert coefficients[-2] % 2 == 1
    assert coefficients[0] % 2 == 1 and coefficients[0] % 3 != 0
    assert all(c % 3 == 0 for c in coefficients[1:])
    assert leading % 9 != 0
    derivative = degree * leading
    for i in range(degree - 1, 0, -1):
        derivative = derivative * m + i * coefficients[i]
    assert 0 < derivative < modulus
    common = gcd(derivative, modulus)
    return {"m": m, "coefficients": coefficients, "coefficient_sum": sum(coefficients),
            "leading_coefficient": leading, "leading_exponent": h,
            "parity_adjusted": adjusted,
            "derivative_at_m": derivative, "proper_factor": common if common > 1 else None,
            "irreducibility_certificate": "reversed polynomial is Eisenstein at 3"}


def norm_intervals(polynomial, side):
    """Rational norm and positive homogeneous numerator F=A*Norm(a-b*alpha)."""
    _integer(side)
    m, coefficients = polynomial["m"], polynomial["coefficients"]
    degree, total = len(coefficients) - 1, sum(coefficients)
    return {
        "rational": {"minimum": (m - 2) * side + 1,
                     "maximum": (2 * m - 1) * side - m, "sign": -1},
        "algebraic": {"minimum": total * side ** degree,
                      "maximum": total * (2 * side - 1) ** degree, "sign": 1},
    }


def exceptional_bonus(line, scale):
    """Missing p|b contributions: v_2(b)*w_2 + [3|b]*w_3.

    Exact on primitive pairs under h>ell, and an undercount on other pairs.
    The executing program uses a charged trailing-zero scan and division by 3.
    """
    _integer(line)
    _integer(scale)
    two_valuation = (line & -line).bit_length() - 1
    return two_valuation * scale + (line % 3 == 0) * integer_log_weight(3, scale)


def bonus_preparation_bound(side_log2, score_bits, record_counter_bits):
    ell = _integer(side_log2, 0)
    score = _integer(score_bits)
    counter = _integer(record_counter_bits)
    w = ell + 1
    return (ram.divmod_bits(w) + ram.mul_bits(score) + 2 * ram.add_bits(score)
            + 128 * (w + score + counter + 1))


def capacities(modulus_bits, degree, bound_log2, side_log2, *, scale=32):
    n, d = _integer(modulus_bits), _integer(degree, 2)
    beta, ell, g = _integer(bound_log2, 2), _integer(side_log2), _integer(scale)
    h = leading_exponent(n, d)
    if h <= ell:
        raise ValueError("The explicit 2-adic chart requires h>ell")
    leading = 3 << h
    m_low = 2 * ((floor_root((1 << (n - 1)) // leading, d) - 1) // 2)
    m_high = 2 * ((floor_root(((1 << n) - 1) // leading, d) - 1) // 2)
    if m_low < 6 * d:
        raise ValueError("Uniform coefficient envelope requires every m>=6d")
    # R/m^(d-1) decreases with m. Strict upper inequality becomes ceil()-1.
    numerator = leading * ((m_low + 3) ** d - m_low ** d)
    denominator = m_low ** (d - 1)
    penultimate_cap = ((numerator - 1) // denominator) // 3 * 3
    coefficient_cap = max(leading, penultimate_cap, 6 * m_high - 1)
    total_cap = leading + penultimate_cap + 3 * d * m_high - 1
    length = 1 << ell
    rational_minimum = (m_low - 2) * length + 1
    rational_maximum = (2 * m_high - 1) * length - m_high
    rational_bits = rational_maximum.bit_length()
    algebraic_bits = (total_cap * (2 * length - 1) ** d).bit_length()
    rational_certificate = threshold_certificate(
        rational_minimum, rational_maximum, 1 << beta, g)
    if (not rational_certificate["certified"]
            or g * (beta - d) < algebraic_bits + 1
            or g * (h + 1 + d * ell) <= algebraic_bits):
        raise ValueError("Uniform integer-score certificates are not established")
    # Binary search for floor((N/A)^(1/d)), then charged divisions, powers,
    # digit extraction, parity adjustment, input and small-factor checks.
    width, root_bits = n + d + h + 8, m_high.bit_length()
    base_work = (root_bits + 1) * (
        d * (ram.mul_bits(width) + ram.loop_control(width))
        + 4 * ram.add_bits(width) + 2 * ram.mux_bits(width)
        + ram.loop_control(width))
    base_work += (4 * d + 16) * ram.mul_bits(width)
    base_work += (2 * n + 2 * d + 16) * ram.divmod_bits(width)
    base_work += 256 * (d + 1) * (width + 1) + 64 * (n + width + 1)
    return {
        "strategy": "smooth-leading-reversed-eisenstein-3",
        "leading_exponent": h, "leading_coefficient": leading,
        "m_minimum": m_low, "m_maximum": m_high,
        "coefficient_capacity": coefficient_cap,
        "coefficient_bits": coefficient_cap.bit_length(),
        "coefficient_sum_capacity": total_cap,
        "rational_bits": rational_bits, "algebraic_bits": algebraic_bits,
        "rational_certificate": rational_certificate,
        "base_polynomial_bound": base_work, "algebraic_line_bonus": True,
        "heuristic_assumptions": [], "relation_yield_claim": None,
    }
