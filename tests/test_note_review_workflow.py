from uuid import uuid4

from sqlalchemy import select
from crucible import notebook

from test_notebook import content, create, publication_body, revise
from test_publication_screening_integration import screened, configure, request, run, SafetyProvider, SyntheticProvider


def manual(system, title='Review workflow', **values):
    system.now[0] += 1
    saved=create(system.owner,content(title=title,**values))
    assert request(system.owner,saved).status_code==200
    assert run(system,SafetyProvider())['status']=='human_review'
    return saved


def review(system,saved,**values):
    return system.reviewer.post(f'/api/notebook/notes/{saved["id"]}/publication-reviews',publication_body(saved,reason='Reviewer feedback.',**values))


def test_decline_is_terminal_private_and_a_new_revision_can_be_submitted(screened):
    configure(screened);saved=manual(screened)
    assert review(screened,saved,decision='declined').status_code==200
    owned=screened.owner.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']
    assert owned['publication_status']=='declined'
    assert screened.reader.client.get(f'/api/notebook/notes/{saved["id"]}').status_code==404
    assert request(screened.owner,saved).status_code==409
    assert request(screened.owner,revise(screened.owner,saved,content(body='A revised, bounded research note.'))).status_code==200
    rows=screened.reviewer.client.get('/api/notebook/review-queue?summary=true&screening=published&tag=status:declined').json()['notes']
    assert len(rows)==1 and rows[0]['publication_status']=='declined'


def test_author_flag_reason_is_internal_and_is_bound_to_the_decision(screened):
    configure(screened);saved=manual(screened)
    private='INTERNAL_AUTHOR_FLAG_REASON'
    response=review(screened,saved,decision='declined',flag_author=True,flag_reason=private)
    assert response.status_code==200,response.text
    assert response.json()['note']['revisions'][0]['publication']['internal_author_flag']['reason']==private
    owner=screened.owner.client.get(f'/api/notebook/notes/{saved["id"]}')
    assert private not in owner.text and 'internal_author_flag' not in owner.text
    assert review(screened,manual(screened,title='Simple internal flag'),decision='declined',flag_author=True).status_code==200


def test_private_review_draft_roundtrip_is_retry_safe_and_uses_revision_and_version_guards(screened):
    configure(screened);saved=manual(screened)
    note=screened.reviewer.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']
    pub=note['revisions'][0]['publication']
    payload={'revision':saved['revision'],'content_sha256':saved['content_sha256'],'requested_at':pub['requested_at'],
        'expected_version':0,'idempotency_key':str(uuid4()),'decision':None,'reason':'Private draft feedback.',
        'flag_author':False,'flag_reason':'Private draft flag analysis.'}
    path=f'/api/notebook/notes/{saved["id"]}/publication-review-draft'
    assert screened.owner.client.put(path,json=payload,headers={"Origin":"http://testserver","X-CSRF-Token":screened.owner.csrf}).status_code==403
    response=screened.reviewer.client.put(path,json=payload,headers={"Origin":"http://testserver","X-CSRF-Token":screened.reviewer.csrf})
    assert response.status_code==200,response.text
    assert response.json()['review_draft_version']==1
    for changes in ({'requested_at':pub['requested_at']+1},{'content_sha256':'0'*64}):
        stale={**payload,**changes,'expected_version':1,'idempotency_key':str(uuid4())}
        assert screened.reviewer.client.put(path,json=stale,headers={'Origin':'http://testserver','X-CSRF-Token':screened.reviewer.csrf}).status_code==409
    assert screened.reviewer.client.put(path,json=payload,headers={"Origin":"http://testserver","X-CSRF-Token":screened.reviewer.csrf}).json()['review_draft_version']==1
    restored=screened.reviewer.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']
    assert restored['review_draft']['reason']==payload['reason']
    assert screened.reviewer2.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']['review_draft'] is None
    assert 'review_draft' not in screened.owner.client.get(f'/api/notebook/notes/{saved["id"]}').text
    assert screened.reviewer.client.put(path,json={**payload,'idempotency_key':str(uuid4())},headers={"Origin":"http://testserver","X-CSRF-Token":screened.reviewer.csrf}).status_code==409
    assert review(screened,saved,decision='approved',expected_draft_version=0).status_code==409
    assert review(screened,saved,decision='approved',expected_draft_version=1).status_code==200
    assert screened.reviewer.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']['review_draft'] is None
    assert screened.reviewer.client.put(path,json=payload,headers={"Origin":"http://testserver","X-CSRF-Token":screened.reviewer.csrf}).status_code==409


