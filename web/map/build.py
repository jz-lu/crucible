"""Validate the curated catalogue and emit its offline browser payload. No dependencies."""
import json
import hashlib
import copy
import re
import sys
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from crucible.notebook_limits import CURATED_BYTES
CONTENT_FIELDS = {'title', 'claim', 'conditions', 'body', 'sections', 'statements', 'arguments',
                  'tags', 'kind', 'references', 'artifacts', 'extensions'}


def validate_citation(reference, sources):
    if not isinstance(reference, dict):
        raise ValueError('A citation must be a bounded source record.')
    if 'id' in reference:
        if not isinstance(reference['id'], str) or sources.get(reference['id']) != reference:
            raise ValueError('Note source metadata must match the source registry.')
        return
    extra = {'path', 'sha256', 'checked_on', 'note_id', 'revision', 'content_sha256', 'section_id'}
    if (not {'title'} <= set(reference) <= {'title', 'url', 'scope', 'relation'} | extra
            or ('url' in reference) == ('path' in reference)
            or not isinstance(reference['title'], str)
            or not reference['title'].strip() or len(reference['title']) > 500):
        raise ValueError('An unregistered citation needs a bounded title and HTTPS URL.')
    target = reference.get('url', reference.get('path'))
    if (not isinstance(target, str) or not 1 <= len(target) <= 2048
            or any(ord(char) <= 32 or ord(char) == 127 for char in target)):
        raise ValueError('Invalid citation target')
    for field in ('sha256', 'content_sha256'):
        if field in reference and not re.fullmatch('[0-9a-f]{64}', str(reference[field])):
            raise ValueError('Invalid citation hash')
    if 'checked_on' in reference and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(reference['checked_on'])):
        raise ValueError('Invalid citation date')
    if ('scope' in reference and (not isinstance(reference['scope'], str) or len(reference['scope']) > 2000)
            or 'relation' in reference and reference['relation'] not in {'cites', 'uses', 'extends', 'compares'}):
        raise ValueError('Invalid citation scope or relation.')
    if 'path' in reference:
        if (not re.fullmatch(r'[A-Za-z0-9_./-]+', target) or target.startswith('/')
                or '..' in target.split('/') or 'note_id' in reference):
            raise ValueError('Use a relative inert source path')
        return
    if target.startswith(('#notebook?', '/#notebook?')):
        query = parse_qs(target.partition('?')[2], strict_parsing=True)
        if (not {'note', 'revision', 'sha256'} <= query.keys()
                or not query.keys() <= {'note', 'revision', 'sha256', 'note_section', 'statement', 'argument'}
                or any(len(v) != 1 for v in query.values())
                or not re.fullmatch(r'curated:[a-z0-9-]{1,100}', query['note'][0])
                or not re.fullmatch(r'[1-9][0-9]{0,9}', query['revision'][0])
                or not re.fullmatch(r'[0-9a-f]{64}', query['sha256'][0])
                or any(not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', query[name][0])
                       for name in ('note_section', 'statement', 'argument') if name in query)
                or 'note_id' in reference and (reference['note_id'] != query['note'][0]
                    or reference.get('revision') != int(query['revision'][0])
                    or reference.get('content_sha256') != query['sha256'][0])):
            raise ValueError('Use an exact curated note citation')
        return
    if re.fullmatch(r'/api/agent/(?:pipeline|guidance/[a-z0-9][a-z0-9._-]{0,99})', reference['url']):
        return
    try:
        url = urlparse(reference['url'])
        if (url.scheme != 'https' or not url.hostname or url.username or url.password
                or url.port is not None and not 1 <= url.port <= 65535):
            raise ValueError
    except ValueError:
        raise ValueError('An unregistered citation needs a valid HTTPS URL.') from None


