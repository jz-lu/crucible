"""Candidate finite quantum recovery accounts; no hardware-time conversion.

Kitaev phase measurements + clean reversible modular multiplication. Integer
budgets include classical circuit construction/control and final key derivation.
This module generates review artifacts; it does not silently adopt live curves.
"""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import math

from . import common as ram
from .quantum_arithmetic import arithmetic_bounds


MODEL_ID = "logical-clifford-toffoli-v1"
MODEL = {
    "id": MODEL_ID,
    "label": "Logical Clifford+Toffoli circuits · candidate account",
    "status": "research-draft",
    "unit": "log2 Toffoli gates",
    "experiment": "one-fresh-honest-kem-shared-secret-v1",
    "success_target": "1/2",
    "quantum_basis": ["X", "H", "S-dagger", "CNOT", "Toffoli", "Z measurement", "reset-to-zero"],
    "quantum_charge": "Report Toffoli and each Clifford gate count, measurement/reset count, peak logical qubits and serial depth separately. Exact noiseless logical semantics; arbitrary connectivity. No qRAM, arbitrary-angle rotation or oracle call is primitive.",
    "classical_model": ram.MODEL_ID,
    "classical_charge": "The existing bit-RAM operations plus one charged unbiased random bit. Include circuit construction, dispatch, classical arithmetic, measurement processing and KDF.",
    "resource_vector": "No weighted sum of quantum gates and classical work. Toffoli count is a conventional quantum resource metric; the other resources remain necessary companions.",
    "depth": "A serial quantum schedule is supplied: its quantum depth is bounded by its charged quantum operations. Classical feed-forward pauses are not physical quantum-clock cycles.",
    "preprocessing": "Single target, all setup charged; no target-dependent advice or amortization.",
    "hardware": "No physical qubits, error-correction overhead, elapsed seconds, energy or claim of practical feasibility.",
}

SOURCES = [
    {"title": "Kitaev (1995), Sections 2–4: reversible computation and eigenvalue measurement",
     "url": "https://arxiv.org/abs/quant-ph/9511026v1"},
    {"title": "Shor (1996), Sections 3–5: reversible arithmetic and factoring reduction",
     "url": "https://arxiv.org/abs/quant-ph/9508027v2"},
    {"title": "Hoeffding (1963), Theorem 2: sums of independent bounded variables",
     "url": "https://doi.org/10.1080/01621459.1963.10500830"},
]


