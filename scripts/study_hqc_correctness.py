#!/usr/bin/env python3
"""Offline HQC communication/correctness sensitivity; no runtime changes.

All decisions use exact rational arithmetic inside the stated Model 1.
The study does not validate that model for actual correlated errors, build new
workers, approve an exception, or change the admitted parameter table.
"""
from fractions import Fraction
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import hqc_model_correctness as model
from scripts.hqc_model_parameters import primitive_prime

OUTPUT = ROOT / 'docs/hqc-correctness-cost-study-20261204.json'


def first_ring(length):
    return next(n for n in range(length+1, length+1024) if primitive_prime(n))


def codec(n, rs, repeat):
    pk = 32+(n+7)//8
    ct = (n+7)//8+rs*16*repeat+16
    return {'n': n, 'rs_length': rs, 'repetitions': repeat,
            'public_key_bytes': pk, 'ciphertext_bytes': ct, 'total_bytes': pk+ct}


def extended_bound(n, w, wr, rs, repeat):
    # The same dimension-16 shortened RS argument permits longer codes; each
    # 16 coordinates remain independent under the declared model. The tie
    # correction for 17 coordinates and finite sampler adjustment are retained.
    # This extends ONLY arithmetic, not the native builder's reviewed domain.
    assert 18 <= rs <= 52 and rs % 2 == 0 and n > rs*128*repeat
    inner, tie, _ = model.inner_bounds(model.marginal(n, w, wr, wr), repeat)
    bound = min(Fraction(1), (
        model.binomial_tail(rs, (rs-16)//2+1, inner)
        + model.choose(rs, 17)*tie**17) * Fraction(2**32+n, 2**32)**(3*wr))
    if rs <= 46:
        assert bound == model.model_bound(n, w, wr, wr, rs, repeat)['bound']
    return bound


def assessed(n, w, wr, rs, repeat):
    bound = extended_bound(n, w, wr, rs, repeat)
    return {**codec(n, rs, repeat), 'weight': w, 'encryption_weight': wr,
            'error_weight': wr, 'conservative_exponent': model.exponent_floor(bound),
            'log2_bound_display': model.log2_display(bound),
            'rational_bound_sha256': hashlib.sha256(
                (hex(bound.numerator)+'/'+hex(bound.denominator)).encode()).hexdigest()}


def build():
    candidates = sorted((codec(first_ring((16+2*d)*128*r), 16+2*d, r)
                         for r in (1, 2, 3) for d in range(1, 16)),
                        key=lambda c: (c['total_bytes'], c['public_key_bytes'],
                                       c['ciphertext_bytes'], c['repetitions'], c['rs_length'], c['n']))
    profiles = []
    for w in (1, 4, 8, 16, 32, 48, 66):
        wr = (75*w+65)//66
        selected = {}
        for c in candidates:
            row = assessed(c['n'], w, wr, c['rs_length'], c['repetitions'])
            for target in (64, 96, 128):
                if str(target) not in selected and row['conservative_exponent'] >= target:
                    selected[str(target)] = row
            if len(selected) == 3:
                break
        assert len(selected) == 3
        profiles.append({'weight': w, 'encryption_weight': wr, 'targets': selected})
    baseline = assessed(17669, 67, 76, 46, 3)
    longer_ring = None
    for n in range(17670, 18444):
        if primitive_prime(n):
            row = assessed(n, 67, 76, 46, 3)
            if row['conservative_exponent'] >= 128:
                longer_ring = row
                break
    assert longer_ring and longer_ring['n'] == 18043
    longer_codes = [assessed(first_ring(rs*384), 67, 76, rs, 3) for rs in (48, 50, 52)]
    names = ('scripts/study_hqc_correctness.py', 'scripts/hqc_model_parameters.py',
             'crucible/hqc_model_correctness.py', 'crucible/data/hqc_model_profiles.json')
    return {
        'format': 'crucible-hqc-correctness-cost-study-v1',
        'status': 'offline comparison; no admission, exception or native qualification',
        'scope': 'Exact arithmetic within Model 1; no proof of actual correlated-tail transfer. '
                 'Smaller targets are counterfactual comparisons, not approved guarantees.',
        'current_family_comparison': profiles,
        'candidate_count_per_weight': 45,
        'newer_weights_comparison': {'original_ring': baseline,
            'first_longer_primitive_ring_meeting_128': longer_ring,
            'longer_codes': longer_codes,
            'qualification': 'Weights 67/76 from HQC v5.1. These code/ring variants are not '
                'the published parameter set. GF representation, seed-only key format, '
                'conformance, attack assessment and model adequacy remain separate.'},
        'source_sha256': {n: hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in names},
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    raw = json.dumps(build(), indent=2, sort_keys=True)+'\n'
    if args.check:
        if OUTPUT.read_text() != raw:
            raise SystemExit('HQC sensitivity study differs')
    else:
        OUTPUT.write_text(raw)
    print('HQC cost sensitivity and unactivated candidates checked; runtime unchanged.')
