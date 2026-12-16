"""Rebuild the timing and RSS summaries from an offline reference ZIP.

The caller pins the complete report and its independently reviewed plan.
Nothing in an archive is imported, extracted or executed by this reader.
"""
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import io
import re
import stat
import statistics
import zipfile
import zlib

from crucible import resource_identity, timing_quality
from crucible.resource_publications import _name, _portable_integers, canonical, digest, validate_binding

FORMAT = 'crucible-reference-timing-rss-v1'
SAMPLING = {'workers': 5, 'warmups': 3, 'trials': 20, 'memory_trials': 5}
OPS = ('keygen', 'encapsulate', 'decapsulate')
OUTPUTS = {'keygen': ('public_key', 'private_key'), 'encapsulate': ('ciphertext', 'shared_secret'),
           'decapsulate': ('shared_secret',)}
SCHEDULE = [(phase, trial, op) for phase, count in (('first-call', 1), ('warmup', 3), ('measured', 20))
            for trial in range(count) for op in OPS]
SHA = re.compile(r'[0-9a-f]{64}\Z')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_measurement(value):
    require(type(value) is dict, 'Invalid reference capability contract')
    expected = {'format': FORMAT, 'profile_sha256': value.get('profile_sha256'),
                'measurement_producer_sha256': value.get('measurement_producer_sha256'),
                'native_profile': 'serialized-native-honest-v3', 'sampling': SAMPLING,
                'memory_mode': 'rss', 'required': ['communication', 'native_timing', 'process_rss'],
                'not_requested': ['companion_stack', 'massif']}
    require(digest(value) == digest(expected) and all(type(value[k]) is str and SHA.fullmatch(value[k])
            for k in ('profile_sha256', 'measurement_producer_sha256')),
            'Unsupported reference capability contract')
    return value


def stats(values):
    require(len(values) >= 2 and all(type(x) is int and 0 <= x < 2**63 for x in values),
            'Invalid raw reference observations')
    q1, _, q3 = statistics.quantiles(values, n=4, method='inclusive')
    return {'n': len(values), 'mean': statistics.fmean(values), 'median': statistics.median(values),
            'q1': q1, 'q3': q3, 'min': min(values), 'max': max(values)}


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(None),
            'Expected a UTC timestamp')
    return parsed


def completed(attempt):
    outcome = attempt['outcome']
    return (outcome['status'] == 'complete' and type(outcome.get('exit_code')) is int
            and outcome['exit_code'] == 0 and 'output_error' not in outcome)


def timing_schedule(events):
    if type(events) is not list or len(events) != len(SCHEDULE) + 2:
        return False
    setup, clock = events[:2]
    return (setup.get('event') == 'setup' and clock.get('event') == 'clock'
            and all(type(setup.get(k)) is int and setup[k] >= 0 for k in
                    ('duration_ns', 'driver_io_capacity_bytes', 'verification_capacity_bytes', 'guard_bytes'))
            and all(type(clock.get(k)) is int and 0 < clock[k] < 10**9 for k in
                    ('resolution_ns', 'minimum_positive_pair_ns'))
            and all(e.get('event') == 'sample' for e in events[2:])
            and [(e.get('phase'), e.get('trial'), e.get('operation')) for e in events[2:]] == SCHEDULE)


def complete_exchange(event, operation, lengths):
    actual = event.get('lengths')
    return (type(event['status']) is int and event['status'] == 0 and event['lengths_valid'] is True
            and type(actual) is dict
            and all(type(actual.get(k)) is int and actual[k] == lengths[k]['exact'] for k in OUTPUTS[operation])
            and (event.get('agreement_checked') is True and event.get('agreement') is True
                 if operation == 'decapsulate' else
                 event.get('agreement_checked') is False and event.get('agreement') is None))


