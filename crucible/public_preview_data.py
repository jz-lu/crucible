"""Bounded, anonymous listing metadata for the public site preview.

This is an explicit projection, not an anonymous member session. It never loads
note bodies, drafts, submission packets, reviewer feedback or account contact
details. Publication/moderation predicates remain the notebook's own predicates.
"""
from typing import Literal

from fastapi import Query, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import and_, func, select

from .account_identity import display_handle
from .bounty_models import BountyTask
from .db import User
from . import beta_access, notebook, notebook_author_withdrawal, notebook_trash, note_ratings, people
from .publication_screening import approved_clause
from .public_json import catalogue_response


def _schemes(catalogue):
    result = []
    scoring = catalogue['recovery_scoring']
    for scheme in catalogue['schemes']:
        profiles = scheme['profiles']
        largest = next((p for p in profiles if p['id'] == scheme['largest_recovered_profile_id']), None)
        label = lambda p: (p.get('stage_label') or p.get('profile_label') or
                           'Level ' + str(p.get('instance_size', ''))).replace('Stage ', 'Level ', 1)
        locked = scheme['generation_admission'].get('reason') == 'deployed_scheme'
        show_history = not locked or scheme['generation_admission'].get('history_retained')
        result.append({'id': scheme['id'], 'name': scheme['name'],
            'group': scheme.get('display_group') or ('number-theory' if scheme['id'] in
                ('teaching-dh-kem', 'rsa-kem', 'dhkem-x25519') else None), 'locked': locked,
            'participants': scheme.get('participant_count'),
            'proposed_by': (scheme.get('proposed_by') or {}).get('handle'),
            'largest_recovery': label(largest) if largest and show_history else None,
            'recovered_by': (scheme.get('first_recovery') or {}).get('handle') if largest and show_history else None})
    weekly = next((s for featured in ('mr39', 'frodokem') for s in catalogue['schemes']
                   if s['id'] == featured and s['profiles'] and s['generation_admission'].get('admitted')), None)
    if weekly:
        profiles = weekly['profiles']
        frontier = next((i for i, p in enumerate(profiles) if p['id'] == weekly['largest_recovered_profile_id']), -1)
        enrolled = any(s['id'] == weekly['id'] and s['version'] == str(weekly['version'])
                       for s in scoring['enrolled_releases'])
        weekly = {'name': weekly['name'], 'levels': len(profiles), 'frontier': frontier,
                  'record': label(profiles[frontier]) if frontier >= 0 else None,
                  'points': scoring['record_advance_points'] if enrolled and frontier < len(profiles) - 1 else None}
    return result, weekly


def _page(rows, limit, offset):
    more = len(rows) > limit
    return {'items': rows[:limit], 'has_more': more,
            'pagination': {'limit': limit, 'offset': offset, 'has_more': more}}


def _notes(session, settings, limit=50, offset=0):
    Note, Revision, Publication = notebook.NotebookNote, notebook.NotebookRevision, notebook.NotebookPublication
    latest = (select(Revision.note_id, func.max(Revision.revision).label('revision'),
                     func.min(Publication.reviewed_at).label('published_at'))
        .join(Publication, Publication.revision_id == Revision.id)
        .where(approved_clause(allow_development=not settings.production and settings.allow_self_review))
        .group_by(Revision.note_id).subquery())
    curated = () if settings.local_note_corpus_only else notebook.curated_collection(include_archived=False)
    # All curated rows fit in the fixed release corpus. Skip only database rows
    # that must precede this merged page, then read a bounded overlap. This
    # keeps ordering correct even when curated and account notes interleave,
    # without loading every preceding account note for later pages.
    database_offset = max(0, offset - len(curated))
    query = (select(Note.id, User.handle, latest.c.published_at,
                    Revision.content['title'].as_string().label('title'), Revision.content['tags'].label('tags'))
        .join(latest, latest.c.note_id == Note.id)
        .join(Revision, and_(Revision.note_id == Note.id, Revision.revision == latest.c.revision))
        .join(User, User.id == Note.author_id)
        .where(Note.latest_revision > 0, Note.id.not_in(notebook_trash.deleted_ids()),
               Note.id.not_in(notebook_author_withdrawal.ids()), notebook.featured_revision_clause())
        .order_by(latest.c.published_at.desc(), Note.id)
        .offset(database_offset).limit(limit + len(curated) + 1))
    rows = [{'id': r.id, 'title': r.title, 'tags': r.tags, 'author': display_handle(r.handle),
             'published_at': r.published_at} for r in session.execute(query)]
    for note in curated:
        revision = note['revisions'][-1]
        rows.append({'id': note['id'], 'title': revision['content']['title'],
                     'tags': revision['content'].get('tags', []), 'author': None,
                     'published_at': note['created_at']})
    rows.sort(key=lambda r: (-(r['published_at'] or 0), r['id']))
    start = offset - database_offset
    page = _page(rows[start:start + limit + 1], limit, offset)
    displayed = page['items']
    account_ids = [r['id'] for r in displayed if not r['id'].startswith('curated:')]
    totals = note_ratings.notebook_metadata(session, account_ids) if account_ids else {}
    curated_totals = note_ratings.curated_scores(session, [n for n in curated if any(r['id'] == n['id'] for r in displayed)])
    for row in displayed:
        row['upvotes'] = totals.get(row['id'], {}).get('rating', curated_totals.get(row['id'], {})).get('score', 0)
        row.pop('id')  # The preview cannot navigate to individual note records.
    return page


