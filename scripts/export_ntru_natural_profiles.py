#!/usr/bin/env python3
"""Export the independently checked arithmetic study without reselecting it.

The original Sage selection and independent polynomial checker are retained.
No estimator, floating-point calculation or attack cost chooses a parameter.
This export does not register a construction or collect resource measurements.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.ntru_reference import encoded_length


def build():
    path = ROOT / 'docs/ntru-natural-parameters-20261204.json'
    raw = path.read_bytes()
    study = json.loads(raw)
    evidence = json.loads((ROOT / 'docs/evidence/ntru-candidate-review-20261204.json').read_text())
    if evidence['sources_sha256'][str(path.relative_to(ROOT))] != hashlib.sha256(raw).hexdigest():
        raise ValueError('Study differs from its independently checked input')
    certificates = {(row['p'], row['q'], row['w']): row['independent_field_certificate']
                    for row in evidence['profiles']}
    profiles = []
    for index, row in enumerate(study['profiles'], 1):
        p, q, w = (row[k] for k in ('p', 'q', 'w'))
        certificate = certificates[p, q, w]
        if not (p % 4 == 1 and q % 6 == 1 and 5 <= p <= 653
                and w == max(1, 288*p//653) and 16*w+1 <= q <= 16*p
                and all(certificate[k] is True for k in
                    ('prime_p', 'prime_q', 'gcd_xq_minus_x_is_one', 'x_to_qp_equals_x'))):
            raise ValueError('Parameter rule or retained certificate disagrees')
        profiles.append({'tier': index, **row, 'public_key_bytes': encoded_length(p, q),
                         'ciphertext_bytes': encoded_length(p, (q+2)//3)+32})
    if len(profiles) != 18 or study['profiles'][-1] != {'p': 653, 'q': 4621, 'w': 288}:
        raise ValueError('Frozen construction domain differs')
    return {'format': 'crucible-ntru-natural-profiles-v1', 'scheme_id': 'sntrup', 'version': '4',
            'scope': 'Arithmetic-selected construction; source review, runtime qualification, admission and resource measurements are separate.', 'rule': study['rule'],
            'source_study_sha256': hashlib.sha256(raw).hexdigest(), 'profiles': profiles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    path = ROOT / 'crucible/data/ntru_natural_profiles.json'
    text = json.dumps(build(), indent=2, sort_keys=True)+'\n'
    if args.check:
        if path.read_text() != text:
            raise SystemExit('Natural parameter export differs')
    else:
        path.write_text(text)
    print('Eighteen configurations match the independent arithmetic study.')


if __name__ == '__main__':
    main()
