"""Small independent witnesses for the tighter account, not large Shor runs."""
from collections import Counter
import cmath
from fractions import Fraction
import math

import pytest

from crucible.attack_models import quantum as first
from crucible.attack_models import quantum_efficient as q
from crucible.attack_models import quantum_inplace as gates


def encode(value, wires):
    return sum(((value >> bit) & 1) << wire for bit, wire in enumerate(wires))


def test_constant_adders_and_comparators_exhaustively_restore_workspace():
    for n in range(2, 5):
        for value in range(1 << n):
            add = gates.Circuit()
            c, carry = add.allocate(2)
            x, constant = add.allocate(n), add.allocate(n)
            add.add_constant(x, value, c, constant, carry)
            assert Counter(g[0] for g in add.gates)["ccx"] == 2 * n
            assert Counter(g[0] for g in add.gates)["cx"] <= 6 * n
            for ge in (False, True):
                compare = gates.Circuit()
                control, target, zero = compare.allocate(3)
                bits, borrow = compare.allocate(n), compare.allocate(n)
                compare.compare_constant(bits, value, control, target, borrow, zero, ge=ge)
                census = Counter(g[0] for g in compare.gates)
                assert census["ccx"] <= 2 * n + 1
                assert census["cx"] <= 2 * n + 1
                assert census["x"] <= 4 * n
                for v in range(1 << n):
                    for enabled in (0, 1):
                        if not ge:
                            start = encode(v, x) | enabled << c
                            expected = encode((v + enabled * value) % (1 << n), x) | enabled << c
                            assert gates.simulate(add.gates, start) == expected
                        for previous in (0, 1):
                            start = encode(v, bits) | enabled << control | previous << target
                            predicate = v >= value if ge else v < value
                            assert gates.simulate(compare.gates, start) == start ^ ((enabled & predicate) << target)


def test_modular_adders_cover_wrap_and_nonwrap_without_residual_ancillas():
    for modulus in range(3, 17):
        n = modulus.bit_length()
        for value in range(modulus):
            circuit = gates.Circuit()
            c, carry, wrap = circuit.allocate(3)
            x, constant, borrow = (circuit.allocate(n) for _ in range(3))
            circuit.add_mod(x, value, modulus, c, constant, borrow, carry, wrap)
            census = Counter(g[0] for g in circuit.gates)
            assert census["ccx"] <= 8 * n + 2
            assert census["cx"] <= 16 * n + 2
            assert census["x"] <= 8 * n
            for v in range(modulus):
                for enabled in (0, 1):
                    start = encode(v, x) | enabled << c
                    expected = encode((v + enabled * value) % modulus, x) | enabled << c
                    assert gates.simulate(circuit.gates, start) == expected


def test_controlled_multiplier_stream_matches_materialized_clean_permutation():
    for modulus in range(3, 18):
        for multiplier in range(1, modulus):
            if math.gcd(multiplier, modulus) != 1:
                continue
            circuit = gates.controlled_multiplier(multiplier, modulus)
            streamed = []
            other = gates.controlled_multiplier(multiplier, modulus, gate_sink=streamed.append)
            assert streamed == circuit["gates"] and other["gates"] == []
            census, bound = Counter(g[0] for g in streamed), gates.bounds(modulus.bit_length())
            assert set(census) <= {"x", "cx", "ccx"}
            for kind, key in (("ccx", "toffoli"), ("cx", "cnot"), ("x", "pauli_x")):
                assert census[kind] <= bound[key]
            assert circuit["qubits"] <= bound["qubits_with_control"]
            for enabled in (0, 1):
                for value in range(modulus):
                    start = encode(value, circuit["input"]) | enabled << circuit["control"]
                    expected = encode(value * multiplier % modulus if enabled else value, circuit["input"])
                    expected |= enabled << circuit["control"]
                    # Whole-state equality checks all ancillas, not just output bits.
                    assert gates.simulate(streamed, start) == expected


