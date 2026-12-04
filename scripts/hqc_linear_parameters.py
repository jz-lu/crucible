#!/usr/bin/env python3
"""Offline HQC v5.1 ray: scale weights and RS dimensions, keep dRM fixed.

No native adoption, admission or security estimate. The endpoint's newer
Model-2 analysis remains separate from this conservative Model-1 calculation.
"""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
import json
from math import comb
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.hqc_model_correctness import (
    binomial_tail, inner_bounds, log2_display, marginal,
)
from scripts.hqc_model_parameters import primitive_prime

UPSTREAM = '06567ccbad10580d78dd7863b15d23f41076d57f'


@dataclass(frozen=True)
class Candidate:
    w: int
    wr: int
    k: int
    delta: int
    n: int
    repetitions: int = 3

    @property
    def n1(self):
        return self.k + 2 * self.delta

    @property
    def code_length(self):
        return 128 * self.repetitions * self.n1

    @property
    def key_bytes(self):
        return 32 + (self.n + 7) // 8

    @property
    def ciphertext_bytes(self):
        return (self.n + 7) // 8 + self.code_length // 8 + 16

    @property
    def perfect(self):
        # Each bad dRM block needs >=32*repetitions errors, including ties.
        # RS corrects delta whole-symbol errors. No noise model is needed.
        return 2 * self.w * self.wr + self.wr < 32 * self.repetitions * (self.delta + 1)


