"""Independent, data-only checks of fixed-work sessions and measurement windows."""
from statistics import median

from crucible.resource_identity import strict_json
from crucible.resource_publications import digest
from scripts.verify_reference_archive import SHA, require, timestamp

CONTROLS = {'integer-mix': (2**25, 0), 'memory-4mib': (2**27, 2**22),
            'memory-8mib': (2**27, 2**23), 'memory-sweep': (2**27, 2**24), 'memory-64mib': (2**27, 2**26)}
CHECKSUMS = {'integer-mix': '3cd9ed8e94d25764', 'memory-4mib': '23a34bba54053b26',
             'memory-8mib': 'ef5194e0b53f3586', 'memory-sweep': 'bf6e00512b8bda4a',
             'memory-64mib': 'd63580761ef03479'}
GATED = ('integer-mix', 'memory-4mib', 'memory-8mib', 'memory-64mib')
SPREAD_LIMITS = {'memory-64mib': 0.10}
PHASES = ('early', 'late')


def sealed(record):
    require(type(record) is dict and record.get('sha256') == digest({
        k: v for k, v in record.items() if k != 'sha256'}), 'Changed control receipt')
    return record


def document(path, limit=1024**2):
    require(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= limit,
            'Missing or oversized reference document')
    return sealed(strict_json(path.read_bytes()))


def spread(values):
    return (max(values) - min(values)) / median(values)


def verify_policy(policy):
    expected = dict(sessions=3, minimum_boots=2, minimum_session_gap_seconds=1800,
                    phases=list(PHASES), samples_per_control_per_phase=7,
                    minimum_sample_ns=50_000_000, maximum_sample_ns=60_000_000_000,
                    maximum_session_median_spread=0.05, maximum_within_session_drift=0.05,
                    maximum_cpu_steal_fraction=0.01, maximum_swap_pages=0,
                    working_bytes={name: spec[1] for name, spec in CONTROLS.items()},
                    checksums=CHECKSUMS, spread_controls=list(GATED), diagnostic_spread=['memory-sweep'],
                    spread_limits=SPREAD_LIMITS)
    require(digest(policy) == digest(expected), 'Different fixed-work policy')


def check_spread(name, value, limit, diagnostics, label, reason):
    if value > SPREAD_LIMITS.get(name, limit):
        require(name == 'memory-sweep', reason)
        diagnostics.add(label)


def inspect_window(window, summary, number, diagnostics, policy):
    """Measure drift from every raw observation, including the slower phases."""
    before, after = window['before'], window['after']
    require(window['status'] == 'complete' and SHA.fullmatch(before['boot_sha256'])
            and before['boot_sha256'] == after['boot_sha256']
            and timestamp(window['started_utc']) <= timestamp(before['observed_utc'])
            <= timestamp(after['observed_utc']) <= timestamp(window['finished_utc']),
            'Incomplete control window or changed boot')
    keys = ('cpu_ticks', 'cpu_steal_ticks', 'swap_in_pages', 'swap_out_pages', 'monotonic_ns')
    require(all(type(before[k]) is type(after[k]) is int and 0 <= before[k] <= after[k] for k in keys),
            'Invalid control counters')
    counters = {k: after[k] - before[k] for k in keys}
    require(counters['monotonic_ns'] > 0 and counters['cpu_ticks'] > 0
            and counters['cpu_steal_ticks'] / counters['cpu_ticks'] <= policy['maximum_cpu_steal_fraction']
            and counters['swap_in_pages'] + counters['swap_out_pages'] <= policy['maximum_swap_pages'],
            'Invalid clock, CPU steal or paging during collection')
    require(summary['counter_deltas'] == {k: counters[k] for k in keys[:-1]}
            and summary['cpu_steal_fraction'] == counters['cpu_steal_ticks'] / counters['cpu_ticks'],
            'Scheduling summary differs')
    samples = window['samples']
    count = policy['samples_per_control_per_phase']
    names = tuple(CONTROLS)
    expected = [(name, phase, i) for phase in PHASES for i in range(count)
                for name in (names[::-1] if i % 2 else names)]
    require([(s['control'], s['phase'], s['index']) for s in samples] == expected,
            'Missing or repeated control samples or different order')
    for s in samples:
        name = s['control']
        require(set(s) == {'index', 'control', 'phase', 'elapsed_ns', 'process_cpu_ns',
                           'iterations', 'working_bytes', 'checksum'}
                and all(type(s[k]) is int for k in ('index', 'elapsed_ns', 'process_cpu_ns', 'iterations', 'working_bytes'))
                and (s['iterations'], s['working_bytes']) == CONTROLS[name]
                and 0 < s['process_cpu_ns'] <= policy['maximum_sample_ns']
                and policy['minimum_sample_ns'] <= s['elapsed_ns'] <= policy['maximum_sample_ns']
                and s['checksum'] == CHECKSUMS[name],
                'The fixed work, checksum or sample duration changed')
    if 'operation_start' in window:
        for phase, left, right in (('early', before['observed_utc'], window['operation_start']),
                                   ('late', window['operation_finish'], after['observed_utc'])):
            elapsed = sum(s['elapsed_ns'] for s in samples if s['phase'] == phase)
            require((timestamp(right) - timestamp(left)).total_seconds() * 1e9 >= elapsed,
                    'Control measurements do not fit around the operation')
    require(counters['monotonic_ns'] >= sum(s['elapsed_ns'] for s in samples),
            'Control observations cannot fit in recorded interval')
    medians, reconstructed = {}, {}
    for name in CONTROLS:
        rows = [s for s in samples if s['control'] == name]
        phases, shares = [], {}
        for phase in PHASES:
            block = [s for s in rows if s['phase'] == phase]
            elapsed = sum(s['elapsed_ns'] for s in block)
            cpu = sum(s['process_cpu_ns'] for s in block)
            require(abs(elapsed - cpu) / elapsed <= policy['maximum_within_session_drift'],
                    'Control process CPU time differs from elapsed time')
            shares[phase] = cpu / elapsed
            phases.append(median(s['elapsed_ns'] for s in block))
        values = [s['elapsed_ns'] for s in rows]
        pooled = median(values)
        drift = abs(phases[1] - phases[0]) / pooled
        check_spread(name, drift, policy['maximum_within_session_drift'], diagnostics,
                     f'session-{number}:{name}:phase-drift', 'Control drift during a measured interval')
        medians[name] = (pooled, phases)
        reconstructed[name] = dict(median_ns=pooled, min_ns=min(values), max_ns=max(values),
                                   samples=len(values), phase_medians_ns=dict(zip(PHASES, phases)),
                                   process_cpu_shares=shares, within_session_drift=drift)
    require(summary['controls'] == reconstructed, 'Control summary differs')
    return medians


