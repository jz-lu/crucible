#!/usr/bin/env python3
"""Stage one complete, independently audited comparison for a source review.

This command cannot contact the site. It creates a new directory of additions
and a proposed index. Previously released reports keep their original IDs.
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from statistics import median
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crucible import reference_resources, resource_identity
from crucible.resource_publications import _chart_resources, canonical, digest, validate_binding
from scripts.package_vm_resources import verify_rows, without_scientific_claims
from scripts.verify_reference_archive import SHA, require, verify_archive
from scripts.verify_reference_controls import document, sealed, verify_controls, verify_policy
from scripts.verify_reference_repeat import POLICY as REPEAT_POLICY, verify_repeat

INPUTS = ROOT / 'docs/evidence/reference-inputs-20261215.json'
INPUTS_SHA256 = 'ce115bbc6cec413c83dba3bddca1c232c76df86f0da0e070b12eb70e0929b4a5'


def reviewed_inputs():
    raw = reference_resources._checked(INPUTS, INPUTS_SHA256, 128 * 1024)
    wanted = resource_identity.strict_json(raw)
    require(wanted['format'] == 'crucible-reviewed-reference-inputs-v1', 'Wrong reference inputs')
    plan = sealed(wanted['plan'])
    verify_policy(plan['controls'])
    require(digest(plan['repeat']) == digest(REPEAT_POLICY), 'Different repeat policy')
    routes = plan['policy']['routes']
    require(plan['policy']['profile_sha256'] == plan['measurement']['profile_sha256']
            and len({r['key'] for r in routes}) == len(routes) == 11
            and sum(r['profiles'] for r in routes) == 490, 'Incomplete reviewed catalogue')
    return wanted


def check_candidate(candidate, expected, wanted):
    require(SHA.fullmatch(expected) and sealed(candidate)['sha256'] == expected
            and candidate['format'] == 'crucible-reference-campaign-v4-audit'
            and candidate['source_commit'] == wanted['source_commit']
            and digest(candidate['plan']) == digest(wanted['plan'])
            and candidate['status'] == 'ready-for-review'
            and candidate['publication_authorized'] is False, 'Unreviewed comparison source, plan or receipt')
    routes = wanted['plan']['policy']['routes']
    reports = candidate['reports']
    require(type(reports) is list and len(reports) == len(routes), 'Missing comparison report')
    seen = set()
    for route, report in zip(routes, reports):
        binding = report['binding']
        require(report['key'] == route['key'] == binding['scheme_id'] + '@' + binding['version']
                and route['profiles'] == len(binding['profiles'])
                and digest(binding) == route['binding_sha256'] and SHA.fullmatch(report['archive_sha256'])
                and report['archive_sha256'] not in seen, 'Unreviewed release, implementation, order or binding')
        seen.add(report['archive_sha256'])


def verify_preparation(candidate, evidence, wanted):
    preparation = document(evidence / 'preparation.json')
    campaign = document(evidence / 'qualification/campaign.json')
    profile = sealed(campaign['profile'])
    plan = wanted['plan']
    require(preparation['format'] == 'crucible-reference-campaign-v4-preparation'
            and preparation['source_commit'] == wanted['source_commit']
            and preparation['sha256'] == candidate['preparation_sha256']
            and digest(preparation['plan']) == digest(plan)
            and set(preparation['builds']) == {row['key'] for row in plan['policy']['routes']},
            'Different preparation, catalogue or measurement source')
    require(campaign['format'] == 'crucible-reference-qualification-v4'
            and campaign['sha256'] == candidate['qualification']['campaign_sha256']
            and campaign['collector_sha256'] == wanted['qualification_source_sha256']
            and campaign['control_source_sha256'] == wanted['control_source_sha256']
            and profile['sha256'] == plan['measurement']['profile_sha256']
            and digest(campaign['producer_inputs']) == plan['measurement']['measurement_producer_sha256']
            and digest(campaign['policy']) == digest(plan['controls']),
            'Different control procedure, producer or machine')
    return preparation['builds']


def package_report(candidate, report, batch, resources):
    binding, identity = report['binding'], report['archive_sha256']
    verify_rows(binding, resources, batch)
    # Match the site's chart path as well as the numeric report.
    charts = _chart_resources(resources)
    require(len(charts['measurement_profiles']) == 1, 'Multiple chart profiles in one reference report')
    projected = charts['configurations']
    require([row['configuration'] for row in projected] == [p['configuration'] for p in binding['profiles']],
            'Unexpected chart route')
    measurement = candidate['plan']['measurement']
    source = {'kind': 'packaged-reference', 'repository': 'countableclouds/crucible-kems',
              'commit': candidate['source_commit'], 'machine_profile_sha256': measurement['profile_sha256'],
              'collection_plan_sha256': candidate['plan']['sha256'],
              'measured_at': batch['finished_utc'], 'raw_sha256': report['inventory_sha256']}
    publication = {
        'id': identity, 'source': source, 'binding': binding, 'measurement': measurement,
        'outcome': 'complete', 'completeness': 'complete', 'measurement_status': 'same-machine',
        'evidence_url': '/api/resource-publications/' + identity + '/download',
        'provenance': {'authenticated_workflow': False, 'comparison_sha256': candidate['sha256'],
                       'resources_sha256': report['resources_sha256'], 'window_sha256': report['window']['sha256']},
        'quality': {'fixed_work_relative_spread': candidate['quality']['relative_spread'],
                    'spread_controls': candidate['plan']['controls']['spread_controls'],
                    'repeat_sha256': digest(candidate['repeat']),
                    'diagnostic_spread': candidate['plan']['controls']['diagnostic_spread'],
                    'session_diagnostics': candidate['qualification']['diagnostics'],
                    'window_diagnostics': candidate['quality']['diagnostics'],
                    'qualification_sha256': candidate['qualification']['campaign_sha256']},
        'release_review': {'kind': 'source-packaged-reference-comparison', 'admission_granted': False,
                           'scope': 'Observed warm operation costs on one reference VM. No ranking or error bound.'}}
    return {'schema_revision': 2, 'state': 'current', 'scheme_id': binding['scheme_id'],
            'version': binding['version'], 'publication': publication,
            'resources': without_scientific_claims(resources), 'expected': None, 'lifecycle': None,
            'historical': [], 'selected_historical': False}


def stage_report(directory, path, data):
    publication = data['publication']
    identity, binding = publication['id'], publication['binding']
    raw = canonical(data) + b'\n'
    require(len(raw) <= 16 * 1024**2, 'Report too large for the website')
    archive = directory / (identity + '.zip')
    shutil.copyfile(path, archive)
    reference_resources._checked(archive, identity, 128 * 1024**2)
    (directory / (identity + '.json')).write_bytes(raw)
    metadata = {k: publication[k] for k in (
        'id', 'source', 'completeness', 'outcome', 'measurement_status', 'evidence_url')}
    metadata['binding'] = {k: binding[k] for k in ('scheme_id', 'version', 'implementation')}
    return {'id': identity, 'scheme_id': data['scheme_id'], 'version': data['version'],
            'implementation': binding['implementation'], 'default': True, 'binding_sha256': digest(binding),
            'document': identity + '.json', 'document_sha256': hashlib.sha256(raw).hexdigest(),
            'document_bytes': len(raw), 'archive': archive.name, 'archive_bytes': archive.stat().st_size,
            'metadata': metadata}


def next_index(current, additions, candidate):
    result = deepcopy(current)
    keys = {(row['scheme_id'], row['version']) for row in additions}
    ids = {row['id'] for row in additions}
    require(len(keys) == len(ids) == len(additions) == len(candidate['plan']['policy']['routes'])
            and not ids.intersection(row['id'] for row in current['entries'])
            and len(current['entries']) + len(additions) <= 64, 'Duplicate, missing or excess packaged references')
    for old in result['entries']:
        if (old['scheme_id'], old['version']) in keys:
            old['default'] = False
    result['entries'] = additions + result['entries']
    result['comparison'] = {'sha256': candidate['sha256'], 'plan_sha256': candidate['plan']['sha256'],
                            'profile_sha256': candidate['plan']['measurement']['profile_sha256'],
                            'source_commit': candidate['source_commit'],
                            'report_ids': [row['id'] for row in additions]}
    return result


def timing_review(data, previous):
    """Describe the shape of each series for a reviewer. Never adjust a sample or choose a report."""
    publication = data['publication']
    binding = publication['binding']
    measurement = publication['measurement']
    result = {'id': publication['id'], 'machine_profile_sha256': measurement['profile_sha256'],
              'prior': None, 'operations': {}}
    prior_rows = None
    if previous:
        old = previous['publication']
        method = old.get('measurement', {})
        if (old['binding'] == binding and old['id'] != publication['id']
                and all(method.get(k) == measurement[k] for k in ('native_profile', 'sampling'))):
            prior_rows = previous['resources']['configurations']
            result['prior'] = {'id': old['id'], 'machine_profile_sha256': method['profile_sha256'],
                               'same_profile': method['profile_sha256'] == measurement['profile_sha256']}

    def observations(rows, operation):
        values = []
        for pin, row in zip(binding['profiles'], rows, strict=True):
            require(row['configuration'] == pin['configuration'], 'Unexpected timing review order')
            native, = row['native_evidence']
            values.append(native['computation'][operation]['duration_ns']['median'])
        require(values and min(values) > 0, 'Cannot compare unresolved times')
        return values

    for op in ('keygen', 'encapsulate', 'decapsulate'):
        times = observations(data['resources']['configurations'], op)
        old_times = observations(prior_rows, op) if prior_rows is not None else None
        changes = [x / y for x, y in zip(times, old_times, strict=True)] if old_times else []
        typical = median(changes) if changes else None
        points = []
        for i, value in enumerate(times):
            neighbors = None
            if 0 < i < len(times) - 1:
                left, right = times[i-1], times[i+1]
                # Compare to the closer neighbor only for a local maximum or minimum.
                neighbors = value / max(left, right) if value > max(left, right) else (
                    value / min(left, right) if value < min(left, right) else 1.0)
            points.append({'profile': binding['profiles'][i]['profile_id'], 'median_ns': value,
                           'local_extremum_ratio': neighbors,
                           'prior_median_ns': old_times[i] if old_times else None,
                           'relative_to_typical_change': changes[i] / typical if changes else None})
        result['operations'][op] = {'median_time_ratio': typical, 'points': points}
    return result


def attach_repeat_flags(reviews, builds, flags):
    """Surface every verified exception next to the named release, even without prior data."""
    pending = {item['request']: item['medians_ns'] for item in flags}
    require(len(pending) == len(flags), 'Duplicate repeat flag')
    for key, review in reviews.items():
        alerts = review['repeat_flags'] = []
        for i, request in enumerate(builds[key]['requests']):
            changes = pending.pop(request, None)
            if changes is None:
                continue
            require(len(changes) == 1, 'Expected one flagged operation at this setting')
            op, (first, second) = next(iter(changes.items()))
            point = review['operations'][op]['points'][i]
            require(first == point['median_ns'], 'Repeat flag does not match the plotted median')
            alerts.append(dict(request=request, profile=point['profile'], operation=op,
                               original_ns=first, repeat_ns=second, ratio=max(first, second) / min(first, second),
                               direction='repeat_slower' if second > first else 'repeat_faster'))
    require(not pending, 'Repeat flag missing from the worksheet')


def check_packaging_host(reports):
    """Fail before opening the report archives if a required worker is unavailable."""
    for report in reports:
        try:
            validate_binding(report['binding'])
        except RuntimeError as exc:
            raise ValueError(f"Cannot load the reviewed adapter for {report['key']}. "
                             "Check the pinned native workers in docs/resource-publications.txt.") from exc


def stage(folder, evidence, output, expected):
    wanted = reviewed_inputs()
    candidate = document(folder / 'candidate.json', 8 * 1024**2)
    check_candidate(candidate, expected, wanted)
    check_packaging_host(candidate['reports'])
    builds = verify_preparation(candidate, evidence, wanted)
    verify_controls(candidate, evidence)
    require(not output.exists() and not output.is_symlink(), 'Choose a new staging directory')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        directory = Path(tmp) / 'comparison'
        directory.mkdir()
        additions, reviews, targets, profiles = [], {}, [], set()
        for route, report in zip(wanted['plan']['policy']['routes'], candidate['reports'], strict=True):
            path = folder / (report['key'] + '.zip')
            batch, resources = verify_archive(path, report, wanted['plan']['measurement'],
                                              report['window'], targets=targets,
                                              reviewed_binding_sha256=route['binding_sha256'])
            require(builds[report['key']]['requests'] == [entry['request_sha256'] for entry in batch['entries']],
                    'Reference requests differ from the original preparation')
            data = package_report(candidate, report, batch, resources)
            profiles.add(resources['configurations'][0]['native_evidence'][0]['comparison_profile'])
            require(len(profiles) == 1, 'Different chart profiles across reference releases')
            additions.append(stage_report(directory, path, data))
            previous = reference_resources.document(data['scheme_id'], data['version'])
            reviews[report['key']] = timing_review(data, previous)
        flags = verify_repeat(candidate, evidence, targets)
        attach_repeat_flags(reviews, builds, flags)
        (directory / 'timing-review.json').write_text(json.dumps(reviews, indent=2) + '\n', encoding='utf-8')
        index = next_index(reference_resources._index(), additions, candidate)
        raw = (json.dumps(index, indent=2, sort_keys=True) + '\n').encode()
        require(len(raw) <= 256 * 1024, 'Proposed index exceeds its size limit')
        (directory / 'index.json').write_bytes(raw)
        directory.rename(output)
    return {'index_sha256': hashlib.sha256(raw).hexdigest(), 'reports': len(additions),
            'comparison_sha256': expected, 'publication_authorized': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--candidate-sha256', required=True, help='Receipt from the separate, offline audit')
    args = parser.parse_args()
    print(json.dumps(stage(args.candidate, args.evidence, args.output, args.candidate_sha256), indent=2))
