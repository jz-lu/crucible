import pytest

from crucible.attack_models import bit_multiplication as mul
from scripts import check_bit_multiplication


def test_boolean_programs_against_independent_integer_products():
    # Includes both branches of signed differences, carries, nonpower-of-two
    # input widths and actual recursive circuits, not just formula substitution.
    result = check_bit_multiplication.check()
    assert len(result["finite_checks"]) == 14
    assert result["accounts"][-2]["input_bits_each"] == 3072


@pytest.mark.parametrize("width", [0, -1, True, 1.5])
def test_width_rejects_invalid_values(width):
    with pytest.raises(ValueError):
        mul.account(width)


def test_large_accounts_do_not_materialize_large_circuits():
    row = mul.account(3072)
    assert row["padded_bits_each"] == 4096
    assert row["boolean_operations"] < 6 * 3072 ** 2 + 5 * 3072
    assert row["compiler_and_interpreter_work"] is None
    with pytest.raises(ValueError, match="Materialize"):
        mul.Circuit(3072)


def test_verifier_detects_corrupted_gate():
    circuit = mul.Circuit(32)
    # An output wire corruption must be detected independently of gate counts.
    circuit.outputs = [0] * 64
    assert circuit.evaluate_cases([(12345, 54321)]) != [12345 * 54321]
