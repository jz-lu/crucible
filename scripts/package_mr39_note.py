#!/usr/bin/env python3
"""Package the three reading companions without changing the accepted proposals."""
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
from scripts import reference_readings as readings


def apply_reading_revision(workspace, bindings, catalogue, inputs, qfesta_reading, sampling, costs):
    """Pin new editions and preserve the full contents of every prior revision."""
    required = {'research-mr39', 'research-csidh-kem', 'research-qfesta-i'}
    if set(inputs) != required or set(costs) != required:
        raise ValueError('Expected exactly three reading companions')
    for identifier, update in inputs.items():
        note = next(n for n in workspace['notes'] if n['id'] == identifier)
        history = note['revisions']
        qfesta = identifier == 'research-qfesta-i'
        if len(history) < 2 or history[1]['revision'] != 2:
            raise ValueError('Missing prior companion or unexpected later revision')
        old = {k: v for k, v in history[1].items() if k not in ('createdAt', 'revision')}
        previous = notebook._hash(old)
        if (set(update) != {'prior_sha256', 'title', 'claim', 'sections'} or
                update['prior_sha256'] != previous or
                sorted(item['id'] for item in update['sections']) !=
                sorted(item['id'] for item in old['sections'])):
            raise ValueError('The prior revision and section identities must match')
        content = deepcopy(old)
        for key in ('title', 'claim', 'sections'):
            content[key] = update[key]
        if identifier == 'research-mr39':
            content['extensions']['foundation']['generator'] = 'crucible-mr39-companion-v3'
        notebook.NoteContent.model_validate(content)
        additions = [{'revision': 3, 'createdAt': 1797189983471, **content}]
        pins = [{'revision': 2, 'content_sha256': previous},
                {'revision': 3, 'content_sha256': notebook._hash(content)}]
        if qfesta:
            # Revision 4 only changes the security section. The formal record, earlier
            # explanations and external source citations retain their hashes.
            if (set(qfesta_reading) != {'prior_sha256', 'section'} or
                    qfesta_reading['prior_sha256'] != pins[-1]['content_sha256'] or
                    qfesta_reading['section'].get('id') != 'security'):
                raise ValueError('Expected the QFESTA security section on its pinned predecessor')
            content = deepcopy(content)
            index, = (i for i, section in enumerate(content['sections']) if section['id'] == 'security')
            content['sections'][index] = qfesta_reading['section']
            notebook.NoteContent.model_validate(content)
            additions.append({'revision': 4, 'createdAt': 1797212640000, **content})
            pins.append({'revision': 4, 'content_sha256': notebook._hash(content)})

            # Report subsequent certificates in a separate edition. Only the
            # evidence, A-4 definition and its readable explanation may change.
            if (set(sampling) != {'prior_sha256', 'correctness_addendum', 'definition',
                                  'previous_evidence', 'evidence'} or
                    sampling['prior_sha256'] != pins[-1]['content_sha256'] or
                    not sampling['previous_evidence'].startswith('The direct integer check establishes') or
                    content['body'].count(sampling['previous_evidence']) != 1):
                raise ValueError('Expected the previous QFESTA sampling evidence on revision 4')
            content = deepcopy(content)
            section, = (s for s in content['sections'] if s['id'] == 'correctness')
            statement, = (s for s in content['statements'] if s['id'] == 'bounded-sampling')
            section['body'] += '\n\n' + sampling['correctness_addendum']
            statement['definition'] = sampling['definition']
            content['body'] = content['body'].replace(sampling['previous_evidence'], sampling['evidence'])
            notebook.NoteContent.model_validate(content)
            additions.append({'revision': 5, 'createdAt': 1797222360000, **content})
            pins.append({'revision': 5, 'content_sha256': notebook._hash(content)})

        # Explain the exchange in prose and add the measured costs. Preserve the
        # exact argument, premises and citations of the preceding edition.
        cost = costs[identifier]
        if (set(cost) != {'prior_sha256', 'opening', 'section', 'references'} or
                content['sections'][0]['id'] != 'overview' or
                cost['prior_sha256'] != pins[-1]['content_sha256'] or
                cost['section']['id'] != content['sections'][-1]['id'] or
                not cost['references']):
            raise ValueError('Expected the measured costs on the pinned prior edition')
        content = deepcopy(content)
        content['sections'][0]['body'] = cost['opening']
        content['sections'][-1] = cost['section']
        content['references'].extend(cost['references'])
        if qfesta:
            content['body'] = content['body'].replace(
                'This proposal asks for a 32-level research challenge.',
                'This note describes the 32 levels of the QFESTA Split challenge.')
        notebook.NoteContent.model_validate(content)
        revision = pins[-1]['revision'] + 1
        additions.append({'revision': revision, 'createdAt': 1797235500000, **content})
        pins.append({'revision': revision, 'content_sha256': notebook._hash(content)})
        # Only the costs paragraph and report citation can advance. The note
        # itself remains ordinary prose with the same argument and premises.
        content = readings.update_costs(content, cost['references'][0])
        additions.append({'revision': revision + 1, 'createdAt': readings.edition_time(), **content})
        pins.append({'revision': revision + 1, 'content_sha256': notebook._hash(content)})
        for new in additions:
            position = new['revision'] - 1
            if len(history) == position:
                history.append(new)
            elif history[position] != new:
                raise ValueError('An existing companion revision cannot be overwritten')
        context = content['extensions']['scheme_context']
        entry = next(b for b in bindings['releases'] if all(b[k] == v for k, v in context.items()))
        scheme = next(i for i in catalogue['schemes'] if i['id'] == context['scheme_id'])

        def advance(ref, identity):
            historical = [{**identity, **pin} for pin in pins]
            if ref in historical:
                ref.update(pins[-1])
                return
            # A later append-only revision may pin this same companion. Keep
            # the examined later pin only when it resolves to an exact later
            # revision of this note's retained history.
            note_id = identity.get('id') or identity.get('note_id')
            later = next((item for item in history
                          if item['revision'] == ref.get('revision')
                          and item['revision'] > pins[-1]['revision']), None)
            if (later is None or ref.get('id', ref.get('note_id')) != note_id
                    or ref.get('content_sha256') != notebook._hash(
                        {key: value for key, value in later.items()
                         if key in notebook.CONTENT_FIELDS})):
                raise ValueError('Companion pin changed independently')

        advance(entry['note'], {'id': 'curated:' + identifier})
        # The MR39 map intentionally opens the participant's accepted proposal.
        if identifier != 'research-mr39':
            advance(scheme['note_ref'], {'note_id': identifier})
        else:
            source = content['extensions']['foundation']['source_note']
            if any(scheme['note_ref'][key] != source[field] for key, field in
                   [('note_id', 'id'), ('revision', 'revision'), ('content_sha256', 'content_sha256')]):
                raise ValueError('The MR39 map must retain the accepted proposal')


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
    elif current['revisions'][:2] != note['revisions']:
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
    elif existing != {**binding, 'note': existing['note']}:
        raise ValueError('A different adoption must be reviewed explicitly')
    catalogue = read('web/map/catalogue.json')
    apply_reading_revision(workspace, bindings, catalogue, read('docs/examples/scheme-companions-v3.json'),
                           read('docs/examples/qfesta-split-reading-v4.json'),
                           read('docs/examples/qfesta-split-sampling-v5.json'),
                           read('docs/examples/scheme-exchange-costs.json'))
    preserve_history(original, workspace)
    notebook.validate_curated_workspace(workspace)
    note_sections.BindingManifest.model_validate(bindings)
    spec = importlib.util.spec_from_file_location('mr39_map', root / 'web/map/build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    # Validate the original map links; the accepted participant note stays linked.
    projection = builder.project(catalogue, workspace)
    browser = {**workspace, 'revision_hashes': {n['id']: {
        str(r['revision']): builder.content_hash(r) for r in n['revisions']}
        for n in workspace['notes']}}
    compact = lambda value: json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    return {
        'web/map/catalogue.json': json.dumps(catalogue, indent=2, ensure_ascii=False, allow_nan=False) + '\n',
        'web/map/catalogue.js': '// Generated projection.\nwindow.CRUCIBLE_LANDSCAPE = ' + compact(projection) + ';\n',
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
        raise SystemExit('Scheme reading companions differ: ' + ', '.join(stale))
    if not args.check:
        for name in stale:
            (ROOT / name).write_text(outputs[name])
    print('Companions, map and exact bindings agree. Existing history preserved.')


if __name__ == '__main__':
    main()
