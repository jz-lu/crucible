#!/usr/bin/env python3
"""Offline candidate degree progression; never an admitted native release.

Run with SageMath. Arithmetic selects the points before any attack estimator is
consulted. This command cannot change the active parameter table or registry.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / 'docs/ntru-natural-parameters-20261204.json'


def build():
    from sage.all import GF, PolynomialRing, ZZ, prime_range, version
    candidates, profiles, narrow_window = [], [], []

    def first_field_modulus(p, lower, upper):
        tested = 0
        for modulus in prime_range(lower, min(16384, upper+1)):
            q = int(modulus)
            if q % 6 != 1:
                continue
            tested += 1
            ring = PolynomialRing(GF(q), 'x')
            x = ring.gen()
            if (x**p-x-1).is_irreducible():
                assert ZZ(p).is_prime(proof=True) and ZZ(q).is_prime(proof=True)
                return q, tested
        return None, tested

    for degree in prime_range(5, 654):
        p = int(degree)
        if p % 4 != 1:
            continue
        w = max(1, 288*p//653)
        first, tested = first_field_modulus(p, 16*w+1, 16*p)
        candidates.append({'p': p, 'w': w, 'first_q': first, 'moduli_tested': tested})
        if first is not None:
            assert 2*p >= 3*w and first >= 16*w+1
            profiles.append({'p': p, 'q': first, 'w': w})
        q, _ = first_field_modulus(p, 6*p, 8*p)
        if q is not None:
            w_alt = (q-1)//16
            assert w_alt > 0 and 2*p >= 3*w_alt and q >= 16*w_alt+1
            narrow_window.append({'p': p, 'q': q, 'w': w_alt})
    assert len(candidates) == 56 and len(profiles) == 18
    assert profiles[-1] == {'p': 653, 'q': 4621, 'w': 288}
    assert len(narrow_window) == 9 and narrow_window[0]['p'] == 157
    return {
        'format': 'crucible-ntru-natural-parameter-study-v1',
        'status': 'candidate-only; not implemented or activated as a native release',
        'rule': {
            'degrees': 'Prime p=1 mod4 from5 through653, increasing.',
            'weight': 'max(1,floor(288*p/653)): fixed density anchored at sntrup653.',
            'modulus': 'First prime q=1 mod6 with16w+1<=q<=16p andq<16384 such thatx^p-x-1 is irreducible moduloq; omit a degree if none exists.',
            'upper_bound': 'q<=16p is an explicit linear-size design restriction, not a correctness or hardness theorem. It prevents arbitrarily enlarged moduli at inconvenient degrees.',
            'estimator': 'No attack estimator, bit target or byte-cost optimizer participates in selection.',
        },
        'certificate': {'tool': version(), 'prime_proof': True,
            'irreducibility': 'Exact finite-field polynomial test at every selected pair.',
            'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        'considered_degrees': candidates, 'profiles': profiles,
        'alternative': {
            'rule': 'Same prime-degree domain; first admissible q in[6p,8p], then maximum correctness weight floor((q-1)/16).',
            'profiles': narrow_window,
            'assessment': 'Narrower modulus ratios but no tiny degree; kept as a comparison, not the recommended candidate.',
        },
        'limitations': [
            'Not a global cost optimum, monotone-security proof or hardness certificate.',
            'Irregular spacing follows field constraints; excluded degrees are not declared insecure.',
            'The 653 anchor limits this study, not a theorem that a larger family cannot be constructed.',
            'Native implementation, exact release identities, independent conformance and resource publication remain separate before adoption.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    protected = ROOT / 'crucible/data'
    if output.is_relative_to(protected):
        raise SystemExit('Candidate studies cannot overwrite runtime data')
    raw = json.dumps(build(), indent=2, sort_keys=True)+'\n'
    if args.check:
        if output.read_text() != raw:
            raise SystemExit('NTRU natural parameter study differs')
    else:
        output.write_text(raw)
    print('Certified 18 candidate tuples from 56 prime degrees; no runtime selection changed.')


if __name__ == '__main__':
    main()
