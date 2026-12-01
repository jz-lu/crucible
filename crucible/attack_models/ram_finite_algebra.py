"""Bounded factoring and inverse square roots in a finite etale algebra.

The input is a reduced squarefree monic polynomial over a known odd prime.
Distinct-degree/Cantor-Zassenhaus factoring and Tonelli-Shanks use bounded
independent random draws. No irreducible-mod-prime or Galois-group heuristic.
"""
from __future__ import annotations

from fractions import Fraction
from . import common as ram
from .ram_poly_roots import PolynomialOps


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid finite-algebra capacity")
    return value


def account(degree, prime_bits, *, split_attempts=128, draw_attempts=128,
            nonsquare_attempts=128, address_bits=None):
    d, k = _integer(degree), _integer(prime_bits, 2)
    t, r, u = map(_integer, (split_attempts, draw_attempts, nonsquare_attempts))
    slots = 64 * (d + 1) ** 2 * (1 << (k - 1).bit_length())
    minimum_address = 8 + (slots + 4096 * (d * k + d + t + r + u + 1)).bit_length()
    a = minimum_address if address_bits is None else _integer(address_bits)
    if a < minimum_address:
        raise ValueError("Address width is too small")
    field_action = ram.pow_mod(k, k) + 64 * (a + k + 1)
    # A polynomial gcd, product/reduction or bookkeeping block costs no
    # more than P base-field actions, by school division of degree<=2d.
    p = 128 * (d + 1) ** 3
    factoring_actions = (d * (2 * k + 3) + (d - 1) * t * (2 * d * k + 8) + d + 1) * p
    root_actions = d * p * (16 * d * k + u * (2 * d * k + 2) + 8 * (d * k + 1) ** 2 + 16)
    crt_actions = d * p * (2 * d * k + 8)
    branches = 1 << (d - 1)
    branch_actions = branches * 256 * (d + 1) ** 2
    words = d * ((d - 1) * t + d * u)
    sampling = words * (r * (9 * k + 16 * (a + 1)) + 2 * k + 32 * (a + 1))
    exponent_work = 128 * (d + 1) ** 3 * ram.mul_bits(d * k + 2)
    scratch = 256 * (d * k + a + d + t.bit_length() + r.bit_length() + u.bit_length() + 1)
    memory = slots + scratch
    work = (factoring_actions + root_actions + crt_actions + branch_actions) * field_action
    work += sampling + exponent_work + 8 * memory + 512 * (d + 1) * (a + k + 1)
    split_failure = Fraction(d - 1, 1 << t)
    draw_failure = Fraction(words, 1 << r)
    nonsquare_failure = d * Fraction(2, 3) ** u
    return {'model_id': ram.MODEL_ID, 'kind': 'finite-etale-inverse-square-root-seeds',
        'degree_capacity': d, 'prime_bit_capacity': k, 'address_bits': a,
        'base_field_action_bound': field_action, 'polynomial_block_actions': p,
        'factoring_base_field_actions': factoring_actions, 'root_base_field_actions': root_actions,
        'crt_base_field_actions': crt_actions, 'branch_base_field_actions': branch_actions,
        'random_coefficient_capacity': words, 'sampling_bound': sampling,
        'exponent_construction_bound': exponent_work, 'branch_capacity_up_to_global_sign': branches,
        'split_failure_bound': str(split_failure), 'draw_failure_bound': str(draw_failure),
        'nonsquare_search_failure_bound': str(nonsquare_failure),
        'failure_bound': str(min(Fraction(1), split_failure + draw_failure + nonsquare_failure)),
        'work_bound': work, 'log2_work': ram.log2_int(work),
        'memory_bits': memory, 'heuristic_assumptions': [],
        'limits': ['Known odd prime and reduced squarefree monic input are caller preconditions.',
            'The element must be a unit square for the success conclusion; nonsquares are rejected.',
            'Seeds are enumerated sequentially up to global sign, not retained simultaneously.']}


def _sum(left, right, ops, *, subtract=False):
    size = max(len(left), len(right))
    result = []
    for i in range(size):
        a = left[i] if i < len(left) else 0
        b = right[i] if i < len(right) else 0
        result.append(ops.sub(a, b) if subtract else ops.add(a, b))
    return ops.trim(result)


def _draw(degree, prime, getbits, draw_attempts, census):
    result = []
    for _ in range(degree):
        for _ in range(draw_attempts):
            value = getbits(prime.bit_length())
            if type(value) is not int or not 0 <= value < 1 << prime.bit_length():
                raise ValueError("Invalid random-bit word")
            census['draws'] += 1
            if value < prime:
                result.append(value)
                break
        else:
            return None
    return result


