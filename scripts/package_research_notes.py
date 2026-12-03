"""Package selected authored research and exact dependency closure, without a DB.

The input contains content only. New curated identities get their own hashes;
the receipt maps each original exact revision to the packaged revision. Existing
curated history remains readable for graph citations but leaves discovery.
"""
from copy import deepcopy
import argparse
import importlib.util
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl, urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import notebook

INPUT = ROOT / 'docs/release-notes-20261201/inputs.json'
URL = re.compile(r'#notebook\?[^\s)\]<>"\']+')
KEYS = ('id', 'revision', 'content_sha256')


def key(pin):
    return tuple(pin[name] for name in KEYS)


def package(workspace, inputs, bindings, *, include_proposal_guide=False):
    if inputs.get('format') != 'crucible-selected-research-inputs-v1':
        raise ValueError('Unexpected research inputs')
    names = inputs['selection']
    records = {key(row['source']): row for row in inputs['records']}
    if len(records) != len(inputs['records']) or len(set(names.values())) != len(names):
        raise ValueError('Duplicate source or destination')
    if set(names) != {pin[0] for pin in records}:
        raise ValueError('Research closure differs from selection')
    for pin, row in records.items():
        if notebook._hash(row['content']) != pin[2]:
            raise ValueError('Research input hash mismatch')
        notebook.NoteContent.model_validate(row['content'])
    roots = {p['id']: key(p) for p in inputs['roots']}
    numbers = {pin: index for nid in names for index, pin in
               enumerate(sorted(p for p in records if p[0] == nid), 1)}
    completed, mapping = {}, {}

    def rewrite(value):
        if isinstance(value, list):
            return [rewrite(child) for child in value]
        if isinstance(value, dict):
            result = {name: rewrite(child) for name, child in value.items()}
            field = next((name for name in ('id', 'note_id', 'noteId')
                          if value.get(name) in names), None)
            if field and 'revision' in value and 'content_sha256' in value:
                old = (value[field], value['revision'], value['content_sha256'])
                if old not in mapping:
                    raise ValueError('Missing ordered note dependency')
                pin = mapping[old]
                result.update({field: pin['id'], 'revision': pin['revision'],
                               'content_sha256': pin['content_sha256']})
            return result
        if not isinstance(value, str):
            return value
        def replace(match):
            query = dict(parse_qsl(match[0].partition('?')[2]))
            nid = query.get('note')
            if nid not in names:
                return match[0]
            number = int(query.get('revision', roots[nid][1]))
            choices = [pin for pin in records if pin[:2] == (nid, number)
                       and ('sha256' not in query or pin[2] == query['sha256'])]
            if len(choices) != 1 or choices[0] not in mapping:
                raise ValueError('Missing exact linked note revision')
            pin = mapping[choices[0]]
            query.update(note=pin['id'], revision=str(pin['revision']), sha256=pin['content_sha256'])
            return '#notebook?' + urlencode(query)
        return URL.sub(replace, value)

    while len(completed) < len(records):
        progress = False
        for old, row in records.items():
            if old in completed or any(key(p) not in completed for p in row['dependencies']):
                continue
            content = rewrite(row['content'])
            content.setdefault('extensions', {})['research_note'] = {
                'schema_version': 1, 'role': 'research-note', 'origin': 'crucible-compilation',
                'scheme_ids': [], 'prepared_by': 'AI-written research prepared with Codex.',
                'evidence_scope': 'Conditional results and explicit premises in the note; editorial inclusion is not independent scientific review.'}
            if not set(content['tags']) & {'ai-written', 'human-written', 'human-ai-hybrid'}:
                content['tags'].append('ai-written')
            notebook.NoteContent.model_validate(content)
            if len(notebook._bytes(content)) > notebook.MAX_CONTENT_BYTES:
                raise ValueError('Packaged content exceeds note limit')
            completed[old] = content
            mapping[old] = {'id': 'curated:' + names[old[0]], 'revision': numbers[old],
                            'content_sha256': notebook._hash(content)}
            progress = True
        if not progress:
            raise ValueError('Cyclic or missing research dependencies')
    updated = deepcopy(workspace)
    existing = {n['id']: n for n in updated['notes']}
    for nid, identifier in names.items():
        revisions = [{'revision': numbers[p], 'createdAt': records[p]['created_at'], **completed[p]}
                     for p in sorted(records) if p[0] == nid]
        note = {'id': identifier, 'revisions': revisions}
        if identifier in existing:
            if existing[identifier] != note:
                raise ValueError('A packaged research identity already differs')
        else:
            updated['notes'].append(note)
    selection = updated.setdefault('extensions', {}).setdefault('editorial_selection', {})
    selection.update(reviewed_on='2026-12-01', purpose=
        'Selected RSA, finite-field discrete-log and supporting security-estimate notes. Editorial inclusion is not independent scientific review.')
    selection['archived'] = {n['id']: 'Removed from discovery at the owner’s request; retained only for exact historical and graph citations.'
                             for n in updated['notes'] if n['id'] not in names.values()}
    if include_proposal_guide:
        if 'proposal-advice' not in existing:
            raise ValueError('The procedural proposal guide is missing')
        selection['archived'].pop('proposal-advice', None)
    notebook.validate_curated_workspace(updated)
    result_bindings = rewrite(bindings)
    receipt = {'format': 'crucible-selected-research-package-v1',
               'input_sha256': notebook._hash(inputs), 'featured': sorted(names.values()),
               'mappings': [{'source': dict(zip(KEYS, old)), 'packaged': mapping[old]}
                            for old in sorted(mapping)], 'independent_scientific_review': False}
    return updated, result_bindings, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bindings', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--include-proposal-guide', action='store_true',
                        help='Keep the procedural proposal guide in discovery alongside the frozen research selection.')
    args = parser.parse_args()
    workspace = json.loads((ROOT / 'web/map/notes.json').read_text())
    updated, bindings, receipt = package(workspace, json.loads(INPUT.read_text()),
                                        json.loads(args.bindings.read_text()),
                                        include_proposal_guide=args.include_proposal_guide)
    # Compact JSON retains the complete closure under the separate release-owned
    # history budget. Participant imports keep their smaller transfer limit.
    # Match the guide builder so either producer verifies the same projections.
    compact = lambda x: json.dumps(x, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    raw = compact(updated) + '\n'
    if len(raw.encode()) > notebook.MAX_CURATED_BYTES:
        raise ValueError('Packaged corpus exceeds the release-owned reader budget')
    spec = importlib.util.spec_from_file_location('research_map_builder', ROOT / 'web/map/build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    hashes = {n['id']: {str(r['revision']): builder.content_hash(r) for r in n['revisions']}
              for n in updated['notes']}
    for n in updated['notes']:
        for r in n['revisions']:
            if hashes[n['id']][str(r['revision'])] != notebook._hash({k: v for k, v in r.items() if k in notebook.CONTENT_FIELDS}):
                raise ValueError('Browser/server note hash mismatch')
    projection = builder.project(json.loads((ROOT / 'web/map/catalogue.json').read_text()), updated)
    outputs = {
        'web/map/notes.json': raw,
        'web/map/notes-data.js': '// Generated; edit notes.json.\nwindow.CRUCIBLE_NOTES = ' + compact({**updated, 'revision_hashes': hashes}) + ';\n',
        'web/map/catalogue.js': '// Generated projection.\nwindow.CRUCIBLE_LANDSCAPE = ' + compact(projection) + ';\n',
        'crucible/data/scheme_note_bindings.json': json.dumps(bindings, ensure_ascii=False, indent=2) + '\n',
        'docs/release-notes-20261201/receipt.json': json.dumps(receipt, indent=2) + '\n',
    }
    if args.check:
        stale = [path for path, text in outputs.items() if (ROOT / path).read_text() != text]
        if stale:
            raise ValueError('Research package differs: ' + ', '.join(stale))
    else:
        for path, text in outputs.items():
            (ROOT / path).write_text(text)
    print(json.dumps({'featured_notes': len(receipt['featured']), 'required_revisions': len(receipt['mappings']), 'corpus_bytes': len(raw.encode())}))


if __name__ == '__main__':
    main()
