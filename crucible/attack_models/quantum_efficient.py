"""Finite phase-kickback accounts with linear-space modular arithmetic.

Same logical Clifford+Toffoli model as the archived first baseline. Dyadic
rotations are compiled into counted additions on a bounded, prepared gradient.
"""
from fractions import Fraction
import math

from . import quantum as first
from . import quantum_inplace
from . import common as ram

MODEL_ID = first.MODEL_ID
MODEL = first.MODEL
SOURCES = first.SOURCES + [
    {"title": "Cuccaro et al. (2004): MAJ/UMA ripple addition", "url": "https://arxiv.org/abs/quant-ph/0410184v1"},
    {"title": "Cleve et al. (1997): phase estimation and phase kickback", "url": "https://arxiv.org/abs/quant-ph/9708016v1"},
    {"title": "Barenco et al. (1996): approximate quantum Fourier transforms", "url": "https://arxiv.org/abs/quant-ph/9601018v1"},
]


def denominator_from_sample(sample, phase_bits, modulus):
    """Decode the reduced denominator, which need not equal the entire order."""
    if type(sample) is not int or not 0 <= sample < 1 << phase_bits:
        raise ValueError("Phase sample outside its register")
    for candidate in first.convergents(Fraction(sample, 1 << phase_bits)):
        order = candidate.denominator
        if order >= modulus:
            break
        if abs(sample * order - candidate.numerator * (1 << phase_bits)) <= 128 * order:
            # The QPE schedule makes this interval narrower than 1/N^2, so
            # at most one reduced rational with denominator <N can qualify.
            return order
    return None


def order_from_samples(samples, phase_bits, base, modulus):
    """Combine two independent eigenphase samples for the same base."""
    if len(samples) != 2:
        raise ValueError("This account uses exactly two independent order samples")
    denominators = [denominator_from_sample(s, phase_bits, modulus) for s in samples]
    if None in denominators:
        return None
    order = math.lcm(*denominators)
    return order if pow(base, order, modulus) == 1 else None


