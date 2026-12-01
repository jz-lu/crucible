"""Exact per-configuration GNFS accounts for the RSA graph.

No interpolation or asymptotic cost is plotted. A cheap deterministic search
orders candidates, then the full finite account decides every retained point.
The original trial-division catalogue remains an independently pinned fallback.
"""
from copy import deepcopy
from fractions import Fraction
from functools import lru_cache
from math import log

from . import common as ram
from . import rsa_nfs_factor, rsa_nfs_characters, rsa_nfs_heuristics
from .rsa_nfs_polynomial import capacities
from .rsa_nfs_screen import prime_bin_capacity

MODEL_ID = 'ram-rsa-kdf3-gnfs-conditional-v1'
PRIMITIVE_CUTOFFS = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31)
PREMISES = (
    {'id': 'gnfs-smooth-tail-with-slack-v2', 'title': 'Enough smooth relations',
     'summary': 'The finite smoothness-shortage probability is at most the stated binomial comparison plus 1/100.'},
    {'id': 'gnfs-finite-character-separation-with-slack-v1', 'title': 'Separating quadratic characters',
     'summary': 'The selected characters are unavailable or fail to separate square classes with probability at most 2^-32 + 1/100.'},
    {'id': 'gnfs-nontrivial-useful-functional-v1', 'title': 'A useful dependency exists',
     'summary': 'Keys with sufficient relations and separating characters but no useful kernel vector have probability at most 1/4.'},
    {'id': 'rsa-issued-key-validity-v1', 'title': 'Valid issued RSA keys',
     'summary': 'After successful key generation, the probability of an invalid prime factorization or inverse relation is at most 2^-128.'},
)

SOURCE_PATHS = frozenset({
    'crucible/rsa_v5.py', 'crucible/attack_models/rsa_standard.py',
    'crucible/attack_models/common.py', 'scripts/check_rsa_v5_attack.py',
    'crucible/attack_models/rsa_nfs_curve.py', 'scripts/build_rsa_nfs_curves.py',
    *('crucible/attack_models/' + name + '.py' for name in (
        'rsa_nfs_factor', 'rsa_nfs_characters', 'rsa_nfs_dependencies',
        'rsa_nfs_heuristics', 'rsa_nfs_relations', 'rsa_nfs_selected_relations',
        'rsa_nfs_polynomial', 'rsa_nfs_event_screen', 'rsa_nfs_screen', 'rsa_nfs_sieve',
        'rsa_nfs_square_root', 'ram_sparse_solver', 'ram_poly_roots',
        'ram_finite_algebra', 'ram_radix', 'ram_sieve', 'ram_valuation_sieve',
        'ram_lattice_sieve')),
})


@lru_cache(maxsize=128)
def primitive_certificate(ell):
    """Choose the strongest already proved CRT/tail bound, including small L."""
    return max((rsa_nfs_heuristics.primitive_count_lower(ell, cutoff=cutoff), cutoff)
               for cutoff in PRIMITIVE_CUTOFFS)


@lru_cache(maxsize=128)
def prime_capacity(beta):
    return sum(prime_bin_capacity(j) for j in range(1, beta))


def finite_yield(n, d, beta, ell):
    polynomial = capacities(n, d, beta, ell)
    obstruction = rsa_nfs_characters.obstruction_bound(d,
        polynomial['coefficient_capacity'], polynomial['leading_coefficient'])
    quota = (d + 1) * prime_capacity(beta) + 3 + obstruction['dimension_upper_bound'] + 32 + 32
    trials, cutoff = primitive_certificate(ell)
    rational = rsa_nfs_heuristics.dickman_bounds(polynomial['rational_bits'], beta)[0]
    algebraic = rsa_nfs_heuristics.dickman_bounds(polynomial['algebraic_bits'], beta)[0]
    density = rational * algebraic / 4
    mean = trials * density
    shortage = min(Fraction(1), mean / (mean - quota) ** 2) if mean > quota else Fraction(1)
    return {'primitive_trials_lower': trials, 'primitive_cutoff': cutoff,
        'quota_upper': quota, 'joint_density_lower_in_model': str(density),
        'mean_lower_in_model': str(mean), 'conditional_shortage_bound': str(shortage)}


