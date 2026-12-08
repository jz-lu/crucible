"""Only public exact versions can be formal targets, including private sources."""
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from crucible import notebook, notebook_link_policy as policy
from test_registration_flow import signup_app
from test_account_deletion import joined, admin
from test_notebook import content, create, revise, request_publication, approve, publication_body, revision_body, workspace
from test_notebook_graph import reference


@pytest.mark.parametrize('form', ['reference', 'markdown', 'beside_code', 'beside_comment', 'conditions',
                                 'absolute', 'scheme_relative', 'default_port', 'dot_path', 'encoded_dot',
                                 'query', 'unpinned'])
def test_private_and_unknown_targets_have_identical_refusal(signup_app, form):
    app, author = signup_app, joined(signup_app)
    private = create(author, content(title='A private draft'))
    def value(note):
        link = reference(note)['url']
        if form == 'absolute': link = 'http://testserver' + link
        if form == 'scheme_relative': link = '//testserver' + link
        if form == 'default_port': link = 'http://testserver:80' + link
        if form == 'dot_path': link = '/./' + link[1:]
        if form == 'encoded_dot': link = '/%2e/' + link[1:]
        if form == 'query': link = '/?from=elsewhere' + link[1:]
        if form == 'unpinned': link = '/#notebook?note=' + note['id']
        prose='See [the source]('+link+').'
        if form == 'markdown': return content(body=prose)
        if form == 'beside_code': return content(body='Use `x` and '+prose)
        if form == 'beside_comment': return content(body='<!-- context --> '+prose)
        if form == 'conditions': return content(conditions=prose)
        return content(references=[{'url':link}])
    responses = [author.post('/api/notebook/notes', {'content':value(note),'idempotency_key':str(uuid4())})
                 for note in (private, {**private,'id':str(uuid4())})]
    assert [r.status_code for r in responses] == [422,422]
    assert responses[0].json() == responses[1].json() == {'detail':policy.NOTICE}
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(notebook.NotebookNote)) == 1


def test_published_exact_version_allowed_private_later_version_rejected(signup_app):
    author, reviewer = joined(signup_app), admin(signup_app)
    public = create(author)
    request_publication(author, public);approve(reviewer, public)
    draft = revise(author, public, content(title='Private revision two'))
    dependent = create(author, content(references=[reference(public)]))
    bad = author.post('/api/notebook/notes/'+dependent['id']+'/revisions', revision_body(dependent, content(references=[reference(draft)])))
    assert bad.status_code == 422 and bad.json() == {'detail':policy.NOTICE}
    request_publication(author, dependent);approve(reviewer, dependent)


def test_plain_text_mentions_and_literal_examples_remain_private(signup_app):
    author = joined(signup_app)
    private = create(author)
    note = create(author, content(body='See my unpublished working note for the tentative idea.\n\n'
        '`[Inline example]('+reference(private)['url']+')`\n\n'
        '```text\n[Literal example]('+reference(private)['url']+')\n```'))
    assert note['revisions'][0]['content']['body'].startswith('See my unpublished')


def test_old_linked_draft_cannot_enter_publication_or_be_approved(signup_app, monkeypatch):
    author, reviewer = joined(signup_app), admin(signup_app)
    private = create(author)
    with monkeypatch.context() as legacy:
        legacy.setattr(policy, 'validate', lambda *a, **k:None)
        legacy.setattr(policy, 'require_published', lambda *a, **k:None)
        unsubmitted = create(author, content(references=[reference(private)]))
        pending = request_publication(author, create(author, content(references=[reference(private)])))
    request = author.post('/api/notebook/notes/'+unsubmitted['id']+'/publication-requests', publication_body(unsubmitted))
    decision = reviewer.post('/api/notebook/notes/'+pending['id']+'/publication-reviews', publication_body(pending,decision='approved',reason='Synthetic review'))
    assert request.status_code == decision.status_code == 422
    assert request.json() == decision.json() == {'detail':policy.NOTICE}


def test_import_rejects_explicit_private_target_without_saving_archive(signup_app):
    author = joined(signup_app)
    private = create(author)
    document = workspace()
    document['notes'][0]['revisions'][0]['references'] = [reference(private)]
    response = author.post('/api/notebook/import', {'workspace':document,'idempotency_key':str(uuid4())})
    assert response.status_code == 422 and response.json() == {'detail':policy.NOTICE}
    with signup_app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(notebook.NotebookImport)) == 0


def test_private_source_cannot_allocate_a_new_citation(signup_app):
    author, reviewer = joined(signup_app), admin(signup_app)
    note = create(author, content(body='## A premise\nSome text.'))
    target = {'note_id':note['id'],'revision':note['revision'],'content_sha256':note['content_sha256'],'passage':'p1-b-1-2'}
    denied = author.post('/api/notebook/locs',target)
    assert denied.status_code == 422 and denied.json() == {'detail':policy.NOTICE}
    request_publication(author,note);approve(reviewer,note)
    assert author.post('/api/notebook/locs',target).status_code == 200


def test_definition_pins_require_publication_but_local_statement_anchors_do_not(signup_app):
    from test_statement_workflow import block, pin, argument
    author, reviewer = joined(signup_app), admin(signup_app)
    definition = create(author)
    value = content(statements=[{**block(), 'definitions': [pin(definition)]}])
    denied = author.post('/api/notebook/notes', {'content': value, 'idempotency_key': str(uuid4())})
    assert denied.status_code == 422 and denied.json() == {'detail': policy.NOTICE}
    request_publication(author, definition); approve(reviewer, definition)
    note = create(author, value)
    request_publication(author, note); approve(reviewer, note)
    local = create(author, content(statements=[block()], arguments=[argument()]))
    request_publication(author, local); approve(reviewer, local)


def test_legacy_private_link_cannot_be_published_by_automatic_screening(signup_app):
    from types import SimpleNamespace
    from crucible import publication_screening_worker as worker
    from crucible.publication_screening_models import AutomaticPublication
    from published_note_fixtures import historical_private_links
    from test_publication_screening_integration import SyntheticProvider, request, configure
    app = signup_app
    author = joined(app)
    object.__setattr__(app.state.settings, 'publication_screening_mode', 'automatic')
    configure(SimpleNamespace(app=app, now=app.test_now))
    private = create(author)
    with historical_private_links():
        source = create(author, content(references=[reference(private)]))
        assert request(author, source).status_code == 200
    worker.run_once(app.state.db, app.state.settings, SyntheticProvider(), clock=app.state.clock)
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(AutomaticPublication)) == 0
        assert session.scalar(select(notebook.NotebookPublication)).decision != 'approved'