def plan(modulus_bits, subgroup_bits=None):
    n = modulus_bits
    if type(n) is not int or not 32 <= n <= 4096:
        raise ValueError("This account covers the registered 32–4096 bit arithmetic range")
    dh = subgroup_bits is not None
    if dh and (type(subgroup_bits) is not int or not 2 <= subgroup_bits <= n):
        raise ValueError("Invalid subgroup width")
    operators = 2
    t = subgroup_bits + 8 if dh else 2 * n + 8
    total = operators * t
    b = (4096 * total - 1).bit_length()
    bootstrap_levels = b + 2
    estimates = 2 * bootstrap_levels
    repetitions = 512 * (2048 * estimates - 1).bit_length()
    samples = estimates * repetitions
    kept = min(b - 1, t - 1)
    phases = operators * (kept * t - kept * (kept + 1) // 2)
    attempts, per_trial = 1, Fraction(31, 32) * Fraction(2, 3)
    if not dh:
        # Two independent eigenindices reconstruct their common order through
        # the LCM with probability >=1/2. Nonunit bases are already successful.
        per_trial = Fraction(217, 1024)
        attempts = 4
    return {"phase_register_bits": t, "operators": operators, "controlled_multiplications_per_attempt": total,
        "gradient_bits": b, "gradient_preparation_attempts": 8,
        "bootstrap_levels": bootstrap_levels, "bootstrap_repetitions": repetitions,
        "bootstrap_hadamard_tests_per_attempt": samples,
        "controlled_phases_per_attempt": phases, "attempts": attempts,
        "gradient_success_lower_bound": "63/64", "fourier_accuracy_lower_bound": "31/32",
        "per_trial_success_lower_bound": str(per_trial),
        "group_preparations_per_attempt": 1 if dh else 2,
        "phase_relation": "shared-eigenindex" if dh else "independent-eigenindices-same-base"}


def budget(modulus_bits, *, subgroup_bits=None, hash_input_bytes):
    if type(hash_input_bytes) is not int or hash_input_bytes < 1:
        raise ValueError("Invalid hash input length")
    n = modulus_bits
    schedule = plan(n, subgroup_bits)
    b, t, operators, attempts = (schedule[k] for k in ("gradient_bits", "phase_register_bits", "operators", "attempts"))
    samples = 8 * schedule["bootstrap_hadamard_tests_per_attempt"]
    multiplications = attempts * schedule["controlled_multiplications_per_attempt"]
    phases = attempts * schedule["controlled_phases_per_attempt"]
    arithmetic = quantum_inplace.bounds(n)
    toffoli_parts = {"phase_gradient_preparation": samples * 2 * b,
        "modular_exponentiation": multiplications * arithmetic["toffoli"],
        "compiled_fourier_phases": phases * (2 * b + 2)}
    counts = {"toffoli": sum(toffoli_parts.values()),
        "cnot": samples * 6 * b + multiplications * arithmetic["cnot"] + phases * 6 * b
                + attempts * operators * (t // 2) * 3,
        "pauli_x": multiplications * arithmetic["pauli_x"] + attempts * schedule["group_preparations_per_attempt"],
        "hadamard": 2 * samples + 2 * attempts * operators * t,
        "s_dagger": samples // 2}
    gates = sum(counts.values())
    qubits = 4 * n + operators * t + b + 8
    measurements = samples + attempts * operators * t
    resets = samples + 8 * (b + 1) + attempts * (qubits + (schedule["group_preparations_per_attempt"] - 1) * n)
    operations = gates + measurements + resets
    width = 4 * (n + t + b + 16)
    address = (qubits + 1).bit_length()
    # A streaming instruction emitter holds one comparator's O(n) gates,
    # never an O(n^2) multiplier or the whole attack circuit in memory.
    classical = {
        "streaming_circuit_emission_and_dispatch": operations * 128 * (address + 1) ** 2,
        "gradient_measurement_decoding_and_inverse": samples * 64 * (width + 1) + 8 * (
            (b + 3) * (32 * ram.mul_bits(width) + 128 * ram.add_bits(width))
            + first._euclid_work(width)),
        "classical_parameters_and_constants": attempts * operators * (
            first._euclid_work(width) + 3 * t * ram.mul_mod(n)),
        "modular_coefficient_doubling": multiplications * 2 * n * (
            2 * ram.add_bits(n + 1) + ram.compare_bits(n + 1) + ram.loop_control(n + 1)),
        "bounded_sampling_and_postprocessing": attempts * (
            3 * (n + ram.compare_bits(n) + ram.loop_control(n))
            + operators * (2 * width + 2) * (2 * ram.divmod_bits(width) + 4 * ram.mul_bits(width)
                + 16 * ram.add_bits(width) + 16 * ram.loop_control(width))
            + ram.mul_bits(width) + ram.divmod_bits(width) + ram.pow_mod(width, width)),
        "private_value_verification_and_key_derivation": attempts * (
            5 * first._euclid_work(width) + 4 * ram.pow_mod(width, width)
            + ram.sha256(hash_input_bytes) + 128 * (width + 1)),
    }
    memory = 256 * (width + 1) + 64 * (n + 1) * (address + 1) + 16 * hash_input_bytes + 16 * operators * t
    return {"toffoli_gates": counts["toffoli"], "log2_toffoli_gates": ram.log2_int(counts["toffoli"]),
        "toffoli_breakdown": toffoli_parts, "logical_gate_counts": counts, "logical_gate_count": gates,
        "measurements": measurements, "resets": resets, "quantum_operations": operations,
        "quantum_serial_depth_bound": operations, "logical_qubits": qubits,
        "classical_bit_operations": sum(classical.values()), "classical_breakdown": classical,
        "classical_memory_bits": memory, "classical_register_width": width,
        "instruction_address_bits": address, "attempts": attempts,
        "phase_plan": schedule, "arithmetic": arithmetic, "hash_input_bytes": hash_input_bytes,
        "success_lower_bound": "5/8" if subgroup_bits is not None else "1/2"}


def estimate(scheme_id, version, profile):
    original = first.estimate(scheme_id, version, profile)
    if scheme_id == "teaching-dh-kem":
        n = int(profile["parameters"]["p"], 16).bit_length()
        qbits = int(profile["parameters"]["q"], 16).bit_length()
        algorithm = "phase-kickback-dlp-v2"
    else:
        n, qbits = profile["parameter_bits"], None
        algorithm = "phase-kickback-rsa-factoring-v2"
    identity = {k: original[k] for k in ("format", "model_id", "model_sha256", "scheme_id", "version",
        "profile_id", "profile_sha256", "status", "unit", "conditions", "not_best_known")}
    return {**identity, "algorithm": algorithm, "sources": SOURCES,
        **budget(n, subgroup_bits=qbits, hash_input_bytes=original["hash_input_bytes"])}
