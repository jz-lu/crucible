#!/usr/bin/env python3
"""Finite parameter search; fixed heuristic choices, no calibrated claim."""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_heuristics import yield_model
from crucible.attack_models.rsa_nfs_factor import account


def search(collection_strategy='traced'):
    results, checked, rejected, screened = [], 0, 0, 0
    for d in range(6, 12):
        for beta in range(60, 73):
            for ell in range(62, 74):
                checked += 1
                try:
                    # Necessary coarse screen only: actual enlarged quota and
                    # complete success are recomputed by the final account.
                    y = yield_model(3072, d, beta, ell, discount_bits=2)
                    if Fraction(y['conditional_shortage_bound']) >= Fraction(1, 32):
                        screened += 1
                        continue
                    item = account(3072, d, beta, ell,
                        collection_strategy=collection_strategy,
                        smoothness_probability_slack=Fraction(1, 100),
                        character_probability_slack=Fraction(1, 100))
                except ValueError:
                    rejected += 1
                    continue
                if not item['meets_half_success_target']:
                    screened += 1
                    continue
                results.append({'degree': d, 'bound_log2': beta, 'side_log2': ell,
                    'log2_work': item['log2_work'], 'log2_memory': item['log2_memory'],
                    'conditional_success_lower_bound': item['conditional_success_lower_bound'],
                    'conditional_success_decimal': item['conditional_success_decimal']})
    results.sort(key=lambda x: x['log2_work'])
    assert checked == rejected + screened + len(results)
    best = results[0]
    full = account(3072, best['degree'], best['bound_log2'], best['side_log2'],
        collection_strategy=collection_strategy,
        smoothness_probability_slack=Fraction(1, 100), character_probability_slack=Fraction(1, 100))
    names = ('scripts/search_rsa_nfs_parameters.py', 'crucible/attack_models/rsa_nfs_factor.py',
             'crucible/attack_models/rsa_nfs_characters.py', 'crucible/attack_models/rsa_nfs_dependencies.py',
             'crucible/attack_models/rsa_nfs_relations.py', 'crucible/attack_models/rsa_nfs_heuristics.py',
             'crucible/attack_models/rsa_nfs_square_root.py')
    if collection_strategy == 'selected':
        names += ('crucible/attack_models/rsa_nfs_selected_relations.py',)
    return {'format': 'crucible-finite-rsa-nfs-parameter-search-v1',
        'scope': {'modulus_bits': 3072, 'degrees_inclusive': [6, 11],
            'bound_log2_inclusive': [60, 72], 'side_log2_inclusive': [62, 73],
            'smoothness_discount_bits': 2, 'character_margin': 32, 'kernel_surplus': 32,
            'useful_exception': '1/4', 'attempts': 2,
            'smoothness_probability_slack': '1/100', 'character_probability_slack': '1/100'},
        **({'collection_strategy': collection_strategy} if collection_strategy != 'traced' else {}),
        'checked': checked, 'capacity_rejected': rejected, 'success_screened': screened,
        'accepted': len(results), 'results': results, 'best_complete_account': full,
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names},
        'limits': ['Best in this declared finite grid, not a global optimum.',
            'Every parameter choice requires its stated finite number-theory hypotheses.',
            'A parameter search neither calibrates those hypotheses nor normalizes the hardware reference.']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', type=Path, required=True)
    parser.add_argument('--collection-strategy', choices=('traced', 'selected'), default='traced')
    args = parser.parse_args()
    result = search(args.collection_strategy)
    args.write.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'checked': result['checked'], 'accepted': result['accepted'], 'best': result['results'][0]}))


if __name__ == '__main__':
    main()
