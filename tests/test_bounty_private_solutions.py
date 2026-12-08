"""Private solution review, atomic publication/points and deletion erasure."""
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from crucible import beta_access, notebook, notebook_visibility
from crucible.bounty_models import BountyAward, BountyDecision, BountySubmission
from crucible.db import LoginSession
from test_bounties import system, body, opened, post, assess, published, submit, boost
from test_notebook import content, create, revise, publication_body, request_publication
from test_notebook_agents import agent
from test_notebook_publication_cancellation import cancel


def pin(note):
    return {'note_id':note['id'], 'revision':note['revision'], 'content_sha256':note['content_sha256']}


def note_path(note):
    return '/api/notebook/notes/' + note['id'] + '?revision=' + str(note['revision']) + '&sha256=' + note['content_sha256']


def private_submission(system, note, value=None, *, consent=True):
    value = value or opened(system)
    payload = body(value, terms_sha256=value['bounty']['terms_sha256'], contribution_note=pin(note),
                   claim='solution', explanation='PRIVATE_SOLUTION_EXPLANATION',
                   **({'publish_private_solution':True} if consent else {}))
    return payload, post(system[3], '/api/bounties/' + value['bounty']['id'] + '/submissions', payload,
                         200 if consent else 422)


def approval(value):
    path = '/api/bounties/' + value['bounty']['id'] + '/submissions/' + value['receipt']['submission_id'] + '/decisions'
    return path, body(value, kind='pipeline', decision='approved', reason='Reviewed the exact complete solution for acceptance and publication.',
                      publish_private_solution=True)


def test_private_solution_requires_author_consent(system):
    app, _, reviewer, solver, reader, *_ = system
    note = create(solver)
    private_submission(system, note, consent=False)
    assert reviewer.client.get(note_path(note)).status_code==404
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountySubmission))==0
        assert session.scalar(select(func.count()).select_from(notebook.NotebookPublication))==0


def test_acceptance_publishes_exact_private_solution_and_awards_once(system):
    app, poster, reviewer, solver, reader, *_ = system
    first = create(solver, content(title='Private solution', body='Only the submitted solution.'))
    request, value = private_submission(system, first)
    later = revise(solver, first, content(title='Unsubmitted revision', body='LATER_PRIVATE_SECRET'))
    assert post(solver, '/api/bounties/' + value['bounty']['id'] + '/submissions', request)['receipt']==value['receipt']
    for actor in (poster, reader):
        assert actor.client.get(note_path(first)).status_code==404
        detail=actor.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']
        assert detail['submissions']==[] and detail['pending_claim_count'] is None
        assert first['id'] not in str(detail)
    response=reviewer.client.get(note_path(first))
    assert response.status_code==200 and 'Only the submitted solution.' in response.text
    assert 'LATER_PRIVATE_SECRET' not in response.text
    assert reviewer.client.get(note_path(later)).status_code==404
    detail=reviewer.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']
    assert detail['submissions'][0]['will_publish_on_acceptance'] is True
    # A later boost changes the task version, not the solver's pinned consent.
    boosted=boost(reader,value)
    value={**boosted,'receipt':value['receipt']}
    assert reviewer.client.get(note_path(first)).status_code==200
    path,payload=approval(value)
    post(reviewer,path,{k:v for k,v in payload.items() if k!='publish_private_solution'},422)
    result=post(reviewer,path,payload)
    assert result['bounty']['status']=='completed' and result['bounty']['award']['points']==100
    assert result['receipt']['published_solution']==pin(first)
    assert post(reviewer,path,payload)['receipt']==result['receipt']
    assert reader.client.get(note_path(first)).status_code==200
    for actor in (reviewer,reader): assert actor.client.get(note_path(later)).status_code==404
    with app.state.db.transaction() as session:
        pub,=session.scalars(select(notebook.NotebookPublication)).all()
        assert (pub.author_id,pub.reviewer_id,pub.decision,pub.decision_source)==(solver.identifier,reviewer.identifier,'approved','human')
        assert session.scalar(select(func.count()).select_from(BountyAward))==1