def check_memory(memory, components, operation, lengths):
    # RSS includes the process, a setup-only baseline runs no exchange, and
    # the native stack probe reports a separate watermark. Never sum them.
    for method, field, label in (('rss', 'process_peak_rss_bytes', 'process RSS'),
                                 ('rss-baseline', 'process_peak_rss_bytes', 'RSS baseline'),
                                 ('stack', 'stack_watermark_bytes', 'native stack')):
        trials = [a for a in memory if a['method'] == method and a['operation'] == operation]
        require([a['trial'] for a in trials] == list(range(5))
                and all(completed(a) and len(a['events']) == 1 and a['events'][0]['event'] == 'memory'
                        for a in trials), f'Incomplete reference {label} observations')
        events = [a['events'][0] for a in trials]
        if method == 'rss-baseline':
            inputs = {'keygen': (), 'encapsulate': ('public_key',), 'decapsulate': ('private_key', 'ciphertext')}
            expected = {k: size['exact'] if k in inputs[operation] else 0 for k, size in lengths.items()}
            require(all(type(e['status']) is int and e['status'] == 0 and e['lengths_valid'] is True
                        and e['agreement_checked'] is False and e['agreement'] is None
                        and digest(e['lengths']) == digest(expected) for e in events),
                    'Invalid reference RSS baseline observations')
        else:
            require(all(complete_exchange(e, operation, lengths) for e in events),
                    f'Incomplete reference {label} observations')
        values = [e[field] for e in events]
        recorded = components[operation + ':' + method]
        require(recorded['complete'] is True and digest(recorded['values']) == digest(stats(values))
                and (method == 'stack' or min(values) > 0),
                f'Reference graph {label} differs from raw observations')