def factor_squarefree(coefficients, prime, getbits, *, split_attempts=128,
                      draw_attempts=128):
    _integer(prime, 3)
    _integer(split_attempts)
    _integer(draw_attempts)
    if prime % 2 == 0 or len(coefficients) < 2 or coefficients[-1] != 1 or any(
            type(c) is not int or not 0 <= c < prime for c in coefficients):
        raise ValueError("Expected reduced monic polynomial over a known odd prime")
    f = list(coefficients)
    ops = PolynomialOps(prime)
    derivative = [i * f[i] % prime for i in range(1, len(f))]
    if ops.gcd(f, derivative) != [1]:
        return {'status': 'not-squarefree', 'factors': []}
    census = {'draws': 0, 'split_trials': 0}
    remaining, power, groups = f, [0, 1], []
    for degree in range(1, len(f)):
        power = ops.power_mod(power, prime, f)
        block = ops.gcd(remaining, _sum(power, [0, 1], ops, subtract=True))
        if len(block) > 1:
            assert (len(block) - 1) % degree == 0
            groups.append((block, degree))
            remaining, remainder = ops.division(remaining, block)
            assert not remainder
        if remaining == [1]:
            break
    assert remaining == [1]
    factors = []
    for block, degree in groups:
        split_exponent = (prime ** degree - 1) // 2
        stack = [block]
        while stack:
            current = stack.pop()
            if len(current) - 1 == degree:
                factors.append(current)
                continue
            for _ in range(split_attempts):
                census['split_trials'] += 1
                sampled = _draw(len(current) - 1, prime, getbits, draw_attempts, census)
                if sampled is None:
                    return {'status': 'sampling-exhausted', 'factors': [], **census}
                zero = ops.gcd(current, sampled)
                rest, remainder = ops.division(current, zero)
                assert not remainder
                if len(rest) > 1:
                    powered = ops.power_mod(sampled, split_exponent, rest)
                    plus = ops.gcd(rest, ops.minus_one(powered))
                    minus, remainder = ops.division(rest, plus)
                    assert not remainder
                else:
                    plus, minus = [1], [1]
                parts = [part for part in (zero, plus, minus) if len(part) > 1]
                if len(parts) > 1:
                    stack.extend(parts)
                    break
            else:
                return {'status': 'splitting-exhausted', 'factors': [], **census}
    factors.sort(key=lambda f: (len(f), f))
    product = [1]
    for factor in factors:
        product = ops.product(product, factor)
    assert product == f
    return {'status': 'ok', 'factors': factors, 'base_field_actions': ops.actions, **census}


def _inverse_sqrt(value, factor, ops, getbits, nonsquare_attempts, draw_attempts, census):
    degree, prime = len(factor) - 1, ops.p
    size = prime ** degree
    value = ops.division(value, factor)[1]
    if not value:
        return 'nonunit', None
    if ops.power_mod(value, (size - 1) // 2, factor) != [1]:
        return 'nonsquare', None
    inverse = ops.power_mod(value, size - 2, factor)
    odd, valuation = size - 1, 0
    while odd % 2 == 0:
        odd //= 2
        valuation += 1
    if valuation == 1:
        root = ops.power_mod(inverse, (size + 1) // 4, factor)
    else:
        for _ in range(nonsquare_attempts):
            census['nonsquare_trials'] += 1
            sampled = _draw(degree, prime, getbits, draw_attempts, census)
            if sampled is None:
                return 'sampling-exhausted', None
            if ops.power_mod(sampled, (size - 1) // 2, factor) == [prime - 1]:
                break
        else:
            return 'nonsquare-search-exhausted', None
        c = ops.power_mod(sampled, odd, factor)
        root = ops.power_mod(inverse, (odd + 1) // 2, factor)
        remainder = ops.power_mod(inverse, odd, factor)
        m = valuation
        while remainder != [1]:
            powered = remainder
            for i in range(1, m):
                powered = ops.division(ops.product(powered, powered), factor)[1]
                if powered == [1]:
                    break
            else:
                raise AssertionError('Square-field precondition violated')
            adjustment = c
            for _ in range(m - i - 1):
                adjustment = ops.division(ops.product(adjustment, adjustment), factor)[1]
            root = ops.division(ops.product(root, adjustment), factor)[1]
            c = ops.division(ops.product(adjustment, adjustment), factor)[1]
            remainder = ops.division(ops.product(remainder, c), factor)[1]
            m = i
            census['tonelli_shanks_iterations'] += 1
    checked = ops.division(ops.product(ops.product(root, root), value), factor)[1]
    assert checked == [1]
    return 'ok', root


def inverse_sqrt_components(coefficients, value, prime, getbits, *,
                            split_attempts=128, draw_attempts=128, nonsquare_attempts=128):
    _integer(nonsquare_attempts)
    if len(value) >= len(coefficients) or any(
            type(c) is not int or not 0 <= c < prime for c in value):
        raise ValueError("Expected a reduced element of the finite algebra")
    factored = factor_squarefree(coefficients, prime, getbits,
        split_attempts=split_attempts, draw_attempts=draw_attempts)
    if factored['status'] != 'ok':
        return factored
    ops = PolynomialOps(prime)
    census = {'draws': factored['draws'], 'nonsquare_trials': 0, 'tonelli_shanks_iterations': 0}
    terms = []
    for factor in factored['factors']:
        status, root = _inverse_sqrt(value, factor, ops, getbits,
            nonsquare_attempts, draw_attempts, census)
        if status != 'ok':
            return {'status': status, 'terms': [], **census}
        complement, remainder = ops.division(coefficients, factor)
        assert not remainder
        inverse = ops.power_mod(complement, prime ** (len(factor) - 1) - 2, factor)
        local = ops.division(ops.product(inverse, root), factor)[1]
        terms.append(ops.division(ops.product(complement, local), coefficients)[1])
    return {'status': 'ok', 'factors': factored['factors'], 'terms': terms,
        'base_field_actions': ops.actions + factored['base_field_actions'],
        'split_trials': factored['split_trials'], **census}


def inverse_sqrt_seeds(components, prime):
    """Yield one CRT sign pattern at a time, identifying global negatives."""
    if components['status'] != 'ok' or not components['terms']:
        raise ValueError("Successful finite-algebra components are required")
    ops = PolynomialOps(prime)
    terms = components['terms']
    for signs in range(1 << (len(terms) - 1)):
        value = list(terms[0])
        for i, term in enumerate(terms[1:]):
            value = _sum(value, term, ops, subtract=bool(signs >> i & 1))
        yield value
