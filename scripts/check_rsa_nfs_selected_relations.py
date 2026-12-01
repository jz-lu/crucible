#!/usr/bin/env python3
"""Independent division and retained-factorization equivalence checks."""
from collections import Counter
from fractions import Fraction
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models import rsa_nfs_relations as relations
from crucible.attack_models import rsa_nfs_selected_relations as selected
from crucible.attack_models import rsa_nfs_factor as factor
from crucible.attack_models import rsa_nfs_characters as characters
from crucible.attack_models.rsa_nfs_polynomial import construct


def aggregate(entries):
    counts = Counter()
    for label, exponent in entries:
        counts[label] += exponent
    return dict(counts)


def check():
    checks, rng = Counter(), random.Random(2026120131)
    for value in range(256):
        for divisor in range(1, 128):
            assert selected.short_division(value, divisor, 8, 7) == divmod(value, divisor)
            checks['exhaustive_rectangular_divisions'] += 1
    for t, k in ((1, 9), (63, 2), (1024, 67), (2048, 128), (128, 1024)):
        for _ in range(40):
            value, divisor = rng.getrandbits(t), max(1, rng.getrandbits(k))
            assert selected.short_division(value, divisor, t, k) == divmod(value, divisor)
            checks['wide_rectangular_divisions'] += 1
    cases = [(16, 2, 8, 1, None), (16, 2, 8, 2, 1),
             (28, 3, 8, 2, None), (28, 3, 9, 3, None),
             (40, 4, 9, 3, None), (64, 5, 10, 3, None),
             (28, 2, 8, 6, None), (34, 2, 9, 8, None)]
    profiles = []
    for n, d, beta, ell, limit in cases:
        modulus = (1 << (n - 1)) + 57
        while modulus % 3 == 0 or construct(modulus, d)['proper_factor'] is not None:
            modulus += 2
        kwargs = {'relation_limit': limit}
        baseline = relations.collect(modulus, d, beta, ell, random.Random(271).getrandbits, **kwargs)
        current = relations.collect(modulus, d, beta, ell, random.Random(271).getrandbits,
                                    collection_strategy='selected', **kwargs)
        costs = selected.account(n, d, beta, ell, **kwargs)
        assert current['status'] == baseline['status']
        assert current['labels'] == baseline['labels']
        assert current['quota'] == baseline['quota']
        assert len(current['relations']) == len(baseline['relations'])
        for before, after in zip(baseline['relations'], current['relations']):
            assert (before['a'], before['b']) == (after['a'], after['b'])
            for side in ('rational', 'algebraic'):
                assert aggregate(before[side]) == aggregate(after[side])
                value = (after['b'] * current['polynomial']['m'] - after['a'] if side == 'rational'
                         else sum(c * after['a'] ** i * after['b'] ** (d - i)
                                  for i, c in enumerate(current['polynomial']['coefficients'])))
                # Independent exact divisibility/product check of each output.
                for label, exponent in after[side]:
                    prime = current['labels'][label]['prime']
                    for _ in range(exponent):
                        assert value % prime == 0
                        value //= prime
                assert value == 1
                checks['independent_norm_factorizations'] += 1
            checks['identical_retained_relations'] += 1
        census, retained = current['census'], len(current['relations'])
        assert all(value == 0 for value in census['trace_entries'].values())
        assert all(value == 0 for value in census['peak_line_nodes'].values())
        counts = census['selected_factorization']
        assert counts['trial_divisions'] <= retained * costs['trial_divisions_per_relation_bound']
        assert counts['successful_divisions'] < max(1, retained * sum(costs['norm_bit_capacities'].values()))
        assert counts['label_checks'] <= retained * costs['label_checks_per_relation_bound']
        assert costs['allocated_memory_bits'] <= costs['memory_bits']
        checks[current['status']] += 1
        profiles.append({'modulus': modulus, 'degree': d, 'bound_log2': beta,
                         'side_log2': ell, 'retained': retained, 'status': current['status']})
    # Same balanced RSA fixture as the complete factoring checker: identical
    # parity columns transfer all its exact useful-functional checks unchanged.
    modulus = 100003 * 100019
    char = characters.account(modulus.bit_length(), 2, 12, 8, kernel_surplus=32)
    kwargs = {'extra_rows': char['character_count'], 'kernel_surplus': 32}
    baseline = relations.collect(modulus, 2, 12, 8, random.Random(29).getrandbits, **kwargs)
    current = relations.collect(modulus, 2, 12, 8, random.Random(29).getrandbits,
                                collection_strategy='selected', **kwargs)
    assert current['status'] == baseline['status'] == 'quota-reached'
    assert current['labels'] == baseline['labels']
    assert len(current['relations']) == len(baseline['relations'])
    for before, after in zip(baseline['relations'], current['relations']):
        assert (before['a'], before['b']) == (after['a'], after['b'])
        assert all(aggregate(before[s]) == aggregate(after[s]) for s in ('rational', 'algebraic'))
        checks['actual_rsa_identical_parity_columns'] += 1
    profiles3072 = []
    for d, beta, ell in ((8, 67, 70), (8, 69, 69), (9, 70, 70)):
        kwargs = {'smoothness_probability_slack': Fraction(1, 100),
                  'character_probability_slack': Fraction(1, 100)}
        before = factor.account(3072, d, beta, ell, **kwargs)
        after = factor.account(3072, d, beta, ell, collection_strategy='selected', **kwargs)
        assert before['conditional_success_lower_bound'] == after['conditional_success_lower_bound']
        assert before['heuristic_assumptions'] == after['heuristic_assumptions']
        assert before['memory_bits'] == after['memory_bits']
        assert after['work_bound'] == (before['work_bound']
            - after['collection_replacement']['baseline_work_bound']
            + after['collection_replacement']['work_bound'])
        checks['complete_probability_preserved'] += 1
        profiles3072.append(after)
    assert profiles3072[0]['work_bound'] < factor.account(3072, 8, 67, 70)['work_bound']
    files = ('crucible/attack_models/rsa_nfs_selected_relations.py',
        'crucible/attack_models/rsa_nfs_relations.py', 'crucible/attack_models/rsa_nfs_factor.py',
        'scripts/check_rsa_nfs_selected_relations.py', 'docs/rsa-nfs-selected-relations-proof.txt')
    return {'format': 'crucible-selected-nfs-factorizations-v1', 'checks': dict(checks),
        'profiles': profiles, 'complete_3072_bit_accounts': profiles3072,
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files},
        'limits': ['Arithmetic witnesses corroborate the derivation; not a formal proof assistant certificate.',
            'No extra number-theory hypothesis is introduced or calibrated by these checks.',
            'The full-size work remains a symbolic account, not an executed RSA factorization.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', type=Path, required=True)
    args = parser.parse_args()
    result = check()
    args.write.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'checks': result['checks'], 'log2_work': [a['log2_work'] for a in result['complete_3072_bit_accounts']]}))