def check_native(receipt, record, evidence, configuration, profile, binding):
    checks = receipt['adapter_checks']
    mandatory = (binding['scheme'] == 'qfesta-kem' or
                 (binding['scheme'], binding['release']) == ('dhkem-x25519', '1'))
    require(type(checks) is list and len(checks) == 1 and checks[0]['configuration'] == configuration
            and completed(checks[0]) and checks[0]['trust'] == 'adapter-reported'
            and checks[0]['result']['event'] == 'adapter-check'
            and type(checks[0]['result']['status']) is int
            and checks[0]['result']['status'] in ((0,) if mandatory else (0, 3)),
            'Reference adapter self-test is missing, failed or mismatched')
    require(receipt['format'] == 'crucible-kem-run-draft-1' and record['format'] == 'crucible-benchmark-record-v1'
            and receipt['sha256'] == digest({k: v for k, v in receipt.items() if k != 'sha256'})
            == record['payload_sha256'] and receipt['package']['package_id'] == record['package_id'],
            'Reference native receipt identity differs')
    require(receipt['profile']['id'] == 'serialized-native-honest-v3' and receipt['sampling'] == SAMPLING,
            'Reference native sampling differs')
    build = receipt['build']
    require(record['status'] == evidence['status'] == 'measured'
            and record['scheme'] == binding['scheme'] and record['release'] == binding['release']
            and record['package_id'] == build['package_id'] == evidence['package_id']
            and build['sha256'] == digest({k: v for k, v in build.items() if k != 'sha256'})
            == evidence['build_sha256'], 'Reference implementation record differs')
    actual = deepcopy(receipt['environment'])
    actual.pop('memory', None)
    snapshots = {}
    if 'cpu MHz' in actual.get('hardware', {}):
        snapshots['cpu_mhz_snapshot'] = actual['hardware'].pop('cpu MHz')
    require(actual == profile['machine']['environment'] and actual.get('identified') is True,
            'Native receipt was collected on a different reference machine')
    require(receipt['environment'].get('os') == 'Linux', 'Reference receiver requires the declared Linux instrument')
    memory = receipt['environment'].get('memory', '')
    match = re.fullmatch(r'MemTotal:\s+([0-9]+) kB', memory.strip())
    require(match is not None and abs(int(match[1]) * 1024 - profile['memory']['baseline_usable_ram_bytes'])
            <= profile['memory']['usable_ram_tolerance_bytes'] <= 1048576,
            'Reference usable memory differs')
    snapshots['usable_ram_bytes'] = int(match[1]) * 1024
    view = evidence['profile']
    # This is the canonical digest of the reviewed native_v3/profile.json.
    # The source file digest (including whitespace) is checked separately.
    require(digest(receipt['profile']) == '9beb7b942dd5459e4058d3bc61b247a07acc51f3f6995d6878dc6dc7a914ae4e'
            and set(view) == {'method', 'compiler', 'environment', 'sampling', 'platform_context'}
            and digest(view['method']) == digest(receipt['profile'])
            and view['compiler'] == build['compiler'] == profile['machine']['tools']['cc']['version']
            and digest(view['environment']) == digest(actual)
            and digest(view['sampling']) == digest(receipt['sampling'])
            and digest(evidence['environment_observations']) == digest(snapshots),
            'Reference chart profile differs from native receipt')
    lengths = receipt['package']['configurations'][0]['lengths']
    attempts = receipt['timing_attempts']
    require(type(attempts) is list and [a['run'] for a in attempts] == list(range(5))
            and all(type(a['run']) is int and a['configuration'] == configuration and completed(a)
                    and timing_schedule(a['events']) for a in attempts),
            'Incomplete reference worker schedule')
    fixtures = receipt['fixture_attempts']
    require(len(fixtures) == 15 and all(type(a['trial']) is int and a['configuration'] == configuration
            and completed(a) for a in fixtures)
            and {(a['operation'], a['trial']) for a in fixtures}
            == {(op, i) for op in OPS for i in range(5)}, 'Missing reference memory fixtures')
    # Check the two ancillary measurements as well as process RSS.
    schedule = {(op, method, trial) for op in OPS for method in ('rss', 'rss-baseline', 'stack')
                for trial in range(5)}
    memory = receipt['memory_attempts']
    require(len(memory) == len(schedule)
            and all(type(a['trial']) is int and a['configuration'] == configuration for a in memory)
            and {(a['operation'], a['method'], a['trial']) for a in memory} == schedule,
            'Unexpected native memory observation schedule')
    for operation in OPS:
        workers, first = [], []
        for attempt in attempts:
            events = [e for e in attempt['events'] if e.get('operation') == operation and e.get('event') == 'sample']
            for phase, count in (('first-call', 1), ('warmup', 3), ('measured', 20)):
                selected = [e for e in events if e['phase'] == phase]
                require([e['trial'] for e in selected] == list(range(count))
                        and all(type(e['trial']) is type(e['duration_ns']) is int and e['duration_ns'] >= 0
                                and complete_exchange(e, operation, lengths) for e in selected),
                        'Incomplete or failed native reference observations')
            require(len(events) == 24, 'Unexpected native reference observations')
            workers.append([e['duration_ns'] for e in events if e['phase'] == 'measured'])
            first.append(next(e['duration_ns'] for e in events if e['phase'] == 'first-call'))
        measured = [x for worker in workers for x in worker]
        timing = evidence['computation'][operation]
        require(timing['complete'] is True and timing['planned'] == timing['recorded'] == 100
                and timing['agreement_failures'] == 0 and timing['encoding_checks_passed'] is True
                and timing['statuses'] == {'0': 100} and timing['all_phase_statuses'] == {'0': 120}
                and digest(timing['duration_ns']) == digest(stats(measured))
                and timing['worker_medians_ns'] == [statistics.median(x) for x in workers],
                'Reference graph timing differs from raw observations')
        require(digest(evidence['first_call'][operation]) == digest({'complete': True, 'duration_ns': stats(first)}),
                'Reference first-call projection differs')
        check_memory(memory, evidence['memory_components'], operation, lengths)
    require(not timing_quality.timing_issues(evidence['computation']), 'Unstable worker timing')
    require(record['summary'][configuration]['computation'] == evidence['computation']
            and record['summary'][configuration]['memory'] == evidence['memory_components'],
            'Reference projection differs from retained numeric record')


