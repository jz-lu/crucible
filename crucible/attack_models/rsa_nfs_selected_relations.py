"""Factor only retained smooth norms; avoid per-hit contribution lists.

The sieve still classifies every primitive pair exactly. This deterministic
alternative scans the known factor base only for the selected quota. It has
the same coordinates, labels and exponent totals as the traced collector.
"""
from __future__ import annotations

from . import common as ram
from . import rsa_nfs_relations, rsa_nfs_event_screen
from .rsa_nfs_screen import prime_bin_capacity


def _stride(width):
    return 1 << (width - 1).bit_length()


def short_division_bound(numerator_bits, divisor_bits):
    """Restoring division keeps only a (k+1)-bit partial remainder."""
    if (type(numerator_bits) is not int or numerator_bits < 1
            or type(divisor_bits) is not int or divisor_bits < 1):
        raise ValueError('Positive public division widths required')
    t, k = numerator_bits, divisor_bits
    h = t.bit_length()
    return t * (24 * (k + 1) + 16 * (h + 1) + 8) + 8 * (t + k + h + 2)


def short_division(numerator, divisor, numerator_bits, divisor_bits):
    """Bit-at-a-time arithmetic witness; no full-width division oracle."""
    short_division_bound(numerator_bits, divisor_bits)
    if not (0 <= numerator < 1 << numerator_bits and 0 < divisor < 1 << divisor_bits):
        raise ValueError('Division operands outside their public widths')
    quotient = remainder = 0
    for i in range(numerator_bits - 1, -1, -1):
        remainder = (remainder << 1) | ((numerator >> i) & 1)
        assert remainder < 2 * divisor
        take = int(remainder >= divisor)
        if take:
            remainder -= divisor
        quotient = (quotient << 1) | take
    return quotient, remainder


def account(modulus_bits, degree, bound_log2, side_log2, **kwargs):
    baseline = rsa_nfs_relations.account(modulus_bits, degree, bound_log2,
                                         side_log2, **kwargs)
    screen = rsa_nfs_event_screen.account(modulus_bits, degree, bound_log2,
        side_log2, scale=kwargs.get('scale', 32),
        split_attempts=kwargs.get('split_attempts', 128),
        draw_attempts=kwargs.get('draw_attempts', 128), polynomial_strategy='eisenstein')
    d, beta, w = degree, bound_log2, side_log2 + 1
    primes = sum(prime_bin_capacity(j) for j in range(1, beta))
    widths = {name: side['norm_bit_capacity'] for name, side in screen['sides'].items()}
    total, largest = sum(widths.values()), max(widths.values())
    width = max(largest, w + beta + 2)
    rows, quota = baseline['factor_label_capacity'], baseline['relation_quota_capacity']
    u, a = rows.bit_length(), 8 + baseline['memory_bits'].bit_length()
    # Two sorted label streams and the two projective labels are merged.
    # A group holds its prime and offsets/counts into the two label streams.
    group_memory = primes * (_stride(beta + 1) + 8 * _stride(u))
    scratch = 64 * (a + width + u + quota.bit_length() + total.bit_length() + 1)
    removed_memory = sum(side['memory_bits'] for side in baseline['traces'].values())
    actual_memory = baseline['memory_bits'] - removed_memory + group_memory + scratch
    if actual_memory > baseline['memory_bits']:
        raise ValueError('Selected-factor banks exceed the retained baseline memory envelope')
    grouping = (rows + primes + 4) * 256 * (a + u + beta + 2)
    grouping += 8 * (group_memory + scratch)
    # At most two initial unsuccessful tests per prime plus one extra test
    # per successful division. Every success decreases the norm by >=2.
    trial_divisions = 2 * primes + total
    trial = trial_divisions * (short_division_bound(width, beta + 1)
        + 128 * (a + width + u + beta + 2))
    # Only successful prime groups inspect residue/projective labels.
    label_checks = total * (d + 2)
    locate = label_checks * (ram.mul_bits(width) + 2 * ram.divmod_bits(width)
        + 128 * (a + width + u + beta + 2))
    norms = (3 * d + 8) * ram.mul_bits(width) + 256 * (d + 1) * (width + w + 1)
    factoring = quota * (trial + locate + norms)
    removed_work = sum(side['work_bound'] for side in baseline['traces'].values())
    work = baseline['work_bound'] - removed_work + grouping + factoring
    # The old retained-copy budget also pays all new output appends/offsets.
    # Retain its full verification and its conservative peak memory envelope.
    return {'model_id': ram.MODEL_ID, 'kind': 'nfs-selected-norm-factorization',
        'status': 'derived deterministic alternative; not independently reviewed',
        'parameters': {**baseline['parameters'], 'collection_strategy': 'selected'},
        'factor_label_capacity': rows, 'relation_quota_capacity': quota,
        'norm_bit_capacities': widths, 'prime_capacity': primes,
        'arithmetic_bits': width, 'address_bits': a,
        'trial_division_bound': short_division_bound(width, beta + 1),
        'trial_divisions_per_relation_bound': trial_divisions,
        'label_checks_per_relation_bound': label_checks,
        'group_setup_bound': grouping, 'selected_factorization_bound': factoring,
        'removed_trace_work_bound': removed_work,
        'baseline_work_bound': baseline['work_bound'],
        'work_bound': work, 'log2_work': ram.log2_int(work),
        'saved_collection_work_bits': baseline['log2_work'] - ram.log2_int(work),
        'group_memory_bits': group_memory, 'scratch_bits': scratch,
        'allocated_memory_bits': actual_memory,
        'memory_bits': baseline['memory_bits'], 'log2_memory': baseline['log2_memory'],
        'root_failure_bound': baseline['root_failure_bound'],
        'heuristic_assumptions': [], 'same_selected_coordinates_and_parities': True,
        'limits': ['Factoring is restricted to retained, certified-smooth norms, not the RSA modulus.',
            'The prime scan is quadratic in factor-base size when the quota is proportional to it; it is an explicit optional algorithm, not an unavoidable model overhead.',
            'The baseline memory envelope is retained. No tighter memory claim is made.',
            'Finite smoothness yield and subsequent factoring success are unchanged assumptions.']}