def content_hash(revision):
    content = {key: value for key, value in revision.items() if key in CONTENT_FIELDS}
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def published_note(binding, scheme, sources):
    """Resolve a member note only when its URL pins this exact revision."""
    note_id, number, digest = binding.get('note_id'), binding.get('revision'), binding.get('content_sha256')
    source = sources.get(binding.get('published_source'))
    if (not isinstance(note_id, str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', note_id)
            or type(number) is not int or number < 1 or not isinstance(digest, str)
            or not re.fullmatch('[0-9a-f]{64}', digest)
            or not source or source['id'] not in scheme['sources']
            or source['url'] != f'https://crucible.fail/#notebook?note={note_id}&revision={number}&sha256={digest}'):
        raise ValueError('Published map description needs its exact notebook citation.')
    return source


def validate_notes(workspace, data):
    if workspace.get('format') != 'crucible-theory-local-v1' or workspace.get('views') != []:
        raise ValueError('Use the global notebook format; this map does not fabricate legacy views.')
    notes = workspace['notes']
    if not 1 <= len(notes) <= 200 or len({n['id'] for n in notes}) != len(notes):
        raise ValueError('Each note needs a unique bounded identity.')
    archived = workspace.get('extensions', {}).get('editorial_selection', {}).get('archived', {})
    if (not isinstance(archived, dict) or not set(archived) <= {n['id'] for n in notes}
            or any(not isinstance(reason, str) or not reason.strip() for reason in archived.values())):
        raise ValueError('Archive entries need an existing note ID and an editorial reason.')
    sources = {s['id']: s for s in data['sources']}
    revisions = {}
    for note in notes:
        if not 1 <= len(note['id']) <= 100 or not 1 <= len(note['revisions']) <= 100:
            raise ValueError('Invalid note identity or revision count.')
        for number, revision in enumerate(note['revisions'], 1):
            if revision['revision'] != number or type(revision['createdAt']) is not int or revision['createdAt'] < 0:
                raise ValueError('Notes need consecutive revisions with integer millisecond dates.')
            for field, limit in [('title', 240), ('claim', 20000), ('conditions', 20000), ('body', 120000)]:
                if (not isinstance(revision[field], str) or len(revision[field]) > limit
                        or field in {'title', 'body'} and not revision[field].strip()):
                    raise ValueError('Invalid global note content.')
            if not isinstance(revision['tags'], list) or len(revision['tags']) > 40 or len(set(revision['tags'])) != len(revision['tags']):
                raise ValueError('Use a small, deduplicated tag set.')
            if any(not isinstance(tag, str) or not tag.strip() or len(tag) > 100 for tag in revision['tags']):
                raise ValueError('Invalid tag.')
            if not set(revision) <= CONTENT_FIELDS | {'revision', 'createdAt'}:
                raise ValueError('Do not invent review or publication fields in note revisions.')
            metadata = revision['extensions']['research_note']
            # Retained notes may describe a construction before map admission,
            # or after its map entry is removed. Admission belongs to the
            # catalogue; it must not require deleting citation history.
            subjects = metadata['scheme_ids']
            if (not isinstance(subjects, list) or len(subjects) > 200
                    or any(not isinstance(subject, str)
                           or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}', subject)
                           for subject in subjects)
                    or len(subjects) != len(set(subjects))):
                raise ValueError('Note subjects need unique bounded scheme identifiers.')
            for reference in revision['references']:
                validate_citation(reference, sources)
            revisions[note['id'], number] = revision
    if len(json.dumps(workspace, ensure_ascii=False, separators=(',', ':')).encode()) > CURATED_BYTES:
        raise ValueError('Release-owned notes exceed their curated history budget.')
    for scheme in data['schemes']:
        binding = scheme['note_ref']
        if 'published_source' in binding:
            # A manually selected hosted revision stays in the ordinary notebook.
            # The static map carries a citation and display metadata only.
            source = published_note(binding, scheme, sources)
            note_id, number = binding['note_id'], binding['revision']
            revisions[note_id, number] = {'title': source['title'], 'claim': source['scope'],
                                          'tags': [], 'conditions': ''}
            continue
        if binding['note_id'] in archived:
            raise ValueError('An active map entry cannot reference an archived note.')
        revision = revisions.get((binding['note_id'], binding['revision']))
        if not revision or content_hash(revision) != binding['content_sha256']:
            raise ValueError('Map binding references a missing or changed note revision.')
        metadata = revision['extensions']['research_note']
        if metadata['role'] != 'scheme-description' or scheme['id'] not in metadata['scheme_ids']:
            raise ValueError('A map entry needs a descriptive note about that scheme.')
    return revisions