def verify_archive(path, report, approved, window, *, targets=None, reviewed_binding_sha256=None):
    """Replay one exact report against a reviewed binding or a qualified local registry."""
    require(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size == report['archive_bytes']
            <= 128 * 1024**2, 'Unexpected reference archive size')
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == report['archive_sha256'], 'Reference ZIP identity differs')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        items = archive.infolist()
        require(0 < len(items) <= 15000 and sum(x.file_size for x in items) <= 192 * 1024**2,
                'Reference archive expansion exceeds its limit')
        files = {}
        for item in items:
            name = _name(item.filename)
            mode = item.external_attr >> 16
            require(name.startswith('report/') and name not in files and not item.is_dir()
                    and not item.flag_bits & 1 and (not stat.S_IFMT(mode) or stat.S_ISREG(mode))
                    and item.compress_type in {zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED},
                    'Invalid or duplicate reference member')
            files[name] = archive.read(item)
    return verify_files(report, files, approved, window, targets=targets,
                        reviewed_binding_sha256=reviewed_binding_sha256)


def verify_files(report, files, approved, window, *, targets=None, reviewed_binding_sha256=None):
    def document(name):
        require(name in files and len(files[name]) <= 16 * 1024**2, 'Missing or oversized reference document')
        value = resource_identity.strict_json(files[name])
        require(type(value) is dict, 'Invalid reference document')
        return value

    binding = report['binding']
    if reviewed_binding_sha256 is None:
        validate_binding(binding)
    else:
        # Portable source CI has no native workers. Its independent pin comes
        # from the reviewed website plan, never from the report being replayed.
        # Packaging and the native image must also check the actual registry.
        require(digest(binding) == reviewed_binding_sha256, 'Archive differs from reviewed website binding')
    measurement = validate_measurement(approved)
    inventory = document('report/inventory.json')
    require(set(inventory) == {'files'} and type(inventory['files']) is list
            and hashlib.sha256(files['report/inventory.json']).hexdigest() == report['inventory_sha256'],
            'Reference inventory identity differs')
    names = {'report/inventory.json'}
    for item in inventory['files']:
        require(type(item) is dict and set(item) == {'path', 'sha256', 'bytes'}, 'Invalid reference inventory entry')
        name = 'report/' + _name(item['path'])
        require(name not in names and name in files and type(item['bytes']) is int
                and item['bytes'] == len(files[name]) and hashlib.sha256(files[name]).hexdigest() == item['sha256'],
                'Reference inventory differs')
        names.add(name)
    require(set(files) == names, 'Unlisted reference publication file')
    require(hashlib.sha256(files['report/resources.json']).hexdigest() == report['resources_sha256'],
            'Reference graph inventory differs')
    batch, data, settings = (document('report/' + name) for name in ('batch.json', 'resources.json', 'measurement-settings.json'))
    profile = batch['profile']; definition = batch['definition']; implementation = batch['implementation']
    require(batch['format'] == 'crucible-reference-batch-v1' and batch['status'] == 'complete'
            and profile['format'] == 'crucible-reference-machine-v1'
            and profile['sha256'] == digest({k: v for k, v in profile.items() if k != 'sha256'}) == measurement['profile_sha256']
            and digest(batch['producer_inputs']) == measurement['measurement_producer_sha256'],
            'Reference machine, producer or batch identity differs')
    require(profile['policy']['sampling'] == SAMPLING and profile['policy']['native_profile'] == measurement['native_profile']
            and profile['policy']['concurrency'] == profile['policy']['threads'] == 1,
            'Reference measurement policy differs')
    platform = document('report/platform.json')
    require(platform == {'format': 'crucible-platform-context-v1', 'reference_profile': profile},
            'Reference chart platform differs from the batch')
    context = {'record': 'platform.json', 'declaration': platform,
               'sha256': hashlib.sha256(files['report/platform.json']).hexdigest()}
    method_files = [item['sha256'] for item in batch['producer_inputs']
                    if item['path'] == 'crucible_schemes/native_v3/profile.json']
    require(definition['scheme'] == binding['scheme'] and definition['release'] == binding['release']
            and digest(definition) == binding['definition_sha256']
            and definition['specification_sha256'] == binding['specification_sha256']
            and {'id': implementation['id'], 'sha256': digest(implementation)} == binding['implementation'],
            'Reference construction or implementation differs')
    ids = [x['configuration'] for x in binding['profiles']]
    require(ids == [x['configuration']['id'] for x in batch['requests']]
            == [x['configuration'] for x in batch['entries']]
            == [x['configuration'] for x in data['configurations']]
            == [x['configuration'] for x in settings['runs']], 'Reference route is incomplete or differs')
    require(settings['format'] == 'crucible-measurement-settings-v1'
            and settings['batch_sha256'] == hashlib.sha256(files['report/batch.json']).hexdigest()
            and settings['machine_profile'] == profile and settings['implementation'] == implementation
            and settings['measurement_producers'] == batch['producer_inputs'],
            'Reference settings differ from the retained batch')
    start, finish = map(timestamp, (window['operation_start'], window['operation_finish']))
    prior, end = map(timestamp, (batch['started_utc'], batch['finished_utc']))
    require(start <= prior <= end <= finish, 'Reference batch outside its control window')
    expanded = 0
    for wanted, entry, row, setting in zip(batch['requests'], batch['entries'], data['configurations'], settings['runs']):
        identifier = entry['configuration']; folder = 'report/runs/' + identifier
        declared = wanted['configuration']
        require(wanted['format'] == 'crucible-reference-request-v1'
                and entry['bundle'] == 'runs/' + identifier and SHA.fullmatch(identifier)
                and wanted['sha256'] == digest({k: v for k, v in wanted.items() if k != 'sha256'}) == entry['request_sha256']
                and wanted['profile_sha256'] == profile['sha256'] and wanted['producer_sha256'] == measurement['measurement_producer_sha256']
                and wanted['definition_sha256'] == binding['definition_sha256'] and wanted['implementation'] == implementation
                and wanted['specification_sha256'] == binding['specification_sha256']
                and wanted['sampling'] == SAMPLING and wanted['memory_mode'] == 'rss'
                and all(wanted['instruments'][kind]['enabled'] is False for kind in ('stack', 'massif')),
                'Reference request differs from approved measurement')
        plan, outcome = document(folder + '/plan.json'), document(folder + '/workflow.json')
        require(plan['sha256'] == digest({k: v for k, v in plan.items() if k != 'sha256'}) == outcome['plan_sha256']
                and plan['configurations'] == [declared] and plan['definition_sha256'] == binding['definition_sha256']
                and plan['implementation'] == implementation and plan['profile'] == measurement['native_profile']
                and plan['sampling'] == SAMPLING and plan['memory_mode'] == 'rss'
                and plan['instruments'] == wanted['instruments'], 'Reference executed plan differs')
        require(outcome['status'] == 'complete-with-unavailable' and len(outcome['outcomes']) == 1,
                'Incomplete native/RSS reference evaluation')
        result = outcome['outcomes'][0]
        require(result['configuration'] == identifier and all(result[k]['status'] == 'measured' for k in ('native', 'rss'))
                and all(result[k] == {'status': 'unavailable', 'reason': 'Only process RSS requested'} for k in ('stack', 'massif')),
                'Requested or failed instruments cannot become unrequested')
        require(type(entry['selected_attempt']) is int and entry['selected_attempt'] == len(entry['history']) == 1 and entry['reused'] is False
                and entry['history'][-1]['status'] == 'complete-with-unavailable'
                and setting['selected_attempt'] == entry['selected_attempt'] and setting['reused'] == entry['reused']
                and all(setting[k] == entry['history'][-1][k] for k in ('started_utc', 'finished_utc')),
                'Reference original collection history differs')
        require(row['scheme'] == binding['scheme'] and row['release'] == binding['release']
                and canonical(row['parameters']) == canonical(_portable_integers(declared['parameters']))
                and canonical(row['sizes_bytes']) == canonical(_portable_integers(declared['sizes']))
                and identifier == digest({'format': 'crucible-configuration-v1', 'scheme': binding['scheme'],
                    'release': binding['release'], 'specification': binding['specification_sha256'], 'parameters': declared['parameters']}),
                'Reference configuration or sizes differ')
        require(len(row['native_evidence']) == 1 and row['stack_evidence'] == row['memory_evidence'] == [],
                'Reference instrument coverage differs')
        evidence = row['native_evidence'][0]; view = evidence['profile']; native = setting['native']
        require(evidence['implementation'] == binding['implementation'] and evidence['platform_identified'] is True
                and digest(view) == evidence['comparison_profile'] and view['sampling'] == SAMPLING
                and view['method']['id'] == measurement['native_profile']
                and digest(view['platform_context']) == digest(context),
                'Reference graph identifies a different implementation or machine')
        record_name = folder + '/runs/' + identifier + '/record.json'
        receipt_name = folder + '/runs/' + identifier + '/receipt.json.gz'
        require(native['record'] == record_name.removeprefix('report/')
                and native['receipt'] == receipt_name.removeprefix('report/')
                and evidence['record'] == native['record']
                and hashlib.sha256(files[record_name]).hexdigest() == native['record_sha256']
                and hashlib.sha256(files[receipt_name]).hexdigest() == native['receipt_sha256'],
                'Reference raw evidence links differ')
        record = document(record_name)
        # Bound nested gzip independently of the outer ZIP and cumulatively.
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(files[receipt_name])) as stream:
                raw = stream.read(2 * 1024 * 1024 + 1)
        except (OSError, EOFError, zlib.error):
            raise ValueError('Invalid compressed reference receipt') from None
        expanded += len(raw)
        require(len(raw) <= 2 * 1024 * 1024 and expanded <= 128 * 1024 * 1024,
                'Expanded reference receipts exceed their limit')
        receipt = resource_identity.strict_json(raw)
        require(hashlib.sha256(raw).hexdigest() == record['receipt_sha256']
                and record['configuration'] == identifier and record['implementation'] == binding['implementation']
                and native['environment'] == receipt['environment'] and native['build'] == receipt['build']
                and native['method'] == receipt['profile'] and native['sampling'] == SAMPLING
                and method_files == [receipt['profile_sha256']],
                'Reference raw receipt or settings differ')
        native_config = receipt['package']['configurations']
        require(len(native_config) == 1 and native_config[0]['id'] == identifier
                and {name: value['exact'] for name, value in native_config[0]['lengths'].items()} == declared['sizes']
                and canonical(record['parameters']) == canonical(declared['parameters']),
                'Native measurements differ from the requested inputs or encoding lengths')
        times = [prior] + [timestamp(value) for value in (
            setting['started_utc'], outcome['started_utc'], receipt['started_at'], receipt['finished_at'],
            outcome['finished_utc'], setting['finished_utc'])] + [end]
        require(times == sorted(times), 'A reference receipt is outside its original measurement interval')
        prior = times[-2]
        check_native(receipt, record, evidence, identifier, profile, binding)
        if targets is not None:
            binary = receipt['build']['binary_sha256']
            require(SHA.fullmatch(binary), 'Missing measured executable identity')
            targets.append(dict(id=identifier, request=entry['request_sha256'], binary=binary, sizes=row['sizes_bytes'],
                                medians=[evidence['computation'][op]['duration_ns']['median'] for op in OPS]))
    require(len({row['native_evidence'][0]['comparison_profile'] for row in data['configurations']}) == 1,
            'Every level must use one reference chart profile')
    return batch, data
