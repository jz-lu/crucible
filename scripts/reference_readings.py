"""Bind ordinary note editions to the same reviewed comparison as the plots."""
from copy import deepcopy
from datetime import datetime
from functools import lru_cache

from crucible import notebook, reference_resources as refs

COMPARISON = 'bb3e1bbb441b65e2f969a765251848c59dd80211f1f184b04197e9182875e0fc'
PREVIOUS = {
    'mr39': '2ed2d77570f417b83db1319e622f3d09b1580ca2e78781fc52d569aa5330e999',
    'csidh-kem': '010490f9c81f6a9913efbeb9c588168b367de233bc35cc6907fdfb9522f8d3d3',
    'qfesta-kem': '13ba130f7be4729c5c3319bf3797d9bd23f8b37925596d94c0b23b38aa1bcfb3',
}
TITLES = {
    'mr39': 'MinRank', 'csidh-kem': 'CSIDH-KEM', 'qfesta-kem': 'QFESTA Split',
    'classic-mceliece': 'Classic McEliece', 'dhkem-x25519': 'Elliptic-curve DH',
    'frodokem': 'Frodo', 'hqc': 'HQC', 'ml-kem': 'Module lattice', 'rsa-kem': 'RSA',
    'sntrup': 'Streamlined NTRU Prime', 'teaching-dh-kem': 'Finite-field DH',
}


def comparison():
    current = refs._index().get('comparison')
    if not current or current['sha256'] != COMPARISON:
        raise ValueError('A new comparison requires review of the measurement notes')
    rows = [refs._entry(ident) for ident in current['report_ids']]
    if len(rows) != len(TITLES) or {row['scheme_id'] for row in rows} != TITLES.keys():
        raise ValueError('The measurement note must cover the whole comparison')
    return current, {row['scheme_id']: row for row in rows}


def edition_time():
    _, reports = comparison()
    last = max(datetime.fromisoformat(row['metadata']['source']['measured_at']) for row in reports.values())
    return int(last.timestamp() * 1000) + 1


def citation(row):
    scheme, version = row['scheme_id'], row['version']
    url = '/api/resource-publications/' + row['id'] + '/download'
    if (row['metadata']['evidence_url'] != url or refs.default_id(scheme, version) != row['id']):
        raise ValueError('Note evidence differs from the displayed report')
    return {'title': f'{TITLES[scheme]} · {version} · Reference VM measurements (ZIP)',
            'url': 'https://crucible.fail' + url}


@lru_cache(maxsize=3)
def endpoint(scheme, version, identity):
    report = refs.document(scheme, version, identity)
    if report is None or report['publication']['provenance']['comparison_sha256'] != COMPARISON:
        raise ValueError('Missing comparison evidence')
    rows = report['resources']['configurations']
    if len(rows) != {'mr39': 10, 'csidh-kem': 64, 'qfesta-kem': 32}[scheme]:
        raise ValueError('Unexpected number of levels in the note')
    config = rows[-1]
    sizes = config['sizes_bytes']
    if (sizes['public_key'], sizes['ciphertext']) != {
            'mr39': (16420, 15803), 'csidh-kem': (64, 64), 'qfesta-kem': (255, 502)}[scheme]:
        raise ValueError('The measurements no longer support the byte counts in the note')
    native, = config['native_evidence']
    result = []
    for operation in ('encapsulate', 'decapsulate'):
        duration = native['computation'][operation]['duration_ns']
        if duration['n'] != 100 or duration['median'] <= 0:
            raise ValueError('The note needs the median of 100 complete observations')
        result.append(f"{duration['median'] / 1_000_000:.3g}")
    return tuple(result)


def update_costs(previous, old_citation):
    context = previous['extensions']['scheme_context']
    scheme, version = context['scheme_id'], context['version']
    _, reports = comparison()
    row = reports[scheme]
    if (notebook._hash(previous) != PREVIOUS[scheme] or row['version'] != version
            or previous['references'].count(old_citation) != 1):
        raise ValueError('Expected the exact earlier note and measurement citation')
    note = deepcopy(previous)
    note['references'][note['references'].index(old_citation)] = citation(row)
    enc, dec = endpoint(scheme, version, row['id'])
    # The MinRank paragraph compares serialized lengths. No timing claim to replace.
    if scheme != 'mr39':
        section = note['sections'][-1]
        motivation = {
            'csidh-kem': 'Faster curve arithmetic could shorten the wait without adding a byte to either message.',
            'qfesta-kem': 'How much of that time goes to combining the paths, and how much to checking the result? '
                          'Timing the two steps separately would show where a faster implementation would help most.',
        }
        section['body'] = (section['body'].rsplit('\n\n', 1)[0] + '\n\n'
                           f'On the reference VM, encapsulation took **{enc} ms** and decapsulation **{dec} ms** '
                           'at this setting. Each figure is the median of 100 warm calls. ' + motivation[scheme])
    notebook.NoteContent.model_validate(note)
    return note
