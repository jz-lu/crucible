"""Conditional complete RSA-KEM recovery via the finite NFS construction.

Smoothness, character separation and nontriviality of the useful-dependency
functional are explicitly assumed. The half-kernel success consequence,
bounded retries, modular reconstruction and KEM finish are derived separately.
This is not a calibrated best-known estimate or an adopted website curve.
"""
from __future__ import annotations

from fractions import Fraction
import hashlib
from math import gcd

from . import common as ram
from . import rsa_nfs_characters, rsa_nfs_relations, rsa_nfs_square_root
from .ram_sparse_solver import kernel_attempts
from .rsa_nfs_polynomial import capacities
from .. import rsa_v5


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError('Invalid RSA factor-recovery capacity')
    return value


def _stride(value):
    return 1 << (value - 1).bit_length()


def finish_account(modulus_bits, degree, bound_log2, side_log2, relation_capacity,
                   label_capacity, rational_norm_bits, coefficient_bits, root_digits,
                   *, address_bits):
    """One rational partner, streamed algebraic image and two Euclidean gcds."""
    n, d, beta, ell, columns, rows, norm, c, e, a = map(_integer,
        (modulus_bits, degree, bound_log2, side_log2, relation_capacity,
         label_capacity, rational_norm_bits, coefficient_bits, root_digits, address_bits))
    total_bits = (columns * norm).bit_length()
    width = max(n, (d + 1) * c + d.bit_length() + 2, beta + 2)
    aggregation = columns * norm * 128 * (a + total_bits + norm.bit_length() + 1)
    aggregation += 256 * (columns + rows + 1) * (a + ell + total_bits + 1)
    powers = rows * (ram.pow_mod(n, total_bits) + ram.mul_mod(n) + 128 * (a + n + total_bits + 1))
    image = d * e * (ram.mul_mod(n) + ram.mod_add(n) + 128 * (a + n + beta + 2))
    image += ram.pow_mod(n, e.bit_length()) + (3 * d + 8) * ram.mul_mod(n)
    image += (d + 1) * ram.divmod_bits(width) + ram.pow_mod(n, columns.bit_length())
    image += 256 * (d + 1) * (width + a + n + 1)
    # Every two Euclidean divisions decrease the larger remainder by >=2.
    gcd_work = 2 * (2 * n + 2) * (ram.divmod_bits(n) + 128 * (a + n + 1))
    verification = 4 * ram.mul_mod(n) + 4 * ram.divmod_bits(n) + 256 * (a + n + 1)
    memory = rows * _stride(total_bits) + columns * (2 * _stride(ell + 1) + 1)
    memory += 512 * (width + a + n + total_bits + d + 1)
    work = aggregation + powers + image + gcd_work + verification + 8 * memory
    return {'kind': 'nfs-rational-partner-and-proper-factor', 'address_bits': a,
        'exponent_sum_bits': total_bits, 'aggregation_bound': aggregation,
        'rational_square_root_bound': powers, 'algebraic_image_bound': image,
        'gcd_bound': gcd_work, 'verification_bound': verification,
        'work_bound': work, 'log2_work': ram.log2_int(work), 'memory_bits': memory,
        'heuristic_assumptions': []}


def kem_finish_account(modulus_bits):
    n = _integer(modulus_bits)
    width = (n + 7) // 8
    costs = {
        'private_exponent': 3 * ram.divmod_bits(n + 17) + 2 * ram.mul_bits(n + 17)
            + ram.pow_mod(17, 17) + 8 * ram.add_bits(n + 17),
        'inversion_and_verification': ram.pow_mod(n, n) + ram.pow_mod(n, 17),
        'kdf3_sha256': ram.sha256(width + 4),
        'input_output_and_control': 8 * (4 * width + 7 + 32) + 64 * (n + 18) ** 2,
    }
    return {'work_bound': sum(costs.values()), 'memory_bits': 256 * (n + 18) + 16384,
            'breakdown': costs, 'conditional_success': '1'}


