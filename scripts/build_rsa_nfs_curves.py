#!/usr/bin/env python3
"""Generate the complete per-stage RSA graph portfolio offline."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import rsa_v5
from crucible.attack_models import common, rsa_nfs_curve
from crucible.attack_models.catalogue import digest
from scripts.check_rsa_v5_attack import catalogue as baseline_catalogue


def build():
    baseline = baseline_catalogue()
    old = baseline['releases']['rsa-kem@5']
    values = {p['profile_id']: p for p in old['estimates']}
    estimates, searches = [], []
    for manifest in rsa_v5.manifests():
        account, search = rsa_nfs_curve.search_profile(manifest['parameter_bits'])
        original = values[manifest['id']]
        selected = rsa_nfs_curve.point(manifest, account) if account and account['work_bound'] < int(original['work_bound']) else deepcopy(original)
        if selected['model_id'] != rsa_nfs_curve.MODEL_ID and manifest['parameter_bits'] >= 72:
            from fractions import Fraction
            selected['assumptions'] = [deepcopy(rsa_nfs_curve.PREMISES[-1])]
            selected['analysis_success_statement'] = str(1 - Fraction(1, 1 << 128))
            selected['success_status'] = 'conditional-on-issued-key-validity'
        estimates.append(selected)
        searches.append({'profile_id': manifest['id'], 'modulus_bits': manifest['parameter_bits'], **search,
                         'selected_model': selected['model_id'], 'selected_bits': selected['bits']})
        print(json.dumps({'stage': manifest['id'], 'modulus_bits': manifest['parameter_bits'],
                          'bits': selected['bits'], 'model': selected['model_id']}), flush=True)
    hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(rsa_nfs_curve.SOURCE_PATHS)}
    model = {'id': rsa_nfs_curve.MODEL_ID, 'section_id': 'current-cost',
        'label': 'Conditional number-field-sieve recovery', 'unit': 'log2 bit operations',
        'computation_model_id': common.MODEL_ID,
        'scope': 'One fresh issued release-5 RSA-KEM instance; at least 50% success under the exact linked finite GNFS and key-validity premises. All setup and bounded retries included.',
        'assumptions': deepcopy(list(rsa_nfs_curve.PREMISES)),
        'limitations': ['The finite numerical heuristic probabilities are assumed, not empirically calibrated.',
            'A constructive conditional upper bound; not a security lower bound or a best-known accuracy guarantee.',
            'Every plotted configuration is recomputed exactly. No interpolation from RSA-3072.',
            'The search is finite and need not find the globally cheapest parameters.'],
        'sources': [{'title': 'Complete conditional RSA research note', 'path': 'docs/examples/rsa-estimate-review-note.json'}]}
    models = [*deepcopy(old['models']), model]
    models[0]['scope'] = ('One fresh issued release-5 RSA instance; success at least 50%. '
        'The key-validity premise is explicit from stage 5 onward; the first four stages use proved deterministic primality checks. '
        'All original trial division, inversion and KDF work is retained.')
    models[0]['assumptions'] = [deepcopy(rsa_nfs_curve.PREMISES[-1])]
    models = [m for m in models if any(p['model_id'] == m['id'] for p in estimates)]
    row = {'scheme_id': 'rsa-kem', 'version': '5', 'models': models, 'estimates': estimates,
        'computation_model_sha256': digest(common.MODEL), 'source_sha256': hashes,
        'analysis_kind': 'finite-conditional-gnfs-with-elementary-fallback',
        'baseline_analysis_sha256': old['analysis_sha256'], 'parameter_search': searches}
    row['analysis_sha256'] = digest(row)
    return {'format': 'crucible-ram-attack-catalogue-v1',
        'status': 'User-requested graph candidate; conditional derivation, not independent scientific review.',
        'computation_model': common.MODEL, 'source_sha256': hashes, 'releases': {'rsa-kem@5': row}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    value = build()
    args.output.write_text(json.dumps(value, indent=2) + '\n')
