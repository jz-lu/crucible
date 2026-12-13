#!/usr/bin/env python3
"""Package the MinRank reading companion without changing the accepted proposal."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import notebook, note_sections
from scripts.package_scheme_dossiers import preserve_history


def plan(root=ROOT):
    read = lambda name: json.loads((root / name).read_text())
    original = read('web/map/notes.json')
    workspace = deepcopy(original)
    content = read('docs/examples/mr39-note.json')
    notebook.NoteContent.model_validate(content)
    context = {'scheme_id': 'mr39', 'version': 'mr39-ladder-v1'}
    if content['extensions']['scheme_context'] != context:
        raise ValueError('The companion must describe the exact MR39 release')
    revision = {'revision': 1, 'createdAt': 1796817600000, **content}
    revised = read('docs/examples/mr39-note-v2.json')
    notebook.NoteContent.model_validate(revised)
    if (revised['extensions']['scheme_context'] != context or
            revised['extensions']['foundation']['source_note'] != content['extensions']['foundation']['source_note'] or
            any(revised[name] != content[name] for name in ('arguments', 'statements'))):
        raise ValueError('The reading update preserves the accepted source and exact arguments')
    second = {'revision': 2, 'createdAt': 1797126600000, **revised}
    current = next((n for n in workspace['notes'] if n['id'] == 'research-mr39'), None)
    note = {'id': 'research-mr39', 'revisions': [revision, second]}
    if current is None:
        workspace['notes'].append(note)
    elif current['revisions'] == [revision]:
        current['revisions'].append(second)
    elif current != note:
        raise ValueError('A published companion requires a new revision, never a rewrite')
    original_pin = {'id': 'curated:research-mr39', 'revision': 1,
                    'content_sha256': notebook._hash(content)}
    pin = {'id': 'curated:research-mr39', 'revision': 2,
           'content_sha256': notebook._hash(revised)}
    binding = {**context, 'note': pin,
               'sections': {'security': 'security', 'correctness': 'correctness'},
               'arguments': {'security': 'scheme-security', 'correctness': 'scheme-correctness'},
               'graph_models': {}}
    bindings = read('crucible/data/scheme_note_bindings.json')
    existing = next((b for b in bindings['releases'] if all(b[k] == v for k, v in context.items())), None)
    if existing is None:
        bindings['releases'].append(binding)
    elif existing == {**binding, 'note': original_pin}:
        existing['note'] = pin
    elif existing != binding:
        raise ValueError('A different adoption must be reviewed explicitly')
    preserve_history(original, workspace)
    notebook.validate_curated_workspace(workspace)
    note_sections.BindingManifest.model_validate(bindings)
    spec = importlib.util.spec_from_file_location('mr39_map', root / 'web/map/build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    # Validate the original map links; the accepted participant note stays linked.
    builder.project(read('web/map/catalogue.json'), workspace)
    browser = {**workspace, 'revision_hashes': {n['id']: {
        str(r['revision']): builder.content_hash(r) for r in n['revisions']}
        for n in workspace['notes']}}
    compact = lambda value: json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    return {
        'web/map/notes.json': compact(workspace) + '\n',
        'web/map/notes-data.js': '// Generated; edit notes.json.\nwindow.CRUCIBLE_NOTES = ' + compact(browser) + ';\n',
        'crucible/data/scheme_note_bindings.json': json.dumps(bindings, indent=2, ensure_ascii=False, allow_nan=False) + '\n',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    outputs = plan()
    stale = [name for name, text in outputs.items() if (ROOT / name).read_text() != text]
    if args.check and stale:
        raise SystemExit('MinRank package differs: ' + ', '.join(stale))
    if not args.check:
        for name in stale:
            (ROOT / name).write_text(outputs[name])
    print('MinRank companion and exact binding agree; existing history preserved.')


if __name__ == '__main__':
    main()