def account(modulus_bits, degree, bound_log2, side_log2, *, kernel_surplus=32,
            useful_exception=Fraction(1, 4), attempts=2, character_margin=32,
            discount_bits=2, split_attempts=128, draw_attempts=128,
            nonsquare_attempts=128, smoothness_probability_slack=0,
            character_probability_slack=0, collection_strategy='traced'):
    n, d, beta, ell = modulus_bits, degree, bound_log2, side_log2
    _integer(kernel_surplus)
    if collection_strategy not in ('traced', 'selected'):
        raise ValueError('Unknown relation-collection strategy')
    if beta > n // 2 - 2:
        raise ValueError('Smoothness bound must lie below both honest RSA prime factors')
    exceptional = Fraction(useful_exception)
    if not 0 <= exceptional < 1:
        raise ValueError('Useful-functional exceptional-key bound must lie in [0,1)')
    smooth_slack, char_slack = map(Fraction,
        (smoothness_probability_slack, character_probability_slack))
    if not (0 <= smooth_slack < 1 and 0 <= char_slack < 1):
        raise ValueError('Additive heuristic probability slack must lie in [0,1)')
    character = rsa_nfs_characters.account(n, d, beta, ell,
        character_margin=character_margin, discount_bits=discount_bits,
        split_attempts=split_attempts, draw_attempts=draw_attempts,
        attempts=attempts, kernel_surplus=kernel_surplus)
    replacement = None
    if collection_strategy == 'selected':
        from .rsa_nfs_selected_relations import account as selected_account
        replacement = selected_account(n, d, beta, ell,
            extra_rows=character['character_count'], kernel_surplus=kernel_surplus,
            split_attempts=split_attempts, draw_attempts=draw_attempts)
        difference = replacement['work_bound'] - replacement['baseline_work_bound']
        dependency = character['dependency']
        assert dependency['collection_work_bound'] == replacement['baseline_work_bound']
        dependency['collection_work_bound'] = replacement['work_bound']
        for stage in (dependency, character):
            stage['work_bound'] += difference
            stage['log2_work'] = ram.log2_int(stage['work_bound'])
            stage['parameters'] = {**stage['parameters'], 'collection_strategy': 'selected'}
    polynomial = capacities(n, d, beta, ell)
    solver = character['dependency']['solver']
    columns = solver['columns']
    root = rsa_nfs_square_root.account(d, polynomial['coefficient_capacity'],
        polynomial['leading_coefficient'], beta, ell, columns,
        prior_memory_bits=character['memory_bits'], split_attempts=split_attempts,
        draw_attempts=draw_attempts, nonsquare_attempts=nonsquare_attempts)
    finish = finish_account(n, d, beta, ell, columns, solver['rows'] - character['character_count'],
        polynomial['rational_bits'], polynomial['coefficient_bits'], root['geometry']['root_digits'],
        address_bits=root['address_bits'])
    kem = kem_finish_account(n)
    memory = root['memory_bits'] + finish['memory_bits'] + kem['memory_bits']
    if memory.bit_length() + 5 > root['address_bits']:
        raise ValueError('Finishing storage exceeds the global address capacity')
    coupling = Fraction(solver['coupling_error_per_attempt'])
    root_failure = Fraction(root['failure_bound'])
    per_attempt = max(Fraction(0), Fraction(1, 2) - coupling - root_failure)
    good_key_success = (1 - Fraction(solver['field_failure_bound'])) * (1 - (1 - per_attempt) ** attempts)
    previous_failures = (Fraction(character['assumed_character_failure_bound'])
        + Fraction(character['combined_proved_root_failure_bound'])
        + Fraction(character['collection_yield']['conditional_shortage_bound']))
    success = max(Fraction(0), (1 - exceptional) * good_key_success - previous_failures
                  - smooth_slack - char_slack)
    work = character['work_bound'] + attempts * (root['work_bound'] + finish['work_bound']) + kem['work_bound']
    return {'model_id': ram.MODEL_ID, 'kind': 'conditional-complete-rsa-kem-nfs-recovery',
        'status': 'research derivation; finite heuristics uncalibrated; not independently reviewed',
        'parameters': {**character['parameters'], 'kernel_surplus': kernel_surplus, 'attempts': attempts,
                       'useful_exception': str(exceptional),
                       'smoothness_probability_slack': str(smooth_slack),
                       'character_probability_slack': str(char_slack)},
        'character_stage': character, 'square_root_stage_per_attempt': root,
        **({'collection_replacement': replacement} if replacement is not None else {}),
        'factor_finish_per_attempt': finish, 'kem_finish': kem,
        'useful_hypothesis_id': 'gnfs-nontrivial-useful-functional-v1',
        'useful_hypothesis': {'exceptional_key_probability_upper_bound': str(exceptional),
            'statement': 'On honest keys with no early factor, a sufficient relation collection and separating characters, the exact useful-dependency functional is nonzero except on a key set of at most the declared probability.',
            'kernel_dimension_lower_bound': kernel_surplus,
            'motivation': 'The conventional GNFS useful-dependency heuristic. A uniform functional on a k-dimensional kernel is zero with probability 2^-k; neither uniformity nor that numerical tail is assumed here.',
            'calibrated': False},
        'useful_density_when_functional_nonzero': '1/2',
        'useful_success_per_attempt_lower_bound': str(per_attempt),
        'good_key_bounded_success_lower_bound': str(good_key_success),
        'conditional_success_lower_bound': str(success), 'conditional_success_decimal': float(success),
        'meets_half_success_target': success >= Fraction(1, 2),
        'heuristic_assumptions': [
            'gnfs-smooth-tail-with-slack-v1' if smooth_slack else 'gnfs-smooth-tail-v1',
            'gnfs-finite-character-separation-with-slack-v1' if char_slack else 'gnfs-finite-character-separation-v1',
            'gnfs-nontrivial-useful-functional-v1'],
        'probability_relaxation': {
            'smoothness': 'The actual shortage probability may exceed the nominal binomial comparison by at most the declared additive slack.',
            'characters': 'The actual unavailable/nonseparating-character probability may exceed 2^-margin by at most the declared additive slack.',
            'scope': 'These weaken the earlier component hypotheses. Only their deterministic work accounts and model quantities are used in this relaxed composition.',
            'calibrated': False},
        'work_bound': work, 'log2_work': ram.log2_int(work),
        'memory_bits': memory, 'log2_memory': ram.log2_int(memory), 'complete_attack': True,
        'best_known_comparison_established': False,
        'conditions': ['Valid honest release-5 two-prime RSA key of this exact bit size, with fixed e=65537.',
            'All three finite heuristic statements hold for the stated key distribution and actual deterministic construction.',
            'Independent charged random bits for bounded field/solver/root subroutines; all setup and both attempts charged.'],
        'limits': ['The finite numerical heuristic probabilities are assumptions, not proved or empirically validated tails.',
            'This is a complete conditional account for the stated parameters, not a 5–10-bit accuracy guarantee.',
            'No website curve adoption or claim that this implementation is the fastest known attack.']}


