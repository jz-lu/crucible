"""Explicit finite smoothness-tail hypothesis, separate from proved costs.

The Dickman enclosures and primitive-count lower bound are deterministic.
Transferring the resulting Bernoulli lower tail to actual GNFS values is
an explicitly stated heuristic assumption, not a numerical theorem about RSA.
"""
from __future__ import annotations

from fractions import Fraction
from functools import lru_cache

from . import common as ram
from .rsa_nfs_relations import account as collection_account
from .rsa_nfs_polynomial import capacities


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid finite smoothness-model parameter")
    return value


@lru_cache(maxsize=32)
def _dickman_grid(maximum, mesh, precision):
    """Outward-rounded positive integral recurrence on a rational grid."""
    unit = 1 << precision
    lower = [unit] * (mesh + 1)
    upper = [unit] * (mesh + 1)
    low_sum, high_sum = (mesh - 1) * unit, mesh * unit
    for i in range(mesh + 1, maximum * mesh + 1):
        lo = low_sum // (i - 1)
        hi = (high_sum + i - 1) // i
        lower.append(lo)
        upper.append(hi)
        low_sum += lo - lower[i - mesh + 1]
        high_sum += hi - upper[i - mesh]
    return tuple(lower), tuple(upper)


def dickman_bounds(numerator, denominator=1, *, mesh=1024, precision=192):
    """Enclose rho(numerator/denominator), not a smoothness probability claim."""
    _integer(numerator, 0)
    _integer(denominator)
    _integer(mesh, 2)
    _integer(precision, 8)
    maximum = max(1, (numerator + denominator - 1) // denominator)
    lower, upper = _dickman_grid(maximum, mesh, precision)
    floor_index = numerator * mesh // denominator
    ceil_index = (numerator * mesh + denominator - 1) // denominator
    unit = 1 << precision
    return Fraction(lower[ceil_index], unit), Fraction(upper[floor_index], unit)


def primitive_count_lower(side_log2, *, cutoff=31):
    """CRT count for small primes, then a deterministic tail union bound."""
    _integer(side_log2)
    allowed = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31)
    if cutoff not in allowed:
        raise ValueError("Use a listed fixed prime cutoff")
    length = 1 << side_log2
    period = residue_pairs = 1
    for p in allowed:
        if p > cutoff:
            break
        period *= p
        residue_pairs *= p * p - 1
    blocks = length // period
    tail = (length * length + cutoff - 1) // cutoff
    tail += 2 * length * (side_log2 + 1)
    return max(0, blocks * blocks * residue_pairs - tail)


def _log(value):
    value = Fraction(value)
    return None if value <= 0 else ram.log2_int(value.numerator) - ram.log2_int(value.denominator)


def yield_model(modulus_bits, degree, bound_log2, side_log2, *, discount_bits=0,
                extra_rows=0, kernel_surplus=1, mesh=1024, precision=192):
    """Conditional shortage bound under H_smooth(discount_bits).

    H_smooth: over the declared honest RSA-key distribution, the number of
    primitive jointly smooth pairs has lower tails no worse than Bin(J,p).
    J is the proved primitive count and p is the product of the enclosed
    Dickman lower bounds, discounted by 2**discount_bits. The actual polynomial
    values are not asserted to be independent random integers.
    """
    _integer(discount_bits, 0)
    _integer(extra_rows, 0)
    _integer(kernel_surplus)
    polynomial = capacities(modulus_bits, degree, bound_log2, side_log2)
    collector = collection_account(modulus_bits, degree, bound_log2, side_log2)
    r_bounds = dickman_bounds(polynomial["rational_bits"], bound_log2, mesh=mesh, precision=precision)
    a_bounds = dickman_bounds(polynomial["algebraic_bits"], bound_log2, mesh=mesh, precision=precision)
    trials = primitive_count_lower(side_log2)
    density = r_bounds[0] * a_bounds[0] / (1 << discount_bits)
    mean = trials * density
    quota = collector["relation_quota_capacity"] + extra_rows + kernel_surplus - 1
    # Var(Bin(J,p))<=mean; the event X<quota is at least mean-quota away
    # from the mean. Chebyshev suffices; no extreme-tail fit is used.
    shortage = min(Fraction(1), mean / (mean - quota) ** 2) if mean > quota else Fraction(1)
    return {
        "kind": "conditional-finite-gnfs-smoothness-tail-model",
        "parameters": {"modulus_bits": modulus_bits, "degree": degree,
                       "bound_log2": bound_log2, "side_log2": side_log2,
                       "discount_bits": discount_bits, "extra_rows": extra_rows,
                       **({'kernel_surplus': kernel_surplus} if kernel_surplus != 1 else {}),
                       "dickman_mesh": mesh, "dickman_precision": precision},
        "hypothesis_id": "gnfs-smooth-tail-v1",
        "primitive_trials_lower": trials, "quota_upper": quota,
        "rational_norm_bits": polynomial["rational_bits"],
        "algebraic_norm_bits": polynomial["algebraic_bits"],
        "rho_rational_interval": [str(x) for x in r_bounds],
        "rho_algebraic_interval": [str(x) for x in a_bounds],
        "joint_density_lower_in_model": str(density),
        "mean_lower_in_model": str(mean), "log2_mean_lower_in_model": _log(mean),
        "log2_quota_upper": ram.log2_int(quota),
        "log2_mean_over_quota": _log(mean / quota),
        "conditional_shortage_bound": str(shortage),
        "log2_conditional_shortage_bound": _log(shortage),
        "base_collection_log2_work": collector["log2_work"],
        "base_collection_log2_memory": collector["log2_memory"],
        "full_attack_bound": None,
        "limits": [
            "The finite lower-tail comparison is an assumption, motivated by the conventional GNFS smoothness heuristic.",
            "Discount bits are explicit sensitivity parameters, not a proved approximation error.",
            "Dickman enclosures certify numerical evaluation only; they do not prove actual polynomial-value smoothness.",
            "Extra rows change the required yield; their construction and retention costs are not included in the base collector.",
            "Character behavior, full solver, square-root recovery and useful factor probability remain separate.",
        ],
    }
