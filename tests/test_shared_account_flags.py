"""One flag state across note review and admin controls, with separate privacy."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from crucible import account_moderation as moderation
from crucible.beta_access import AccessEvent
from test_note_review_workflow import manual,review
from test_publication_screening_integration import screened,configure

pytestmark=pytest.mark.parametrize('screened',[{'admin':True}],indirect=True)


def admin_actor(system):
    assert system.reviewer2.identifier in system.app.state.settings.access_admin_ids
    return system.reviewer2


def control(actor,author,action,note=''):
    return actor.post(f'/api/access/accounts/{author.identifier}/moderation',
        {'request_id':str(uuid4()),'action':action,'note':note})


def test_note_flag_is_shared_clearable_and_a_review_retry_cannot_restore_it(screened):
    configure(screened);admin=admin_actor(screened);saved=manual(screened)
    payload={'decision':'changes_requested','flag_author':True,'flag_reason':'Private note-review concern.',
        'idempotency_key':str(uuid4())}
    assert review(screened,saved,**payload).status_code==200
    path=f'/api/access/accounts/{screened.owner.identifier}'
    assert screened.reviewer.client.get(path).status_code==403
    detail=admin.client.get(path).json()
    assert detail['account']['flagged'] and not detail['account']['suspended']
    assert detail['account']['flag_note']==payload['flag_reason']
    assert [event['action'] for event in detail['history']]==['flag']
    assert control(screened.reviewer,screened.owner,'clear_flag').status_code==403
    assert control(admin,screened.owner,'clear_flag','Resolved by an admin.').status_code==200
    assert review(screened,saved,**payload).status_code==200
    note=screened.reviewer.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']
    assert note['author_flagged'] is False
    assert note['revisions'][0]['publication']['internal_author_flag']['reason']==payload['flag_reason']
    assert admin.client.get('/api/access/accounts?status=flagged').json()['accounts']==[]
    assert [event['action'] for event in admin.client.get(path).json()['history']]==['clear_flag','flag']
    with screened.app.state.db.transaction() as session:
        assert len(session.scalars(select(AccessEvent).where(AccessEvent.action=='publication_author_flagged')).all())==1
        assert len(session.scalars(select(moderation.AccountModerationEvent)).all())==2


def test_admin_flag_is_visible_in_notes_without_exposing_admin_note_or_private_drafts(screened):
    configure(screened);admin=admin_actor(screened);saved=manual(screened)
    private='ADMIN_ONLY_FLAG_EXPLANATION'
    assert control(admin,screened.owner,'flag',private).status_code==200
    path=f'/api/notebook/notes/{saved["id"]}'
    note=screened.reviewer.client.get(path)
    assert note.json()['note']['author_flagged'] is True
    assert private not in note.text
    queue=screened.reviewer.client.get('/api/notebook/review-queue?summary=true&screening=attention&tag=author:flagged')
    assert len(queue.json()['notes'])==1 and private not in queue.text
    owned=screened.owner.client.get(path)
    assert 'author_flagged' not in owned.json()['note'] and private not in owned.text
    assert control(admin,screened.owner,'clear_flag').status_code==200
    assert screened.reviewer.client.get('/api/notebook/review-queue?summary=true&screening=attention&tag=author:flagged').json()['notes']==[]
    # A later review flag still takes effect when the host clock repeats/moves back.
    screened.now[0]-=1
    assert review(screened,saved,decision='declined',flag_author=True,flag_reason='New publication concern.').status_code==200
    assert admin.client.get('/api/access/accounts?status=flagged').json()['accounts'][0]['flag_note']=='New publication concern.'
    assert screened.reviewer.client.get(path).json()['note']['author_flagged'] is True
