"""The displayed RSA portfolio must be complete, conditional and replayable."""
from copy import deepcopy
from fractions import Fraction
import json
from math import gcd
from pathlib import Path

import pytest

from crucible import rsa_v5
from crucible.attack_models import catalogue, rsa_nfs_curve, rsa_nfs_factor


def test_every_graph_point_replays_its_complete_account():
    row = catalogue.for_release('rsa-kem', '5', expected_manifests=rsa_v5.manifests())
    baseline = catalogue.for_release('rsa-kem', '5', path=catalogue.CANDIDATE_PATH,
                                     expected_manifests=rsa_v5.manifests())
    originals = {p['profile_id']: p for p in baseline['estimates']}
    assert len(row['estimates']) == 50
    conditional = []
    manifests = {p['id']: p for p in rsa_v5.manifests()}
    for p in row['estimates']:
        assert int(p['work_bound']) <= int(originals[p['profile_id']]['work_bound'])
        assert Fraction(p['analysis_success_statement']) >= Fraction(1, 2)
        assert sum(map(int, p['breakdown'].values())) == int(p['work_bound'])
        if p['model_id'] != rsa_nfs_curve.MODEL_ID:
            assert p['work_bound'] == originals[p['profile_id']]['work_bound']
            assert p['memory_bits'] == originals[p['profile_id']]['memory_bits']
            continue
        v = p['parameters']
        full = rsa_nfs_curve.account(p['modulus_bits'], v['degree'], v['bound_log2'], v['side_log2'],
                                    collection_strategy=v.get('collection_strategy', 'traced'))
        assert rsa_nfs_curve.point(manifests[p['profile_id']], full) == p
        # Independently compose the explicit probabilities, including validity.
        y = p['finite_yield']
        mean = Fraction(y['joint_density_lower_in_model']) * y['primitive_trials_lower']
        assert mean == Fraction(y['mean_lower_in_model'])
        q = y['quota_upper']
        shortage = min(Fraction(1), mean / (mean - q) ** 2) if mean > q else Fraction(1)
        assert shortage == Fraction(y['conditional_shortage_bound'])
        expected = max(Fraction(0), Fraction(3, 4) * Fraction(p['good_key_bounded_success_lower_bound'])
            - Fraction(1, 1 << 32) - Fraction(p['proved_setup_root_failure_bound']) - shortage - Fraction(1, 50))
        assert expected == Fraction(p['valid_key_success_lower_bound'])
        assert (1 - Fraction(1, 1 << 128)) * expected == Fraction(p['analysis_success_statement'])
        conditional.append(p)
    assert len(conditional) == 43
    assert conditional[0]['profile_id'] == 'rsa-v5-stage-8'
    assert conditional[-1]['bits'] == 154.64976846450256
    endpoint = rsa_nfs_factor.account(3072, 8, 67, 70, collection_strategy='selected',
        smoothness_probability_slack=Fraction(1, 100), character_probability_slack=Fraction(1, 100))
    assert int(conditional[-1]['work_bound']) == endpoint['work_bound']
    assert conditional[-1]['parameters']['primitive_cutoff'] == 31


def test_best_primitive_certificate_is_still_a_lower_bound():
    for ell in range(1, 9):
        length = 1 << ell
        exact = sum(gcd(a, b) == 1 for a in range(length, 2 * length) for b in range(length, 2 * length))
        lower, cutoff = rsa_nfs_curve.primitive_certificate(ell)
        assert 0 <= lower <= exact
        assert cutoff in rsa_nfs_curve.PRIMITIVE_CUTOFFS


@pytest.mark.parametrize('change', ['premise', 'probability', 'manifest'])
def test_conditional_catalogue_rejects_resigned_incomplete_claims(tmp_path, change):
    data = json.loads(catalogue.RSA_NFS_PATH.read_text())
    row = data['releases']['rsa-kem@5']
    point = next(p for p in row['estimates'] if p['model_id'] == rsa_nfs_curve.MODEL_ID)
    if change == 'premise':
        point['assumptions'].pop()
    elif change == 'probability':
        point['analysis_success_statement'] = '1/3'
    else:
        point['manifest_sha256'] = '0' * 64
    row['analysis_sha256'] = catalogue.digest({k: v for k, v in row.items() if k != 'analysis_sha256'})
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='premises|insufficient success|exact registered profile'):
        catalogue.for_release('rsa-kem', '5', path=path, expected_manifests=rsa_v5.manifests())


def test_canonical_graph_note_has_exact_scoped_dependencies():
    from crucible.notebook import NoteContent
    root = Path(__file__).resolve().parents[1]
    note = json.loads((root / 'docs/examples/rsa-estimate-review-note.json').read_text())
    NoteContent.model_validate(note)
    row = catalogue.for_release('rsa-kem', '5')
    assert note['extensions']['ram_analysis_sha256'] == row['analysis_sha256']
    arguments = {a['id']: a for a in note['arguments']}
    for model in row['models']:
        argument = arguments['complete-gnfs-recovery' if model['id'] == rsa_nfs_curve.MODEL_ID else 'trial-fallback']
        expected = {}
        for p in row['estimates']:
            if p['model_id'] == model['id']:
                for premise in p['assumptions']:
                    expected.setdefault('ram-' + premise['id'], set()).add(p['profile_id'])
        actual = {use['statement']['statement_id']: set(use['configuration_ids']) for use in argument['dependencies']}
        assert actual == expected