def verify_controls(candidate, evidence):
    plan, report, quality = candidate['plan'], candidate['qualification'], candidate['quality']
    policy = plan['controls']
    verify_policy(policy)
    require(report['format'] == 'crucible-reference-qualification-v4-assessment'
            and report['official_reference_ready'] is False
            and digest(report['policy']) == digest(policy) and report['status'] == 'controls-repeatable'
            and report['profile_sha256'] == plan['measurement']['profile_sha256']
            and quality['status'] == 'stable' and report['issues'] == quality['issues'] == [],
            'Incomplete or failed reference assessment')
    count = policy['sessions']
    sessions = evidence / 'qualification/sessions'
    require(count == len(report['sessions']) == 3
            and {p.name for p in sessions.iterdir()} == {'01', '02', '03'},
            'Expected all three qualification sessions')
    prev, boots = None, set()
    session_diagnostics, window_diagnostics = set(), set()
    program = report['sessions'][0]['control_sha256']
    require(SHA.fullmatch(program), 'Missing fixed-work executable identity')
    phase_values, session_values = ({name: [] for name in CONTROLS} for _ in range(2))
    for i, summary in enumerate(report['sessions'], 1):
        row = document(sessions / f'{i:02d}' / 'session.json')
        require(row['format'] == 'crucible-reference-qualification-v4-session'
                and type(row['number']) is int and row['number'] == summary['number'] == i
                and row['sha256'] == summary['receipt_sha256']
                and row['campaign_sha256'] == report['campaign_sha256']
                and row['build']['executable_sha256'] == summary['control_sha256'] == program
                and row['before']['boot_sha256'] == summary['boot_sha256']
                and all(row[k] == summary[k] for k in ('started_utc', 'finished_utc')),
                'Wrong qualification session')
        start = timestamp(row['started_utc'])
        require(prev is None or (start - prev).total_seconds() >= policy['minimum_session_gap_seconds'],
                'Qualification sessions too close together')
        prev = timestamp(row['finished_utc'])
        boots.add(row['before']['boot_sha256'])
        for name, (pooled, phases) in inspect_window(row, summary, i, session_diagnostics, policy).items():
            session_values[name].append(pooled)
            phase_values[name].extend(phases)
    require(len(boots) >= policy['minimum_boots'], 'Missing independent boot')
    limit = policy['maximum_session_median_spread']
    comparisons = {}
    for name in CONTROLS:
        sessions_spread, phases_spread = spread(session_values[name]), spread(phase_values[name])
        for kind, value in (('phase', phases_spread), ('session', sessions_spread)):
            check_spread(name, value, limit, session_diagnostics, f'{name}:between-{kind}-spread',
                         'Qualification samples are unstable')
        comparisons[name] = dict(session_medians_ns=session_values[name], relative_spread=sessions_spread,
                                 phase_medians_ns=list(phase_values[name]), phase_relative_spread=phases_spread)
    require(report['comparisons'] == comparisons and report['diagnostics'] == sorted(session_diagnostics),
            'Qualification samples or diagnostics disagree with the assessment')

    boot, tick = None, -1
    require(len(candidate['reports']) == len(quality['windows']) == len(plan['policy']['routes']) == 11,
            'Missing comparison windows')
    for i, (item, checked) in enumerate(zip(candidate['reports'], quality['windows']), 1):
        window = sealed(item['window'])
        before, after = window['before'], window['after']
        boot = boot or before['boot_sha256']
        require(window['format'] == 'crucible-reference-campaign-v4-window'
                and item['key'] == window['key'] == checked['key'] and window['sha256'] == checked['window_sha256']
                and item['inventory_sha256'] == window['inventory_sha256']
                and window['control_sha256'] == program and window['plan_sha256'] == candidate['preparation_sha256']
                and before['boot_sha256'] == boot and before['monotonic_ns'] > tick
                and prev <= timestamp(window['started_utc'])
                and timestamp(before['observed_utc']) <= timestamp(window['operation_start'])
                <= timestamp(window['operation_finish']) <= timestamp(after['observed_utc']),
                'Reference control window does not bracket its exact report')
        prev, tick = timestamp(window['finished_utc']), after['monotonic_ns']
        for name, (_, phases) in inspect_window(window, checked, i, window_diagnostics, policy).items():
            phase_values[name].extend(phases)
    measured = {name: spread(values) for name, values in phase_values.items()}
    for name, value in measured.items():
        check_spread(name, value, limit, window_diagnostics, name + ':between-route-spread',
                     'Combined controls are unstable')
    require(measured == quality['relative_spread'] and quality['diagnostics'] == sorted(window_diagnostics),
            'Combined controls or diagnostics disagree with the assessment')
    return measured
