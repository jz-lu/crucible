"""Exercise the second reader without native code, a benchmark host or a live service."""
import json

import pytest

from crucible.resource_publications import digest
from scripts.verify_reference_repeat import POLICY, verify_repeat


@pytest.fixture
def repeat_records(tmp_path):
    targets = [dict(id=digest(i), request=digest([i]), binary=digest([i, 1]), medians=[100, 100, 100])
               for i in range(490)]

    def tick(n):
        return dict(monotonic_ns=n, cpu_ticks=n, cpu_steal_ticks=0, swap_in_pages=0, swap_out_pages=0,
                    boot_sha256='0' * 64)

    candidate = dict(plan={'repeat': POLICY.copy()}, preparation_sha256='a' * 64,
                     reports=[{'window': {'after': tick(1)}}])
    summary = dict(format=POLICY['format'], plan_sha256=digest(targets), settings=490,
                   measured_calls=147000, rounds=[], review=[])
    candidate['repeat'] = summary
    dest = tmp_path / 'repeat'
    dest.mkdir()
    for number in range(1, 6):
        base = number * 10000000
        block = dict(format=summary['format'], preparation_sha256='a' * 64, round=number,
                     plan_sha256=summary['plan_sha256'], before=tick(base), after=tick(base + 9900000),
                     rows=[[t['request'], base + 20000 * i, base + 20000 * (i + 1), [100] * 60]
                           for i, t in enumerate(targets)])
        block['sha256'] = digest(block)
        summary['rounds'].append(block['sha256'])
        (dest / f'{number}.json').write_text(json.dumps(block))
    return candidate, tmp_path, targets


def mutate(candidate, folder, number, change):
    path = folder / 'repeat' / f'{number}.json'
    data = json.loads(path.read_bytes())
    del data['sha256']
    change(data)
    data['sha256'] = digest(data)
    candidate['repeat']['rounds'][number - 1] = data['sha256']
    path.write_text(json.dumps(data))


def test_repeat_coverage_and_order(repeat_records):
    candidate, folder, targets = repeat_records
    assert verify_repeat(candidate, folder, targets) == []
    with pytest.raises(ValueError, match='coverage'):
        verify_repeat(candidate, folder, targets[1:])
    with pytest.raises(ValueError, match='plan'):
        verify_repeat(candidate, folder, targets[::-1])
    (folder / 'repeat' / '1.json').rename(folder / 'repeat' / '6.json')
    with pytest.raises(ValueError, match='Missing or extra'):
        verify_repeat(candidate, folder, targets)


@pytest.mark.parametrize('alter', [
    lambda doc: doc['rows'].reverse(),
    lambda doc: doc['rows'][-1][3].pop(),
    lambda doc: doc['rows'][-1][3].__setitem__(0, True),
    lambda doc: doc['rows'][-1][3].__setitem__(0, 20000),
    lambda doc: doc['rows'][-1].__setitem__(1, doc['rows'][0][1]),
    lambda doc: doc['after'].update(cpu_steal_ticks=100000),
    lambda doc: doc['before'].update(boot_sha256='b' * 64),
    lambda doc: doc['after'].update(swap_in_pages=1),
    lambda doc: doc.update(round=True),
    lambda doc: doc.update(preparation_sha256='c' * 64),
])
def test_rehashed_bad_repeat_is_rejected(repeat_records, alter):
    candidate, folder, targets = repeat_records
    mutate(candidate, folder, 1, alter)
    with pytest.raises(ValueError):
        verify_repeat(candidate, folder, targets)


def test_changes_in_both_directions(repeat_records):
    candidate, folder, targets = repeat_records
    for n in range(1, 6):
        mutate(candidate, folder, n, lambda doc: doc['rows'][0].__setitem__(3, [80, 125, 100] * 20))
    assert not verify_repeat(candidate, folder, targets)
    for n in range(1, 6):
        mutate(candidate, folder, n, lambda doc: doc['rows'][0].__setitem__(3, [79, 125, 100] * 20))
    with pytest.raises(ValueError, match='disagree with the review'):
        verify_repeat(candidate, folder, targets)
    flags = [dict(request=targets[0]['request'], medians_ns={'keygen': [100, 79.0]})]
    candidate['repeat']['review'] = flags
    assert verify_repeat(candidate, folder, targets) == flags
    for n in range(1, 6):
        mutate(candidate, folder, n, lambda doc: doc['rows'][0].__setitem__(3, [79, 126, 100] * 20))
    with pytest.raises(ValueError, match='Several operations'):
        verify_repeat(candidate, folder, targets)