def validate(data, workspace=None):
    if data.get('schema_version') != 2 or data.get('mode') != 'design_draft':
        raise ValueError('This builder accepts only the version-2 notes-backed draft.')
    if data.get('entry_scope') != 'kem':
        raise ValueError('The active research map is KEM-only.')
    if workspace is None:
        workspace = json.loads((ROOT / 'notes.json').read_text())
    revisions = validate_notes(workspace, data)
    indexes = {}
    for kind in ('domains', 'families', 'assumptions', 'schemes', 'sources'):
        rows = data[kind]
        ids = [row['id'] for row in rows]
        if len(ids) != len(set(ids)):
            raise ValueError(f'Duplicate {kind} identifier')
        if not all(isinstance(id, str) and id and all(c in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in id) for id in ids):
            raise ValueError(f'Invalid {kind} identifier')
        indexes[kind] = set(ids)

    def references(values, kind):
        if not values or not set(values) <= indexes[kind]:
            raise ValueError(f'Missing or unknown {kind} reference: {values}')

    def parameter_table(table):
        labels = table.get('row_labels')
        if labels is not None and (not isinstance(labels, list) or len(labels) != len(table['rows'])
                                   or any(not isinstance(v, str) or not v.strip() for v in labels)
                                   or len(set(labels)) != len(labels)):
            raise ValueError('Each profile needs a distinct row label.')
        width = len(table['columns']) - int(labels is not None)
        if (not table['caption'] or not table['description'] or width < 1 or not table['rows']
                or any(len(row) != width or any(type(v) is not int or v < 0 for v in row)
                       for row in table['rows'])):
            raise ValueError('A map parameter table needs labeled columns and complete numeric rows.')

    for family in data['families']:
        references([family['domain']], 'domains')
        if not family['boundary']:
            raise ValueError('A family needs a stated boundary.')
    for source in data['sources']:
        url = urlparse(source['url'])
        if 'proposer' in source and not re.fullmatch(r'[a-z0-9_]{3,32}', source['proposer']):
            raise ValueError('Use the published proposal author handle.')
        if url.scheme != 'https' or not url.hostname or url.username or url.password:
            raise ValueError(f'Unsafe source URL: {source["id"]}')
    for assumption in data['assumptions']:
        references(assumption['sources'], 'sources')
        if assumption['scope'] != 'overview':
            raise ValueError('Do not turn overview labels into unreviewed formal assumptions.')
    source_index = {s['id']: s for s in data['sources']}
    for scheme in data['schemes']:
        references([scheme['family']], 'families')
        references(scheme['assumptions'], 'assumptions')
        references(scheme['sources'], 'sources')
        if 'design_source' in scheme:
            key = scheme['design_source']
            if (key not in scheme['sources'] or key == scheme['note_ref'].get('published_source')
                    or not isinstance(source_index[key].get('author'), str)
                    or not source_index[key]['author'].strip()):
                raise ValueError('Credit the scheme to an authored source separate from its nomination.')
        if scheme['status'] not in {'reference', 'research'}:
            raise ValueError('Unknown map status')
        if scheme['kind'] != 'kem' or scheme['form'] != 'specified-kem':
            raise ValueError('Only specified KEM entries belong in the active map.')
        if scheme['scoring_admission'] is not None:
            raise ValueError('This standalone seed cannot assert live scoring authority.')
        if any(field in scheme for field in ('name', 'summary', 'introduction', 'explanation', 'rationale', 'review', 'body', 'tags')):
            raise ValueError('Descriptive content belongs in notes, not duplicated map records.')
        if scheme['origin'] not in {'literature', 'local_baseline'}:
            raise ValueError('Do not invent Crucible discoveries in the seed catalogue.')
        if 'specification' in scheme:
            spec = scheme['specification']
            ref = spec.get('note_ref', scheme['note_ref'])
            revision = revisions.get((ref['note_id'], ref['revision']))
            archived = workspace.get('extensions', {}).get('editorial_selection', {}).get('archived', {})
            if (not revision or ref['note_id'] in archived or content_hash(revision) != ref['content_sha256']
                    or revision.get('extensions', {}).get('scheme_context', {}).get('scheme_id') != scheme['id']):
                raise ValueError('An implementation passage needs its exact scheme note revision.')
            lines = revision['body'].splitlines()
            if not spec.get('passages') or not all(
                    type(p.get('line')) is int and 1 <= p['line'] <= len(lines)
                    and lines[p['line'] - 1].strip() and p.get('label', '').strip()
                    for p in spec['passages']):
                raise ValueError('An implementation passage needs a label and a nonempty source line.')
        if 'implementation_notes' in scheme:
            notes = scheme['implementation_notes']
            refs = notes.get('references', [])
            proposal = notes.get('proposal', {})
            if (not refs or not all(isinstance(handle, str) and re.fullmatch('[a-z0-9_]{3,32}', handle)
                                    for handle in (proposal.get('proposer'), notes.get('author')))):
                raise ValueError('Implementation notes need credited authors and published sources.')
            for ref in [proposal, *refs]:
                published_note(ref, scheme, source_index)
        if 'parameter_table' in scheme:
            parameter_table(scheme['parameter_table'])
    # Layout is optional. Adding a scheme before editing the layout switches
    # that area back to automatic positioning, without blocking a new entry.
    domains = {family['id']: family['domain'] for family in data['families']}
    for area in data['domains']:
        if 'rows' not in area:
            continue
        rows = area['rows']
        if not isinstance(rows, list) or not all(isinstance(row, list) and len(row) == 2 for row in rows):
            raise ValueError('Map positions need rows of two slots.')
        members = {s['id'] for s in data['schemes'] if domains[s['family']] == area['id']}
        cells = [key for row in rows for key in row if key is not None]
        if not all(isinstance(key, str) and key in members for key in cells) or len(set(cells)) != len(cells):
            raise ValueError('Map positions must refer to distinct schemes in the same area.')
    highlighted = [row['scheme'] for row in data['highlights']]
    references(highlighted, 'schemes')
    if len(highlighted) != len(set(highlighted)):
        raise ValueError('Duplicate highlight')
    for scheme in data['schemes']:
        if scheme['id'] in highlighted and (scheme['kind'] != 'kem' or scheme['status'] != 'reference'):
            raise ValueError('Literature entries cannot silently become highlighted.')
    snapshot = data['scoring_snapshot']
    if not snapshot['policy_id'] or not snapshot['captured_at'] or len(snapshot['source_sha256']) != 64:
        raise ValueError('Scoring membership needs dated, traceable policy evidence.')
    scored = [row['scheme'] for row in snapshot['releases']]
    references(scored, 'schemes')
    if len(scored) != len(set(scored)) or not set(highlighted) <= set(scored):
        raise ValueError('Highlights must be included in scored membership without duplicates.')
    kem_ids = {row['id'] for row in data['schemes'] if row['kind'] == 'kem'}
    if not set(scored) <= kem_ids:
        raise ValueError('A research direction cannot have a scored KEM release.')
    for release in snapshot['releases']:
        if not release['version'] or not release['profile_prefix'] or type(release['max_stage']) is not int or release['max_stage'] < 1:
            raise ValueError('A scored entry must identify its exact enrolled release.')
    seen = set()
    for relation in data['relationships']:
        if 'from_card_only' in relation and type(relation['from_card_only']) is not bool:
            raise ValueError('from_card_only must be a boolean.')
        references([relation['from'], relation['to']], 'schemes')
        references(relation['sources'], 'sources')
        key = tuple(sorted((relation['from'], relation['to']))) + (relation['type'],)
        if relation['from'] == relation['to'] or key in seen:
            raise ValueError('Self-link or duplicate relationship')
        seen.add(key)
        if relation['type'] not in {'comparison', 'shared_project', 'contrast'}:
            raise ValueError('This draft makes no formal reduction or independence claims.')
        if not relation['explanation']:
            raise ValueError('A relationship needs its actual meaning.')
    for key, links in data.get('reading', {}).items():
        if key not in indexes['schemes']:
            raise ValueError('Reading lists must belong to a map entry.')
        references(links, 'sources')
    introductions = data.get('introductions', {})
    if not isinstance(introductions, dict):
        raise ValueError('Map introductions must be keyed by design.')
    pins = {entry['id']: entry['note_ref']['content_sha256'] for entry in data['schemes']}
    for key, intro in introductions.items():
        if (key not in pins or not isinstance(intro, dict) or set(intro) != {'content_sha256', 'text'}
                or intro['content_sha256'] != pins[key] or not isinstance(intro['text'], str)
                or not intro['text'].strip() or len(intro['text'].splitlines()) != 1):
            raise ValueError(f'Map introduction for {key} needs one paragraph matching its pinned note.')


