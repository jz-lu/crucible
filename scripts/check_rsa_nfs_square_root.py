#!/usr/bin/env python3
"""Independent arithmetic/field oracles and an actual RSA dependency recovery."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
from itertools import product
import json
from math import isqrt
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models import common as ram
from crucible.attack_models import ram_radix as radix, ram_finite_algebra as finite
from crucible.attack_models import rsa_nfs_square_root as recovery
from crucible.attack_models import rsa_nfs_characters as characters
from crucible.attack_models import rsa_nfs_relations, rsa_nfs_dependencies
from crucible.attack_models.rsa_nfs_polynomial import construct, capacities
from check_rsa_nfs_characters import first_dependency, quadratic_square_root, discriminant


def integer(value, q, *, centered=False):
    result = sum(x * q ** i for i, x in enumerate(value))
    modulus = q ** len(value)
    return result - modulus if centered and 2 * result > modulus else result


def reduce_poly(values, monic, modulus=None):
    """Independent integer long reduction; no implementation ring helpers."""
    result, d = list(values), len(monic) - 1
    while len(result) > d:
        coefficient = result.pop()
        offset = len(result) - d
        for j in range(d):
            result[offset + j] -= coefficient * monic[j]
    result += [0] * (d - len(result))
    return tuple(x % modulus if modulus else x for x in result)


def multiply_poly(left, right, monic, modulus=None):
    result = [0] * (len(left) + len(right) - 1)
    for i, x in enumerate(left):
        for j, y in enumerate(right):
            result[i + j] += x * y
    return reduce_poly(result, monic, modulus)


def irreducible_trial(f, q):
    """Exhaust all possible monic divisors up to half the degree."""
    for d in range(1, (len(f) - 1) // 2 + 1):
        for low in product(range(q), repeat=d):
            if not any(reduce_poly(f, list(low) + [1], q)):
                return False
    return True


def check_arithmetic(rng, checks):
    peaks = []
    for q, e in ((2, 5), (3, 3), (5, 2), (7, 2)):
        for x, y in product(range(q ** e), repeat=2):
            a, b = recovery.encode(x, q, e), recovery.encode(y, q, e)
            assert integer(radix.multiply(a, b, q), q) == x * y % (q ** e)
            assert integer(radix.add(a, b, q), q) == (x + y) % (q ** e)
            assert integer(radix.subtract(a, b, q), q) == (x - y) % (q ** e)
            checks['exhaustive_radix_pairs'] += 1
        if q % 2:
            for x in range(q ** e):
                a = recovery.encode(x, q, e)
                assert integer(radix.halve(a, q), q) * 2 % (q ** e) == x
                for delta in (0, 1, 3):
                    extended = recovery.resize(a, e + delta, q, centered=True)
                    assert integer(extended, q, centered=True) == integer(a, q, centered=True)
                    checks['exhaustive_centered_extensions'] += 1
                checks['exhaustive_modular_halves'] += 1
    for e in (16, 17, 31, 32, 33, 64, 65, 127, 128, 257):
        for q in (3, 17, 257, 65537):
            cases = [([q - 1] * e, [q - 1] * e),
                     ([q - 1 if i % 2 else 0 for i in range(e)], [q - 1] * e)]
            cases += [([rng.randrange(q) for _ in range(e)],
                       [rng.randrange(q) for _ in range(e)]) for _ in range(3)]
            for a, b in cases:
                out, census = radix.multiply(a, b, q, inspect=True)
                assert integer(out, q) == integer(a, q) * integer(b, q) % q ** e
                assert census['peak_coefficient_slots'] <= census['slot_capacity']
                peaks.append(Fraction(census['peak_coefficient_slots'], census['slot_capacity']))
                checks['karatsuba_carry_and_space_witnesses'] += 1
    for invalid in (([3], [0], 3), ([], [], 3), ([0], [0, 1], 3)):
        try:
            radix.multiply(*invalid)
        except ValueError:
            checks['invalid_radix_inputs_rejected'] += 1
        else:
            raise AssertionError('Invalid radix input accepted')
    return str(max(peaks))


def check_finite_algebras(rng, checks):
    # Exhaust squarefree monic cubics over F3, all elements and all roots;
    # additionally cover extension fields of odd/even degree and mixed factors.
    polynomials = [(3, list(low) + [1]) for low in product(range(3), repeat=3)]
    polynomials += [(5, [2, 0, 1]), (7, [1, 0, 1]), (3, [1, 1, 0, 0, 1]),
                    (5, [1, 0, 0, 0, 1]), (5, [0, 4, 0, 1])]
    for q, f in polynomials:
        factored = finite.factor_squarefree(f, q, rng.getrandbits)
        if discriminant(f) % q == 0:
            assert factored['status'] == 'not-squarefree'
            checks['repeated_factor_rejections'] += 1
            continue
        assert factored['status'] == 'ok'
        assert all(irreducible_trial(factor, q) for factor in factored['factors'])
        checks['independent_irreducible_factorizations'] += 1
        d = len(f) - 1
        elements = list(product(range(q), repeat=d))
        square_preimages = {}
        for x in elements:
            square_preimages.setdefault(multiply_poly(x, x, f, q), []).append(x)
        one = (1,) + (0,) * (d - 1)
        for value in elements:
            inverses = [x for x in elements if multiply_poly(x, value, f, q) == one]
            result = finite.inverse_sqrt_components(f, value, q, rng.getrandbits)
            if not inverses:
                assert result['status'] in ('nonunit', 'nonsquare')
                checks['exhaustive_nonunit_rejections'] += 1
                continue
            expected = square_preimages.get(inverses[0], [])
            if not expected:
                assert result['status'] == 'nonsquare'
                checks['exhaustive_nonsquare_rejections'] += 1
                continue
            assert result['status'] == 'ok'
            seeds = [reduce_poly(x, f, q) for x in finite.inverse_sqrt_seeds(result, q)]
            expanded = set(seeds) | {tuple(-x % q for x in seed) for seed in seeds}
            assert expanded == set(expected)
            assert len(seeds) * 2 == len(expected)
            budget = finite.account(d, q.bit_length())
            actions = sum(budget[key] for key in ('factoring_base_field_actions',
                                                 'root_base_field_actions', 'crt_base_field_actions'))
            assert result['base_field_actions'] <= actions
            assert result['draws'] <= budget['random_coefficient_capacity'] * 128
            checks['exhaustive_seed_sets_up_to_sign'] += 1
    zero = lambda width: 0
    reject = lambda width: (1 << width) - 1
    split_f = [0, 4, 0, 1]
    assert finite.factor_squarefree(split_f, 5, zero, split_attempts=1)['status'] == 'splitting-exhausted'
    assert finite.factor_squarefree(split_f, 5, reject, draw_attempts=1)['status'] == 'sampling-exhausted'
    assert finite.inverse_sqrt_components([2, 0, 1], [1], 5, zero,
        nonsquare_attempts=1)['status'] == 'nonsquare-search-exhausted'
    checks['bounded_finite_algebra_failures'] += 3


def check_recovery(rng, checks):
    examples = []
    for bits, d in ((34, 2), (40, 3), (64, 4), (64, 5), (80, 6)):
        modulus = (1 << (bits - 1)) + 57
        while modulus % 3 == 0:
            modulus += 2
        f = construct(modulus, d)['coefficients']
        g = recovery.monic_transform(f)
        for count in (2, 6, 10):
            base = [{'a': -(8 + i % 8), 'b': 8 + (3 * i) % 8} for i in range(count // 2)]
            rows = base + base
            capacity = count + 3  # Non-power-of-two padding and unused capacity.
            result = recovery.recover(f, rows, 8, 3, rng.getrandbits, relation_capacity=capacity)
            assert result['status'] == 'ok', result
            y = tuple(integer(x, result['prime'], centered=True) for x in result['root_numerator_digits'])
            gamma = (1,) + (0,) * (d - 1)
            for row in base:
                gamma = multiply_poly(gamma, [f[-1] * row['a'], -row['b']], g)
            derivative = [i * g[i] for i in range(1, d + 1)]
            expected = multiply_poly(gamma, derivative, g)
            assert y in (expected, tuple(-x for x in expected))
            shape = result['geometry']
            assert max(abs(x).bit_length() for x in y) <= shape['root_numerator_bits']
            assert result['tested_primes'] <= shape['bad_prime_capacity'] + 1
            budget = recovery.account(d, max(map(abs, f)), f[-1], 8, 3, capacity)
            assert result['attempted_branches'] <= budget['branch_capacity']
            maximum_rings = (shape['padded_leaves'] - 1 + 2
                + budget['branch_capacity'] * (3 * len(shape['lifting_digits']) + 3))
            assert result['census']['ring_multiplications'] <= maximum_rings
            checks['known_square_recoveries_degrees_2_through_6'] += 1
            examples.append({'degree': d, 'relations': count, 'branches_tried': result['attempted_branches'],
                             'residue_factor_degrees': result['residue_factor_degrees']})
    # This unit is a square modulo 17 but not in Q(sqrt(2)). Both lift/CRT
    # branches must be rejected by the larger exact-check precision.
    f, rows = [-2, 0, 1], [{'a': 15, 'b': 14}]
    result = recovery.recover(f, rows, 4, 3, rng.getrandbits)
    # The particular residue may also be rejected before lifting; the exact
    # residue-square fixture below is selected independently to exercise it.
    q = recovery.choose_prime(f, 4)['prime']
    for a, b in product(range(8, 16), repeat=2):
        if quadratic_square_root(a, -b, -2, 0) is not None:
            continue
        residues = {multiply_poly(x, x, f, q) for x in product(range(q), repeat=2)}
        if (a % q, -b % q) in residues and (a * a - 2 * b * b) % q:
            result = recovery.recover(f, [{'a': a, 'b': b}], 4, 3, rng.getrandbits)
            assert result['status'] == 'no-exact-square-root', result
            checks['residue_squares_rejected_by_exact_check'] += 1
            break
    assert checks['residue_squares_rejected_by_exact_check']
    return examples


def actual_dependency(rng, checks):
    params, modulus = (34, 2, 12, 8), 8589934649
    character_count = characters.account(*params)['character_count']
    collected = rsa_nfs_relations.collect(modulus, *params[1:], rng.getrandbits,
                                         extra_rows=character_count)
    assert collected['status'] == 'quota-reached'
    selected = characters.construct_characters(collected['polynomial'], params[2],
                                               character_count, rng.getrandbits)
    assert selected['status'] == 'ok'
    raw = rsa_nfs_dependencies.compact_columns(collected)
    dense = [[sum(i == row for i in column) % 2 for column in raw.columns]
             for row in range(raw.rows)]
    dense += [[characters.character_bit(row['a'], row['b'], p, s) for row in collected['relations']]
              for p, s in selected['characters']]
    dependency = first_dependency(dense)
    assert dependency
    rows = [row for j, row in enumerate(collected['relations']) if dependency >> j & 1]
    f = collected['polynomial']['coefficients']
    result = recovery.recover(f, rows, params[2], params[3], rng.getrandbits,
                             relation_capacity=collected['quota'])
    assert result['status'] == 'ok', result
    g = recovery.monic_transform(f)
    delta = (1, 0)
    for row in rows:
        delta = multiply_poly(delta, [f[-1] * row['a'], -row['b']], g)
    square = quadratic_square_root(*delta, g[0], g[1])
    assert square is not None
    expected = multiply_poly(square, [g[1], 2], g)
    assert all(value.denominator == 1 for value in expected)
    y = tuple(integer(x, result['prime'], centered=True) for x in result['root_numerator_digits'])
    assert y in (expected, tuple(-x for x in expected))
    derivative_squared = multiply_poly([g[1], 2], [g[1], 2], g)
    assert multiply_poly(y, y, g) == multiply_poly(delta, derivative_squared, g)
    checks['actual_collected_dependency_recovered_without_oracle'] += 1
    return {'modulus': modulus, 'relations': len(rows), 'retained_quota': collected['quota'],
        'prime': result['prime'], 'root_digits': result['precision'],
        'verified_product_bits': max(abs(x).bit_length() for x in delta),
        'root_numerator_coefficient_bits': max(abs(x).bit_length() for x in y),
        'attempted_branches': result['attempted_branches'],
        'residue_factor_degrees': result['residue_factor_degrees'], 'census': result['census']}


def check():
    rng, checks = random.Random(2026120121), Counter()
    space_fraction = check_arithmetic(rng, checks)
    check_finite_algebras(rng, checks)
    examples = check_recovery(rng, checks)
    actual = actual_dependency(rng, checks)
    for beta in range(2, 20):
        table, _ = rsa_nfs_relations.spf_table(beta + 1)
        exact = sum(table[p] == p for p in range((1 << beta) + 1, 2 << beta))
        assert 0 < recovery.prime_interval_lower_bound(beta) <= exact
        checks['independent_prime_interval_censuses'] += 1
    stage = characters.account(3072, 8, 69, 69)
    p = capacities(3072, 8, 69, 69)
    root = recovery.account(8, p['coefficient_capacity'], p['leading_coefficient'], 69, 69,
        stage['dependency']['solver']['columns'], prior_memory_bits=stage['memory_bits'])
    combined = stage['work_bound'] + root['work_bound']
    success = Fraction(stage['conditional_square_dependency_success_lower_bound']) - Fraction(root['failure_bound'])
    checks['large_symbolic_recovery_accounts'] += 1
    files = ('crucible/attack_models/ram_radix.py', 'crucible/attack_models/ram_finite_algebra.py',
             'crucible/attack_models/rsa_nfs_square_root.py', 'scripts/check_rsa_nfs_square_root.py',
             'docs/rsa-nfs-square-root-proof.txt')
    return {'format': 'crucible-nfs-square-root-v1', 'checks': dict(checks),
        'largest_witness_arena_fraction': space_fraction, 'small_recovery_examples': examples,
        'actual_collected_dependency': actual, 'rsa3072_recovery_account': root,
        'combined_conditional_log2_work': ram.log2_int(combined),
        'combined_conditional_work_bound': combined,
        'combined_conditional_success_lower_bound': str(success),
        'combined_conditional_success_decimal': float(success),
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in files if (ROOT / name).exists()},
        'limits': ['Derived finite recovery, not independent proof review.',
                   'Small witnesses do not validate the GNFS collection/character hypotheses.',
                   'No useful-factor success or complete factoring estimate yet.']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', type=Path)
    args = parser.parse_args()
    result = check()
    if args.write:
        args.write.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'checks': result['checks'], 'actual': result['actual_collected_dependency'],
        'recovery_log2_work': result['rsa3072_recovery_account']['log2_work'],
        'combined_log2_work': result['combined_conditional_log2_work']}))


if __name__ == '__main__':
    main()