def _bounties(session, status='active', limit=6, offset=0):
    fields = (BountyTask.title, BountyTask.summary, BountyTask.background_tags,
              BountyTask.reward_points, BountyTask.status)
    states = ('completed', 'closed', 'cancelled') if status == 'past' else ('open', 'frozen')
    query = (select(*fields).where(BountyTask.status.in_(states))
             .order_by(BountyTask.scope.desc(), BountyTask.created_at, BountyTask.id)
             .offset(offset).limit(limit + 1))
    return _page([dict(row) for row in session.execute(query).mappings()], limit, offset)


def _people(session, settings, limit=50, offset=0):
    participants = people._participants(session, beta_access.reviewer_ids(settings), settings=settings)
    query = (select(participants.c.handle, participants.c.rank, participants.c.points,
                    participants.c.accepted_proposal_count)
             .where(participants.c.rank.is_not(None))
             .order_by(participants.c.points.desc(), participants.c.handle, participants.c.id)
             .offset(offset).limit(limit + 1))
    rows = [{**dict(row), 'handle': display_handle(row.handle)}
            for row in session.execute(query).mappings()]
    # PostgreSQL's exact score aggregates can be Decimal. Match the member
    # endpoint's JSON conversion on only these explicitly selected fields.
    return _page(jsonable_encoder(rows), limit, offset)


def register_routes(app, db, settings, throttle):
    def respond(request, read):
        throttle(request, 'public-preview', 60, 60)
        with db.transaction() as session:
            result = read(session)
        return catalogue_response(result, request.headers.get('accept-encoding'))

    @app.get('/api/preview/notes')
    def preview_notes(request: Request, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)):
        return respond(request, lambda session: _notes(session, settings, limit, offset))

    @app.get('/api/preview/bounties')
    def preview_bounties(request: Request, status: Literal['active', 'past'] = 'active',
                         limit: int = Query(6, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)):
        return respond(request, lambda session: _bounties(session, status, limit, offset))

    @app.get('/api/preview/people')
    def preview_people(request: Request, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)):
        return respond(request, lambda session: _people(session, settings, limit, offset))


def snapshot(db, settings, catalogue):
    schemes, weekly = _schemes(catalogue)
    with db.transaction() as session:
        # Select only public board fields, never the task/terms ORM objects or
        # their relationships (which include private submissions and decisions).
        fields = (BountyTask.id, BountyTask.title, BountyTask.summary, BountyTask.background_tags,
                  BountyTask.reward_points, BountyTask.status)
        query = select(*fields).where(BountyTask.status.in_(('open', 'frozen')))
        top = [dict(row) for row in session.execute(query.order_by(
            BountyTask.reward_points.desc(), BountyTask.created_at, BountyTask.id).limit(3)).mappings()]
        top.sort(key=lambda item: (-item['reward_points'], item['id']))
        board = _bounties(session)
        for item in top:
            item.pop('id')
        notes = _notes(session, settings)
    return {'schemes': schemes, 'weekly': weekly, 'top_bounties': top,
            'bounties': board, 'notes': notes}
