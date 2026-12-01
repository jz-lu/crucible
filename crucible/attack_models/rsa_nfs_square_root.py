"""Finite algebraic recovery for the nonmonic RSA NFS construction.

The square-dependency premise is supplied by the preceding stage. Recovery
uses an unramified prime, all residue-root branches up to global sign, radix
Newton lifting and a bounded exact check. No new GNFS heuristic is introduced.
Python witnesses run small instances; the account uses public capacities.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction

from . import common as ram
from . import ram_radix, ram_finite_algebra
from .ram_poly_roots import PolynomialOps
from .rsa_nfs_characters import obstruction_bound
from .rsa_nfs_relations import spf_table


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError('Invalid square-root recovery capacity')
    return value


def _ceil(n, d):
    return (n + d - 1) // d


def _stride(n):
    return 1 << (n - 1).bit_length()


def prime_interval_lower_bound(bound_log2):
    """Exact small census; otherwise Dusart 2010, Theorem 6.9 (6.6)."""
    beta = _integer(bound_log2, 2)
    bound = 1 << beta
    if beta < 16:
        table, _ = spf_table(beta + 1)
        return sum(table[p] == p for p in range(bound + 1, 2 * bound))
    # .69 < ln(2) < .70 gives strict rational lower/upper comparisons.
    return (200 * bound // (70 * beta - 30) + 1
            - 100 * bound // (69 * beta - 110))


def geometry(degree, coefficient_capacity, leading_coefficient, bound_log2,
             side_log2, relation_capacity):
    d, c, leading = (_integer(degree, 2), _integer(coefficient_capacity),
                      _integer(leading_coefficient))
    beta, ell, n = (_integer(bound_log2, 2), _integer(side_log2),
                    _integer(relation_capacity))
    if leading > c:
        raise ValueError('Coefficient capacity must include the leading coefficient')
    r = (leading + c).bit_length()
    factor = (((2 << ell) - 1) * (2 * leading + c)).bit_length()
    log_degree = (d - 1).bit_length()
    monic_cap = c * leading ** (d - 1)
    monic_bits = monic_cap.bit_length()
    product_constant = (log_degree + d - 1 + (d - 1) * r
                        + (d - 1) ** 2 * (r + 1) + 1)
    root_bits = _ceil(n * factor, 2) + (d - 1) * r + d - 1 + log_degree + 1
    root_digits = _ceil(root_bits + 2, beta)
    product_bits = n * factor + product_constant
    reduction = log_degree + (d - 1) * monic_bits
    derivative_bits = (d * monic_cap).bit_length()
    candidate_bits = (beta + 1) * root_digits
    exact_check_bits = max(2 * candidate_bits + reduction,
                          product_bits + 2 * derivative_bits + 2 * reduction) + 2
    verify_digits = max(root_digits, _ceil(exact_check_bits, beta))
    leaf_bits = leading.bit_length() + ell + 2
    leaf_digits = min(verify_digits, _ceil(leaf_bits + 2, beta))
    padded = 1 << (n - 1).bit_length()
    tree_digits = [leaf_digits]
    for j in range(1, padded.bit_length()):
        height = min(1 << j, n) * factor + product_constant
        tree_digits.append(min(verify_digits, max(leaf_digits, _ceil(height + 2, beta))))
    lift_digits, e = [], 1
    while e < root_digits:
        e = min(2 * e, root_digits)
        lift_digits.append(e)
    obstruction = obstruction_bound(d, c, leading)
    # Primes dividing A are also excluded. For the intended A=3*2^h they
    # cannot lie above B, but including them keeps this capacity general.
    bad_bits = (leading * obstruction['discriminant_upper_bound']).bit_length()
    bad_primes = (bad_bits - 1) // beta
    available = prime_interval_lower_bound(beta)
    return {'degree': d, 'coefficient_capacity': c, 'leading_coefficient': leading,
        'bound_log2': beta, 'side_log2': ell, 'relation_capacity': n,
        'embedding_root_bits': r, 'relation_embedding_bits': factor,
        'monic_coefficient_bits': monic_bits, 'product_height_constant': product_constant,
        'root_numerator_bits': root_bits, 'product_coefficient_bits': product_bits,
        'ring_multiplication_height_constant': reduction,
        'derivative_coefficient_bits': derivative_bits,
        'candidate_coefficient_bits': candidate_bits, 'exact_check_bits': exact_check_bits,
        'root_digits': root_digits, 'verify_digits': verify_digits,
        'leaf_bits': leaf_bits, 'padded_leaves': padded, 'tree_digits': tree_digits,
        'lifting_digits': lift_digits, 'bad_prime_capacity': bad_primes,
        'interval_prime_lower_bound': available, 'prime_existence_proved': available > bad_primes}


def _ring_work(shape, digits, address):
    d, k = shape['degree'], shape['bound_log2'] + 1
    scalar = ram_radix.account(digits, k, address_bits=address)
    actions = 2 * d * d - d
    width = max(shape['monic_coefficient_bits'], k) + 1
    conversions = d * _ceil(width, shape['bound_log2']) * (
        ram.divmod_bits(width) + 64 * (address + width + k + 1))
    conversions += 32 * d * digits * (k + address + 1)
    work = actions * (scalar['multiply_work_bound'] + 2 * scalar['add_work_bound'])
    work += 128 * d * d * digits * (k + address + 1) + conversions
    return work


def account(degree, coefficient_capacity, leading_coefficient, bound_log2,
            side_log2, relation_capacity, *, prior_memory_bits=0,
            split_attempts=128, draw_attempts=128, nonsquare_attempts=128):
    """One recovery from an already selected valid square dependency."""
    g = geometry(degree, coefficient_capacity, leading_coefficient, bound_log2,
                 side_log2, relation_capacity)
    if not g['prime_existence_proved']:
        raise ValueError('This capacity does not yet prove an available unramified prime')
    prior = _integer(prior_memory_bits, 0)
    d, beta, ell, n = degree, bound_log2, side_log2, relation_capacity
    k, e, bound = beta + 1, g['verify_digits'], 1 << beta
    stack = d * _stride(k) * sum(g['tree_digits'])
    resident = 16 * d * e * _stride(k) + stack
    prime_memory = 2 * bound * _stride(beta + 2)
    scalar0 = ram_radix.account(e, k)
    seeds0 = ram_finite_algebra.account(d, k, split_attempts=split_attempts,
        draw_attempts=draw_attempts, nonsquare_attempts=nonsquare_attempts)
    a = max(scalar0['address_bits'], seeds0['address_bits'],
            8 + (prior + resident + prime_memory + scalar0['memory_bits']
                 + seeds0['memory_bits'] + 4096 * (g['monic_coefficient_bits'] + 1)).bit_length())
    scalar = ram_radix.account(e, k, address_bits=a)
    seeds = ram_finite_algebra.account(d, k, split_attempts=split_attempts,
        draw_attempts=draw_attempts, nonsquare_attempts=nonsquare_attempts, address_bits=a)
    scratch = 4096 * (g['monic_coefficient_bits'] + a + d + n.bit_length() + 1)
    memory = prior + resident + prime_memory + scalar['memory_bits'] + seeds['memory_bits'] + scratch
    if memory.bit_length() + 5 > a:
        raise ValueError('Global address capacity is insufficient')
    width = max(g['monic_coefficient_bits'] + d.bit_length() + 1, k)
    prime_scan = 2 * bound * (beta + 3) * 128 * (a + beta + 3)
    gcd_actions = 128 * (d + 1) ** 3
    one_test = (d + 1) * ram.divmod_bits(width)
    one_test += gcd_actions * (ram.pow_mod(k, k) + 64 * (a + k + 1))
    prime_work = prime_scan + (g['bad_prime_capacity'] + 1) * one_test
    setup = 256 * (d + 1) ** 3 * (ram.mul_bits(width) + ram.divmod_bits(width))
    leaf_width = max(g['leaf_bits'], k)
    leaf_work = (ram.mul_bits(leaf_width) + 2 * _ceil(leaf_width, beta) * (
        ram.divmod_bits(leaf_width) + 64 * (a + leaf_width + k + 1))
        + 128 * d * g['tree_digits'][0] * (a + k + 1))
    tree_work = g['padded_leaves'] * leaf_work
    tree_levels = []
    for j, precision in enumerate(g['tree_digits'][1:], 1):
        count = g['padded_leaves'] >> j
        one = _ring_work(g, precision, a) + 256 * d * precision * (a + k + 1)
        tree_work += count * one
        tree_levels.append({'level': j, 'nodes': count, 'digits': precision, 'node_work': one})
    # The root of the product tree may have fewer digits than the exact check.
    # Centered extension is valid by its proved coefficient-height bound.
    tree_work += 256 * d * e * (a + k + 1)
    lift_work = sum(3 * _ring_work(g, precision, a)
        + 512 * d * precision * (a + k + 1) for precision in g['lifting_digits'])
    derivative_conversion = 2 * d * _ceil(width, beta) * (
        ram.divmod_bits(width) + 64 * (a + width + k + 1))
    recovery = lift_work + 2 * _ring_work(g, g['root_digits'], a)
    recovery += _ring_work(g, e, a) + 512 * d * e * (a + k + 1) + derivative_conversion
    branches = seeds['branch_capacity_up_to_global_sign']
    target = 2 * _ring_work(g, e, a) + derivative_conversion
    input_scan = n * 256 * (a + ell + n.bit_length() + 1)
    work = (prime_work + setup + input_scan + tree_work + seeds['work_bound']
            + target + branches * recovery + 8 * (memory - prior))
    return {'model_id': ram.MODEL_ID, 'kind': 'finite-nfs-algebraic-square-root-recovery',
        'status': 'derived-component-bound; not independently reviewed', 'geometry': g,
        'address_bits': a, 'prime_selection_bound': prime_work, 'small_setup_bound': setup,
        'input_scan_bound': input_scan, 'product_tree_bound': tree_work,
        'product_tree_levels': tree_levels, 'finite_algebra': seeds,
        'lifting_bound_per_branch': lift_work, 'recovery_bound_per_branch': recovery,
        'branch_capacity': branches, 'target_verification_setup_bound': target,
        'largest_radix_account': scalar, 'tree_stack_memory_bits': stack,
        'prior_memory_bits': prior, 'additional_memory_bits': memory - prior,
        'memory_bits': memory, 'log2_memory': ram.log2_int(memory),
        'work_bound': work, 'log2_work': ram.log2_int(work),
        'failure_bound': seeds['failure_bound'], 'heuristic_assumptions': [],
        'complete_attack': False,
        'limits': ['Caller supplies a square dependency and verified B-smooth relation norms.',
            'The return value represents integral y=g\'(beta)*sqrt(delta), not a unit-cost huge integer.',
            'Useful-factor success and the rational-side congruence are separate stages.']}


def encode(value, radix, digits):
    """Small integer to residue digits; callers charge the input bit width."""
    negative, remaining = value < 0, abs(value)
    result = [0] * digits
    i = 0
    while remaining and i < digits:
        remaining, result[i] = divmod(remaining, radix)
        i += 1
    return ram_radix.subtract([0] * digits, result, radix) if negative else result


def is_negative(value, radix):
    half = (radix - 1) // 2
    for digit in reversed(value):
        if digit != half:
            return digit > half
    return False


def resize(value, digits, radix, *, centered=False):
    if digits <= len(value):
        return value[:digits]
    high = radix - 1 if centered and is_negative(value, radix) else 0
    return list(value) + [high] * (digits - len(value))


class RadixRing:
    """Z[X]/(g,q^e), with scalar arithmetic expanded in radix digits."""
    def __init__(self, monic, prime, digits, census=None):
        if len(monic) < 3 or monic[-1] != 1 or prime < 3 or prime % 2 == 0:
            raise ValueError('Expected monic degree>=2 polynomial and odd prime')
        self.d, self.q, self.e = len(monic) - 1, prime, digits
        self.modulus = [encode(x, prime, digits) for x in monic[:-1]]
        self.census = census if census is not None else Counter()

    def constant(self, value):
        return [encode(value, self.q, self.e)] + [[0] * self.e for _ in range(self.d - 1)]

    def polynomial(self, coefficients):
        if len(coefficients) > self.d:
            raise ValueError('Polynomial must already have degree below the modulus')
        return [encode(coefficients[i] if i < len(coefficients) else 0, self.q, self.e)
                for i in range(self.d)]

    def resized(self, value, *, centered=False):
        return [resize(x, self.e, self.q, centered=centered) for x in value]

    def multiply(self, left, right):
        if len(left) != self.d or len(right) != self.d:
            raise ValueError('Wrong polynomial degree capacity')
        result = [[0] * self.e for _ in range(2 * self.d - 1)]
        for i in range(self.d):
            for j in range(self.d):
                term = ram_radix.multiply(left[i], right[j], self.q)
                result[i + j] = ram_radix.add(result[i + j], term, self.q)
        for j in range(2 * self.d - 2, self.d - 1, -1):
            high = result[j]
            for i in range(self.d):
                term = ram_radix.multiply(high, self.modulus[i], self.q)
                result[j - self.d + i] = ram_radix.subtract(result[j - self.d + i], term, self.q)
        self.census['ring_multiplications'] += 1
        self.census['scalar_multiplications'] += 2 * self.d * self.d - self.d
        return result[:self.d]

    def subtract(self, left, right):
        return [ram_radix.subtract(x, y, self.q) for x, y in zip(left, right)]

    def halve(self, value):
        return [ram_radix.halve(x, self.q) for x in value]


def monic_transform(coefficients):
    leading, d = coefficients[-1], len(coefficients) - 1
    return [coefficients[i] * leading ** (d - 1 - i) for i in range(d)] + [1]


def choose_prime(coefficients, bound_log2):
    """First q in (B,2B) with q not dividing A*Disc(f); no density heuristic."""
    table, visits = spf_table(bound_log2 + 1)
    bound, tested = 1 << bound_log2, 0
    monic = monic_transform(coefficients)
    for prime in range(bound + 1, 2 * bound):
        if table[prime] != prime:
            continue
        tested += 1
        if coefficients[-1] % prime == 0:
            continue
        ops = PolynomialOps(prime)
        reduced = [x % prime for x in monic]
        derivative = [i * reduced[i] % prime for i in range(1, len(reduced))]
        if ops.gcd(reduced, derivative) == [1]:
            return {'status': 'ok', 'prime': prime, 'tested_primes': tested, 'spf_visits': visits}
    return {'status': 'prime-shortfall', 'tested_primes': tested, 'spf_visits': visits}


def product_tree(coefficients, relations, prime, shape, census=None):
    """Balanced depth-first product, with exact centered precision extension."""
    if len(relations) > shape['relation_capacity']:
        raise ValueError('Relation capacity exceeded')
    monic, leading = monic_transform(coefficients), coefficients[-1]
    census = census if census is not None else Counter()
    def visit(start, level):
        precision = shape['tree_digits'][level]
        if not level:
            if start >= len(relations):
                values = [1]
            else:
                row = relations[start]
                values = [leading * row['a'], -row['b']]
            return [encode(values[i] if i < len(values) else 0, prime, precision)
                    for i in range(len(monic) - 1)]
        left = visit(start, level - 1)
        right = visit(start + (1 << (level - 1)), level - 1)
        ring = RadixRing(monic, prime, precision, census)
        return ring.multiply(ring.resized(left, centered=True), ring.resized(right, centered=True))
    result = visit(0, len(shape['tree_digits']) - 1)
    return [resize(value, shape['verify_digits'], prime, centered=True) for value in result]


def recover(coefficients, relations, bound_log2, side_log2, getbits, *,
            relation_capacity=None, coefficient_capacity=None,
            split_attempts=128, draw_attempts=128, nonsquare_attempts=128):
    """Small executable recovery; does not use a quadratic-field root oracle."""
    d, leading = len(coefficients) - 1, coefficients[-1]
    capacity = len(relations) if relation_capacity is None else relation_capacity
    c = max(abs(x) for x in coefficients) if coefficient_capacity is None else coefficient_capacity
    if c < max(abs(x) for x in coefficients):
        raise ValueError('Coefficient capacity exceeded')
    shape = geometry(d, c, leading, bound_log2, side_log2, capacity)
    if len(relations) > capacity or any(not (
            1 << side_log2 <= abs(row['a']) < 2 << side_log2
            and 1 << side_log2 <= abs(row['b']) < 2 << side_log2) for row in relations):
        raise ValueError('Relations exceed the declared box or capacity')
    selected = choose_prime(coefficients, bound_log2)
    if selected['status'] != 'ok':
        return selected
    q, census = selected['prime'], Counter()
    monic = monic_transform(coefficients)
    delta = product_tree(coefficients, relations, q, shape, census)
    seeds = ram_finite_algebra.inverse_sqrt_components([x % q for x in monic],
        [x[0] for x in delta], q, getbits, split_attempts=split_attempts,
        draw_attempts=draw_attempts, nonsquare_attempts=nonsquare_attempts)
    if seeds['status'] != 'ok':
        return {'status': seeds['status'], 'prime': q, 'seed_census': seeds}
    verification = RadixRing(monic, q, shape['verify_digits'], census)
    derivative = [i * monic[i] for i in range(1, d + 1)]
    derivative_digits = verification.polynomial(derivative)
    target = verification.multiply(verification.multiply(derivative_digits, derivative_digits), delta)
    tried = 0
    for seed in ram_finite_algebra.inverse_sqrt_seeds(seeds, q):
        tried += 1
        z = RadixRing(monic, q, 1).polynomial(seed)
        for precision in shape['lifting_digits']:
            ring = RadixRing(monic, q, precision, census)
            z = ring.resized(z)
            local_delta = ring.resized(delta)
            error = ring.subtract(ring.constant(3), ring.multiply(local_delta, ring.multiply(z, z)))
            z = ring.halve(ring.multiply(z, error))
        ring = RadixRing(monic, q, shape['root_digits'], census)
        y = ring.multiply(ring.polynomial(derivative), ring.multiply(ring.resized(delta), z))
        enlarged = verification.resized(y, centered=True)
        if verification.multiply(enlarged, enlarged) == target:
            return {'status': 'ok', 'prime': q, 'root_numerator_digits': y,
                'root_numerator_negative': [is_negative(value, q) for value in y],
                'precision': shape['root_digits'], 'geometry': shape,
                'attempted_branches': tried, 'residue_factor_degrees': [len(f) - 1 for f in seeds['factors']],
                'census': dict(census), 'tested_primes': selected['tested_primes'],
                'seed_census': {key: value for key, value in seeds.items() if key not in ('terms', 'factors')}}
    return {'status': 'no-exact-square-root', 'prime': q, 'attempted_branches': tried,
            'census': dict(census)}
