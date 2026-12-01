"""Verified NFS factor lists -> compact parity matrix -> binary dependencies.

These are integer-product dependencies. Character rows, algebraic squarehood
and square-root recovery are deliberately not asserted by this composition.
"""
from . import common as ram
from . import rsa_nfs_relations, rsa_nfs_event_screen, ram_sparse_solver


def distinct_factor_capacity(bits):
    """If 0 < x < 2^bits, its distinct prime count k has (k+1)! < 2^bits."""
    if type(bits) is not int or bits < 1:
        raise ValueError("Positive norm capacity required")
    count, factorial = 0, 1
    while factorial * (count + 2) < 1 << bits:
        count += 1
        factorial *= count + 1
    return count


def account(modulus_bits, degree, bound_log2, side_log2, *, scale=32,
            split_attempts=128, draw_attempts=128, attempts=2, extra_rows=0,
            dense_block_bits=None, kernel_surplus=1):
    collector = rsa_nfs_relations.account(modulus_bits, degree, bound_log2, side_log2,
        scale=scale, split_attempts=split_attempts, draw_attempts=draw_attempts,
        extra_rows=extra_rows, kernel_surplus=kernel_surplus)
    screen = rsa_nfs_event_screen.account(modulus_bits, degree, bound_log2, side_log2,
        scale=scale, split_attempts=split_attempts, draw_attempts=draw_attempts,
        polynomial_strategy='eisenstein')
    widths = {name: side['norm_bit_capacity'] for name, side in screen['sides'].items()}
    counts = {name: distinct_factor_capacity(bits) for name, bits in widths.items()}
    r = collector['factor_label_capacity'] + extra_rows
    n = collector['relation_quota_capacity']
    per_column = 1 + sum(counts.values())  # rational sign plus both sides
    solver = ram_sparse_solver.account(r, n, n * per_column, attempts=attempts,
        dense_rows=extra_rows, dense_block_bits=dense_block_bits)
    # Read each odd contribution, insertion-sort labels in one reused local
    # array, and cancel equal labels in a linear pass. Complexity is quadratic
    # only in the SMALL per-relation list bound, never in the matrix dimension.
    length = 1 + sum(widths.values())
    row_bits = max(1, r.bit_length())
    stride = 1 << (row_bits - 1).bit_length()
    scratch = 2 * length * stride + 128 * (max(widths.values()) + row_bits + 1)
    a = 8 + (collector['memory_bits'] + solver['memory_bits'] + scratch).bit_length()
    preparation = n * (length * length * 128 * (a + row_bits + 1)
        + 128 * (length + per_column + 1) * (a + row_bits + 1))
    # The negative rational sign follows from m>=6d and the prescribed box;
    # it is a charged constant write. Public factorial certificates can also
    # be constructed and checked within this setup allowance.
    preparation += 2 * sum(widths.values()) * ram.mul_bits(max(widths.values()) + 1)
    preparation += 256 * (n + r + 1) * (a + 1)
    solver_work = preparation + solver['work_bound']
    work = collector['work_bound'] + solver_work
    memory = collector['memory_bits'] + solver['memory_bits'] + scratch
    return {'model_id': ram.MODEL_ID, 'kind': 'nfs-collection-and-integer-parity-dependencies',
        'status': 'derived-stage-composition; not independently reviewed',
        'parameters': collector['parameters'], 'norm_bit_capacities': widths,
        'distinct_prime_capacities': counts, 'nonzeros_per_column_bound': per_column,
        'uncompacted_list_capacity': length, 'matrix_preparation_bound': preparation,
        'matrix_preparation_address_bits': a, 'matrix_preparation_scratch_bits': scratch,
        'solver': solver, 'collection_work_bound': collector['work_bound'],
        'dependency_work_bound': solver_work, 'log2_dependency_work': ram.log2_int(solver_work),
        'work_bound': work, 'log2_work': ram.log2_int(work),
        'memory_bits': memory, 'log2_memory': ram.log2_int(memory),
        'dependency_success_given_collection': solver['nonzero_dependency_success_lower_bound'],
        'collection_success': 'Requires the separately stated finite smoothness hypothesis and root-success account.',
        'complete_attack': False,
        'limits': [('Dense tail allocation and products are charged; the caller must construct and justify its extra rows.'
                    if extra_rows else 'The matrix currently has sign/prime/root parity rows, not the additional quadratic characters.'),
            'An integer norm-square dependency does not yet imply an algebraic square or a useful factor.',
            'All factor-base rows retain their unconditional capacity; no mean-root-count heuristic is used.']}


def compact_columns(collection, *, dense_tail=(), block_bits=None):
    """Witness of bounded insertion sort and XOR duplicate cancellation."""
    labels, relations = collection['labels'], collection['relations']
    columns = []
    for relation in relations:
        if relation['a'] - relation['b'] * collection['polynomial']['m'] >= 0:
            raise ValueError("Expected the proved negative rational sign")
        values = [0]
        for side in ('rational', 'algebraic'):
            for label, exponent in relation[side]:
                if exponent & 1:
                    values.append(label)
        for i in range(1, len(values)):
            value, j = values[i], i
            while j and values[j - 1] > value:
                values[j] = values[j - 1]
                j -= 1
            values[j] = value
        compact, at = [], 0
        while at < len(values):
            following = at + 1
            while following < len(values) and values[following] == values[at]:
                following += 1
            if (following - at) & 1:
                compact.append(values[at])
            at = following
        columns.append(compact)
    return ram_sparse_solver.BinaryColumns(len(labels) + len(dense_tail), columns,
        dense_tail=dense_tail, block_bits=block_bits)
