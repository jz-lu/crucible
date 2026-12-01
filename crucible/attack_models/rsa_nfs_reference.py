"""Reproducible GNFS research references, deliberately outside the bound catalogue.

The EMVCo report's FLOP-equivalent extrapolation and hardware-gate proxy are
not a count of an executable bit-RAM attack. In particular, neither the
reference nor the sensitivity scenarios below establish a success quantile.
"""
from __future__ import annotations

from fractions import Fraction
import math


REPORT_URL = "https://www.emvco.com/resources/the-cost-of-factoring-a-2048-bit-integer/"
REPORT_SHA256 = "50e21b35edff543cd55fbdb13f69f89fb2c6486d28ff287258aeb530509a9046"
RECORD_URL = "https://caramba.loria.fr/rsa250.txt"
REFERENCE_ID = "jaques-emvco-2025-rsa250-gnfs-extrapolation-v1"
ANCHOR_BITS = 829
ANCHOR_CORE_YEARS = 2700
ANCHOR_HZ = 2_100_000_000
FLOPS_PER_CYCLE = 16
SECONDS_PER_YEAR = 31_557_600  # Explicit reconstruction convention: 365.25 days.
GATES_PER_FLOP_PROXY = 600
COEFFICIENT = 1.923  # The report's printed coefficient, not a fitted one.


def _leading_log2(modulus_bits, coefficient=COEFFICIENT):
    x = modulus_bits * math.log(2)
    return coefficient * x ** (1 / 3) * math.log(x) ** (2 / 3) / math.log(2)


def reference(modulus_bits):
    """An anchored extrapolation, restricted to our reviewed 829..3072 range.

    Above 2048 bits this is our extension of the report's method, not a table
    entry printed by its author. There is no asserted error bar.
    """
    if type(modulus_bits) is not int or not ANCHOR_BITS <= modulus_bits <= 3072:
        return None
    anchor_flops = ANCHOR_CORE_YEARS * SECONDS_PER_YEAR * ANCHOR_HZ * FLOPS_PER_CYCLE
    log2_flops = (math.log2(anchor_flops) + _leading_log2(modulus_bits)
                  - _leading_log2(ANCHOR_BITS))
    return {
        "reference_id": REFERENCE_ID,
        "status": "heuristic-extrapolation-not-a-work-bound",
        "log2_flop_equivalents": log2_flops,
        "log2_hardware_gate_proxy": log2_flops + math.log2(GATES_PER_FLOP_PROXY),
        "unit": "log2 FLOP-equivalents; separately, log2 hardware-gate proxy",
        "extends_beyond_report_table": modulus_bits > 2048,
        "bit_ram_work_bound": None,
        "success_probability_lower_bound": None,
        "peak_memory_bound": None,
        "uncertainty_interval": None,
        "eligible_for_attack_bound_curve": False,
    }


def sensitivity(modulus_bits):
    """Scenarios, not confidence intervals and not a choice of best attack.

    Keep the RSA-250 anchor fixed while varying scaling, then expose arithmetic
    unit-conversion sensitivity. No scenario is silently selected as a bound.
    """
    row = reference(modulus_bits)
    if row is None:
        return None
    coefficient_shifts = {
        str(c): (_leading_log2(modulus_bits, c) - _leading_log2(ANCHOR_BITS, c)
                 - _leading_log2(modulus_bits) + _leading_log2(ANCHOR_BITS))
        for c in (1.902, 1.903, COEFFICIENT, 3.114)
    }
    return {
        "meaning": "illustrative sensitivity only; no confidence coverage",
        "anchored_scaling_coefficient_shifts_bits": coefficient_shifts,
        "conversion_factor_shifts_bits": {
            "60_gates_per_flop_proxy": math.log2(60 / GATES_PER_FLOP_PROXY),
            "600_gates_per_flop_proxy": 0.0,
            "6000_gates_per_flop_proxy": math.log2(6000 / GATES_PER_FLOP_PROXY),
        },
    }


def conditional_pipeline_budget(phases, *, root_work, root_memory, attempts,
                                recovery_work, recovery_memory, retained_bits=0):
    """Arithmetic for the note's finite conditional composition theorem.

    Each phase supplies deterministic work/storage caps and an upper bound on
    its failure probability conditional on all earlier phases succeeding.
    The square-root trials additionally require the conditional balanced-root
    premise stated in the note. This function verifies arithmetic, not premises.

    A caller may not use literature FLOP proxies as these bit-RAM work caps.
    Sum of storage caps is safe even if all phase allocations remain live.
    """
    phases = tuple(phases)
    if not phases:
        raise ValueError("At least one explicitly accounted phase is required")
    for value in (root_work, root_memory, attempts, recovery_work, recovery_memory):
        if type(value) is not int or value < 1:
            raise ValueError("Positive integer budgets and attempt count required")
    if type(retained_bits) is not int or retained_bits < 0:
        raise ValueError("Invalid retained storage")
    prefix_success = Fraction(1)
    work = attempts * root_work + recovery_work
    memory = retained_bits + attempts * root_memory + recovery_memory
    for phase in phases:
        for key in ("work", "memory"):
            if type(phase[key]) is not int or phase[key] < 1:
                raise ValueError("Phase budgets must be positive integers")
        failure = Fraction(phase["failure_upper"])
        if not 0 <= failure <= 1:
            raise ValueError("Invalid conditional failure probability")
        prefix_success *= 1 - failure
        work += phase["work"]
        memory += phase["memory"]
    success = prefix_success * (1 - Fraction(1, 2 ** attempts))
    return {
        "work_bound": work,
        "memory_bits": memory,
        "success_lower_bound": str(success),
        "meets_half_success_conditionally": success >= Fraction(1, 2),
        "premises_verified": False,
    }


def split_square_congruence(modulus, x, y):
    """The exact final gcd step, not a factoring or square-root generator.

    For a two-prime modulus and a unit y, exactly two of the four roots x of
    y^2 produce a proper factor. The generator's distribution is a separate
    premise; a valid congruence alone does not imply a 1/2 split probability.
    """
    if (type(modulus) is not int or modulus <= 1
            or type(x) is not int or type(y) is not int
            or not 0 <= x < modulus or not 0 <= y < modulus):
        raise ValueError("Noncanonical congruence inputs")
    if x * x % modulus != y * y % modulus:
        raise ValueError("Not a congruence of squares")
    if math.gcd(y, modulus) != 1:
        raise ValueError("The balanced-root lemma requires a unit")
    factor = math.gcd((x - y) % modulus, modulus)
    return factor if 1 < factor < modulus else None