def account(n, d, beta, ell, *, collection_strategy='selected'):
    """Compose the same algorithm with any proved primitive-count certificate.

    Only the analytic count certificate changes; it never changes the selected
    pairs, the quota or the executing collector. Small cutoffs are essential
    when a whole CRT period through 31 would not fit in the box.
    """
    value = rsa_nfs_factor.account(n, d, beta, ell,
        collection_strategy=collection_strategy,
        smoothness_probability_slack=Fraction(1, 100),
        character_probability_slack=Fraction(1, 100))
    refined = finite_yield(n, d, beta, ell)
    character = value['character_stage']
    previous = character['collection_yield']
    assert previous['quota_upper'] == refined['quota_upper']
    assert previous['joint_density_lower_in_model'] == refined['joint_density_lower_in_model']
    previous.update(refined)
    previous['parameters']['primitive_cutoff'] = refined['primitive_cutoff']
    previous['hypothesis_id'] = 'gnfs-smooth-tail-with-slack-v2'
    previous['log2_mean_lower_in_model'] = rsa_nfs_heuristics._log(Fraction(refined['mean_lower_in_model']))
    previous['log2_mean_over_quota'] = rsa_nfs_heuristics._log(
        Fraction(refined['mean_lower_in_model']) / refined['quota_upper'])
    previous['log2_conditional_shortage_bound'] = rsa_nfs_heuristics._log(
        Fraction(refined['conditional_shortage_bound']))
    failure = (Fraction(character['assumed_character_failure_bound'])
        + Fraction(character['combined_proved_root_failure_bound'])
        + Fraction(refined['conditional_shortage_bound']) + Fraction(1, 50))
    conditional = max(Fraction(0), Fraction(3, 4) * Fraction(value['good_key_bounded_success_lower_bound']) - failure)
    # The construction's existing validity premise transfers the valid-key
    # result to fresh issued instances. Its tiny loss is included explicitly.
    issued = (1 - Fraction(1, 1 << 128)) * conditional
    value.update(valid_key_success_lower_bound=str(conditional),
        issued_key_validity_failure_bound=str(Fraction(1, 1 << 128)),
        conditional_success_lower_bound=str(issued), conditional_success_decimal=float(issued),
        meets_half_success_target=issued >= Fraction(1, 2),
        heuristic_assumptions=[p['id'] for p in PREMISES])
    value['parameters']['primitive_cutoff'] = refined['primitive_cutoff']
    # Do not expose the old stricter intermediate success claim as if it had
    # been established by the new relaxed premises.
    character.pop('conditional_square_dependency_success_lower_bound', None)
    character.pop('conditional_square_dependency_success_decimal', None)
    character['success_scope'] = 'Use the complete graph composition and its explicit slacks.'
    return value