def test_declined_solution_stays_private_and_reviewer_access_ends(system):
    app, _, reviewer, solver, reader, *_=system
    note=create(solver)
    _,value=private_submission(system,note)
    result=assess(reviewer,value,'pipeline','declined')
    assert result['bounty']['status']=='open'
    for actor in (reviewer,reader): assert actor.client.get(note_path(note)).status_code==404
    assert solver.client.get(note_path(note)).status_code==200
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(notebook.NotebookPublication))==0
        assert session.scalar(select(func.count()).select_from(BountyAward))==0


@pytest.mark.parametrize('change',['delete_note','delete_account','cancel_publication'])
def test_removed_private_solution_cannot_be_accepted_or_restored(system,change):
    app, _, reviewer, solver, reader, *_=system
    note=create(solver,content(body='PRIVATE_SOLUTION_BODY'))
    if change=='cancel_publication': request_publication(solver,note)
    request,value=private_submission(system,note)
    if change=='delete_note':
        post(solver,'/api/notebook/notes/'+note['id']+'/delete',publication_body(note,permanent=True))
    elif change=='delete_account':
        with app.state.db.transaction(write=True) as session:
            session.execute(update(LoginSession).where(LoginSession.user_id==solver.identifier).values(authenticated_at=app.state.clock()))
        post(solver,'/api/auth/account/delete',{'request_id':str(uuid4()),'expected_handle':'solver'})
    else:
        assert cancel(solver,note).status_code==200
    path,payload=approval(value)
    denied=reviewer.post(path,payload)
    assert denied.status_code in (404,409,410),denied.text
    assert reader.client.get(note_path(note)).status_code==404
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward))==0
        assert not session.scalar(select(notebook.NotebookPublication.id).where(notebook.publication_screening.published_history_clause()))
        record=session.get(BountySubmission,value['receipt']['submission_id'])
        if change!='cancel_publication':
            assert record.status=='withdrawn' and record.explanation==''
            revisions=session.scalars(select(notebook.NotebookRevision).where(notebook.NotebookRevision.note_id==note['id'])).all()
            assert all(not r.content for r in revisions)
    if change=='delete_note':
        assert post(solver,'/api/bounties/'+value['bounty']['id']+'/submissions',request)['receipt']==value['receipt']
        assert reviewer.client.get(note_path(note)).status_code==404
        replacement=create(solver)
        private_submission(system,replacement,value)


def test_deletion_redacts_declined_solution_feedback_and_keeps_later_claim_reviewable(system):
    app, _, reviewer, solver, reader, *_=system
    note=create(solver)
    _,value=private_submission(system,note)
    value=assess(reviewer,value,'pipeline','declined')
    post(solver,'/api/notebook/notes/'+note['id']+'/delete',publication_body(note,permanent=True))
    detail=reviewer.client.get('/api/bounties/'+value['bounty']['id']).json()['bounty']
    assert detail['submissions'][0]['status']=='withdrawn'
    assert 'PRIVATE_SOLUTION_EXPLANATION' not in str(detail)
    assert detail['submissions'][0]['pipeline_decision']['reason']==''
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward))==0


def test_deleted_private_solution_stays_in_withdrawn_filter_after_bounty_closure(system):
    _,_,reviewer,solver,*_=system
    note=create(solver)
    _,value=private_submission(system,note)
    post(solver,'/api/notebook/notes/'+note['id']+'/delete',publication_body(note,permanent=True))
    identifier=value['bounty']['id']
    endpoint='/api/bounties?status=mine&participation=solutions'
    for close in (False,True):
        if close:
            post(reviewer,'/api/bounties/'+identifier+'/closures',
                 body(value,reason='The task no longer needs a solution.'))
        for phase in ('all','withdrawn','closed'):
            rows=solver.client.get(endpoint+'&phase='+phase).json()['bounties']
            assert [row['id'] for row in rows]==[identifier]
            assert rows[0]['your_submission']['status']=='withdrawn'
        for phase in ('not_reviewed','pending','declined','awarded','approved_no_award'):
            assert solver.client.get(endpoint+'&phase='+phase).json()['bounties']==[]


