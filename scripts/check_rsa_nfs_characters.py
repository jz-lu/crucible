#!/usr/bin/env python3
"""Independent finite witnesses for character construction and packed tails."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
from itertools import product
import json
from math import isqrt, prod
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models import rsa_nfs_characters as characters
from crucible.attack_models import rsa_nfs_dependencies, rsa_nfs_relations
from crucible.attack_models.rsa_nfs_polynomial import construct
from crucible.attack_models.ram_sparse_solver import BinaryColumns, BinaryField, kernel_sample, account


def determinant(matrix):
    """Fraction-free elimination, independent of the discriminant envelope."""
    a = [list(row) for row in matrix]
    sign, previous = 1, 1
    for k in range(len(a) - 1):
        if not a[k][k]:
            pivot = next((i for i in range(k + 1, len(a)) if a[i][k]), None)
            if pivot is None:
                return 0
            a[k], a[pivot] = a[pivot], a[k]
            sign = -sign
        pivot = a[k][k]
        for i in range(k + 1, len(a)):
            for j in range(k + 1, len(a)):
                numerator = a[i][j] * pivot - a[i][k] * a[k][j]
                assert numerator % previous == 0
                a[i][j] = numerator // previous
            a[i][k] = 0
        previous = pivot
    return sign * a[-1][-1]


def discriminant(coefficients):
    d = len(coefficients) - 1
    f = coefficients[::-1]
    derivative = [i * coefficients[i] for i in range(d, 0, -1)]
    rows = [[0] * i + f + [0] * (d - 2 - i) for i in range(d - 1)]
    rows += [[0] * i + derivative + [0] * (d - 1 - i) for i in range(d)]
    value = determinant(rows)
    assert value % f[0] == 0
    return (-1) ** (d * (d - 1) // 2) * value // f[0]


def explicit_product(matrix, vector):
    output = []
    for row in matrix:
        value = 0
        for bit, coordinate in zip(row, vector):
            if bit:
                value ^= coordinate
        output.append(value)
    return output


def first_dependency(matrix):
    """Independent GF(2) elimination; not the large attack's costed solver."""
    pivots = {}
    for j in range(len(matrix[0])):
        column = sum(row[j] << i for i, row in enumerate(matrix))
        witness = 1 << j
        while column:
            top = column.bit_length() - 1
            if top not in pivots:
                pivots[top] = column, witness
                break
            value, previous = pivots[top]
            column ^= value
            witness ^= previous
        if not column:
            return witness
    return None


def rational_sqrt(value):
    if value < 0:
        return None
    a, b = isqrt(value.numerator), isqrt(value.denominator)
    return Fraction(a, b) if a * a == value.numerator and b * b == value.denominator else None


def quadratic_square_root(u, v, constant, linear):
    """Exact oracle for u+v*beta, beta^2+linear*beta+constant=0."""
    disc = linear * linear - 4 * constant
    a, b = Fraction(2 * u - linear * v, 2), Fraction(v, 2)
    norm = rational_sqrt(a * a - disc * b * b)
    if norm is None:
        return None
    for signed in (norm, -norm):
        x = rational_sqrt((a + signed) / 2)
        if x:
            y = b / (2 * x)
        elif x == 0 and b == 0:
            y = rational_sqrt(a / disc)
            if y is None:
                continue
        else:
            continue
        # x+y sqrt(disc)=(x+linear*y)+2y*beta.
        left, right = x + linear * y, 2 * y
        if (left * left - constant * right * right == u
                and 2 * left * right - linear * right * right == v):
            return left, right
    return None