def search_profile(n, *, exact_candidates=24):
    """Public finite design search, never an attack-side unpriced search."""
    if n < 96:
        return None, {'coarse_candidates': 0, 'complete_candidates': 0, 'reason': 'Retain the elementary small-instance bound.'}
    scale = (n / 3072) ** (1 / 3) * (log(n) / log(3072)) ** (2 / 3)
    center_d = round(8 * ((n / log(n)) / (3072 / log(3072))) ** (1 / 3))
    center_b, center_l = round(67 * scale), round(70 * scale)
    candidates = []
    ranges = {'degree': [max(2, center_d - 2), min(11, center_d + 2)],
        'bound_log2': [max(4, center_b - 6), min(n // 2 - 2, center_b + 6)],
        'side_log2': [max(3, center_l - 6), center_l + 6]}
    checked = 0
    for d in range(ranges['degree'][0], ranges['degree'][1] + 1):
        for beta in range(ranges['bound_log2'][0], ranges['bound_log2'][1] + 1):
            for ell in range(ranges['side_log2'][0], ranges['side_log2'][1] + 1):
                checked += 1
                try:
                    y = finite_yield(n, d, beta, ell)
                except ValueError:
                    continue
                if Fraction(y['conditional_shortage_bound']) >= Fraction(1, 32):
                    continue
                # Ranking only. This number is NEVER a plotted bound.
                proxy = (d + 1) * (1 << (2 * ell + 11)) + y['quota_upper'] ** 2 * (1 << 23)
                candidates.append((proxy, d, beta, ell))
    choices = [(d, b, l) for _, d, b, l in sorted(candidates)[:exact_candidates]]
    if n == 3072 and (8, 67, 70) not in choices:
        choices.append((8, 67, 70))  # preserve the already checked endpoint
    results, attempted = [], 0
    for d, beta, ell in choices:
        for strategy in ('selected', 'traced'):
            attempted += 1
            try:
                value = account(n, d, beta, ell, collection_strategy=strategy)
            except ValueError:
                continue
            if value['meets_half_success_target']:
                results.append(value)
    best = min(results, key=lambda x: x['work_bound']) if results else None
    return best, {'ranges_inclusive': ranges, 'coarse_candidates': checked,
        'yield_eligible': len(candidates), 'complete_candidates': attempted,
        'success_eligible': len(results), 'ranking_is_not_an_attack_bound': True,
        'global_optimum_claimed': False}


def point(manifest, value):
    from .catalogue import digest
    c = value['character_stage']
    breakdown = {'relation_collection': c['dependency']['collection_work_bound'],
        'matrix_preparation_and_solver': c['dependency']['dependency_work_bound'],
        'characters': c['character_setup_bound'] + c['character_matrix_build_bound'],
        'algebraic_recovery': value['parameters']['attempts'] * value['square_root_stage_per_attempt']['work_bound'],
        'factor_finishing': value['parameters']['attempts'] * value['factor_finish_per_attempt']['work_bound'],
        'kem_finishing': value['kem_finish']['work_bound']}
    assert sum(breakdown.values()) == value['work_bound']
    return {'profile_id': manifest['id'], 'manifest_sha256': digest(manifest),
        'model_id': MODEL_ID, 'computation_model_id': ram.MODEL_ID,
        'modulus_bits': manifest['parameter_bits'], 'parameters': value['parameters'],
        'work_bound': str(value['work_bound']), 'bits': value['log2_work'],
        'memory_bits': str(value['memory_bits']), 'memory_log2_bits': value['log2_memory'],
        'breakdown': {k: str(v) for k, v in breakdown.items()},
        'assumptions': deepcopy(list(PREMISES)), 'success_lower_bound': '1/2',
        'analysis_success_statement': value['conditional_success_lower_bound'],
        'analysis_success_decimal': value['conditional_success_decimal'],
        'success_status': 'conditional-on-explicit-finite-gnfs-and-key-validity-premises',
        'finite_yield': {key: value['character_stage']['collection_yield'][key] for key in
            ('primitive_trials_lower', 'primitive_cutoff', 'quota_upper', 'joint_density_lower_in_model',
             'mean_lower_in_model', 'conditional_shortage_bound')},
        'proved_solver_coupling_error': value['character_stage']['dependency']['solver']['coupling_error_per_attempt'],
        'good_key_bounded_success_lower_bound': value['good_key_bounded_success_lower_bound'],
        'proved_setup_root_failure_bound': c['combined_proved_root_failure_bound'],
        'valid_key_success_lower_bound': value['valid_key_success_lower_bound'],
        'issued_key_validity_failure_bound': value['issued_key_validity_failure_bound']}