def test_private_solution_needs_publication_scope_and_human_review(system):
    app, poster, reviewer, solver, reader, *_=system
    note=create(solver);value=opened(system)
    payload=body(value,terms_sha256=value['bounty']['terms_sha256'],contribution_note=pin(note),claim='solution',
                 explanation='Complete solution.',publish_private_solution=True)
    path='/api/bounties/'+value['bounty']['id']+'/submissions'
    assert agent(app,solver,['bounties:write']).post(path,json=payload).status_code==403
    accepted=agent(app,solver,['bounties:write','notebook:publish']).post(path,json=payload)
    assert accepted.status_code==200,accepted.text
    value=accepted.json();path,payload=approval(value)
    machine=agent(app,reviewer,['bounties:read','bounties:write','notebook:read','notebook:publish'])
    assert machine.get(note_path(note)).status_code==404
    assert machine.post(path,json=payload).status_code==403


def test_award_failure_rolls_back_private_solution_publication(system):
    app, poster, reviewer, solver, reader, *_=system
    note=create(solver);_,value=private_submission(system,note)
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session,poster.identifier,'revoked',app.state.clock())
    path,payload=approval(value)
    post(reviewer,path,payload,409)
    assert reader.client.get(note_path(note)).status_code==404
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(notebook.NotebookPublication))==0
        assert session.scalar(select(func.count()).select_from(BountyAward))==0
        assert session.get(BountySubmission,value['receipt']['submission_id']).status=='pending'


def test_account_deletion_after_acceptance_retains_public_solution_only(system):
    app, _, reviewer, solver, reader, *_=system
    note=create(solver);_,value=private_submission(system,note)
    later=revise(solver,note,content(body='UNSUBMITTED_PRIVATE_EDIT'))
    path,payload=approval(value);post(reviewer,path,payload)
    with app.state.db.transaction(write=True) as session:
        session.execute(update(LoginSession).where(LoginSession.user_id==solver.identifier).values(authenticated_at=app.state.clock()))
    post(solver,'/api/auth/account/delete',{'request_id':str(uuid4()),'expected_handle':'solver'})
    assert reader.client.get(note_path(note)).status_code==200
    assert reader.client.get(note_path(later)).status_code==404
    with app.state.db.transaction() as session:
        assert session.get(BountySubmission,value['receipt']['submission_id']).status=='awarded'
        assert session.scalar(select(func.count()).select_from(BountyAward))==1


def test_private_solution_cannot_publish_a_link_to_another_private_note(system,monkeypatch):
    from crucible import notebook_link_policy
    from test_notebook_graph import reference
    app,poster,reviewer,solver,reader,*_=system
    target=create(solver)
    # Historical drafts may predate the public-only citation rule. Bounty
    # acceptance must validate them again rather than publish their private link.
    with monkeypatch.context() as legacy:
        legacy.setattr(notebook_link_policy,'validate',lambda *a,**k:None)
        note=create(solver,content(references=[reference(target)]))
    _,value=private_submission(system,note)
    path,payload=approval(value)
    post(reviewer,path,payload,422)
    assert reader.client.get(note_path(note)).status_code==404
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(BountyAward))==0
        assert session.scalar(select(func.count()).select_from(notebook.NotebookPublication))==0


def test_acceptance_retry_never_republishes_a_later_hidden_solution(system):
    app,poster,reviewer,solver,reader,*_=system
    note=create(solver);_,value=private_submission(system,note)
    path,payload=approval(value);result=post(reviewer,path,payload)
    with app.state.db.transaction(write=True) as session:
        target=session.get(notebook.NotebookNote,note['id'])
        publication=session.scalar(select(notebook.NotebookPublication))
        notebook_visibility.record(session,target,[publication],private=True,key=uuid4(),commitment='f'*64,now=app.state.clock())
    assert reader.client.get(note_path(note)).status_code==404
    assert post(reviewer,path,payload)['receipt']==result['receipt']
    assert reader.client.get(note_path(note)).status_code==404
