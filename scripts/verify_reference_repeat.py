"""Independent, data-only reconstruction of all staggered timing repeats."""
from statistics import median

from crucible.resource_publications import digest
from scripts.verify_reference_archive import OPS, require
from scripts.verify_reference_controls import document

POLICY = dict(format='crucible-reference-repeat-v1', rounds=5, warmups=3, trials=20,
              order=list(OPS), maximum_ratio=1.25, hold_at_changed_operations=2)
COUNTERS = ('monotonic_ns', 'cpu_ticks', 'cpu_steal_ticks', 'swap_in_pages', 'swap_out_pages')


def check_interval(previous, first, last):
    require(all(type(point[key]) is int and point[key] >= 0 for key in COUNTERS for point in (first, last))
            and first['boot_sha256'] == previous['boot_sha256'] == last['boot_sha256']
            and all(previous[key] <= first[key] <= last[key] for key in COUNTERS)
            and previous['monotonic_ns'] < first['monotonic_ns'] < last['monotonic_ns']
            and last['swap_in_pages'] == previous['swap_in_pages']
            and last['swap_out_pages'] == previous['swap_out_pages'],
            'Repeat round rebooted, paged or reset its counters')
    wall = last['cpu_ticks'] - first['cpu_ticks']
    stolen = last['cpu_steal_ticks'] - first['cpu_steal_ticks']
    require(wall > 0 and stolen * 100 <= wall, 'Repeat round CPU scheduling failure')


def verify_repeat(candidate, evidence, targets):
    """Reject omitted calls, reordered workers, a different plan or a missing review flag."""
    require(digest(candidate['plan']['repeat']) == digest(POLICY)
            and len(targets) == 490 == len({t['request'] for t in targets}),
            'Different reference repeat rule or coverage')
    folder = evidence / 'repeat'
    files = [f'{n}.json' for n in range(1, 6)]
    require(folder.is_dir() and not folder.is_symlink() and sorted(p.name for p in folder.iterdir()) == files,
            'Missing or extra timing repeat')
    previous = candidate['reports'][-1]['window']['after']
    plan = digest(targets)
    hashes = []
    calls = {t['request']: {op: [] for op in OPS} for t in targets}
    for number, name in enumerate(files, 1):
        block = document(folder / name, 8 * 1024**2)
        require(block['format'] == POLICY['format'] and type(block['round']) is int and block['round'] == number
                and block['preparation_sha256'] == candidate['preparation_sha256']
                and block['plan_sha256'] == plan and len(block['rows']) == len(targets),
                'Repeat changed its plan, order or primary data')
        check_interval(previous, block['before'], block['after'])
        previous = block['after']
        tick = block['before']['monotonic_ns']
        for target, row in zip(targets, block['rows']):
            request, start, end, timings = row
            require(request == target['request'] and type(start) is type(end) is int
                    and tick <= start < end <= previous['monotonic_ns']
                    and type(timings) is list and len(timings) == 60
                    and all(type(value) is int and value >= 0 for value in timings)
                    and sum(timings) <= end - start, 'Invalid repeat worker or timings')
            for index, value in enumerate(timings):
                calls[request][OPS[index % 3]].append(value)
            tick = end
        hashes.append(block['sha256'])

    flags = []
    for item in targets:
        changes = {}
        for op, primary in zip(OPS, item['medians'], strict=True):
            observed = calls[item['request']][op]
            check = median(observed)
            require(len(observed) == 100 and min(primary, check) > 0, 'Incomplete or unresolved repeat')
            if max(primary, check) * 4 > min(primary, check) * 5:
                changes[op] = [primary, check]
        require(len(changes) <= 1, 'Several operations disagree with the repeat measurements')
        if changes:
            flags.append(dict(request=item['request'], medians_ns=changes))
    expected = dict(format=POLICY['format'], plan_sha256=plan, settings=490, measured_calls=147000,
                    rounds=hashes, review=flags)
    require(digest(expected) == digest(candidate['repeat']), 'Repeat observations disagree with the review')
    return flags