def test_search_and_tag_filters_apply_before_pagination(screened):
    configure(screened)
    manual(screened,title='First request')
    wanted=manual(screened,title='Find this needle',tags=['ai-written','local-demo'])
    base='/api/notebook/review-queue?summary=true&screening=attention&limit=1'
    rows=screened.reviewer.client.get(base+'&q=needle&tag=content:local-demo').json()['notes']
    assert [n['id'] for n in rows]==[wanted['id']]
    rows=screened.reviewer.client.get(base+'&tag=concern:deceptive_content').json()['notes']
    assert len(rows)==1
    number=screened.owner.client.get(f'/api/notebook/notes/{wanted["id"]}').json()['note']['number']
    assert screened.reviewer.client.get(base+'&q=%23'+str(number)).json()['notes'][0]['id']==wanted['id']
    assert screened.reviewer.client.get(base+'&q=does-not-exist').json()['notes']==[]


def test_old_flag_receipt_can_replay_without_duplicate_decisions(screened):
    configure(screened);saved=manual(screened)
    body=publication_body(saved,decision='changes_requested',reason='Historical feedback.',flag_author=True)
    path=f'/api/notebook/notes/{saved["id"]}/publication-reviews'
    assert screened.reviewer.post(path,{**body,'flag_reason':'Internal explanation.'}).status_code==200
    with screened.app.state.db.transaction(write=True) as session:
        row=session.scalar(select(notebook.NotebookPublication).where(notebook.NotebookPublication.review_key==body['idempotency_key']))
        row.review_sha256=notebook._hash({'note_id':saved['id'],**{key:value for key,value in body.items() if key!='idempotency_key'}})
    assert screened.reviewer.post(path,body).status_code==200
    assert screened.reviewer.post(path,{**body,'idempotency_key':str(uuid4())}).status_code==409


def test_returned_queue_tracks_unresolved_submission_not_every_old_decision(screened):
    configure(screened)
    saved = manual(screened)
    assert review(screened, saved, decision='changes_requested').status_code == 200
    queue = '/api/notebook/review-queue?summary=true&screening=returned&limit=1'
    assert [n['id'] for n in screened.reviewer.client.get(queue).json()['notes']] == [saved['id']]
    # An author's private edit is not a resubmission and resolves nothing.
    edited = revise(screened.owner, saved, content(body='A corrected research explanation.'))
    assert screened.reviewer.client.get(queue).json()['notes'][0]['revision'] == 1
    assert request(screened.owner, edited).status_code == 200
    assert screened.reviewer.client.get(queue).json()['notes'] == []
    assert run(screened, SafetyProvider())['status'] == 'human_review'
    assert review(screened, edited, decision='changes_requested').status_code == 200
    rows = screened.reviewer.client.get(queue).json()['notes']
    assert len(rows) == 1 and rows[0]['revision'] == 2
    assert screened.reviewer.client.get(queue).json()['next_after'] is None
    latest = revise(screened.owner, edited, content(body='The final corrected research explanation.'))
    assert request(screened.owner, latest).status_code == 200
    assert run(screened, SyntheticProvider())['status'] == 'published'
    assert screened.reviewer.client.get(queue).json()['notes'] == []
    # The old exact decision is still available to its author and reviewers.
    historical = screened.reviewer.client.get(f'/api/notebook/notes/{saved["id"]}?revision=1').json()['note']
    assert historical['latest_publication_revision'] == 3
    revision = next(r for r in historical['revisions'] if r['revision'] == 1)
    assert revision['publication']['reason'] == 'Reviewer feedback.'
    assert screened.reader.client.get(f'/api/notebook/notes/{saved["id"]}?revision=1').status_code == 404
    assert 'latest_publication_revision' not in screened.reader.client.get(f'/api/notebook/notes/{saved["id"]}').json()['note']
