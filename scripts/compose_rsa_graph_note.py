"""Attach canonical, configuration-scoped graph premises to the RSA note."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]


def extend(note, *, catalogue_path=None):
    from crucible.attack_models import rsa_nfs_curve
    source = Path(catalogue_path or ROOT / 'crucible/data/rsa_nfs_attack_curves.json')
    data = json.loads(source.read_text())
    row = data['releases']['rsa-kem@5']
    gnfs = [p for p in row['estimates'] if p['model_id'] == rsa_nfs_curve.MODEL_ID]
    fallback = [p for p in row['estimates'] if p['model_id'] != rsa_nfs_curve.MODEL_ID]
    nfs_ids = [p['profile_id'] for p in gnfs]
    validity_fallback_ids = [p['profile_id'] for p in fallback if p['assumptions']]
    original = next(r for r in note['references'] if r.get('note_id') == 'b0630291-610a-472a-a8b7-092db0bbd096' and r.get('revision') == 8)
    original_url = original['url'].split('&note_section=')[0]
    statements = [
        {'id': 'ram-gnfs-smooth-tail-with-slack-v2', 'label': 'A-S', 'title': 'Enough smooth relations',
         'definition': r'''For each configuration using the GNFS curve, take its exact public \((n,d,\beta,\ell)\) parameters in the configuration list below, with \(B=2^\beta\), \(L=2^\ell\), 32 surplus columns and the stated character quota. The probability is over that configuration’s issued-key distribution, conditioned on a valid two-prime key. It is not conditioned on passing an attack or agreement check.

Let \(X\) be the actual number of primitive pairs in the positive box whose rational and algebraic norms are both \(B\)-smooth. Let \(Q\) be the public capacity for the collector’s actual stop quota. The artifact gives the proved norm capacities \(T_R,T_A\), a proved primitive-pair lower bound \(J\), and

\[p=\rho_{\rm lower}(T_R/\beta)\rho_{\rm lower}(T_A/\beta)/4,\qquad \mu=Jp.\]

The Dickman lower endpoints are numerically enclosed, not asserted to be the actual smoothness probabilities. Set \(z=\min(1,\mu/(\mu-Q)^2)\) when \(\mu>Q\), and \(z=1\) otherwise. Assume that the probability of too few smooth pairs for the actual quota is at most \(z+1/100\).

This is the finite GNFS smoothness heuristic, with a two-bit density discount and one percentage point of additive failure tolerance. Neither independence of the actual norm values nor calibration of this numerical tail is proved. The exact \(J\) uses the strongest of the already proved CRT/tail certificates with cutoff in \(\{2,3,5,7,11,13,17,19,23,29,31\}\); the chosen cutoff is recorded per configuration.'''.strip()},
        {'id': 'ram-gnfs-finite-character-separation-with-slack-v1', 'label': 'A-C', 'title': 'Separating quadratic characters',
         'definition': r'''For each GNFS configuration and its actual polynomial and retained relation list, take the deterministically selected first simple prime/root pairs with \(B<q<2B\), ordered by prime and then root. The number of characters is the proved square-class obstruction dimension bound plus 32.

Over the valid issued-key distribution, assume the probability that this prescribed character set is unavailable or does not separate the relevant nonsquare classes is at most \(2^{-32}+1/100\). Finite-field root-extraction failures are charged separately by proved randomized-algorithm bounds.

This is a finite character-selection and separation hypothesis of the usual GNFS type. A dimension bound by itself does not prove that these particular characters behave randomly or achieve this probability. Its finite numerical tolerance remains uncalibrated.'''.strip()},
        {'id': 'ram-gnfs-nontrivial-useful-functional-v1', 'label': 'A-U', 'title': 'A useful dependency exists',
         'definition': r'''For each GNFS configuration, consider valid issued keys for which no early factor was returned, the collection has enough relations, and the selected characters separate square classes. The resulting binary kernel has dimension at least 32 by the surplus-column construction.

The complete proof defines a linear functional from this kernel to the two CRT sign classes modulo global sign. A nonzero functional has exactly half its vectors useful for revealing a factor. Assume that the event consisting of the preceding conditions together with this functional being identically zero has probability at most \(1/4\), measured over the entire valid issued-key distribution.

The bound is on that event, not a silently strengthened conditional probability. Nonzero-functionality is the remaining usual GNFS useful-dependency heuristic. The fraction \(1/4\) is an explicit finite assumption; neither a uniform random functional nor a \(2^{-32}\) exceptional probability is assumed. Solver sampling error and bounded retries are proved and charged separately.'''.strip()},
        {'id': 'ram-rsa-issued-key-validity-v1', 'label': 'A-K', 'title': 'Valid issued RSA keys',
         'definition': r'''Let \(G_s\) be successful key generation at the selected stage, before encapsulation or an agreement check. Let \(V_s\) mean that the hidden factors are distinct primes with the prescribed sizes and a valid inverse relation. Use the construction note’s existing premise

\[\Pr[\neg V_s\mid G_s]\le 2^{-128}.\]

The GNFS probabilities above are evaluated under \(G_s\cap V_s\). Multiplying their complete success lower bound by \(1-2^{-128}\) gives the plotted guarantee for issued instances. For elementary fallback points after stage 4, the same factor transfers the valid-key success-one theorem. The first four stages use deterministic primality checks and need no unproved validity premise in this graph.

This premise concerns the practical key generator; it is not a new GNFS heuristic or a theorem established by the attack analysis. See the [exact construction statement](''' + original_url + '&statement=key-generation-validity).',
         'definitions': [{'note_id': original['note_id'], 'revision': original['revision'],
                          'content_sha256': original['content_sha256'], 'section_id': 'correctness'}]},
    ]
    note['statements'] = statements
    uses = {
        statements[0]['id']: 'Supplies the finite probability of reaching the relation quota. Setup-root failure is added separately.',
        statements[1]['id']: 'Turns a selected parity dependency into a field square, except for the stated character-failure allowance.',
        statements[2]['id']: 'Together with the proved useful-half-kernel theorem and charged sampler error, supplies useful-factor success for two bounded attempts.',
        statements[3]['id']: 'Transfers the complete valid-key success bound to fresh issued instances, with the 2^-128 loss explicitly included.',
    }
    note['arguments'] = [{
        'id': 'complete-gnfs-recovery', 'title': 'Complete conditional GNFS key recovery',
        'conclusion': 'For each listed GNFS configuration, recover the exact RSA-KEM shared key with probability at least one half within that point’s finite bit-operation and memory bounds.',
        'scope': 'One fresh issued RSA-KEM release-5 instance. Public per-configuration algorithm parameters, all setup and two bounded recovery attempts charged. No preprocessing amortization, interpolation, or best-known optimality claim.',
        'status': 'conditional', 'section_id': 'current-cost',
        'dependencies': [{'statement': {'statement_id': s['id']}, 'configuration_ids': nfs_ids,
                          'use': uses[s['id']]} for s in statements]},
        {'id': 'trial-fallback', 'title': 'Elementary recovery for the smallest configurations',
         'conclusion': 'For the configurations retaining the trial-division account, recover the exact RSA-KEM key with probability at least one half within the original finite work and memory budgets.',
         'scope': 'The exact release-5 trial-division, inversion and KDF construction. The first four stages have deterministic primality checks; later fallback stages use the explicitly linked output-validity premise.',
         'status': 'conditional' if validity_fallback_ids else 'unconditional', 'section_id': 'attack',
         'dependencies': ([{'statement': {'statement_id': statements[-1]['id']},
            'configuration_ids': validity_fallback_ids,
            'use': 'The valid-key trial-division success is one; multiply by 1-2^-128 for issued instances.'}] if validity_fallback_ids else [])}]
    note['extensions'].update(scheme_context={'scheme_id': 'rsa-kem', 'version': '5'},
                              ram_analysis_sha256=row['analysis_sha256'])
    note['extensions']['research_collection']['complete_conditional_example']['curve_adopted'] = True
    note['extensions']['graph_adoption'] = {'scope': 'local website graph; hosted deployment deferred',
        'scientific_review': 'User-authorized display of an unreviewed conditional derivation.',
        'analysis_sha256': row['analysis_sha256'], 'profiles': len(row['estimates']),
        'gnfs_profiles': nfs_ids, 'fallback_profiles': [p['profile_id'] for p in fallback]}
    note['conditions'] = ('Fresh issued RSA-KEM release-5 instances; exact per-configuration bit-RAM accounts. '
        'The graph uses four explicit premises where applicable: enough smooth relations, separating characters, '
        'a nontrivial useful-dependency functional, and the construction’s existing key-output validity bound. '
        'Finite GNFS probabilities remain uncalibrated. Independent scientific review and a 5–10-bit comparison are outstanding.')
    for item in note['sections']:
        item['body'] = item['body'].replace('Publication and graph replacement remain deferred.',
            'These conditional values now support the local graph. Hosted deployment remains deferred.')
        if item['id'] == 'current-cost':
            item['body'] += ('\n\nThe graph recomputes each configuration independently: '
                f'{len(gnfs)} use a complete GNFS account and {len(fallback)} retain the elementary bound. '
                'The linked assumptions identify their exact configuration scope. The curve is not extrapolated from this endpoint.')
    table = []
    for p in gnfs:
        v = p['parameters']
        # Round the prose success downward and work upward; machine data retain exact rationals/integers.
        from math import ceil, floor
        table.append(f"- **Stage {p['profile_id'].rsplit('-',1)[-1]} ({p['modulus_bits']} bits):** degree {v['degree']}; log₂ B = {v['bound_log2']}; log₂ L = {v['side_log2']}; {v.get('collection_strategy','traced')} collector. Work exponent ≤ {ceil(p['bits']*100)/100:.2f}; success ≥ {floor(p['analysis_success_decimal']*10000)/10000:.4f}.")
    note['sections'].extend([
        {'id': 'attack', 'title': 'The smallest configurations retain their earlier bound',
         'body': ('Stages ' + ', '.join(p['profile_id'].rsplit('-',1)[-1] for p in fallback)
            + ' retain the [complete trial-division account](' + original_url + '&note_section=attack). '
            'The attack tries the smaller factor, reconstructs the private exponent, decrypts and computes KDF3/SHA-256. '
            'Its work and memory budgets are unchanged. The applicable key-generation premise is now linked explicitly.\n\n'
            'The switch between algorithms can produce a small dip: these are separate constructive upper bounds, '
            'not a theorem that security decreases with modulus size. No values are smoothed to force monotonicity.')},
        {'id': 'graph-parameters', 'title': 'Exact parameters behind the graph',
         'body': ('Each configuration has a complete finite account with at least one-half success under its linked assumptions. Work exponents are logarithms base two of the bit-operation budgets. '
            'The numerical search only selects public parameters; the executing attack does not run that search. '
            'It checks a finite shortlist and does not claim a global optimum.\n\n' + '\n'.join(table)
            + '\n\nFor small boxes, the proved primitive-count certificate uses a smaller CRT cutoff; '
            'this changes the analytic lower bound, not the sieve or its selected relations. The chosen cutoff and exact '
            'integer/rational accounts are retained in the graph artifact. The same four assumptions have their '
            'per-configuration meaning in the canonical statements below.\n\n'
            'The original 936-choice study for RSA-3072 remains a separate endpoint study. '
            'Local display was requested by the user; it is not independent scientific approval or hosted publication.')},
    ])
    note['body'] = note['body'].replace('## Sources\n',
        '## 22. Local graph application\n\nThe exact per-configuration graph now uses this analysis with canonical, '
        'scoped premises and the original elementary fallback. The readable parameter list and four statement '
        'definitions are part of this same immutable revision. The graph proof supplement records the finite '
        'primitive-count refinement and the issued-key probability transfer; no attack is interpolated from RSA-3072. '
        'Independent scientific review and hosted deployment remain outstanding.\n\n## Sources\n')
    for name in ('crucible/data/rsa_nfs_attack_curves.json', 'crucible/attack_models/rsa_nfs_curve.py',
                 'scripts/build_rsa_nfs_curves.py', 'scripts/compose_rsa_graph_note.py',
                 'docs/rsa-nfs-graph-application.txt'):
        if (ROOT / name).exists():
            note['artifacts'].append({'path': name, 'sha256': hashlib.sha256((ROOT / name).read_bytes()).hexdigest()})
    return note