def project(data, workspace):
    validate(data, workspace)
    revisions = validate_notes(workspace, data)
    result = copy.deepcopy(data)
    for scheme in result['schemes']:
        binding = scheme['note_ref']
        revision = revisions[binding['note_id'], binding['revision']]
        scheme.update(name=revision['title'], summary=revision['claim'], tags=revision['tags'], conditions=revision['conditions'])
        if spec := scheme.get('specification'):
            ref = spec.get('note_ref', binding)
            spec['version'] = revisions[ref['note_id'], ref['revision']]['extensions']['scheme_context']['version']
    # Keep note summaries intact for search and citation. Only the card uses the editorial text.
    introductions = result.pop('introductions', {})
    for entry in result['schemes']:
        if entry['id'] in introductions:
            entry['introduction'] = introductions[entry['id']]['text']
    result['note_index'] = []
    archived = workspace.get('extensions', {}).get('editorial_selection', {}).get('archived', {})
    for note in workspace['notes']:
        if note['id'] in archived:
            continue
        revision = note['revisions'][-1]
        result['note_index'].append({'id': note['id'], 'revision': revision['revision'], 'title': revision['title'], 'tags': revision['tags'], **revision['extensions']['research_note']})
    return result


if __name__ == '__main__':
    data = json.loads((ROOT / 'catalogue.json').read_text())
    workspace = json.loads((ROOT / 'notes.json').read_text())
    payload = json.dumps(project(data, workspace), ensure_ascii=True, separators=(',', ':'))
    (ROOT / 'catalogue.js').write_text('// Generated projection.\nwindow.CRUCIBLE_LANDSCAPE = ' + payload + ';\n')
    note_payload = {**workspace, 'revision_hashes': {n['id']: {str(r['revision']): content_hash(r) for r in n['revisions']} for n in workspace['notes']}}
    (ROOT / 'notes-data.js').write_text('// Generated; edit notes.json.\nwindow.CRUCIBLE_NOTES = ' + json.dumps(note_payload, ensure_ascii=True, separators=(',', ':')) + ';\n')
    print(f'Validated {len(workspace["notes"])} notes, {len(data["schemes"])} map bindings and {len(data["highlights"])} draft highlights.')