def numerator_image(root, beta_image, modulus):
    """Consume the signed radix output directly; no enormous-integer conversion."""
    q, e = root['prime'], root['precision']
    q_power = pow(q, e, modulus)
    value = 0
    for digits, negative in reversed(list(zip(root['root_numerator_digits'], root['root_numerator_negative']))):
        coefficient = 0
        for digit in reversed(digits):
            coefficient = (coefficient * q + digit) % modulus
        if negative:
            coefficient = (coefficient - q_power) % modulus
        value = (value * beta_image + coefficient) % modulus
    return value


def factor_dependency(modulus, collection, vector, bound_log2, side_log2, getbits, *,
                      split_attempts=128, draw_attempts=128, nonsquare_attempts=128):
    """Consume one verified binary kernel sample; return only a checked factor."""
    if len(vector) != len(collection['relations']) or any(type(v) is not int or v not in (0, 1) for v in vector):
        raise ValueError('Expected one binary coordinate per retained relation')
    if not any(vector):
        return {'status': 'zero-dependency'}
    selected = [row for bit, row in zip(vector, collection['relations']) if bit]
    if len(selected) % 2:
        return {'status': 'odd-rational-sign'}
    totals = [0] * len(collection['labels'])
    for row in selected:
        for label, exponent in row['rational']:
            totals[label] += exponent
    if any(exponent % 2 for exponent in totals):
        return {'status': 'odd-rational-exponent'}
    rational = 1
    for label, exponent in enumerate(totals):
        if exponent:
            rational = rational * pow(collection['labels'][label]['prime'], exponent // 2, modulus) % modulus
    polynomial = collection['polynomial']
    root = rsa_nfs_square_root.recover(polynomial['coefficients'], selected,
        bound_log2, side_log2, getbits, relation_capacity=collection['quota'],
        split_attempts=split_attempts, draw_attempts=draw_attempts, nonsquare_attempts=nonsquare_attempts)
    if root['status'] != 'ok':
        return {'status': root['status']}
    leading, m = polynomial['leading_coefficient'], polynomial['m']
    beta_image = leading * m % modulus
    y = numerator_image(root, beta_image, modulus)
    d = len(polynomial['coefficients']) - 1
    derivative = pow(leading, d - 2, modulus) * polynomial['derivative_at_m'] % modulus
    x = derivative * pow(leading, len(selected) // 2, modulus) * rational % modulus
    if (x * x - y * y) % modulus:
        return {'status': 'invalid-square-congruence'}
    for sign in (-1, 1):
        factor = gcd(x + sign * y, modulus)
        if 1 < factor < modulus and modulus % factor == 0:
            return {'status': 'factored', 'factor': factor, 'other_factor': modulus // factor,
                    'rational_partner': x, 'algebraic_partner': y,
                    'selected_relations': len(selected), 'root_branches': root['attempted_branches']}
    return {'status': 'trivial-congruence', 'rational_partner': x, 'algebraic_partner': y,
            'selected_relations': len(selected)}


def key_from_factor(profile_id, public_key, ciphertext, factor):
    profile = rsa_v5._profile(profile_id)
    n, e = rsa_v5._public_values(profile, public_key)
    c = rsa_v5._ciphertext_value(profile, n, ciphertext)
    if type(factor) is not int or not 1 < factor < n or n % factor:
        raise ValueError('A proper factor is required')
    phi = (factor - 1) * (n // factor - 1)
    if phi % e == 0:
        raise ValueError('Honest RSA exponent precondition failed')
    t = (-pow(phi % e, e - 2, e)) % e
    numerator = 1 + t * phi
    assert numerator % e == 0
    secret = pow(c, numerator // e, n)
    if pow(secret, e, n) != c:
        raise ValueError('RSA re-encryption verification failed')
    return hashlib.sha256(b'\x00\x00\x00\x01' + secret.to_bytes(profile.width, 'big')).digest()


def factor(modulus, degree, bound_log2, side_log2, getbits, *, kernel_surplus=32,
           attempts=2, character_margin=32, split_attempts=128, draw_attempts=128,
           nonsquare_attempts=128, collection_strategy='traced'):
    """Small executable composition; full-size parameters are symbolic only."""
    if modulus.bit_length() > 64:
        raise ValueError('Executable witnesses are capped at 64-bit moduli')
    polynomial = capacities(modulus.bit_length(), degree, bound_log2, side_log2)
    obstruction = rsa_nfs_characters.obstruction_bound(degree, polynomial['coefficient_capacity'],
                                                       polynomial['leading_coefficient'])
    count = obstruction['dimension_upper_bound'] + character_margin
    collected = rsa_nfs_relations.collect(modulus, degree, bound_log2, side_log2, getbits,
        extra_rows=count, kernel_surplus=kernel_surplus, split_attempts=split_attempts,
        draw_attempts=draw_attempts, collection_strategy=collection_strategy)
    if collected['status'] == 'factor':
        return {'status': 'factored', 'factor': collected['factor'], 'early': True}
    if collected['status'] != 'quota-reached':
        return {'status': collected['status']}
    chars = rsa_nfs_characters.construct_characters(collected['polynomial'], bound_log2, count, getbits,
        split_attempts=split_attempts, draw_attempts=draw_attempts)
    if chars['status'] != 'ok':
        return {'status': chars['status']}
    matrix = rsa_nfs_characters.matrix(collected, chars['characters'])
    for vector in kernel_attempts(matrix, getbits, attempts=attempts):
        if vector is None:
            continue
        candidate = factor_dependency(modulus, collected, vector, bound_log2, side_log2, getbits,
            split_attempts=split_attempts, draw_attempts=draw_attempts, nonsquare_attempts=nonsquare_attempts)
        if candidate['status'] == 'factored':
            return candidate
    return {'status': 'bounded-attempts-exhausted'}


def recover(profile_id, public_key, ciphertext, degree, bound_log2, side_log2, getbits, **kwargs):
    """Small public-input RSA-KEM witness; never reads a challenge secret."""
    profile = rsa_v5._profile(profile_id)
    modulus, _ = rsa_v5._public_values(profile, public_key)
    rsa_v5._ciphertext_value(profile, modulus, ciphertext)
    result = factor(modulus, degree, bound_log2, side_log2, getbits, **kwargs)
    if result['status'] != 'factored':
        return None, result
    return key_from_factor(profile_id, public_key, ciphertext, result['factor']), result
