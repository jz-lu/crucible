#!/usr/bin/env python3
"""Independent small algebra/gate witnesses for the finite kernel sampler."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.ram_sparse_solver import (
    BinaryColumns, BinaryField, account, construct_field, field_account,
    irreducible, kernel_sample, kernel_attempts, minimal_polynomial)
from crucible.attack_models.rsa_nfs_relations import account as relation_account, collect
from crucible.attack_models.common import log2_int
from crucible.attack_models import rsa_nfs_dependencies


def gate_multiply(left, right, modulus, degree):
    """Explicit AND/XOR convolution and conditional reduction, fixed lanes."""
    s, operations = degree, 2 * degree
    out = [0] * (2 * s)
    for i in range(s):
        for j in range(s):
            partial = ((left >> i) & 1) & ((right >> j) & 1)
            out[i + j] ^= partial
            operations += 2
    for i in range(2 * s - 2, s - 1, -1):
        leading = out[i]
        for j in range(s):
            out[i - s + j] ^= leading & ((modulus >> j) & 1)
            operations += 2
        out[i] = 0
        operations += 1
    # Include operand input and result output transfers.
    operations += 3 * s
    return sum(bit << i for i, bit in enumerate(out[:s])), operations


def oracle_mul(left, right, modulus):
    """Russian-peasant field multiplication; independent of convolution."""
    degree = modulus.bit_length() - 1
    value = 0
    while right:
        if right & 1:
            value ^= left
        right >>= 1
        left <<= 1
        if left >> degree:
            left ^= modulus
    return value


def power(value, exponent, modulus):
    result = 1
    while exponent:
        if exponent & 1:
            result = oracle_mul(result, value, modulus)
        value = oracle_mul(value, value, modulus)
        exponent >>= 1
    return result


def rref(matrix, modulus):
    rows = [list(row) for row in matrix]
    if not rows:
        return rows, []
    pivots, at = [], 0
    for column in range(len(rows[0])):
        pivot = next((i for i in range(at, len(rows)) if rows[i][column]), None)
        if pivot is None:
            continue
        rows[at], rows[pivot] = rows[pivot], rows[at]
        inverse = power(rows[at][column], (1 << (modulus.bit_length() - 1)) - 2, modulus)
        rows[at] = [oracle_mul(x, inverse, modulus) for x in rows[at]]
        for i in range(len(rows)):
            if i != at and rows[i][column]:
                factor = rows[i][column]
                rows[i] = [x ^ oracle_mul(factor, y, modulus) for x, y in zip(rows[i], rows[at])]
        pivots.append(column); at += 1
        if at == len(rows):
            break
    return rows, pivots


def matvec(matrix, vector, modulus):
    output = []
    for row in matrix:
        total = 0
        for left, right in zip(row, vector):
            total ^= oracle_mul(left, right, modulus)
        output.append(total)
    return output


def matmul(left, right, modulus):
    columns = list(zip(*right))
    return [list(row) for row in zip(*(matvec(left, col, modulus) for col in columns))]


def dense_operator(matrix, d, e, modulus):
    n = len(matrix[0])
    output = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            for k, row in enumerate(matrix):
                if row[i] and row[j]:
                    output[i][j] ^= oracle_mul(d[k], e[j], modulus)
    return output


def projection_matrix(matrix, modulus):
    """Independent dense decomposition into image and kernel, or None."""
    n = len(matrix)
    reduced, pivots = rref(matrix, modulus)
    free = [j for j in range(n) if j not in pivots]
    kernel = []
    for column in free:
        vector = [0] * n; vector[column] = 1
        for i, pivot in enumerate(pivots):
            vector[pivot] = reduced[i][column]
        kernel.append(vector)
    basis = [[row[j] for row in matrix] for j in pivots] + kernel
    augmented = [list(row) + [int(i == j) for j in range(n)]
        for i, row in enumerate(zip(*basis))]
    inverse, positions = rref(augmented, modulus)
    if positions[:n] != list(range(n)):
        return None
    inverse = [row[n:] for row in inverse]
    output = [[0] * n for _ in range(n)]
    for i, vector in enumerate(kernel, start=len(pivots)):
        for row in range(n):
            for col in range(n):
                output[row][col] ^= oracle_mul(vector[row], inverse[i][col], modulus)
    return output


def dense_minimal_polynomial(matrix, seed, modulus):
    """First Krylov linear dependence via independent dense elimination."""
    n, basis, current = len(seed), [], list(seed)
    for degree in range(n + 1):
        augmented = [[basis[j][i] for j in range(degree)] + [current[i]] for i in range(n)]
        reduced, pivots = rref(augmented, modulus)
        if degree not in pivots:
            coefficients = [0] * degree
            for i, pivot in enumerate(pivots):
                coefficients[pivot] = reduced[i][-1]
            return coefficients + [1]
        basis.append(current)
        current = matvec(matrix, current, modulus)
    raise AssertionError("Cayley-Hamilton failed in the independent oracle")


def binary_columns(dense):
    return BinaryColumns(len(dense), [[i for i, row in enumerate(dense) if row[j]]
        for j in range(len(dense[0]))])


def check():
    rng, checks = random.Random(20261201), Counter()
    worst_gate_fraction = 0
    # Independent exhaustive polynomial factor trial, including repeated factors.
    for s in range(1, 8):
        count = 0
        for f in range(1 << s, 2 << s):
            reducible = False
            for d in range(1, s // 2 + 1):
                for g in range(1 << d, 2 << d):
                    value = f
                    for shift in range(s - d, -1, -1):
                        if value & (1 << (d + shift)):
                            value ^= g << shift
                    reducible |= value == 0
            assert irreducible(f, s) == (not reducible)
            count += not reducible; checks['polynomial_candidates'] += 1
        assert Fraction(count, 1 << s) >= Fraction(1, 2 * s)
    for s in (1, 2, 3, 4, 7, 8, 15, 32, 75):
        field = construct_field(s, rng.getrandbits)
        assert field is not None
        for _ in range(48):
            left, right = rng.getrandbits(s), rng.getrandbits(s)
            value, gates = gate_multiply(left, right, field.modulus, s)
            assert value == oracle_mul(left, right, field.modulus) == field.mul(left, right)
            assert gates <= field_account(s)['multiply_bits']
            worst_gate_fraction = max(worst_gate_fraction, gates / field_account(s)['multiply_bits'])
            if left:
                assert oracle_mul(left, field.inv(left), field.modulus) == 1
            checks['bit_multiplier_cases'] += 1
    assert construct_field(2, lambda _s: 0, failure_bits=2) is None
    checks['bounded_field_exhaustions'] += 1
    calls = []
    def empty_tape(width):
        calls.append(width)
        return 0
    assert list(kernel_attempts(BinaryColumns(1, [[], []]), empty_tape, field_failure_bits=2)) == [None]
    assert len(calls) == 2 * 8 * 2
    generated = list(kernel_attempts(BinaryColumns(1, [[0], [0]]), rng.getrandbits))
    assert len(generated) == 2
    assert all(v is None or v[0] == v[1] for v in generated)
    checks['bounded_attempt_drivers'] += 2

    # Exhaust all 1x2 binary matrices and all GF(4) D/E choices. On every
    # good preconditioner, exhaust v and u and compare with the independent
    # uniform-kernel projection, not with this algorithm's own recurrence.
    f, q = 7, 4
    exhaustive_mismatches, exhaustive_pairs, good_preconditioners = 0, 0, 0
    for bits in product(range(2), repeat=2):
        dense = [list(bits)]; rank = int(any(bits))
        bad_polynomial = bad_combined = 0
        for d0, e0, e1 in product(range(q), repeat=3):
            d, e = [d0], [e0, e1]
            a = dense_operator(dense, d, e, f)
            arank = len(rref(a, f)[1]); a2rank = len(rref(matmul(a, a, f), f)[1])
            bad = arank != rank or a2rank != rank
            bad_polynomial += bad
            bad_combined += bad or not all(e)
            if bad or not all(e):
                continue
            good_preconditioners += 1
            projection = projection_matrix(a, f)
            assert projection is not None
            ideal_histogram = Counter()
            for v in product(range(q), repeat=2):
                projected = matvec(projection, v, f)
                ideal = tuple(oracle_mul(x, scale, f) & 1 for x, scale in zip(projected, e))
                ideal_histogram[ideal] += 1
                assert not any(matvec(dense, ideal, f))
                mismatches = 0
                minimal = dense_minimal_polynomial(a, v, f)
                for u in product(range(q), repeat=2):
                    matrix, field = binary_columns(dense), BinaryField(2, f)
                    result = kernel_sample(matrix, field, d, e, u, v)
                    if result is not None:
                        assert not any(matrix.forward(result))
                    mismatches += result is None or tuple(result) != ideal
                    # Product-call cap includes one final verification.
                    assert matrix.counts['forward'] <= 3 * 2 + 2
                    assert matrix.counts['transpose'] <= 3 * 2
                    checks['exhaustive_solver_draws'] += 1
                assert Fraction(mismatches, q ** 2) <= Fraction(len(minimal) - 1, q)
                exhaustive_mismatches += mismatches; exhaustive_pairs += q ** 2
            assert set(ideal_histogram.values()) == {q ** 2 // (1 << (2 - rank))}
        assert Fraction(bad_polynomial, q ** 3) <= Fraction(2 * rank, q)
        assert Fraction(bad_combined, q ** 3) <= min(1, Fraction(2 * rank + 2, q))
        checks['exhaustive_preconditioners'] += q ** 3

    profiles = []
    for r, n in ((1, 2), (2, 3), (3, 5), (4, 6), (7, 8), (8, 12)):
        field = construct_field((128 * n - 1).bit_length(), rng.getrandbits)
        q = 1 << field.degree
        outcomes = Counter()
        for case in range(48):
            dense = [[rng.randrange(2) for _ in range(n)] for _ in range(r)]
            if case % 4 == 0:
                dense[-1] = [0] * n
            if case % 7 == 0 and r > 1:
                dense[-1] = list(dense[0])
            matrix = binary_columns(dense)
            # Representation duplicates cancel without a uniqueness promise.
            if case % 5 == 0:
                cols = [list(col) for col in matrix.columns]
                cols[0] += [0, 0]
                matrix = BinaryColumns(r, cols)
            d, e, u, v = [[rng.randrange(q) for _ in range(k)] for k in (r, n, n, n)]
            a = dense_operator(dense, d, e, field.modulus)
            projection = projection_matrix(a, field.modulus)
            before = field.counts.copy()
            result = kernel_sample(matrix, field, d, e, u, v)
            if result is None:
                outcomes['explicit_failure'] += 1
            else:
                assert not any(matvec(dense, result, field.modulus))
                outcomes['nonzero' if any(result) else 'zero'] += 1
            if projection is not None and all(e) and len(rref(a, field.modulus)[1]) == len(rref(dense, field.modulus)[1]):
                ideal = [oracle_mul(x, scale, field.modulus) & 1
                    for x, scale in zip(matvec(projection, v, field.modulus), e)]
                if result != ideal:
                    outcomes['coupling_mismatch'] += 1
            assert matrix.counts['forward'] <= 3 * n + 1
            assert matrix.counts['transpose'] <= 3 * n
            predicted = account(r, n, sum(map(len, matrix.columns)), field_bits=field.degree)
            raw_arithmetic = (field.counts['mul'] - before['mul']) * predicted['field_arithmetic']['multiply_bits']
            raw_arithmetic += (field.counts['add'] - before['add']) * field.degree
            assert raw_arithmetic < predicted['one_attempt_bound']
            checks['random_solver_draws'] += 1
        profiles.append({'rows': r, 'columns': n, 'field_bits': field.degree, 'outcomes': dict(outcomes)})

    # Independent recurrence test from arbitrary dense Krylov systems,
    # including nilpotent (non-semisimple) and zero constant coefficients.
    for n in range(1, 8):
        field = BinaryField(3, 11)
        for case in range(24):
            a = [[rng.randrange(8) for _ in range(n)] for _ in range(n)]
            if case % 4 == 0:
                a = [[int(j == i + 1) for j in range(n)] for i in range(n)]
            v = [rng.randrange(8) for _ in range(n)]
            minimal = dense_minimal_polynomial(a, v, 11)
            for _ in range(4):
                u = [rng.randrange(8) for _ in range(n)]
                current, sequence = v, []
                for i in range(4 * n):
                    sequence.append(matvec([u], current, 11)[0])
                    current = matvec(a, current, 11)
                observed = minimal_polynomial(sequence[:2 * n], field, n)
                assert len(observed) <= len(minimal)
                for start in range(4 * n - len(observed) + 1):
                    assert matvec([observed], sequence[start:start + len(observed)], 11) == [0]
                checks['recurrence_cases'] += 1

    substitutions, compact_substitutions = [], []
    for degree, beta in ((8, 68), (8, 69), (9, 70)):
        relations = relation_account(3072, degree, beta, beta)
        result = account(relations['factor_label_capacity'], relations['relation_quota_capacity'],
            relations['output_entry_capacity'])
        result['collection_parameters'] = {'modulus_bits': 3072, 'degree': degree, 'bound_log2': beta, 'side_log2': beta}
        result['collection_plus_solver_work_bound'] = relations['work_bound'] + result['work_bound']
        result['collection_plus_solver_log2_work'] = log2_int(result['collection_plus_solver_work_bound'])
        substitutions.append(result)
        compact_substitutions.append(rsa_nfs_dependencies.account(3072, degree, beta, beta))
    # Factorial certificates are independently checked against exact small
    # prime factor counts, and duplicate parity compaction against bit masks.
    for value in range(1, 4096):
        remaining, count = value, 0
        for divisor in range(2, value + 1):
            if divisor * divisor > remaining:
                break
            if remaining % divisor == 0:
                count += 1
                while remaining % divisor == 0:
                    remaining //= divisor
        if remaining > 1:
            count += 1
        assert count <= rsa_nfs_dependencies.distinct_factor_capacity(value.bit_length())
        checks['distinct_factor_integers'] += 1
    for _ in range(128):
        r = rng.randrange(2, 12)
        relation = {'a': 3, 'b': 2,
            **{side: [(rng.randrange(1, r), rng.randrange(1, 8)) for _ in range(20)]
                for side in ('rational', 'algebraic')}}
        collection = {'labels': list(range(r)), 'relations': [relation], 'polynomial': {'m': 12}}
        compact = rsa_nfs_dependencies.compact_columns(collection)
        mask = 1
        for side in ('rational', 'algebraic'):
            for label, exponent in relation[side]:
                mask ^= (exponent & 1) << label
        assert compact.columns[0] == tuple(i for i in range(r) if mask >> i & 1)
        checks['parity_compaction_cases'] += 1
    collection = collect(8589934649, 2, 12, 8, random.Random(20261201).getrandbits)
    assert collection['status'] == 'quota-reached'
    matrix = rsa_nfs_dependencies.compact_columns(collection)
    compact_bound = rsa_nfs_dependencies.account(34, 2, 12, 8)
    assert matrix.size > matrix.rows
    for relation, column in zip(collection['relations'], matrix.columns):
        mask = 1
        for side in ('rational', 'algebraic'):
            for label, exponent in relation[side]:
                mask ^= (exponent & 1) << label
        assert sum(1 << i for i in column) == mask
        assert len(column) <= compact_bound['nonzeros_per_column_bound']
        checks['actual_collected_columns'] += 1
    for exponent in (8, 32, 128, 256):
        n = 1 << exponent
        result = account(n - 1, n, 1000 * n)
        assert Fraction(result['nonzero_dependency_success_lower_bound']) > Fraction(2, 3)
        checks['large_symbolic_accounts'] += 1
    return {'format': 'crucible-binary-kernel-sampler-v1', 'checks': dict(checks),
        'maximum_bit_multiplier_budget_fraction': worst_gate_fraction,
        'good_exhaustive_preconditioners': good_preconditioners,
        'exhaustive_coupling_mismatches': exhaustive_mismatches,
        'exhaustive_coupling_pairs': exhaustive_pairs,
        'random_profiles': profiles, 'illustrative_3072_bit_stage_accounts': substitutions,
        'compact_collection_and_dependency_accounts': compact_substitutions}


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--write', type=Path)
    group.add_argument('--check', type=Path)
    args = parser.parse_args()
    report = check()
    raw = json.dumps(report, indent=2) + '\n'
    if args.write:
        args.write.write_text(raw)
    if args.check:
        assert json.loads(args.check.read_text()) == report, 'Recorded evidence differs'
    print(json.dumps({'checks': report['checks'], 'stage_log2_work':
        [x['log2_work'] for x in report['illustrative_3072_bit_stage_accounts']],
        'compact_collection_and_dependency_log2_work':
        [x['log2_work'] for x in report['compact_collection_and_dependency_accounts']]}))


if __name__ == '__main__':
    main()