def check():
    rng = random.Random(2026120119)
    checks = Counter()
    for d in range(2, 7):
        for _ in range(48):
            f = [rng.randrange(-20, 21) for _ in range(d)] + [rng.randrange(1, 12)]
            bound = characters.obstruction_bound(d, max(abs(x) for x in f), f[-1])
            assert abs(discriminant(f)) <= bound['discriminant_upper_bound']
            checks['independent_discriminants'] += 1

    # Exhaust all 2x3 dense binary matrices and every binary input vector.
    for bits in product((0, 1), repeat=6):
        dense = [list(bits[:3]), list(bits[3:])]
        for width in (1, 2):
            matrix = BinaryColumns(2, [[], [], []], dense_tail=dense, block_bits=width)
            for vector in product((0, 1), repeat=3):
                assert matrix.forward(vector) == explicit_product(dense, vector)
                checks['exhaustive_dense_forward'] += 1
            for vector in product((0, 1), repeat=2):
                assert matrix.transpose(vector) == explicit_product(list(zip(*dense)), vector)
                checks['exhaustive_dense_transpose'] += 1

    field = BinaryField(3, 0b1011)
    for c in range(1, 8):
        n, sparse_rows = 12, 2
        for width in range(1, min(c, n.bit_length()) + 1):
            dense = [[rng.randrange(2) for _ in range(n)] for _ in range(c)]
            columns = [[i for i in range(sparse_rows) if rng.randrange(2)] for _ in range(n)]
            # Include duplicate sparse labels to check cancellation with a tail.
            columns[0] += [0, 0]
            combined = [[sum(i == row for i in column) % 2 for column in columns]
                        for row in range(sparse_rows)] + dense
            hybrid = BinaryColumns(sparse_rows + c, columns, dense_tail=dense, block_bits=width)
            expanded = BinaryColumns(sparse_rows + c,
                [[i for i, row in enumerate(combined) if row[j]] for j in range(n)])
            for _ in range(8):
                x = [rng.randrange(8) for _ in range(n)]
                y = [rng.randrange(8) for _ in combined]
                assert hybrid.forward(x) == explicit_product(combined, x)
                assert hybrid.transpose(y) == explicit_product(list(zip(*combined)), y)
                d = [rng.randrange(8) for _ in combined]
                e, u, v = ([rng.randrange(8) for _ in range(n)] for _ in range(3))
                assert kernel_sample(hybrid, field, d, e, u, v) == kernel_sample(expanded, field, d, e, u, v)
                checks['hybrid_solver_equivalence'] += 1
            budget = account(len(combined), n, sum(map(len, columns)), dense_rows=c, dense_block_bits=width)
            assert budget['dense_tail']['pattern_bits'] == hybrid.dense['pattern_bits']
            assert budget['dense_tail']['forward_bound'] > 0

    # Include every possible lookup index, repeated indices and a partial block.
    for width in range(1, 7):
        n = (1 << width) + 3
        dense = [[(j >> bit) & 1 for j in range(n)] for bit in range(width)]
        dense += [[rng.randrange(2) for _ in range(n)]]
        matrix = BinaryColumns(width + 1, [[] for _ in range(n)], dense_tail=dense, block_bits=width)
        for _ in range(8):
            x, y = [rng.randrange(32) for _ in range(n)], [rng.randrange(32) for _ in dense]
            assert matrix.forward(x) == explicit_product(dense, x)
            assert matrix.transpose(y) == explicit_product(list(zip(*dense)), y)
            checks['all_bucket_indices'] += 1

    # Independently enumerate primes and roots, including simple-root filtering.
    for n, d, beta in ((16, 2, 5), (28, 3, 6), (40, 4, 7), (64, 5, 8)):
        modulus = (1 << (n - 1)) + 57
        while modulus % 3 == 0:
            modulus += 2
        polynomial = construct(modulus, d)
        expected = []
        for p in range((1 << beta) + 1, 2 << beta):
            if any(p % j == 0 for j in range(2, isqrt(p) + 1)):
                continue
            f = polynomial['coefficients']
            for s in range(p):
                if sum(value * s ** i for i, value in enumerate(f)) % p == 0:
                    if sum(i * f[i] * s ** (i - 1) for i in range(1, len(f))) % p:
                        expected.append((p, s))
        for count in (1, 3, len(expected) + 1):
            found = characters.construct_characters(polynomial, beta, count, rng.getrandbits)
            assert found['characters'] == expected[:count]
            assert found['status'] == ('ok' if len(expected) >= count else 'character-shortfall')
            checks['independent_character_searches'] += 1
        if d == 2:
            a, b, c = f[2], f[1], f[0]
            for q, s in expected:
                for x, y in product(range(-3, 4), repeat=2):
                    u, v = a * a * x * x - a * c * y * y, 2 * a * a * x * y - a * b * y * y
                    if (u + v * s) % q:
                        assert characters.character_bit(u, -v, q, s) == 0
                        checks['quadratic_square_necessity'] += 1

    repeated = {'coefficients': [1, -2, 1], 'leading_coefficient': 1}
    assert characters.construct_characters(repeated, 2, 1, rng.getrandbits)['status'] == 'character-shortfall'
    splitting = {'coefficients': [2, -3, 1], 'leading_coefficient': 1}
    assert characters.construct_characters(splitting, 2, 1, lambda w: (1 << w) - 1,
        split_attempts=1, draw_attempts=1)['status'] == 'root-finding-exhausted'
    checks['bounded_failure_paths'] += 2
    try:
        characters.character_bit(1, 1, 5, 1)
    except ValueError:
        checks['undefined_character_rejected'] += 1
    else:
        raise AssertionError('Zero character accepted')

    # Actual collector, enlarged quota, character matrix and exact quadratic
    # square oracle. Gaussian elimination is used only as an independent oracle.
    params = (34, 2, 12, 8)
    candidate = characters.account(*params)
    count = candidate['character_count']
    modulus = 8589934649
    collected = rsa_nfs_relations.collect(modulus, *params[1:], rng.getrandbits, extra_rows=count)
    assert collected['status'] == 'quota-reached', collected['status']
    assert collected['quota'] == len(collected['labels']) + count + 1
    selected = characters.construct_characters(collected['polynomial'], params[2], count, rng.getrandbits)
    assert selected['status'] == 'ok'
    hybrid = characters.matrix(collected, selected['characters'])
    raw = rsa_nfs_dependencies.compact_columns(collected)
    dense = [[sum(i == row for i in column) % 2 for column in raw.columns]
             for row in range(raw.rows)]
    for q, s in selected['characters']:
        squares = {x * x % q for x in range(1, q)}
        row = []
        for relation in collected['relations']:
            value = (relation['a'] - relation['b'] * s) % q
            assert value
            row.append(int(value not in squares))
            checks['independent_character_entries'] += 1
        dense.append(row)
    for _ in range(4):
        vector = [rng.randrange(16) for _ in collected['relations']]
        assert hybrid.forward(vector) == explicit_product(dense, vector)
        checks['actual_hybrid_products'] += 1
    dependency = first_dependency(dense)
    assert dependency
    included = [row for j, row in enumerate(collected['relations']) if dependency >> j & 1]
    assert len(included) % 2 == 0
    assert not any(explicit_product(dense, [int(dependency >> j & 1) for j in range(len(collected['relations']))]))
    f = collected['polynomial']['coefficients']
    A, constant, linear = f[-1], f[-1] * f[0], f[1]
    u, v = 1, 0
    for row in included:
        x, y = A * row['a'], -row['b']
        u, v = u * x - constant * v * y, u * y + v * x - linear * v * y
    square = quadratic_square_root(u, v, constant, linear)
    assert square is not None
    rational = prod(row['a'] - row['b'] * collected['polynomial']['m'] for row in included)
    assert isqrt(rational) ** 2 == rational
    checks['exact_quadratic_square_dependencies'] += 1
    checks['enlarged_default_quota_reached'] += 1

    profiles = [characters.account(3072, 8, 69, 69, character_margin=margin) for margin in (16, 32, 64)]
    assert all(x['dependency']['solver']['columns'] > x['dependency']['solver']['rows'] for x in profiles)
    assert all(x['conditional_square_dependency_success_decimal'] > .73 for x in profiles)
    for x in profiles:
        assert x['collection_yield']['quota_upper'] == x['dependency']['solver']['columns']
        assert x['dependency']['solver']['dense_tail']['table_entries'] * 128 <= x['dependency']['solver']['columns']
    checks['large_symbolic_accounts'] += len(profiles)
    files = ('crucible/attack_models/rsa_nfs_characters.py', 'crucible/attack_models/rsa_nfs_relations.py',
             'crucible/attack_models/rsa_nfs_dependencies.py', 'crucible/attack_models/ram_sparse_solver.py',
             'docs/rsa-nfs-characters-proof.txt', 'docs/ram-sparse-solver-proof.txt',
             'scripts/check_rsa_nfs_characters.py')
    return {'format': 'crucible-nfs-characters-v1', 'checks': dict(checks),
        'quadratic_example': {'modulus': modulus, 'parameters': params, 'character_count': count,
            'labels': len(collected['labels']), 'quota': collected['quota'],
            'dependency_relations': len(included), 'square_root_found_by_independent_oracle': True,
            'integral_product_coefficient_bits': max(abs(u).bit_length(), abs(v).bit_length()),
            'this_oracle_is_not_the_costed_general_recovery_algorithm': True},
        'illustrative_accounts': profiles,
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files},
        'limits': ['Small checks do not prove either finite GNFS heuristic.',
                   'General algebraic recovery and useful factoring success remain incomplete.']}


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--write', type=Path)
    group.add_argument('--check', type=Path)
    args = parser.parse_args()
    result = check()
    if args.write:
        args.write.write_text(json.dumps(result, indent=2) + '\n')
    if args.check:
        assert json.loads(args.check.read_text()) == result
    print(json.dumps({'checks': result['checks'], 'quadratic_example': result['quadratic_example'],
        'log2_work': [x['log2_work'] for x in result['illustrative_accounts']]}))


if __name__ == '__main__':
    main()