def apply_qft_schedule(vector, width, retained_bits):
    vector = list(vector)
    for gate in gates.inverse_qft_schedule(width, retained_bits):
        if gate[0] == "swap":
            _, a, b = gate
            out = [0j] * len(vector)
            for index, amplitude in enumerate(vector):
                changed = ((index >> a) ^ (index >> b)) & 1
                out[index ^ (changed << a) ^ (changed << b)] = amplitude
            vector = out
        elif gate[0] == "phase":
            _, a, b, d = gate
            phase = cmath.exp(-2j * math.pi / (1 << d))
            vector = [v * phase if (i >> a) & (i >> b) & 1 else v for i, v in enumerate(vector)]
        else:
            _, wire = gate
            for index in range(len(vector)):
                if not (index >> wire) & 1:
                    other = index | (1 << wire)
                    a, b = vector[index], vector[other]
                    vector[index], vector[other] = (a + b) / math.sqrt(2), (a - b) / math.sqrt(2)
    return vector


def test_inverse_qft_matches_entire_fourier_matrix_and_truncation_bound():
    for width in range(1, 7):
        size = 1 << width
        for column in range(size):
            vector = [complex(i == column) for i in range(size)]
            full = apply_qft_schedule(vector, width, width)
            expected = [cmath.exp(-2j * math.pi * column * row / size) / math.sqrt(size) for row in range(size)]
            assert max(abs(a - b) for a, b in zip(full, expected)) < 1e-12
        # The input is a phase-estimation state, so phases affect amplitudes.
        vector = [cmath.exp(2j * math.pi * 0.173 * i) / math.sqrt(size) for i in range(size)]
        full = apply_qft_schedule(vector, width, width)
        for retained in range(1, width + 1):
            approximate = apply_qft_schedule(vector, width, retained)
            norm = math.sqrt(sum(abs(a - b) ** 2 for a, b in zip(full, approximate)))
            assert norm <= 2 * math.pi * width / (1 << retained) + 1e-12


def test_gradient_compilation_has_the_required_phase_and_preserves_gradient():
    for width in range(2, 6):
        size = 1 << width
        for index in range(1, size, 2):
            resource = [cmath.exp(-2j * math.pi * index * y / size) / math.sqrt(size) for y in range(size)]
            for denominator_bits in range(1, width + 1):
                shift = (-pow(index, -1, size) * (1 << (width - denominator_bits))) % size
                circuit = gates.Circuit()
                a, b, enabled, carry = circuit.allocate(4)
                x, constant = circuit.allocate(width), circuit.allocate(width)
                circuit.emit("ccx", a, b, enabled)
                circuit.add_constant(x, shift, enabled, constant, carry)
                circuit.emit("ccx", a, b, enabled)
                assert Counter(g[0] for g in circuit.gates)["ccx"] <= 2 * width + 2
                for controls in range(4):
                    output = [0j] * size
                    for y, amplitude in enumerate(resource):
                        final = gates.simulate(circuit.gates, encode(y, x) | controls)
                        value = sum(((final >> wire) & 1) << bit for bit, wire in enumerate(x))
                        assert final == encode(value, x) | controls
                        output[value] += amplitude
                    factor = cmath.exp(-2j * math.pi / (1 << denominator_bits)) if controls == 3 else 1
                    assert max(abs(a - factor * b) for a, b in zip(output, resource)) < 1e-12


