"""Regression coverage for the offline, all-schemes comparison importer."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import zipfile

import pytest

from crucible import reference_resources as ref
from crucible.resource_publications import canonical, digest
from scripts import package_reference_cohort as pack
from scripts import verify_reference_archive as archive
from scripts import verify_reference_controls as controls

# The historical report stays immutable and downloadable after a cutover.
HISTORICAL = '52d33c462724d30e0cc26bf7cabe24854651c10b92d0da3568017c2432cef180'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def seal(value):
    value.pop('sha256', None)
    value['sha256'] = digest(value)
    return value


@pytest.fixture
def historical():
    publication = ref.document('ml-kem', 'compressed-research-v4', HISTORICAL)['publication']
    with zipfile.ZipFile(ref.archive(HISTORICAL)) as source:
        files = {name: source.read(name) for name in source.namelist() if name.startswith('report/')}
    batch = json.loads(files['report/batch.json'])
    window = {'operation_start': batch['started_utc'], 'operation_finish': batch['finished_utc']}
    report = {'inventory_sha256': sha(files['report/inventory.json']),
              'resources_sha256': sha(files['report/resources.json']), 'binding': publication['binding']}
    return report, files, publication['measurement'], window


def repack(tmp_path, report, files):
    path = tmp_path / 'repacked.zip'
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as target:
        for name, raw in files.items():
            target.writestr(name, raw)
    report.update(archive_bytes=path.stat().st_size, archive_sha256=sha(path.read_bytes()))
    return path


def replace(report, files, name, value):
    # Regenerate the surrounding hashes to exercise the semantic checks too.
    files[name] = canonical(value)
    inventory = json.loads(files['report/inventory.json'])
    entry = next(item for item in inventory['files'] if 'report/' + item['path'] == name)
    entry.update(bytes=len(files[name]), sha256=sha(files[name]))
    files['report/inventory.json'] = canonical(inventory)
    report.update(inventory_sha256=sha(files['report/inventory.json']),
                  resources_sha256=sha(files['report/resources.json']))


def test_reconstruct_historical_report_without_admitting_it_as_new(tmp_path, historical):
    report, files, measurement, window = historical
    path = repack(tmp_path, report, files)
    batch, resources = archive.verify_archive(path, report, measurement, window)
    assert len(resources['configurations']) == 6
    pack.verify_rows(report['binding'], resources, batch)
    current = pack.reviewed_inputs()['plan']['measurement']
    assert current['profile_sha256'] != measurement['profile_sha256']
    for field in ('profile_sha256', 'measurement_producer_sha256'):
        with pytest.raises(ValueError, match='machine, producer or batch'):
            archive.verify_files(report, files, measurement | {field: 'f' * 64}, window)
    with pytest.raises(ValueError, match='machine, producer or batch'):
        archive.verify_archive(path, report, current, window)
    with pytest.raises(ValueError, match='ZIP identity'):
        archive.verify_archive(path, report | {'archive_sha256': '0' * 64}, measurement, window)
    with pytest.raises(ValueError, match='outside its control window'):
        archive.verify_files(report, files, measurement, window | {'operation_start': window['operation_finish']})


def test_portable_replay_uses_an_independent_pin_and_staging_requires_the_adapter(
        tmp_path, historical, monkeypatch):
    from crucible import registry
    report, files, measurement, window = historical
    report['key'] = 'ml-kem@compressed-research-v4'
    pin = 'f086a8476ddeb7d6f30d37cdbbb7df51d361e003123b65b584e45fec923eeb8e'
    path = repack(tmp_path, report, files)

    def unavailable(*args):
        raise RuntimeError("No native worker")

    monkeypatch.setattr(registry, 'adapter_for', unavailable)
    archive.verify_archive(path, report, measurement, window, reviewed_binding_sha256=pin)
    with pytest.raises(ValueError, match='Cannot load the reviewed adapter for ml-kem@'):
        pack.check_packaging_host([report])
    with pytest.raises(RuntimeError, match='No native worker'):
        archive.verify_files(report, files, measurement, window)
    report['binding']['profiles'][0]['protocol_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='reviewed website binding'):
        archive.verify_files(report, files, measurement, window, reviewed_binding_sha256=pin)


def test_only_exact_archive_inventory_is_allowed(tmp_path, historical):
    report, files, measurement, window = historical
    with pytest.raises(ValueError, match='Unlisted'):
        archive.verify_files(report, files | {'report/extra': b'other'}, measurement, window)
    without_run = dict(files)
    without_run.pop(next(n for n in files if n.endswith('receipt.json.gz')))
    with pytest.raises(ValueError, match='inventory differs'):
        archive.verify_files(report, without_run, measurement, window)
    path = repack(tmp_path, report, files)
    with zipfile.ZipFile(path, 'a') as target, pytest.warns(UserWarning, match='Duplicate'):
        target.writestr('report/inventory.json', files['report/inventory.json'])
    report.update(archive_bytes=path.stat().st_size, archive_sha256=sha(path.read_bytes()))
    with pytest.raises(ValueError, match='duplicate'):
        archive.verify_archive(path, report, measurement, window)


@pytest.mark.parametrize('case,reason', [
    ('timing', 'graph timing'), ('first', 'first-call'), ('rss', 'process RSS'),
    ('profile', 'different implementation or machine'), ('cached', 'original collection history'),
    ('chart-compiler', 'chart profile'), ('chart-method', 'chart profile'),
    ('chart-environment', 'chart profile'), ('chart-snapshot', 'chart profile'),
    ('chart-context', 'different implementation or machine'), ('chart-extra', 'chart profile'),
])
def test_rehashing_a_changed_graph_or_retry_cannot_hide_it(historical, case, reason):
    report, files, measurement, window = historical
    name = 'report/resources.json'
    data = json.loads(files[name])
    evidence = data['configurations'][0]['native_evidence'][0]
    if case == 'timing':
        evidence['computation']['encapsulate']['duration_ns']['median'] += 1
    elif case == 'first':
        evidence['first_call']['decapsulate']['duration_ns']['median'] += 1
    elif case == 'rss':
        evidence['memory_components']['keygen:rss']['values']['median'] += 1
    elif case.startswith('chart-'):
        view = evidence['profile']
        if case == 'chart-compiler':
            view['compiler'] = 'another compiler'
        elif case == 'chart-method':
            view['method']['clock'] = 'a different clock'
        elif case == 'chart-environment':
            view['environment']['cpu'] = 'a different model'
        elif case == 'chart-snapshot':
            evidence['environment_observations']['usable_ram_bytes'] += 1
        elif case == 'chart-extra':
            view['extra'] = True
        else:
            view['platform_context']['sha256'] = '0' * 64
        evidence['comparison_profile'] = digest(view)
    elif case == 'profile':
        evidence['profile']['platform_context']['declaration']['reference_profile']['cpu'] = 999
        evidence['comparison_profile'] = digest(evidence['profile'])
    else:
        name = 'report/measurement-settings.json'
        data = json.loads(files[name])
        data['runs'][0]['reused'] = True
    replace(report, files, name, data)
    with pytest.raises(ValueError, match=reason):
        archive.verify_files(report, files, measurement, window)


@pytest.mark.parametrize('case,reason', [
    ('adapter', 'adapter self-test'), ('agreement', 'native reference observations'),
    ('work', 'memory fixtures'), ('machine', 'different reference machine'),
    ('workers', 'Unstable worker timing'), ('sample', 'native reference observations'),
    ('memory', 'RSS observations'), ('memory-size', 'RSS observations'),
    ('stack-amount', 'native stack differs'), ('stack-exit', 'native stack observations'),
    ('baseline-amount', 'RSS baseline differs'), ('baseline-output', 'RSS baseline observations'),
    ('swapped-events', 'worker schedule'), ('no-clock', 'worker schedule'), ('no-setup', 'worker schedule'),
    ('short-key', 'native reference observations'), ('short-ciphertext', 'native reference observations'),
    ('short-secret', 'native reference observations'),
])
def test_failed_raw_checks_reject_the_report_even_after_rehashing(historical, case, reason):
    report, files, _, _ = historical
    native = json.loads(files['report/measurement-settings.json'])['runs'][0]['native']
    record = json.loads(files['report/' + native['record']])
    receipt = json.loads(gzip.decompress(files['report/' + native['receipt']]))
    data = json.loads(files['report/resources.json'])['configurations'][0]
    evidence = data['native_evidence'][0]
    profile = json.loads(files['report/batch.json'])['profile']
    events = receipt['timing_attempts'][0]['events']
    if case == 'adapter':
        receipt['adapter_checks'][0]['result']['status'] = 1
    elif case == 'work':
        receipt['fixture_attempts'].pop()
    elif case == 'machine':
        receipt['environment']['hardware']['model name'] = 'Different CPU'
    elif case == 'agreement':
        next(e for e in events if e.get('operation') == 'decapsulate')['agreement'] = False
    elif case == 'sample':
        next(e for e in events if e.get('phase') == 'warmup')['status'] = 1
    elif case == 'swapped-events':
        events[2], events[3] = events[3], events[2]
    elif case in ('no-clock', 'no-setup'):
        events.pop(1 if case == 'no-clock' else 0)
    elif case in ('stack-amount', 'stack-exit', 'baseline-amount', 'baseline-output'):
        method = 'stack' if case.startswith('stack-') else 'rss-baseline'
        row = next(a for a in receipt['memory_attempts'] if a['method'] == method)
        event = row['events'][0]
        if case == 'stack-amount':
            event['stack_watermark_bytes'] += 1
        elif case == 'stack-exit':
            row['outcome']['exit_code'] = 1
        elif case == 'baseline-amount':
            event['process_peak_rss_bytes'] += 1
        else:
            event['lengths']['private_key'] = 1
    elif case == 'memory-size':
        row = next(a for a in receipt['memory_attempts'] if a['method'] == 'rss' and a['operation'] == 'keygen')
        row['events'][0]['lengths']['private_key'] = 0
    elif case.startswith('short-'):
        phase, op, field = {'key': ('first-call', 'keygen', 'public_key'),
                            'ciphertext': ('warmup', 'encapsulate', 'ciphertext'),
                            'secret': ('measured', 'decapsulate', 'shared_secret')}[case[6:]]
        next(e for e in events if e.get('phase') == phase and e['operation'] == op)['lengths'][field] = 0
    elif case == 'memory':
        next(a for a in receipt['memory_attempts'] if a['method'] == 'rss')['outcome']['exit_code'] = 1
    else:
        # Rebuild internally consistent summary statistics after a process-wide slowdown.
        import statistics
        for op in archive.OPS:
            workers = [[e for e in attempt['events'] if e.get('phase') == 'measured'
                        and e['operation'] == op] for attempt in receipt['timing_attempts']]
            for event in workers[0]:
                event['duration_ns'] *= 5
            evidence['computation'][op].update(
                duration_ns=archive.stats([e['duration_ns'] for w in workers for e in w]),
                worker_medians_ns=[statistics.median(e['duration_ns'] for e in w) for w in workers])
        record['summary'][data['configuration']]['computation'] = evidence['computation']
    record['payload_sha256'] = seal(receipt)['sha256']
    with pytest.raises(ValueError, match=reason):
        archive.check_native(receipt, record, evidence, data['configuration'], profile, report['binding'])


def control_summary(early, late):
    mid = (early + late) / 2
    return dict(median_ns=mid, phase_medians_ns=dict(early=early, late=late), samples=14,
                max_ns=max(early, late), min_ns=min(early, late), process_cpu_shares=dict(early=1.0, late=1.0),
                within_session_drift=abs(late - early) / mid)


@pytest.fixture
def candidate_controls(tmp_path):
    """Deterministic 100 ms test clock with real schedule sizes and no scheme data."""
    plan = pack.reviewed_inputs()['plan']
    policy = plan['controls']
    program = 'a' * 64
    receipt = 'b' * 64
    qualification = dict(format='crucible-reference-qualification-v4-assessment', official_reference_ready=False,
                         status='controls-repeatable', issues=[], diagnostics=[], policy=policy, campaign_sha256=receipt,
                         profile_sha256=plan['measurement']['profile_sha256'], sessions=[], comparisons={})
    quality = dict(status='stable', windows=[], issues=[], diagnostics=[], relative_spread={})
    candidate = dict(qualification=qualification, plan=plan, quality=quality, reports=[], preparation_sha256='c' * 64)
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(3 + len(plan['policy']['routes'])):
        start = base + timedelta(minutes=31 * i)
        boot = ('1' if i == 0 else '2') * 64

        def stamp(seconds):
            return (start + timedelta(seconds=seconds)).isoformat()

        def counters(seconds):
            tick = i * 2000 + seconds
            return dict(observed_utc=stamp(seconds), monotonic_ns=tick * 10**9, cpu_ticks=100 * tick,
                        cpu_steal_ticks=0, swap_in_pages=0, swap_out_pages=0, boot_sha256=boot)

        names = tuple(controls.CONTROLS.items())
        samples = [dict(control=name, elapsed_ns=10**8, process_cpu_ns=10**8, iterations=n,
                        working_bytes=size, checksum=controls.CHECKSUMS[name], phase=phase, index=k)
                   for phase in controls.PHASES for k in range(policy['samples_per_control_per_phase'])
                   for name, (n, size) in (names[::-1] if k % 2 else names)]
        window = dict(status='complete', started_utc=stamp(0), finished_utc=stamp(10),
                      before=counters(1), after=counters(9), samples=samples)
        summary = {name: control_summary(10**8, 10**8) for name in controls.CONTROLS}
        scheduling = dict(cpu_steal_fraction=0.0,
                          counter_deltas=dict(cpu_steal_ticks=0, cpu_ticks=800, swap_in_pages=0, swap_out_pages=0))
        if i < 3:
            window.update(format='crucible-reference-qualification-v4-session', campaign_sha256=receipt,
                          number=i + 1, build={'executable_sha256': program})
            rows.append(seal(window))
            qualification['sessions'].append(dict(number=i + 1, started_utc=stamp(0), finished_utc=stamp(10),
                                                   receipt_sha256=window['sha256'], boot_sha256=boot,
                                                   control_sha256=program, controls=summary, **scheduling))
        else:
            key = plan['policy']['routes'][i - 3]['key']
            window.update(format='crucible-reference-campaign-v4-window', control_sha256=program, key=key,
                          operation_start=stamp(4.9), operation_finish=stamp(5.1), inventory_sha256=digest(key),
                          plan_sha256=candidate['preparation_sha256'])
            candidate['reports'].append(dict(window=seal(window), key=key, inventory_sha256=digest(key)))
            quality['windows'].append(dict(key=key, window_sha256=window['sha256'], controls=summary, **scheduling))
    for name in controls.CONTROLS:
        qualification['comparisons'][name] = dict(phase_medians_ns=[10**8] * 6, session_medians_ns=[10**8] * 3,
                                                  relative_spread=0.0, phase_relative_spread=0.0)
        quality['relative_spread'][name] = 0.0
    for i, row in enumerate(rows, 1):
        path = tmp_path / 'qualification/sessions' / f'{i:02d}' / 'session.json'
        path.parent.mkdir(parents=True)
        path.write_bytes(canonical(row))
    return candidate, tmp_path


def test_compare_every_raw_control_and_all_reviewed_routes(candidate_controls):
    candidate, evidence = candidate_controls
    assert controls.verify_controls(candidate, evidence) == {name: 0 for name in controls.CONTROLS}
    candidate['reports'].pop()
    with pytest.raises(ValueError, match='Missing comparison windows'):
        controls.verify_controls(candidate, evidence)


@pytest.mark.parametrize('case,reason', [
    ('checksum', 'checksum'), ('size', 'fixed work'), ('swapped', 'different order'),
    ('summary', 'summary differs'), ('counters', 'Scheduling'), ('gap', 'too close'), ('boot', 'independent boot'),
    ('program', 'bracket'), ('order', 'bracket'), ('truncated', 'fit around'), ('monotonic', 'cannot fit'),
    ('dropped', 'Missing or repeated'), ('duplicate', 'Missing or repeated'),
    ('cpu', 'CPU time'), ('steal', 'CPU steal'), ('swap', 'paging'),
    ('drift', 'drift'), ('between', 'Combined controls'), ('reported', 'disagree'),
])
def test_unstable_or_mismatched_controls_are_ineligible(candidate_controls, case, reason):
    candidate, evidence = candidate_controls
    window = candidate['reports'][0]['window']
    samples = window['samples']
    if case in ('gap', 'boot'):
        path = evidence / 'qualification/sessions/01/session.json'
        row = json.loads(path.read_bytes())
        first = candidate['qualification']['sessions'][0]
        if case == 'gap':
            row['finished_utc'] = first['finished_utc'] = '2024-01-01T00:10:00+00:00'
        else:
            row['before']['boot_sha256'] = row['after']['boot_sha256'] = first['boot_sha256'] = '2' * 64
        first['receipt_sha256'] = seal(row)['sha256']
        path.write_bytes(canonical(row))
    elif case == 'checksum':
        samples[2]['checksum'] = '1' * 16
    elif case == 'size':
        samples[2]['working_bytes'] = 2**22
    elif case == 'swapped':
        samples[1], samples[2] = samples[2], samples[1]
    elif case == 'summary':
        candidate['quality']['windows'][0]['controls']['memory-sweep']['max_ns'] += 1
    elif case == 'counters':
        candidate['quality']['windows'][0]['counter_deltas']['cpu_ticks'] += 1
    elif case == 'order':
        window['operation_finish'] = window['started_utc']
    elif case == 'truncated':
        window['operation_start'] = window['before']['observed_utc']
    elif case == 'monotonic':
        window['after']['monotonic_ns'] = window['before']['monotonic_ns'] + 1
    elif case == 'program':
        window['control_sha256'] = 'd' * 64
    elif case == 'dropped':
        samples.pop()
    elif case == 'duplicate':
        samples[1] = samples[0]
    elif case == 'cpu':
        samples[2]['process_cpu_ns'] //= 2
    elif case == 'steal':
        window['after']['cpu_steal_ticks'] += 9
    elif case == 'swap':
        window['after']['swap_out_pages'] += 1
    elif case == 'reported':
        candidate['quality']['relative_spread']['integer-mix'] = 0.01
    else:
        for s in samples:
            if s['control'] == 'memory-64mib' and (case == 'between' or s['phase'] == 'late'):
                s['elapsed_ns'] = s['process_cpu_ns'] = 112_000_000
        if case == 'between':
            candidate['quality']['windows'][0]['controls']['memory-64mib'] = control_summary(112_000_000, 112_000_000)
            candidate['quality']['relative_spread']['memory-64mib'] = 0.12
    candidate['quality']['windows'][0]['window_sha256'] = seal(window)['sha256']
    with pytest.raises(ValueError, match=reason):
        controls.verify_controls(candidate, evidence)


@pytest.mark.parametrize('control', ['memory-4mib', 'memory-8mib', 'memory-64mib', 'integer-mix', 'memory-sweep'])
def test_spread_gates_and_exact_diagnostics_for_each_control(candidate_controls, control):
    candidate, evidence = candidate_controls
    quality = candidate['quality']
    window = candidate['reports'][0]['window']
    for sample in window['samples']:
        if sample['control'] == control and sample['phase'] == 'late':
            sample['elapsed_ns'] = sample['process_cpu_ns'] = 112_000_000
    quality['windows'][0]['window_sha256'] = seal(window)['sha256']
    quality['windows'][0]['controls'][control] = control_summary(10**8, 112_000_000)
    quality['relative_spread'][control] = 0.12
    quality['diagnostics'] = [control + ':between-route-spread', f'session-1:{control}:phase-drift']
    if control != 'memory-sweep':
        with pytest.raises(ValueError, match='Control drift'):
            controls.verify_controls(candidate, evidence)
        return
    assert controls.verify_controls(candidate, evidence)[control] == 0.12
    quality['diagnostics'].pop()
    with pytest.raises(ValueError, match='diagnostics disagree'):
        controls.verify_controls(candidate, evidence)


@pytest.mark.parametrize('control', controls.GATED)
@pytest.mark.parametrize('excess_ns', [0, 1])
def test_stress_limit_only_applies_to_the_large_sweep(candidate_controls, control, excess_ns):
    candidate, evidence = candidate_controls
    quality = candidate['quality']
    report = quality['windows'][0]
    window = candidate['reports'][0]['window']
    half = 5_000_000 if control == 'memory-64mib' else 2_500_000
    lo, hi = 10**8 - half, 10**8 + half + excess_ns
    for sample in window['samples']:
        if sample['control'] == control:
            sample['elapsed_ns'] = sample['process_cpu_ns'] = lo if sample['phase'] == 'early' else hi
    report['window_sha256'] = seal(window)['sha256']
    report['controls'][control] = control_summary(lo, hi)
    quality['relative_spread'][control] = (hi - lo) / 10**8
    if excess_ns:
        with pytest.raises(ValueError, match='Control drift'):
            controls.verify_controls(candidate, evidence)
    else:
        assert controls.verify_controls(candidate, evidence)[control] == 2 * half / 10**8


def test_large_sweep_still_requires_process_cpu_agreement(candidate_controls):
    candidate, evidence = candidate_controls
    window = candidate['reports'][0]['window']
    for sample in window['samples']:
        if sample['control'] == 'memory-64mib':
            sample['process_cpu_ns'] = 94_999_999
    candidate['quality']['windows'][0]['window_sha256'] = seal(window)['sha256']
    with pytest.raises(ValueError, match='Control process CPU time'):
        controls.verify_controls(candidate, evidence)


def test_cannot_reuse_a_version_three_assessment(candidate_controls):
    candidate, evidence = candidate_controls
    candidate['qualification']['format'] = 'crucible-reference-qualification-v3-assessment'
    with pytest.raises(ValueError, match='failed reference assessment'):
        controls.verify_controls(candidate, evidence)


def test_original_sweep_qualification_is_retained_and_verified(candidate_controls):
    candidate, evidence = candidate_controls
    qual = candidate['qualification']
    path = evidence / 'qualification/sessions/01/session.json'
    row = json.loads(path.read_bytes())
    key = 'memory-sweep'
    for sample in row['samples']:
        if sample['control'] == key and sample['phase'] == 'late':
            sample['elapsed_ns'] = sample['process_cpu_ns'] = 120_000_000
    qual['sessions'][0]['receipt_sha256'] = seal(row)['sha256']
    path.write_bytes(canonical(row))
    qual['sessions'][0]['controls'][key] = control_summary(10**8, 120_000_000)
    values = qual['comparisons'][key]
    values['phase_medians_ns'][1] = 120_000_000
    values['session_medians_ns'][0] = 110_000_000
    values.update(relative_spread=0.1, phase_relative_spread=0.2)
    qual['diagnostics'] = ['memory-sweep:between-phase-spread', 'memory-sweep:between-session-spread',
                           'session-1:memory-sweep:phase-drift']
    candidate['quality']['relative_spread'][key] = 0.2
    candidate['quality']['diagnostics'] = ['memory-sweep:between-route-spread']
    assert controls.verify_controls(candidate, evidence)[key] == 0.2
    qual['diagnostics'].clear()
    with pytest.raises(ValueError, match='diagnostics disagree'):
        controls.verify_controls(candidate, evidence)


@pytest.mark.parametrize('change', [
    {'maximum_session_median_spread': 0.06}, {'spread_controls': ['integer-mix']},
    {'spread_limits': {}}, {'spread_limits': {'memory-64mib': 0.10001}},
    {'spread_limits': {'memory-64mib': 0.10, 'memory-8mib': 0.10}},
    {'maximum_within_session_drift': 0.10},
    {'diagnostic_spread': ['memory-64mib']}, {'samples_per_control_per_phase': 6},
])
def test_reader_checks_the_policy_independently_even_if_report_agrees(candidate_controls, change):
    candidate, evidence = candidate_controls
    candidate['plan']['controls'].update(change)
    assert candidate['qualification']['policy'] == candidate['plan']['controls']
    with pytest.raises(ValueError, match='fixed-work policy'):
        controls.verify_controls(candidate, evidence)


def test_operator_procedure_points_at_the_reviewed_producer():
    guide = (pack.ROOT / 'docs/resource-publications.txt').read_text(encoding='utf-8')
    revision = pack.reviewed_inputs()['source_commit']
    assert f'crucible-kems/blob/{revision}/docs/PUBLICATION.md' in guide
    assert 'crucible-kems/blob/main/docs/PUBLICATION.md' not in guide


def test_wrong_revision_or_changed_measurement_recipe_cannot_enter_review():
    wanted = pack.reviewed_inputs()
    candidate = dict(format='crucible-reference-campaign-v4-audit', plan=wanted['plan'],
                     source_commit=wanted['source_commit'], status='ready-for-review',
                     publication_authorized=False, reports=[])
    with pytest.raises(ValueError, match='Missing comparison report'):
        pack.check_candidate(seal(candidate), candidate['sha256'], wanted)
    changed = deepcopy(wanted['plan'])
    changed['controls']['maximum_session_median_spread'] = 0.06
    for update in ({'source_commit': '0' * 40}, {'publication_authorized': True}, {'status': 'failed'},
                   {'plan': seal(changed)}):
        other = seal(candidate | update)
        with pytest.raises(ValueError, match='Unreviewed comparison'):
            pack.check_candidate(other, other['sha256'], wanted)


def test_timing_review_finds_a_slow_setting_even_when_every_worker_agrees():
    def chart(scale, values, tag):
        return {'publication': {
            'id': tag, 'measurement': {'native_profile': 'honest', 'sampling': {'workers': 5},
                                       'profile_sha256': tag},
            'binding': {'profiles': [{'configuration': str(n), 'profile_id': 'p' + str(n)}
                                     for n in range(len(values))]}},
            'resources': {'configurations': [
                {'configuration': str(n), 'native_evidence': [{'computation': {
                    op: {'duration_ns': {'median': v * scale}, 'worker_medians_ns': [v * scale] * 5}
                    for op in ('keygen', 'encapsulate', 'decapsulate')}}]} for n, v in enumerate(values)]}}
    x = chart(3, [10, 36, 14, 16, 18], 'new')
    prior = chart(1, [10, 12, 14, 16, 18], 'old')
    before = deepcopy(x)
    diagnostic = pack.timing_review(x, prior)
    assert x == before
    assert diagnostic['prior'] == {'id': 'old', 'machine_profile_sha256': 'old', 'same_profile': False}
    for op in ('keygen', 'encapsulate', 'decapsulate'):
        series = diagnostic['operations'][op]
        assert series['median_time_ratio'] == 3
        points = series['points']
        assert [p['relative_to_typical_change'] for p in points] == [1, 3, 1, 1, 1]
        assert [p['local_extremum_ratio'] for p in points] == [None, 36/14, 14/16, 1, None]
        assert points[1]['median_ns'] == 108 and points[1]['prior_median_ns'] == 12
    for other in (None, x, chart(1, [7, 9], 'short')):
        result = pack.timing_review(x, other)
        assert result['prior'] is None
        assert all(p['relative_to_typical_change'] is None for p in result['operations']['keygen']['points'])
    altered = deepcopy(prior)
    altered['publication']['measurement']['sampling']['workers'] = 1
    assert pack.timing_review(x, altered)['prior'] is None
    prior['resources']['configurations'].reverse()
    with pytest.raises(ValueError, match='timing review order'):
        pack.timing_review(x, prior)


def test_worksheet_highlights_repeat_drift_even_with_flat_neighbors_and_no_prior_series():
    reviews = {'a@1': {'operations': {'keygen': {'points': [
        dict(profile=p, median_ns=500) for p in ('a1', 'a2', 'a3')]}}},
        'b@2': {'operations': {'encapsulate': {'points': [dict(profile='b1', median_ns=30)]}}}}
    builds = {'a@1': {'requests': ['r1', 'r2', 'r3']}, 'b@2': {'requests': ['r4']}}
    flags = [dict(request='r4', medians_ns={'encapsulate': [30, 60]}),
             dict(request='r2', medians_ns={'keygen': [500, 250]})]
    pack.attach_repeat_flags(reviews, builds, flags)
    assert reviews['a@1']['repeat_flags'] == [
        dict(request='r2', profile='a2', operation='keygen', original_ns=500,
             repeat_ns=250, ratio=2.0, direction='repeat_faster')]
    assert reviews['b@2']['repeat_flags'] == [
        dict(request='r4', profile='b1', operation='encapsulate', original_ns=30,
             repeat_ns=60, ratio=2.0, direction='repeat_slower')]
    with pytest.raises(ValueError, match='missing from the worksheet'):
        pack.attach_repeat_flags(reviews, builds, [dict(request='other', medians_ns={'keygen': [500, 250]})])
    with pytest.raises(ValueError, match='plotted median'):
        pack.attach_repeat_flags(reviews, builds, [dict(request='r1', medians_ns={'keygen': [501, 250]})])


def test_current_graphs_replay_from_all_sources_and_controls(monkeypatch):
    """A portable replay must neither build a worker nor need a native adapter."""
    from crucible import registry, resource_publications
    from scripts.package_vm_resources import without_scientific_claims
    folder = pack.ROOT / 'docs/evidence/reference-comparison-20261215'
    index = ref._index()
    comparison = index['comparison']
    candidate = controls.document(folder / 'candidate.json', 8 * 1024**2)
    wanted = pack.reviewed_inputs()
    pack.check_candidate(candidate, comparison['sha256'], wanted)
    builds = pack.verify_preparation(candidate, folder, wanted)
    spread = controls.verify_controls(candidate, folder)
    assert set(spread) == set(controls.CONTROLS)
    reports = candidate['reports']
    assert [(r['binding']['scheme_id'], r['binding']['version']) for r in reports] == sorted(registry.CURRENT.items())
    assert [r['archive_sha256'] for r in reports] == comparison['report_ids']
    monkeypatch.setattr(registry, 'adapter_for', lambda *a: pytest.fail('Portable replay loaded a native adapter'))
    count, targets, profiles = 0, [], set()
    for route, report in zip(wanted['plan']['policy']['routes'], reports, strict=True):
        binding, identity = report['binding'], report['archive_sha256']
        assert ref.default_id(binding['scheme_id'], binding['version']) == identity
        batch, resources = archive.verify_archive(
            ref.archive(identity), report, wanted['plan']['measurement'], report['window'], targets=targets,
            reviewed_binding_sha256=route['binding_sha256'])
        assert builds[report['key']]['requests'] == [row['request_sha256'] for row in batch['entries']]
        entry = ref._entry(identity)
        raw = ref._checked(ref.DIRECTORY / entry['document'], entry['document_sha256'],
                           16 * 1024**2, entry['document_bytes'])
        data = json.loads(raw)
        publication = data['publication']
        assert publication['id'] == identity
        assert publication['binding'] == binding
        assert digest(binding) == entry['binding_sha256']
        assert publication['source'] == entry['metadata']['source']
        assert publication['provenance']['comparison_sha256'] == comparison['sha256']
        assert publication['quality']['fixed_work_relative_spread'] == spread
        assert publication['quality']['spread_controls'] == list(controls.GATED)
        assert publication['quality']['diagnostic_spread'] == ['memory-sweep']
        assert publication['quality']['session_diagnostics'] == candidate['qualification']['diagnostics']
        assert publication['quality']['window_diagnostics'] == candidate['quality']['diagnostics']
        assert publication['source']['measured_at'] == batch['finished_utc']
        assert data['resources'] == without_scientific_claims(resources)
        charts = resource_publications._chart_resources(data['resources'])
        profiles.update(charts['measurement_profiles'])
        assert len(profiles) == len(charts['measurement_profiles']) == 1
        projected = charts['configurations']
        assert [r['configuration'] for r in projected] == [p['configuration'] for p in binding['profiles']]
        assert len(projected) == len(resources['configurations'])
        for current, original in zip(projected, resources['configurations']):
            for item in ('public_key', 'ciphertext'):
                assert current['sizes_bytes'][item] == original['sizes_bytes'][item]
            for op in ('keygen', 'encapsulate', 'decapsulate'):
                a = current['native_evidence'][0]['computation'][op]['duration_ns']
                b = original['native_evidence'][0]['computation'][op]['duration_ns']
                assert a['n'] == b['n'] == 100 and a['median'] == b['median']
        count += len(projected)
    assert count == 490
    assert pack.verify_repeat(candidate, folder, targets) == candidate['repeat']['review']


def test_mixing_one_older_result_into_the_comparison_is_rejected():
    index = deepcopy(ref._index())
    current = index['comparison']['report_ids']
    original = next(row for row in index['entries'] if row['id'] == HISTORICAL)
    original['default'] = True
    current[current.index(ref.default_id(original['scheme_id'], original['version']))] = HISTORICAL
    original['binding_sha256'] = digest(ref.document(
        original['scheme_id'], original['version'], HISTORICAL)['publication']['binding'])
    with pytest.raises(ValueError, match='Mixed reference comparison'):
        ref._verify_comparison(index)
