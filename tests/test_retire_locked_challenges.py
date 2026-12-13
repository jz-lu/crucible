"""Rehearse the bounded reset with real foreign keys and unrelated data."""
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import challenge_safety, notebook, registry, research
from crucible.db import Challenge, Method, Submission
from crucible.method_sources import MethodSource, SourceArtifact
from crucible.research import Contribution, ContributionRevision
from crucible.resource_state import ResourceActivation, ResourceEvent
from crucible.resource_publications import ResourcePublication
from scripts.retire_locked_challenges import retire
from test_challenge_safety import safety_app, historical_attempt, selection


def test_cleanup_preserves_open_work_notes_and_resource_history(safety_app, monkeypatch):
    app, actor, _, now = safety_app
    source_bundle = {'format': 'crucible-source-v1', 'files': [{'path': 'attack/solve.py', 'content': '# Synthetic retained source\n'}]}
    old, answer, receipt = historical_attempt(actor, monkeypatch, record=True, source=source_bundle)
    old_submission = receipt.json()['submission']['id']
    # A pre-pause Frodo record must survive the older five-family cleanup.
    from crucible import challenge_safety
    with monkeypatch.context() as previous:
        previous.setattr(challenge_safety, 'LOCKED_SCHEMES', challenge_safety.RETIRED_SCHEMES)
        opened = actor.post('/api/challenges', selection('frodokem')).json()['challenge']
        open_answer = {**answer, 'candidate': '00'*16, 'idempotency_key': str(uuid4())}
        result = actor.post('/api/challenges/'+opened['id']+'/submit', open_answer)
    assert result.status_code == 200, result.text
    # A second retired attempt has an exclusively used method/source.
    now[0] += 3600
    from test_note_presentations import Actor
    actor = Actor(app, actor.identifier)
    exclusive_source = {**source_bundle, 'files': [{'path': 'attack/solve.py', 'content': '# Exclusive retired source\n'}]}
    old2, answer2, receipt2 = historical_attempt(actor, monkeypatch, record=True, source=exclusive_source)
    note_id, revision_id, contribution_id, contribution_revision = (str(uuid4()) for _ in range(4))
    content = {'title': 'Retained ordinary note', 'claim': 'Unrelated scientific content', 'conditions': '', 'body': 'Preserve exactly.', 'tags': []}
    with app.state.db.transaction(write=True) as session:
        session.add(notebook.NotebookNote(id=note_id, author_id=actor.identifier, created_at=now[0],
            latest_revision=1, idempotency_key=str(uuid4()), request_sha256='a'*64))
        session.add(Contribution(id=contribution_id, author_id=actor.identifier, created_at=now[0]))
        session.flush()
        session.add(notebook.NotebookRevision(id=revision_id, note_id=note_id, revision=1, created_at=now[0],
            content=content, content_sha256=notebook._hash(content), idempotency_key=str(uuid4()), request_sha256='b'*64))
        session.add(ContributionRevision(id=contribution_revision, contribution_id=contribution_id, revision=1,
            created_at=now[0], target_id='teaching-dh-kem', target_version='7', profile_ids=[], title='Keep authored research',
            claim='Synthetic claim', conditions='Fixture', body='Do not rewrite.', model='classical', evidence_kind='experiment',
            verified_submission_id=old_submission))
        session.add(ResourceActivation(id='a'*64, scheme_id='rsa-kem', version='5', fingerprint='b'*64,
            producer_sha256='c'*64, binding={'fixture': True}, source={'run_id': 1}, created_at=now[0]))
        session.add(ResourceEvent(id='d'*64, repository_id='fixture', run_id=1, run_attempt=1, kind='queued',
            scheme_id='rsa-kem', version='5', activation_id='a'*64, received_at=now[0], payload={'fixture': True}))
        session.add(ResourcePublication(id='e'*64, scheme_id='rsa-kem', version='5', repository_id='fixture',
            run_id=1, run_attempt=1, created_at=now[0], publication={'fixture': True}, resources={'exact': 'retained'}, bundle=b'fixture archive'))
    preview = retire(app.state.db)
    assert preview['counts'] == {'challenges': 2, 'submissions': 2, 'receipt_links': 1, 'orphan_methods': 1, 'orphan_sources': 1, 'orphan_artifacts': 1}
    with app.state.db.transaction() as session:
        assert session.get(Challenge, old['id']) is not None  # dry-run did not write
        view = research._revision_data(session, session.get(ContributionRevision, contribution_revision))
        assert view['submission_id'] is None and view['verification'] is None
        assert view['body'] == 'Do not rewrite.'
    report = retire(app.state.db, preview)
    assert report['status'] == 'retired'
    assert retire(app.state.db, preview)['status'] == 'already_empty'
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Challenge)) == 1
        assert session.get(Challenge, opened['id']) is not None
        assert session.get(Submission, result.json()['submission']['id']) is not None
        assert session.get(Method, answer['method_id']) is not None
        source = session.get(SourceArtifact, session.get(MethodSource, answer['method_id']).sha256)
        assert source.bundle == source_bundle
        assert session.scalar(select(func.count()).select_from(SourceArtifact)) == 1
        assert session.get(Method, answer2['method_id']) is None
        assert session.get(MethodSource, answer2['method_id']) is None
        assert session.get(notebook.NotebookRevision, revision_id).content == content
        authored = session.get(ContributionRevision, contribution_revision)
        assert authored.verified_submission_id is None and authored.body == 'Do not rewrite.'
        assert session.get(ResourceActivation, 'a'*64).binding == {'fixture': True}
        assert session.get(ResourceEvent, 'd'*64).payload == {'fixture': True}
        publication = session.get(ResourcePublication, 'e'*64)
        assert publication.resources == {'exact': 'retained'} and publication.bundle == b'fixture archive'
    actor.client.close()


def test_changed_plan_fails_without_deleting_any_records(safety_app, monkeypatch):
    app, actor, _, _ = safety_app
    preview = retire(app.state.db)
    old, _, _ = historical_attempt(actor, monkeypatch)
    with pytest.raises(ValueError, match='records changed'):
        retire(app.state.db, preview)
    with app.state.db.transaction() as session:
        assert session.get(Challenge, old['id']) is not None
    with pytest.raises(ValueError, match='approved five-family'):
        retire(app.state.db, {**preview, 'families': ['frodokem']})
