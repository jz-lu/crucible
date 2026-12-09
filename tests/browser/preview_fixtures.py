"""Public listing pagination data, only for the disposable browser test app."""
from uuid import uuid4

from crucible import beta_access, notebook
from crucible.bounty_models import BountyTask
from crucible.db import User


def seed(session, owner_id, reviewer_id, now):
    for index in range(55):
        identifier = str(uuid4())
        session.add(User(id=identifier, handle=f'preview_reader_{index:02d}', created_at=now))
        session.flush()
        beta_access.set_membership(session, identifier, 'active', now)
        note_id, revision_id = str(uuid4()), str(uuid4())
        content = {'title': f'Public preview note {index:02d}', 'claim': 'Synthetic listing fixture.',
                   'conditions': 'Disposable browser database only.', 'body': 'BODY_NOT_IN_PREVIEW', 'tags': ['fixture']}
        session.add(notebook.NotebookNote(id=note_id, author_id=owner_id, created_at=now+index,
            latest_revision=1, idempotency_key=str(uuid4()), request_sha256='0'*64))
        session.flush()
        session.add(notebook.NotebookRevision(id=revision_id, note_id=note_id, revision=1,
            created_at=now+index, content=content, content_sha256=notebook._hash(content),
            idempotency_key=str(uuid4()), request_sha256='1'*64))
        session.flush()
        session.add(notebook.NotebookPublication(id=str(uuid4()), revision_id=revision_id, author_id=owner_id,
            requested_at=now+index, decision='approved', decision_source='human', reviewer_id=reviewer_id,
            reviewed_at=now+index, reason='Synthetic publication receipt.', review_key=str(uuid4()),
            review_sha256='2'*64, idempotency_key=str(uuid4()), request_sha256='3'*64))
    for collection, states in [('Active', ('open', 'frozen')), ('Past', ('completed', 'closed', 'cancelled'))]:
        for index in range(7):
            session.add(BountyTask(id=str(uuid4()), owner_id=owner_id, status=states[index % len(states)],
                version=1, revision=1, terms_sha256='4'*64, title=f'{collection} preview bounty {index:02d}',
                summary='Synthetic public listing metadata.', background_tags=['theory'], scope=4,
                reward_points=100, created_at=now+index, updated_at=now+index))