def canonical_sha256(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def phase_plan(levels, operators=1):
    if type(levels) is not int or levels < 1 or operators not in (1, 2):
        raise ValueError("Invalid phase measurement plan")
    estimates = 2 * levels * operators  # sine and cosine for each power
    repetitions = 512 * (16 * estimates - 1).bit_length()
    return {"levels": levels, "operators": operators,
            "repetitions_per_quadrature": repetitions,
            "hadamard_tests": estimates * repetitions,
            "joint_failure_bound": "1/8",
            "phase_error_bound": f"1/{1 << (levels + 2)}"}


OCTANTS = ((256, 0), (181, 181), (0, 256), (-181, 181),
           (-256, 0), (-181, -181), (0, -256), (181, -181))


def octant_from_counts(cosine_ones, sine_ones, repetitions):
    """Integer-only nearest-octant estimator; no free real/angle computation."""
    if (type(repetitions) is not int or repetitions < 1
            or any(type(x) is not int or not 0 <= x <= repetitions
                   for x in (cosine_ones, sine_ones))):
        raise ValueError("Invalid measurement counts")
    x, y = (256 * (repetitions - 2 * count) for count in (cosine_ones, sine_ones))
    return min(range(8), key=lambda k: (x - repetitions * OCTANTS[k][0]) ** 2
                                     + (y - repetitions * OCTANTS[k][1]) ** 2)


def circular_distance(a, b):
    difference = abs(a - b) % 1
    return min(difference, 1 - difference)


def reconstruct_phase(octants):
    """Return a dyadic approximation from estimates of 2^j*phase modulo one."""
    if not octants or any(type(k) is not int or not 0 <= k < 8 for k in octants):
        raise ValueError("Expected nonempty octant estimates in increasing power order")
    phase = Fraction(octants[-1], 8)
    for k in reversed(octants[:-1]):
        possibilities = (phase / 2, (phase + 1) / 2)
        phase = min(possibilities, key=lambda x: circular_distance(x, Fraction(k, 8)))
    return phase


def phase_numerator(phase, denominator):
    """Nearest k/denominator, with circular wrap at 0; used for prime-order DH."""
    scaled = phase * denominator
    return ((2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)) % denominator


def convergents(value):
    numerator, denominator = value.numerator, value.denominator
    previous_n, current_n, previous_d, current_d = 0, 1, 1, 0
    while denominator:
        quotient, remainder = divmod(numerator, denominator)
        numerator, denominator = denominator, remainder
        previous_n, current_n = current_n, quotient * current_n + previous_n
        previous_d, current_d = current_d, quotient * current_d + previous_d
        yield Fraction(current_n, current_d)


def order_from_phase(phase, base, modulus, levels):
    """Bounded continued-fraction postprocessing, not a quantum simulation."""
    tolerance = Fraction(1, 1 << (levels + 2))
    for candidate in convergents(phase):
        order = candidate.denominator
        if (order < modulus and circular_distance(candidate, phase) <= tolerance
                and pow(base, order, modulus) == 1):
            return order
    return None


def factor_from_order(base, modulus, order):
    if order is None or order % 2:
        return None
    middle = pow(base, order // 2, modulus)
    for factor in (math.gcd(middle - 1, modulus), math.gcd(middle + 1, modulus)):
        if 1 < factor < modulus:
            return factor
    return None


def _euclid_work(width):
    return (2 * width + 1) * (2 * ram.divmod_bits(width) + 4 * ram.mul_bits(width)
                            + 16 * ram.add_bits(width) + 8 * ram.loop_control(width))


def budget(modulus_bits, *, subgroup_bits=None, hash_input_bytes):
    """Finite integer upper bounds. Parameters are public, not unknown answers."""
    n = modulus_bits
    if type(n) is not int or n < 2 or type(hash_input_bytes) is not int or hash_input_bytes < 1:
        raise ValueError("Invalid account dimensions")
    dh = subgroup_bits is not None
    if dh and (type(subgroup_bits) is not int or not 2 <= subgroup_bits <= n):
        raise ValueError("Invalid prime subgroup width")
    plan = phase_plan(subgroup_bits + 2, 2) if dh else phase_plan(2 * n + 2)
    levels, samples = plan["levels"], plan["hadamard_tests"]
    ops = plan["operators"]
    arithmetic = arithmetic_bounds(n)
    gates, qubits = arithmetic["controlled_multiply_gates"], arithmetic["logical_qubits"]
    attempts = 1 if dh else 4 * (n + 1)
    # Generous public widths cover signed counters, dyadics, CF and Euclid
    # intermediates. Instruction pointers address one emitted multiplier only.
    width = 4 * (n + levels + plan["repetitions_per_quadrature"].bit_length() + 16)
    address_bits = max(gates, qubits).bit_length()
    dispatch = 128 * (address_bits + 1) ** 2
    gate_counts = {
        "toffoli": attempts * samples * arithmetic["controlled_toffoli_gates"],
        "cnot": attempts * samples * arithmetic["controlled_cnot_gates"],
        "hadamard": 2 * attempts * samples,
        "s_dagger": attempts * samples // 2,
        "pauli_x": 2 * attempts,
    }
    measurements = attempts * samples
    resets = attempts * (samples + 2 * qubits)
    gate_total = sum(gate_counts.values())
    quantum = gate_total + measurements + resets
    per_attempt = {
        "classical_circuit_emission_and_dispatch": samples * gates * dispatch,
        "measurement_counts_and_loops": samples * 64 * (width + 1),
        "phase_estimation_postprocessing": ops * (levels + 1) * (
            32 * ram.mul_bits(width) + 128 * ram.add_bits(width) + 64 * ram.loop_control(width)),
        "constant_powers_and_inverses": ops * (_euclid_work(width) + 2 * levels * ram.mul_mod(n)),
        "register_setup_and_input": 2 * qubits * dispatch + 128 * (width + 1) ** 2 + 8 * hash_input_bytes,
    }
    if not dh:
        per_attempt["bounded_base_sampling"] = 3 * (n + ram.compare_bits(n) + ram.loop_control(n))
        per_attempt["continued_fractions_and_factor_extraction"] = (2 * width + 2) * (
            2 * ram.divmod_bits(width) + 4 * ram.mul_bits(width) + 16 * ram.add_bits(width)
            + ram.pow_mod(width, width) + 16 * ram.loop_control(width)) + 2 * _euclid_work(width)
    # Paying on every trial also covers immediate success through a nonunit base.
    per_attempt["private_value_verification_and_key_derivation"] = (
        3 * _euclid_work(width) + 4 * ram.pow_mod(width, width)
        + 8 * ram.mul_bits(width) + ram.sha256(hash_input_bytes)
        + 128 * (width + 1) ** 2 + 8 * (hash_input_bytes + 32))
    classical = {key: attempts * value for key, value in per_attempt.items()}
    classical_total = sum(classical.values())
    memory = (8 * (gates + arithmetic["boolean_operations"] + qubits) * (address_bits + 8)
              + 128 * (width + 1) ** 2 + 16384 + 8 * hash_input_bytes)
    return {"toffoli_gates": gate_counts["toffoli"], "log2_toffoli_gates": ram.log2_int(gate_counts["toffoli"]),
            "logical_gate_counts": gate_counts, "logical_gate_count": gate_total,
            "measurements": measurements, "resets": resets,
            "quantum_operations": quantum, "quantum_serial_depth_bound": quantum,
            "classical_bit_operations": classical_total, "classical_breakdown": classical,
            "logical_qubits": qubits, "classical_memory_bits": memory,
            "attempts": attempts, "base_sampling_draws_per_attempt": 0 if dh else 3,
            "phase_plan": plan, "arithmetic": arithmetic, "classical_register_width": width,
            "instruction_address_bits": address_bits, "hash_input_bytes": hash_input_bytes,
            "success_lower_bound": "7/12" if dh else "1/2"}


def estimate(scheme_id, version, profile):
    """Candidate for an exact supported configuration, never an extrapolation."""
    version = str(version)
    profile_id = profile.get("id", profile.get("profile_id"))
    if profile.get("scheme_id") != scheme_id or str(profile.get("version")) != version:
        raise ValueError("Configuration and release identities disagree")
    conditions = ["Honest inputs for this exact construction; the declared ideal logical computation model."]
    if scheme_id == "teaching-dh-kem" and version == "7":
        p, q, g = (int(profile["parameters"][key], 16) for key in ("p", "q", "g"))
        if not 2 < q < p or not 1 < g < p:
            raise ValueError("Invalid DH group dimensions")
        n = p.bit_length()
        size = len(b"crucible/teaching-dh-kem/v7/shared-secret\0") + 7 * 4 + len(profile_id) + 6 * ((n + 7) // 8)
        account = budget(n, subgroup_bits=q.bit_length(), hash_input_bytes=size)
        algorithm = "kitaev-prime-order-dlp-v1"
        conditions.append("The public group certificates establish prime p,q and generator order q.")
    elif scheme_id == "rsa-kem" and version in {"4", "5"}:
        n = profile["parameter_bits"]
        if int(profile["parameters"]["e"], 16) != 65537 or n < 32:
            raise ValueError("Unsupported RSA dimensions")
        # Release 4 transcript framing is covered by a deliberately generous
        # byte budget; release 5 uses the exact RFC 9690 one-block KDF3 input.
        size = 4096 + 6 * ((n + 7) // 8) if version == "4" else 4 + (n + 7) // 8
        account = budget(n, hash_input_bytes=size)
        algorithm = "kitaev-rsa-factoring-v1"
        conditions.append("N is a product of distinct odd primes and e is invertible modulo phi(N).")
        if version == "5":
            conditions.append("The success bound is conditional on valid prime output; the candidate key-generator validity premise is recorded separately.")
    else:
        raise ValueError("No accounted quantum attack for this release")
    return {"format": "crucible-quantum-attack-account-v1", "model_id": MODEL_ID,
            "model_sha256": canonical_sha256(MODEL), "scheme_id": scheme_id, "version": version,
            "profile_id": profile_id, "profile_sha256": canonical_sha256(profile),
            "algorithm": algorithm, "status": "candidate-for-review", "unit": MODEL["unit"],
            "conditions": conditions, "not_best_known": True, "sources": SOURCES, **account}
