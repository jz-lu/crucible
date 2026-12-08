"""Explicit note links name published revisions; informal prose stays prose."""
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from fastapi import HTTPException
from sqlalchemy import select, tuple_

from .notebook_limits import REVISION_MAX

NOTICE = ('Crucible links must point to a published note version. Publish the linked '
          'version first, or use a plain-text mention without a link.')


def _refused():
    # Missing, private and malformed targets have the same response. A save
    # must not let another account discover whether a private target exists.
    raise HTTPException(422, NOTICE)


def _pin(session, value, origins):
    from . import notebook_locs

    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme == 'loc':
            pin = notebook_locs.lookup(session, parsed.path)
            if pin is None or parsed.netloc or parsed.query or parsed.fragment:
                _refused()
            return pin['note_id'], pin['revision'], pin['content_sha256']
        # Match the browser's same-origin URL normalization, including default
        # ports and dot-segment paths. Those spellings must not bypass policy.
        if parsed.scheme in ('', 'http', 'https'):
            parsed = urlsplit(value.strip().replace('\\', '/'))
        if parsed.scheme or parsed.netloc:
            if not any(parsed.hostname == host and parsed.scheme in ('', scheme)
                       and (parsed.port or {'http': 80, 'https': 443}.get(scheme)) == port
                       for scheme, host, port in origins):
                return None
        path = re.sub('%2e', '.', parsed.path, flags=re.I)
        path = urlsplit(urljoin('https://local.invalid/', path)).path
        if path != '/' or not parsed.fragment.startswith('notebook?'):
            return None
        if parsed.query:
            _refused()
        fields = parse_qs(parsed.fragment[9:], strict_parsing=True, keep_blank_values=True, max_num_fields=12)
        if not ({'note', 'loc'} & fields.keys()):
            return None  # A link to the notebook browse page is not a note citation.
        if 'loc' in fields:
            fields = notebook_locs.checked_link(fields, session)
            if fields is None:
                _refused()
        if (not {'note', 'revision', 'sha256'} <= fields.keys()
                or fields.keys() - {'note', 'revision', 'sha256', 'location', 'note_section',
                                   'statement', 'passage', 'argument'}
                or any(len(items) != 1 for items in fields.values())):
            _refused()
        identifier, number, digest = (fields[key][0] for key in ('note', 'revision', 'sha256'))
        if (not 1 <= len(identifier) <= 108 or not re.fullmatch(r'[1-9][0-9]{0,9}', number)
                or int(number) > REVISION_MAX or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            _refused()
        return identifier, int(number), digest
    except (ValueError, KeyError, TypeError):
        _refused()


def require_published(session, settings, pins, *, author_id=None):
    from . import notebook, notebook_trash, publication_screening

    pins = set(pins)
    if not pins:
        return
    # Legacy imports may name an author's installation-local source identity.
    # Match the graph's mapping without exposing another author's private IDs.
    if author_id is not None:
        aliases = dict(session.execute(select(notebook.NotebookNote.source_id, notebook.NotebookNote.id)
            .where(notebook.NotebookNote.author_id == author_id,
                   notebook.NotebookNote.source_id.in_({pin[0] for pin in pins}))).all())
        pins = {(aliases.get(identifier, identifier), number, digest) for identifier, number, digest in pins}
    curated = {pin for pin in pins if pin[0].startswith('curated:')}
    if curated:
        if settings.local_note_corpus_only:
            _refused()
        available = {(note['id'], rev['revision'], rev['content_sha256'])
            for note in notebook.curated_collection(session) for rev in note['revisions']}
        if not curated <= available:
            _refused()
    account_pins = list(pins - curated)
    revision, note, publication = notebook.NotebookRevision, notebook.NotebookNote, notebook.NotebookPublication
    for start in range(0, len(account_pins), 200):
        batch = account_pins[start:start + 200]
        available = set(session.execute(select(revision.note_id, revision.revision, revision.content_sha256)
            .join(note, note.id == revision.note_id)
            .join(publication, publication.revision_id == revision.id)
            .where(tuple_(revision.note_id, revision.revision, revision.content_sha256).in_(batch),
                   note.latest_revision > 0, note.id.not_in(notebook_trash.deleted_ids()),
                   publication_screening.approved_clause(
                       allow_development=not settings.production and settings.allow_self_review))).all())
        if set(batch) != available:
            _refused()


def prose_urls(content):
    """Inspect rendered prose, including links beside inline code/comments.

    The graph index deliberately recognizes a conservative subset. Its omissions
    must not become a way to save a working link to a private target.
    """
    texts = [content.get(key, '') for key in ('body', 'claim', 'conditions')]
    texts += [part.get('body', '') for part in content.get('sections', [])]
    texts += [part.get('definition', '') for part in content.get('statements', [])]
    for argument in content.get('arguments', []):
        texts += [argument.get(key, '') for key in ('conclusion', 'scope')]
        texts += [use.get(key, '') for use in argument.get('dependencies', [])
                  for key in ('use', 'required', 'mapping', 'justification')]
    for text in texts:
        fence = None
        for line in text.splitlines():
            marker = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
            if fence:
                if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                    fence = None
                continue
            if marker:
                fence = marker[1]
                continue
            if line.startswith(('    ', '\t')):
                continue
            # Match backtick runs by length in one pass. Remove paired spans;
            # an unmatched run is ordinary prose in the browser renderer.
            runs = list(re.finditer(r'`+', line))
            next_run, matches = {}, {}
            for run in reversed(runs):
                length = len(run[0])
                matches[run.start()] = next_run.get(length)
                next_run[length] = run
            chunks, start = [], 0
            for run in runs:
                if run.start() < start:
                    continue
                close = matches[run.start()]
                if close is not None:
                    chunks.append(line[start:run.start()]); start = close.end()
            chunks.append(line[start:])
            for chunk in chunks:
                yield from re.findall(r'\]\(<?([^\s()<>]+)>?(?=\s*(?:["\'][^\n]*["\']\s*)?\))', chunk)


def validate(session, settings, content, *, author_id=None):
    from .notebook_section_refs import source_references

    origins = {(parsed.scheme, parsed.hostname, parsed.port or {'http': 80, 'https': 443}.get(parsed.scheme))
               for parsed in map(urlsplit, settings.origins)}
    pins = set()
    # Includes structured citations, active Markdown links, and cross-note
    # argument references. Local section anchors and plain prose are untouched.
    references = [*source_references(content), *({'url': url} for url in prose_urls(content))]
    for reference in references:
        url = reference.get('url') if isinstance(reference, dict) else None
        if isinstance(url, str):
            pin = _pin(session, url, origins)
            if pin is not None:
                pins.add(pin)
    for statement in content.get('statements', []):
        for definition in statement.get('definitions', []):
            pins.add((definition['note_id'], definition['revision'], definition['content_sha256']))
    require_published(session, settings, pins, author_id=author_id)
