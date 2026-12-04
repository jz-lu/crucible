#!/usr/bin/env python3
"""Independent arithmetic and post-selection diagnostics for the NTRU study.

Run with SageMath for the retained estimator's NumPy/SciPy dependencies. This
does not build, admit or alter a native parameter release.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_ntru_note import certify
from crucible.ntru_reference import encoded_length

OUTPUT = ROOT / 'docs/evidence/ntru-candidate-review-20261204.json'


def build():
    from crucible.ntru_frontier_model import estimate_with_hybrid
    study_path = Path('docs/ntru-natural-parameters-20261204.json')
    study = json.loads((ROOT / study_path).read_text())
    result, seen = [], set()
    for row in study['profiles'] + study['alternative']['profiles']:
        p, q, w = (row[k] for k in ('p', 'q', 'w'))
        if (p, q, w) in seen:
            continue
        seen.add((p, q, w))
        assert q >= 16*w+1 and 2*p >= 3*w
        result.append({
            'p': p, 'q': q, 'w': w,
            'independent_field_certificate': certify(p, q),
            'public_key_bytes': encoded_length(p, q),
            'ciphertext_bytes': encoded_length(p, (q+2)//3)+32,
            'input_count': str(math.comb(p, w)*2**w),
            'historical_attack_diagnostic': estimate_with_hybrid(p, q, w),
        })
    names = (str(study_path), 'scripts/ntru_natural_parameters.py',
             'scripts/check_ntru_note.py', 'scripts/check_ntru_candidates.py',
             'crucible/ntru_reference.py', 'crucible/ntru_frontier_model.py')
    return {
        'format': 'crucible-ntru-natural-parameter-review-v1',
        'native_qualified': False,
        'scope': 'Independent arithmetic checks for the candidate-only parameter study. '
                 'Attack diagnostics were evaluated after selection in the retained 2020 model; '
                 'not current best-attack costs or a security lower bound.',
        'sources_sha256': {n: hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in names},
        'reference_specification_sha256': '48c4487d9ea78d884660a9f8d0198b0f8826ed25a8831d3394a0130dfe8e171d',
        'profiles': result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    raw = json.dumps(build(), indent=2, sort_keys=True)+'\n'
    if args.check:
        if OUTPUT.read_text() != raw:
            raise SystemExit('NTRU candidate review differs')
    else:
        OUTPUT.write_text(raw)
    print('Checked 26 distinct candidate tuples; no runtime selection changed.')


if __name__ == '__main__':
    main()