def factor_base_groups(labels):
    """Merge sorted finite-label streams; no hash lookup or sorting oracle."""
    streams = []
    for side in ('rational', 'algebraic'):
        groups = []
        for index, item in enumerate(labels):
            if item['side'] != side or item['kind'] != 'finite':
                continue
            prime = item['prime']
            if groups and prime < groups[-1][0]:
                raise ValueError('Finite labels must be ordered by prime within each side')
            if not groups or prime != groups[-1][0]:
                groups.append((prime, []))
            groups[-1][1].append((index, item))
        streams.append(groups)
    streams.append([(labels[i]['prime'], [(i, labels[i])]) for i in (1, 2)])
    positions, merged = [0, 0, 0], []
    while any(at < len(stream) for at, stream in zip(positions, streams)):
        prime = min(stream[at][0] for at, stream in zip(positions, streams) if at < len(stream))
        entries = {'rational': [], 'algebraic': []}
        for i, stream in enumerate(streams):
            at = positions[i]
            if at < len(stream) and stream[at][0] == prime:
                for index, label in stream[at][1]:
                    entries[label['side']].append((index, label))
                positions[i] += 1
        merged.append((prime, entries))
    return merged


def factor_pair(polynomial, a, b, groups, capacities):
    """Arithmetic witness of bounded prime scans and residue-label search."""
    f = polynomial['coefficients']
    z, power = f[-1], b
    for i in range(len(f) - 2, -1, -1):
        z = z * a + f[i] * power
        if i:
            power *= b
    values = {'rational': b * polynomial['m'] - a, 'algebraic': z}
    if any(not 0 < value < 1 << capacities[name] for name, value in values.items()):
        raise ValueError('Norm outside the declared positive capacity')
    result = {'a': a, 'b': b, 'rational': [], 'algebraic': []}
    census = {'trial_divisions': 0, 'successful_divisions': 0, 'label_checks': 0}
    for prime, entries in groups:
        for side in ('rational', 'algebraic'):
            quotient, remainder = short_division(
                values[side], prime, capacities[side], prime.bit_length())
            census['trial_divisions'] += 1
            exponent = 0
            while remainder == 0:
                values[side] = quotient
                exponent += 1
                census['successful_divisions'] += 1
                if exponent >= capacities[side]:
                    raise ValueError('Valuation capacity exceeded')
                quotient, remainder = short_division(
                    values[side], prime, capacities[side], prime.bit_length())
                census['trial_divisions'] += 1
            if not exponent:
                continue
            found = None
            for index, label in entries[side]:
                census['label_checks'] += 1
                valid = (b % prime == 0 if label['kind'] == 'projective'
                         else b % prime != 0 and (a - b * label['root']) % prime == 0)
                if valid:
                    if found is not None:
                        raise ValueError('Ambiguous prime label')
                    found = index
            if found is None:
                raise ValueError('No certified label for a norm divisor')
            result[side].append((found, exponent))
    if any(value != 1 for value in values.values()):
        raise ValueError('Selected norm is not smooth over the certified factor base')
    return result, census