def test_two_independent_eigenindices_reconstruct_order_with_uniform_probability():
    for order in range(1, 97):
        good = 0
        for a in range(order):
            for b in range(order):
                combined = math.lcm(order // math.gcd(a, order), order // math.gcd(b, order))
                assert (combined == order) == (math.gcd(a, b, order) == 1)
                good += combined == order
        assert 2 * good >= order * order
    product = Fraction(1)
    for k in range(2, 100):
        product *= 1 - Fraction(1, k * k)
        assert product == Fraction(k + 1, 2 * k) > Fraction(1, 2)


def test_qpe_order_reconstruction_for_reduced_denominators_and_paired_phases():
    for p, other in ((3, 5), (3, 7), (5, 7), (7, 11)):
        modulus = p * other
        t = 2 * modulus.bit_length() + 8
        units = useful = 0
        for base in range(1, modulus):
            if math.gcd(base, modulus) != 1:
                continue
            units += 1
            order = next(r for r in range(1, modulus) if pow(base, r, modulus) == 1)
            is_useful = first.factor_from_order(base, modulus, order) is not None
            useful += is_useful
            samples = []
            for k in range(order):
                center = Fraction(k * (1 << t), order)
                samples.append(round(center))
                lower = math.ceil(center - 128)
                upper = math.floor(center + 128)
                for sample in (lower, round(center), upper):
                    recovered = q.denominator_from_sample(sample % (1 << t), t, modulus)
                    assert recovered == order // math.gcd(k, order)
            for k, sample in enumerate(samples):
                for other_k, other_sample in enumerate(samples):
                    if math.gcd(k, other_k, order) == 1:
                        recovered = q.order_from_samples([sample, other_sample], t, base, modulus)
                        assert recovered == order
                        if is_useful:
                            assert first.factor_from_order(base, modulus, recovered) in (p, other)
        assert 2 * useful >= units


def test_finite_precision_and_success_budgets_and_separate_resource_counts():
    for n in (32, 64, 256, 1024, 3072, 4096):
        for subgroup in (None, n):
            account = q.budget(n, subgroup_bits=subgroup, hash_input_bytes=4 + (n + 7) // 8)
            plan = account["phase_plan"]
            estimates = 2 * plan["bootstrap_levels"]
            failure = Fraction(2 * estimates, 1 << (plan["bootstrap_repetitions"] // 512))
            assert failure <= Fraction(1, 1024)
            assert 8 * failure + Fraction(1, 256) < Fraction(1, 64)
            assert Fraction(1, 2 * (128 - 2)) < Fraction(1, 128)
            assert Fraction(16 * plan["operators"] * plan["phase_register_bits"], 1 << plan["gradient_bits"]) <= Fraction(1, 256)
            assert Fraction(plan["operators"], 128) + Fraction(1, 256) < Fraction(1, 32)
            assert account["toffoli_gates"] == sum(account["toffoli_breakdown"].values())
            assert account["logical_gate_count"] == sum(account["logical_gate_counts"].values())
            assert account["quantum_operations"] == account["logical_gate_count"] + account["measurements"] + account["resets"]
            assert account["classical_bit_operations"] == sum(account["classical_breakdown"].values())
            if subgroup:
                assert Fraction(63, 64) * Fraction(2, 3) * Fraction(31, 32) > Fraction(5, 8)
            else:
                p = Fraction(plan["per_trial_success_lower_bound"])
                assert p >= Fraction(1, 5)
                assert plan["attempts"] == 4
                assert plan["group_preparations_per_attempt"] == 2
                assert plan["phase_relation"] == "independent-eigenindices-same-base"
                assert Fraction(63, 64) * (1 - (1 - p) ** plan["attempts"]) > Fraction(1, 2)
                assert Fraction(63, 64) * (1 - Fraction(4, 5) ** 4) > Fraction(1, 2)
            assert "work_bound" not in account


def test_new_account_reduces_initial_overhead_without_changing_computation_model():
    assert q.MODEL == first.MODEL
    for subgroup in (None, 1537):
        old = first.budget(3072, subgroup_bits=subgroup, hash_input_bytes=4096)
        new = q.budget(3072, subgroup_bits=subgroup, hash_input_bytes=4096)
        assert new["toffoli_gates"] * 100_000 < old["toffoli_gates"]
        assert new["logical_qubits"] * 1000 < old["logical_qubits"]
    # Sanity comparison ONLY, not an adopted theorem or success normalization.
    published_approximate_rsa = (0.3 + 0.0005 * math.log2(3072)) * 3072 ** 3
    assert q.budget(3072, hash_input_bytes=388)["toffoli_gates"] / published_approximate_rsa < 100_000
    with pytest.raises(ValueError):
        q.plan(8192)