@lru_cache(maxsize=201, typed=True)
def at_weight(w, *, repetitions=3):
    if type(w) is not int or not 1 <= w <= 67:
        raise ValueError('The proposed ray covers integer weights 1 through 67')
    if type(repetitions) is not int or not 1 <= repetitions <= 3:
        raise ValueError('Only 1, 2 or 3 repetitions are in this offline comparison')
    wr, k, delta = ((factor * w + 66) // 67 for factor in (76, 16, 15))
    n = 128 * repetitions * (k + 2 * delta) + 1
    while not primitive_prime(n):
        n += 1
    return Candidate(w, wr, k, delta, n, repetitions)


def model1_bound(c):
    """Exact arithmetic conditional on Model 1 and the stated sampler law.

    For uniform k-byte messages, any k RS symbols are independent. The extra
    term bounds more than k simultaneous ties under the independent noise
    surrogate. Neither that surrogate nor finite SHAKE expansion is proved to
    dominate the actual joint decoder-failure event by this calculation.
    """
    p = marginal(c.n, c.w, c.wr, c.wr)
    inner, tie, rounded = inner_bounds(p, c.repetitions)
    outer = binomial_tail(c.n1, c.delta + 1, inner)
    tie_correction = min(Fraction(1), comb(c.n1, c.k + 1) * tie ** (c.k + 1))
    bias = Fraction((1 << 32) + c.n, 1 << 32) ** (3 * c.wr)
    return {'bound': min(Fraction(1), (outer + tie_correction) * bias),
            'inner': inner, 'outer': outer, 'tie_correction': tie_correction,
            'sampler_density_ratio': bias, 'rounded_marginal': rounded}


def gf_multiply(a, b):
    """Independent polynomial-basis GF(256), modulo X^8+X^4+X^3+X+1."""
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        b >>= 1
        a = ((a << 1) ^ (0x11b if a & 128 else 0)) & 255
    return result


def alpha_power(exponent):
    result, base = 1, 3
    exponent %= 255
    while exponent:
        if exponent & 1:
            result = gf_multiply(result, base)
        base = gf_multiply(base, base)
        exponent >>= 1
    return result


def rs_generator(delta):
    if type(delta) is not int or not 1 <= delta <= 15:
        raise ValueError('This proposal uses RS correction capacities 1 through 15')
    result = [1]
    for j in range(1, 2 * delta + 1):
        root = alpha_power(j)
        following = [0] * (len(result) + 1)
        for i, value in enumerate(result):
            following[i] ^= gf_multiply(value, root)
            following[i+1] ^= value
        result = following
    return tuple(result)


def rs_encode(c, message):
    """Independent polynomial long division; parity first, as in the spec."""
    if type(message) is not bytes or len(message) != c.k:
        raise ValueError('Wrong message size')
    g = rs_generator(c.delta)
    degree = 2 * c.delta
    remainder = [0] * degree + list(message)
    for j in range(len(remainder) - 1, degree - 1, -1):
        scale = remainder[j]
        for i, coefficient in enumerate(g):
            remainder[j-degree+i] ^= gf_multiply(scale, coefficient)
    return bytes(remainder[:degree]) + message


def rm_encode_byte(value):
    """Independent evaluation of the eight affine generator functions."""
    if type(value) is not int or not 0 <= value < 256:
        raise ValueError('Expected one byte')
    output = bytearray(16)
    for position in range(128):
        bit = (value >> 7) & 1
        for j in range(7):
            coefficient = ((position >> j) & 1) ^ int(j < 3)
            bit ^= ((value >> j) & 1) & coefficient
        output[position // 8] |= bit << (position % 8)
    return bytes(output)


def study():
    rows = []
    comparison = []
    previous_repetitions = 1
    for w in range(1, 68):
        c = at_weight(w)
        result = model1_bound(c)
        bound = result['bound']
        rows.append({'weight': w, 'encryption_weight': c.wr, 'error_weight': c.wr,
                     'n': c.n, 'rs_length': c.n1, 'rs_dimension': c.k,
                     'rs_delta': c.delta, 'rm_repetitions': c.repetitions,
                     'public_key_bytes': c.key_bytes, 'ciphertext_bytes': c.ciphertext_bytes,
                     'secret_key_bytes': 32, 'shared_key_bytes': 32,
                     'message_entropy_bits': 8*c.k,
                     'perfect_algebraic_correctness': c.perfect,
                     'conditional_model1_log2_bound': log2_display(bound),
                     'conditional_model1_exponent_128_met': bound.numerator << 128 <= bound.denominator,
                     'conditional_tie_log2_bound': log2_display(result['tie_correction']),
                     'rs_generator_low_first': list(rs_generator(c.delta))})
        alternatives = []
        for repeat in (1, 2, 3):
            alternative = at_weight(w, repetitions=repeat)
            alternative_bound = result['bound'] if repeat == 3 else model1_bound(alternative)['bound']
            alternatives.append({'repetitions': repeat, 'n': alternative.n,
                                 'public_key_bytes': alternative.key_bytes,
                                 'ciphertext_bytes': alternative.ciphertext_bytes,
                                 'perfect_algebraic_correctness': alternative.perfect,
                                 'conditional_model1_log2_bound': log2_display(alternative_bound),
                                 'meets_default_on_stated_premises': alternative.perfect or
                                 alternative_bound.numerator << 128 <= alternative_bound.denominator})
        eligible = [a['repetitions'] for a in alternatives if
                    a['repetitions'] >= previous_repetitions and a['meets_default_on_stated_premises']]
        selected = min(eligible) if eligible else None
        if selected is not None:
            previous_repetitions = selected
        comparison.append({'weight': w, 'alternatives': alternatives,
                           'minimum_nondecreasing_repetitions_under_this_test': selected})
    paths = ('scripts/hqc_linear_parameters.py', 'crucible/hqc_model_correctness.py',
             'scripts/hqc_model_parameters.py')
    return {'format': 'crucible-hqc-linear-proposal-v1', 'status': 'offline-not-admitted',
            'construction_anchor': {'upstream_commit': UPSTREAM, 'release': 'v5.1.0',
                                    'model2_reported_log2_failure': -127.9,
                                    'exception_granted': False},
            'rule': 'w=1..67; wr=we=ceil(76w/67); k=ceil(16w/67); delta=ceil(15w/67); n1=k+2delta; dRM length384; first primitive prime n>384n1',
            'security_estimate': None, 'resource_measurements': None,
            'source_sha256': {p:sha256((ROOT/p).read_bytes()).hexdigest() for p in paths},
            'limitations': ['This exact progression is project-proposed, not a published standard.',
                            'Model 1 event domination and seed-expansion premises remain explicit.',
                            'The endpoint uses the authors newer Model 2 analysis; its full DFR arithmetic is not reproduced here.',
                            'Small messages permit exhaustive message search despite a 32-byte shared key.',
                            'No monotonic actual attack-cost or independent per-profile cryptanalytic qualification is claimed.'],
            'rows': rows, 'inner_repetition_comparison': comparison}


if __name__ == '__main__':
    print(json.dumps(study(), sort_keys=True, indent=2))
