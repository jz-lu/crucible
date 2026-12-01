"""Finite circuit/controller witnesses; these do not simulate large Shor runs."""
from fractions import Fraction
import math

import pytest

from crucible.attack_models import quantum as q
from crucible.attack_models.quantum_arithmetic import arithmetic_bounds, controlled_multiplier, apply_basis


def test_clean_controlled_multiplication_exhaustive_small_basis_states():
    # Covers composite/prime moduli, inverse multipliers, c=0/1, x>=N,
    # all scratch cleanup and actual elementary (no oracle) gates.
    for modulus in range(3, 18):
        for multiplier in range(1, modulus):
            if math.gcd(multiplier, modulus) != 1:
                continue
            circuit = controlled_multiplier(multiplier, modulus)
            n = modulus.bit_length()
            bounds = arithmetic_bounds(n)
            assert len(circuit["gates"]) <= bounds["controlled_multiply_gates"]
            assert circuit["qubits"] <= bounds["logical_qubits"]
            assert circuit["boolean_operations"] <= bounds["boolean_operations"]
            assert sum(g[0] == "ccx" for g in circuit["gates"]) <= bounds["controlled_toffoli_gates"]
            assert sum(g[0] == "cx" for g in circuit["gates"]) <= bounds["controlled_cnot_gates"]
            keep = set(circuit["input_wires"]) | {circuit["control"], circuit["constant_one"]}
            for control in (0, 1):
                for value in range(1 << n):
                    state = apply_basis(circuit, value, control)
                    actual = sum(state[wire] << bit for bit, wire in enumerate(circuit["input_wires"]))
                    assert actual == (value * multiplier % modulus if control and value < modulus else value)
                    assert state[circuit["control"]] == control and state[circuit["constant_one"]] == 1
                    assert all(state[wire] == 0 for wire in range(circuit["qubits"]) if wire not in keep)


def possible_octants(phase, levels, side):
    values = []
    for j in range(levels):
        exact = (phase * (1 << j)) % 1
        eligible = [k for k in range(8) if q.circular_distance(Fraction(k, 8), exact) < Fraction(1, 8)]
        values.append(eligible[(j + side) % len(eligible)])
    return values


def test_phase_unwrapping_and_rational_recovery_including_wrap_boundaries():
    for denominator in range(2, 90):
        levels = 2 * denominator.bit_length() + 2
        for numerator in range(denominator):
            exact = Fraction(numerator, denominator)
            for side in (0, 1):
                measured = q.reconstruct_phase(possible_octants(exact, levels, side))
                assert q.circular_distance(measured, exact) < Fraction(1, 1 << (levels + 2))
                assert q.phase_numerator(measured, denominator) == numerator
    assert q.phase_numerator(Fraction(65535, 65536), 5) == 0


def test_integer_octant_estimator_tolerates_component_error():
    # Floating trigonometry is a test oracle, never part of the attack/controller.
    repetitions = 65536
    for index in range(1024):
        phase = index / 1024
        for dx, dy in ((-1, -1), (-1, 1), (1, -1), (1, 1), (0, 0)):
            cosine = max(-1, min(1, math.cos(math.tau * phase) + dx / 17))
            sine = max(-1, min(1, math.sin(math.tau * phase) + dy / 17))
            k = q.octant_from_counts(round((1 - cosine) * repetitions / 2),
                                    round((1 - sine) * repetitions / 2), repetitions)
            assert q.circular_distance(Fraction(k, 8), Fraction(index, 1024)) < Fraction(1, 8)


def test_order_and_factoring_success_counts_for_small_rsa_moduli():
    for p, other in ((3, 5), (3, 7), (5, 7), (7, 11), (11, 13)):
        modulus = p * other
        n = modulus.bit_length()
        levels = 2 * n + 2
        useful_units = units = 0
        for base in range(1, modulus):
            if math.gcd(base, modulus) != 1:
                continue
            units += 1
            order = next(r for r in range(1, modulus) if pow(base, r, modulus) == 1)
            coprime = [k for k in range(order) if math.gcd(k, order) == 1]
            assert Fraction(len(coprime), order) >= Fraction(1, n + 1)
            useful = q.factor_from_order(base, modulus, order) is not None
            useful_units += useful
            # Inspect phase recovery for every coprime eigenphase, including r=1.
            for k in coprime:
                phase = Fraction(k, order)
                measured = q.reconstruct_phase(possible_octants(phase, levels, 0))
                recovered = q.order_from_phase(measured, base, modulus, levels)
                assert recovered == order
                if useful:
                    assert q.factor_from_order(base, modulus, recovered) in (p, other)
        assert 2 * useful_units >= units


def test_prime_order_dh_common_eigenphase_recovers_public_exponent():
    for prime, order, generator in ((7, 3, 2), (23, 11, 2), (47, 23, 2)):
        levels = order.bit_length() + 2
        for exponent in range(1, order):
            for eigenindex in range(1, order):
                observed = []
                for numerator in (eigenindex, (eigenindex * exponent) % order):
                    phase = Fraction(numerator, order)
                    measured = q.reconstruct_phase(possible_octants(phase, levels, exponent % 2))
                    observed.append(q.phase_numerator(measured, order))
                recovered = observed[1] * pow(observed[0], -1, order) % order
                assert recovered == exponent
                assert pow(generator, recovered, prime) == pow(generator, exponent, prime)


def test_conservative_accounts_bound_sampling_and_preserve_separate_resources():
    for n in (2, 5, 32, 256, 1024, 3072):
        for subgroup in (None, n):
            account = q.budget(n, subgroup_bits=subgroup, hash_input_bytes=(n + 7) // 8 + 4)
            plan = account["phase_plan"]
            estimates = 2 * plan["levels"] * plan["operators"]
            # e^-x <= 2^-x for x>=0: entirely rational, no numerical tail claims.
            failure = Fraction(2 * estimates, 1 << (plan["repetitions_per_quadrature"] // 512))
            assert failure <= Fraction(1, 8)
            assert "work_bound" not in account  # Never add unlike classical/quantum resources.
            assert account["logical_gate_count"] == sum(account["logical_gate_counts"].values())
            assert account["toffoli_gates"] == account["logical_gate_counts"]["toffoli"]
            assert account["quantum_operations"] == account["logical_gate_count"] + account["measurements"] + account["resets"]
            assert account["classical_bit_operations"] == sum(account["classical_breakdown"].values())
            assert account["quantum_serial_depth_bound"] == account["quantum_operations"]
            assert account["logical_qubits"] > 0 and account["classical_memory_bits"] > 0
            assert account["attempts"] == (1 if subgroup else 4 * (n + 1))


def test_release_binding_does_not_apply_a_quantum_curve_to_unknown_profiles():
    from crucible import registry, rsa_v5
    for scheme, version, adapter in (("teaching-dh-kem", "7", registry.ADAPTERS[("teaching-dh-kem", "7")]),
                                      ("rsa-kem", "4", registry.ADAPTERS[("rsa-kem", "4")]),
                                      ("rsa-kem", "5", rsa_v5)):
        profiles = adapter.manifests()
        for profile in (profiles[0], profiles[-1]):
            account = q.estimate(scheme, version, profile)
            assert account["profile_sha256"] == q.canonical_sha256(profile)
            assert account["status"] == "candidate-for-review"
            assert account["not_best_known"] is True
            assert account["model_sha256"] == q.canonical_sha256(q.MODEL)
            with pytest.raises(ValueError):
                q.estimate(scheme, "unknown", profile)
