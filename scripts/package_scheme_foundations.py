#!/usr/bin/env python3
"""Append authored foundations and adopt their exact current reading links.

Historical revisions, native identities, graph numbers and participant data are
never rewritten. Inputs name only the schemes deliberately included in a batch.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import notebook, note_sections
from scripts.package_scheme_dossiers import preserve_history

INPUT = ROOT / 'docs/scheme-foundations-20261203.json'
GENERATOR = 'crucible-scheme-foundations-v1'


def contents(revision):
    return {k: v for k, v in revision.items() if k in notebook.CONTENT_FIELDS}


def pin(note, revision):
    return {'id': 'curated:' + note['id'], 'revision': revision['revision'],
            'content_sha256': notebook._hash(contents(revision))}


def package(workspace, catalogue, bindings, inputs, authored):
    if inputs.get('format') != GENERATOR or not inputs.get('notes'):
        raise ValueError('Explicit foundation inputs required')
    if type(inputs.get('created_at')) is not int or inputs['created_at'] < 0:
        raise ValueError('A fixed creation timestamp is required')
    if len({row['id'] for row in inputs['notes']}) != len(inputs['notes']):
        raise ValueError('Duplicate foundation identity')
    updated, mapped, selected = deepcopy(workspace), deepcopy(catalogue), deepcopy(bindings)
    by_id = {n['id']: n for n in updated['notes']}
    for row in inputs['notes']:
        identifier = row['id']
        if not re.fullmatch(r'research-[a-z0-9-]{1,80}', identifier):
            raise ValueError('Invalid foundation identity')
        content = deepcopy(authored[identifier])
        notebook.NoteContent.model_validate(content)
        if len(notebook._bytes(content)) > notebook.MAX_CONTENT_BYTES:
            raise ValueError('Foundation exceeds ordinary note content limit')
        context = {'scheme_id': row['scheme_id'], 'version': row['version']}
        metadata = content.get('extensions', {})
        if metadata.get('scheme_context') != context or metadata.get('foundation', {}).get('generator') != GENERATOR:
            raise ValueError('Foundation ownership or exact release differs')
        old_pin = row['replaces']
        old_note = by_id.get(old_pin['id'].removeprefix('curated:'))
        old_revision = next((r for r in old_note['revisions'] if r['revision'] == old_pin['revision']), None) if old_note else None
        if old_revision is None or pin(old_note, old_revision) != old_pin:
            raise ValueError('Original evidence identity changed')
        if metadata['foundation'].get('source_note') != old_pin:
            raise ValueError('Authored provenance differs from the selected source')
        current = by_id.get(identifier)
        if current is not None and any(r.get('extensions', {}).get('foundation', {}).get('generator') != GENERATOR for r in current['revisions']):
            raise ValueError('An unrelated note owns this identity')
        old_current_pins = [pin(current, r) for r in current['revisions']] if current else []
        release = next(r for r in selected['releases'] if all(r[k] == v for k, v in context.items()))
        if release['note'] not in [old_pin, *old_current_pins]:
            raise ValueError('A newer independent adoption needs review')
        scheme = next(s for s in mapped['schemes'] if s['id'] == row['scheme_id'])
        adopt_map = row.get('adopt_map', True)
        if type(adopt_map) is not bool:
            raise ValueError('Map adoption must be explicit boolean policy')
        permitted_map = [row['map_replaces'], *[
            {'note_id': p['id'].removeprefix('curated:'), 'revision': p['revision'], 'content_sha256': p['content_sha256']}
            for p in old_current_pins]]
        if scheme['note_ref'] not in permitted_map:
            raise ValueError('A newer independent map adoption needs review')
        if current is None:
            current = {'id': identifier, 'revisions': []}
            updated['notes'].append(current)
            by_id[identifier] = current
        if not current['revisions'] or contents(current['revisions'][-1]) != content:
            current['revisions'].append({'revision': len(current['revisions'])+1,
                'createdAt': inputs['created_at'], **content})
        adopted = pin(current, current['revisions'][-1])
        release['note'] = adopted
        for model in row.get('retired_graph_models', []):
            release['graph_models'].pop(model, None)
        # An explicitly separate graph note keeps its source. Unqualified
        # sources now refer to the retained argument in the new foundation.
        if adopt_map:
            scheme['note_ref'] = {'note_id': identifier, 'revision': adopted['revision'],
                                  'content_sha256': adopted['content_sha256']}
        selection = updated['extensions']['editorial_selection']
        selection['archived'].pop(identifier, None)
    # Established foundations keep their identity. An optional authored input
    # appends a reviewed revision from an exact source; it never rewrites it or
    # silently supersedes an independent newer revision.
    adopted_ids = set()
    for row in inputs.get('existing_foundations', []):
        source = row['source']
        identifier = source['id'].removeprefix('curated:')
        if identifier in adopted_ids or identifier in {r['id'] for r in inputs['notes']}:
            raise ValueError('Duplicate existing foundation adoption')
        adopted_ids.add(identifier)
        current = by_id[identifier]
        original = next(r for r in current['revisions'] if r['revision'] == source['revision'])
        if pin(current, original) != source:
            raise ValueError('Existing foundation source changed')
        content = deepcopy(authored[identifier] if row.get('path') else contents(original))
        context = {'scheme_id': row['scheme_id'], 'version': row['version']}
        if any(value.get('extensions', {}).get('scheme_context') != context
               for value in (original, content)):
            raise ValueError('Existing foundation describes a different release')
        content['extensions']['research_note'].update(role='scheme-description', scheme_ids=[row['scheme_id']])
        notebook.NoteContent.model_validate(content)
        if len(notebook._bytes(content)) > notebook.MAX_CONTENT_BYTES:
            raise ValueError('Foundation exceeds ordinary note content limit')
        latest = current['revisions'][-1]
        if pin(current, latest) != source and contents(latest) != content:
            raise ValueError('A newer existing foundation needs review')
        release = next(r for r in selected['releases'] if all(r[k] == v for k, v in context.items()))
        if release['note'] not in (source, pin(current, latest)):
            raise ValueError('A newer independent adoption needs review')
        scheme = next(s for s in mapped['schemes'] if s['id'] == row['scheme_id'])
        previous_map = {'note_id': identifier, 'revision': latest['revision'],
                        'content_sha256': pin(current, latest)['content_sha256']}
        if scheme['note_ref'] not in (row['map_replaces'], previous_map):
            raise ValueError('A newer independent map adoption needs review')
        if contents(latest) != content:
            current['revisions'].append({'revision': latest['revision']+1,
                'createdAt': inputs['created_at'], **content})
        adopted = pin(current, current['revisions'][-1])
        release['note'] = adopted
        scheme['note_ref'] = {'note_id': identifier, 'revision': adopted['revision'],
                              'content_sha256': adopted['content_sha256']}
        updated['extensions']['editorial_selection']['archived'].pop(identifier, None)
    updated['extensions']['editorial_selection'].update(reviewed_on=inputs['reviewed_on'],
        purpose='Selected scheme foundations and supporting security-estimate notes. Editorial inclusion is not independent scientific review.')
    notebook.validate_curated_workspace(updated)
    note_sections.BindingManifest.model_validate(selected)
    preserve_history(workspace, updated)
    return updated, mapped, selected


def load_authored(root, inputs):
    authored = {}
    rows = [*inputs['notes'], *[
        {**row, 'id': row['source']['id'].removeprefix('curated:')}
        for row in inputs.get('existing_foundations', []) if row.get('path')]]
    for row in rows:
        if row['id'] in authored:
            raise ValueError('Duplicate authored foundation identity')
        path = root / row['path']
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('Authored input must stay in this checkout')
        authored[row['id']] = json.loads(path.read_text())
    return authored


def plan(root=ROOT):
    inputs = json.loads((root / INPUT.relative_to(ROOT)).read_text())
    authored = load_authored(root, inputs)
    read = lambda name: json.loads((root/name).read_text())
    workspace, catalogue, bindings = package(read('web/map/notes.json'), read('web/map/catalogue.json'),
        read('crucible/data/scheme_note_bindings.json'), inputs, authored)
    spec = importlib.util.spec_from_file_location('foundation_map', root / 'web/map/build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    projection = builder.project(catalogue, workspace)
    browser_notes = {**workspace, 'revision_hashes': {n['id']: {str(r['revision']): builder.content_hash(r)
        for r in n['revisions']} for n in workspace['notes']}}
    pretty = lambda value: json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n'
    compact = lambda value: json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    return {
        'web/map/notes.json': compact(workspace) + '\n', 'web/map/catalogue.json': pretty(catalogue),
        'crucible/data/scheme_note_bindings.json': pretty(bindings),
        'web/map/catalogue.js': '// Generated projection.\nwindow.CRUCIBLE_LANDSCAPE = ' + compact(projection) + ';\n',
        'web/map/notes-data.js': '// Generated; edit notes.json.\nwindow.CRUCIBLE_NOTES = ' + compact(browser_notes) + ';\n',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    outputs = plan()
    stale = [name for name, text in outputs.items() if (ROOT/name).read_text() != text]
    if args.check and stale:
        raise SystemExit('Foundation package differs: ' + ', '.join(stale))
    if not args.check:
        for name in stale:
            (ROOT/name).write_text(outputs[name])
    print('Foundation notes, discovery, exact bindings and map projection agree; history preserved.')


if __name__ == '__main__':
    main()
