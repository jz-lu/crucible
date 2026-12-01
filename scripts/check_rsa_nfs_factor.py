#!/usr/bin/env python3
"""Independent useful-functional, actual factor and registered KEM checks."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from math import gcd, isqrt, prod
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import rsa_v5
from crucible.attack_models import rsa_nfs_characters as characters
from crucible.attack_models import rsa_nfs_relations, rsa_nfs_factor as factor
from crucible.attack_models import rsa_nfs_square_root as root
from crucible.attack_models.ram_sparse_solver import BinaryColumns, kernel_attempts
from check_rsa_nfs_characters import quadratic_square_root
from check_rsa_nfs_square_root import integer, multiply_poly


def kernel_basis(matrix, count):
    """Independent binary elimination; used only to construct oracle fixtures."""
    pivots, result = {}, []
    for j, column in enumerate(matrix):
        bits, witness = column, 1 << j
        while bits:
            k = bits.bit_length() - 1
            if k not in pivots:
                pivots[k] = bits, witness
                break
            value, previous = pivots[k]
            bits ^= value
            witness ^= previous
        if not bits:
            result.append(witness)
            if len(result) == count:
                break
    assert len(result) == count
    return result


def independent_ratio(modulus, collection, mask):
    """Exact quadratic-field oracle, independent of q-adic recovery."""
    polynomial = collection['polynomial']
    f, leading, m = polynomial['coefficients'], polynomial['leading_coefficient'], polynomial['m']
    g = [leading * f[0], f[1], 1]
    selected = [row for i, row in enumerate(collection['relations']) if mask >> i & 1]
    delta = (1, 0)
    for row in selected:
        delta = multiply_poly(delta, (leading * row['a'], -row['b']), g)
    square = quadratic_square_root(*delta, *g[:2])
    assert square is not None
    numerator = multiply_poly(square, (g[1], 2), g)
    assert all(x.denominator == 1 for x in numerator)
    y = (int(numerator[0]) + int(numerator[1]) * leading * m) % modulus
    rational_product = prod(row['a'] - row['b'] * m for row in selected)
    rational = isqrt(rational_product)
    assert rational * rational == rational_product
    x = polynomial['derivative_at_m'] * pow(leading, len(selected) // 2, modulus) * rational % modulus
    assert gcd(x, modulus) == 1 and (x * x - y * y) % modulus == 0
    ratio = y * pow(x, -1, modulus) % modulus
    # Quotient by global sign: choose a canonical representative of {r,-r}.
    return min(ratio, modulus - ratio), x, y


def check():
    rng, checks = random.Random(2026120124), Counter()
    p, q = 100003, 100019
    assert all(value % divisor for value in (p, q) for divisor in range(2, isqrt(value) + 1))
    modulus = p * q
    params = (modulus.bit_length(), 2, 12, 8)
    char = characters.account(*params, kernel_surplus=32)
    count = char['character_count']
    collected = rsa_nfs_relations.collect(modulus, *params[1:], rng.getrandbits,
        extra_rows=count, kernel_surplus=32)
    assert collected['status'] == 'quota-reached'
    assert collected['quota'] == len(collected['labels']) + count + 32
    selected = characters.construct_characters(collected['polynomial'], params[2], count, rng.getrandbits)
    assert selected['status'] == 'ok'
    matrix = characters.matrix(collected, selected['characters'])
    assert matrix.size - matrix.rows == 32
    checks['actual_surplus_distinct_from_constraints'] += 1
    columns = []
    for j, sparse in enumerate(matrix.columns):
        bits = 0
        for i in sparse:
            bits ^= 1 << i
        row = collected['relations'][j]
        for i, (prime, residue) in enumerate(selected['characters']):
            bits ^= characters.character_bit(row['a'], row['b'], prime, residue) << (len(collected['labels']) + i)
        columns.append(bits)
    basis = kernel_basis(columns, 6)
    ratios, masks, pairs = [], [], []
    for index in range(1 << len(basis)):
        mask = 0
        for j, vector in enumerate(basis):
            if index >> j & 1:
                mask ^= vector
        ratio, x, y = independent_ratio(modulus, collected, mask)
        masks.append(mask); ratios.append(ratio); pairs.append((x, y))
        checks['independent_exact_kernel_congruences'] += 1
    assert any(value != 1 for value in ratios)
    assert sum(value != 1 for value in ratios) == len(ratios) // 2
    for i in range(len(ratios)):
        for j in range(len(ratios)):
            combined = ratios[i] * ratios[j] % modulus
            assert min(combined, modulus - combined) == ratios[i ^ j]
            checks['exhaustive_useful_functional_additivity'] += 1
    found_examples = []
    # Exercise actual general recovery for both useful and trivial outputs.
    for usefulness in (True, False):
        candidates = [i for i in range(1, len(ratios)) if (ratios[i] != 1) == usefulness][:3]
        assert candidates
        for index in candidates:
            vector = [(masks[index] >> j) & 1 for j in range(matrix.size)]
            assert not any(matrix.forward(vector))
            result = factor.factor_dependency(modulus, collected, vector, 12, 8, rng.getrandbits)
            assert result['status'] == ('factored' if usefulness else 'trivial-congruence')
            if usefulness:
                assert result['factor'] in (p, q)
                found_examples.append(result)
            checks['general_recovery_and_factor_finishes'] += 1
    assert factor.factor_dependency(modulus, collected, [0] * matrix.size, 12, 8, rng.getrandbits)['status'] == 'zero-dependency'
    checks['zero_dependency_explicit_failure'] += 1

    # The existing sampler can sample a small coefficient subspace before the
    # independent expansion into actual relation dependencies. This is a test
    # of composition, not a charged shortcut for the full large matrix solver.
    coordinate_matrix = BinaryColumns(1, [[] for _ in basis])
    sampler_factors = 0
    for draw in kernel_attempts(coordinate_matrix, rng.getrandbits, attempts=12):
        if draw is None:
            continue
        index = sum(x << j for j, x in enumerate(draw))
        if ratios[index] != 1:
            sampler_factors += 1
        checks['sampler_to_useful_subspace_draws'] += 1
    assert sampler_factors

    # Streamed signed-radix evaluation checked against full integer Horner.
    for prime in (3, 17, 257):
        for digits in (1, 2, 7, 19):
            for _ in range(12):
                coefficients = [rng.randrange(-(prime ** digits // 2), prime ** digits // 2 + 1) for _ in range(5)]
                encoded = [root.encode(x, prime, digits) for x in coefficients]
                record = {'prime': prime, 'precision': digits, 'root_numerator_digits': encoded,
                          'root_numerator_negative': [root.is_negative(x, prime) for x in encoded]}
                point = rng.randrange(modulus)
                expected = sum(x * point ** j for j, x in enumerate(coefficients)) % modulus
                assert factor.numerator_image(record, point, modulus) == expected
                checks['independent_streamed_signed_images'] += 1

    # Exact registered 3072-bit known-answer fixture, including nonunits.
    fixture = json.loads((ROOT / 'tests/fixtures/rfc9690-rsa-kem.json').read_text())
    n, prime = int(fixture['n'], 16), int(fixture['p'], 16)
    public = n.to_bytes(384, 'big') + b'\x01\x00\x01'
    for secret in (0, 1, prime, n // prime, n - 1, int(fixture['z'], 16)):
        ciphertext = pow(secret, 65537, n).to_bytes(384, 'big')
        key = factor.key_from_factor('rsa-v5-stage-50', public, ciphertext, prime)
        assert key == hashlib.sha256(bytes.fromhex('00000001') + secret.to_bytes(384, 'big')).digest()
        checks['registered_rsa_kem_finishes_including_nonunits'] += 1
    key = factor.key_from_factor('rsa-v5-stage-50', public, bytes.fromhex(fixture['ciphertext']), prime)
    assert key[:16].hex() == fixture['shared_secret_16']
    checks['rfc9690_known_answer'] += 1

    profiles = [factor.account(3072, 8, 69, 69, useful_exception=delta, attempts=attempts)
                for delta, attempts in ((Fraction(1, 4), 2), (Fraction(1, 8), 2),
                                        (Fraction(1, 2), 2), (Fraction(1, 4), 1),
                                        (Fraction(1, 4), 3))]
    assert profiles[0]['meets_half_success_target']
    assert not profiles[2]['meets_half_success_target']
    assert not profiles[3]['meets_half_success_target']
    for item in profiles:
        c, r, f, k = (item[key] for key in ('character_stage', 'square_root_stage_per_attempt',
                                           'factor_finish_per_attempt', 'kem_finish'))
        assert item['work_bound'] == c['work_bound'] + item['parameters']['attempts'] * (r['work_bound'] + f['work_bound']) + k['work_bound']
        assert c['collection_yield']['quota_upper'] == c['dependency']['solver']['columns']
        assert c['dependency']['solver']['columns'] - c['dependency']['solver']['rows'] == 32
        checks['finite_complete_probability_and_work_accounts'] += 1
    relaxed = []
    for beta, ell in ((69, 69), (67, 70)):
        strict = factor.account(3072, 8, beta, ell)
        weakened = factor.account(3072, 8, beta, ell,
            smoothness_probability_slack=Fraction(1, 100), character_probability_slack=Fraction(1, 100))
        assert weakened['work_bound'] == strict['work_bound']
        assert Fraction(weakened['conditional_success_lower_bound']) == Fraction(strict['conditional_success_lower_bound']) - Fraction(1, 50)
        assert weakened['meets_half_success_target']
        relaxed.append(weakened)
        checks['weaker_finite_heuristic_compositions'] += 1
    files = ('crucible/attack_models/rsa_nfs_factor.py', 'crucible/attack_models/rsa_nfs_relations.py',
             'crucible/attack_models/rsa_nfs_dependencies.py', 'crucible/attack_models/rsa_nfs_characters.py',
             'crucible/attack_models/rsa_nfs_heuristics.py', 'crucible/attack_models/rsa_nfs_square_root.py',
             'crucible/attack_models/ram_sparse_solver.py', 'crucible/rsa_v5.py',
             'scripts/check_rsa_nfs_factor.py', 'docs/rsa-nfs-factor-proof.txt')
    return {'format': 'crucible-conditional-rsa-nfs-factor-v1', 'checks': dict(checks),
        'actual_relation_example': {'modulus': modulus, 'factors': [p, q],
            'retained_relations': matrix.size, 'constraint_rows': matrix.rows,
            'minimum_kernel_dimension': matrix.size - matrix.rows,
            'tested_subspace_dimension': len(basis), 'useful_count': sum(x != 1 for x in ratios),
            'tested_subspace_size': len(ratios), 'general_recovery_examples': found_examples,
            'gaussian_elimination_only_for_independent_fixture_selection': True},
        'illustrative_complete_accounts': profiles,
        'relaxed_complete_accounts': relaxed,
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in files if (ROOT / name).exists()},
        'limits': ['The small fixture does not calibrate the finite useful-functional hypothesis.',
            'The full large matrix solver is covered by its separate proof and independent checks.',
            'A complete conditional account does not establish the 5–10-bit comparison target.']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', type=Path)
    args = parser.parse_args()
    result = check()
    if args.write:
        args.write.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'checks': result['checks'], 'example': result['actual_relation_example'],
        'log2_work': [x['log2_work'] for x in result['illustrative_complete_accounts']],
        'success': [x['conditional_success_decimal'] for x in result['illustrative_complete_accounts']]}))


if __name__ == '__main__':
    main()
