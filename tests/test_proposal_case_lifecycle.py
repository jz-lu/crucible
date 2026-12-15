"""Mixed author/reviewer sequences; immutable citations and one active case."""
from uuid import uuid4

from test_notebook import system, create, revise, revision_body, publication_body, content, import_workspace
from test_publish_and_submit import combined, proposal_content
from test_research_reviews import decision, request_body


def publish(reviewer, note):
    result = reviewer.post('/api/notebook/notes/' + note['id'] + '/publication-reviews',
        {**publication_body(note), 'decision': 'approved', 'reason': 'Checked this exact synthetic revision.'})
    assert result.status_code == 200, result.text


def read_request(actor, identifier):
    result = actor.client.get('/api/notebook/research-requests/' + identifier)
    assert result.status_code == 200, result.text
    return result.json()['request']


def submit(owner, note):
    result = combined(owner, note)
    assert result.status_code == 200, result.text
    return result.json()['note']['revisions'][-1]['requests'][0]['id']


def queue(reviewer):
    return reviewer.client.get('/api/notebook/research-requests?review=true&limit=1').json()


def test_resubmission_replaces_only_active_case_and_preserves_exact_published_versions(system):
    _, owner, reviewer, reader, _ = system
    first = create(owner, proposal_content('general'))
    old_id = submit(owner, first)
    publish(reviewer, first)
    old_packet = read_request(reviewer, old_id)
    second = revise(owner, first, {**proposal_content('general'), 'title': 'Revised plan', 'tags': ['proposal', 'literature']})
    assert [row['id'] for row in queue(reviewer)['requests']] == [old_id]  # Saving is not submitting.
    new_id = submit(owner, second)
    assert new_id != old_id
    assert queue(reviewer)['requests'] == []  # New intent is still in screening.
    old = read_request(reviewer, old_id)
    assert not old['can_review'] and old['proposal_case']['current_request_id'] == new_id
    assert old['sources'] == old_packet['sources']
    stale = reviewer.post('/api/notebook/research-requests/' + old_id + '/assessments', decision(old_packet))
    assert stale.status_code == 409
    publish(reviewer, second)
    pending = queue(reviewer)
    assert [row['id'] for row in pending['requests']] == [new_id] and pending['next_after'] is None
    for saved in (first, second):
        public = reader.client.get('/api/notebook/notes/' + saved['id'], params={'revision': saved['revision']}).json()['note']
        actual = next(row for row in public['revisions'] if row['revision'] == saved['revision'])
        assert actual['content_sha256'] == saved['content_sha256']
        assert actual['content']['tags'] == saved['revisions'][-1]['content']['tags']
        assert not public['can_read_reviews']
    assert reader.client.get('/api/notebook/research-requests/' + new_id).status_code == 404


def test_repeated_clicks_and_alternative_endpoint_do_not_create_another_decision_slot(system):
    _, owner, reviewer, _, _ = system
    note = create(owner, proposal_content('general'))
    first_id = submit(owner, note)
    publish(reviewer, note)
    for _ in range(2):
        response = owner.post('/api/notebook/research-requests', request_body(note, purpose='general_proposal'))
        assert response.status_code == 200, response.text
        assert response.json()['request']['id'] == first_id
    packet = read_request(reviewer, first_id)
    feedback = decision(packet, outcome='changes_requested')
    assert reviewer.post('/api/notebook/research-requests/' + first_id + '/assessments', feedback).status_code == 200
    assert submit(owner, note) == first_id
    assert queue(reviewer)['requests'] == []
    assert read_request(owner, first_id)['assessment']['findings'] == feedback['findings']
    revised = revise(owner, note, {**proposal_content('general'), 'title': 'Addresses requested changes'})
    next_id = submit(owner, revised)
    publish(reviewer, revised)
    assert [row['id'] for row in queue(reviewer)['requests']] == [next_id]
    assert read_request(owner, first_id)['assessment']['outcome'] == 'changes_requested'


def test_acceptance_freezes_the_exact_proposal_but_ordinary_notes_can_keep_evolving(system):
    _, owner, reviewer, reader, _ = system
    note = create(owner, proposal_content('general'))
    identifier = submit(owner, note); publish(reviewer, note)
    draft = revise(owner, note, {**proposal_content('general'), 'title': 'Saved before decision'})
    packet = read_request(reviewer, identifier)
    result = reviewer.post('/api/notebook/research-requests/' + identifier + '/assessments', decision(packet))
    assert result.status_code == 200, result.text
    owned = owner.client.get('/api/notebook/notes/' + note['id']).json()['note']
    assert not owned['can_edit'] and owned['edit_lock'] == 'accepted-proposal'
    assert owner.post('/api/notebook/notes/' + note['id'] + '/revisions', revision_body(draft)).status_code == 409
    assert combined(owner, draft).status_code == 409
    assert read_request(owner, identifier)['sources'] == packet['sources']
    assert reader.client.get('/api/notebook/notes/' + note['id'], params={'revision': 1}).status_code == 200
    assert reader.client.get('/api/notebook/notes/' + note['id'], params={'revision': 2}).status_code == 404
    normal = create(owner); owner.post('/api/notebook/notes/' + normal['id'] + '/publication-requests', publication_body(normal)); publish(reviewer, normal)
    assert revise(owner, normal)['revision'] == 2


def test_first_submission_fixes_type_even_while_screening_and_imports_cannot_bypass_it(system):
    _, owner, reviewer, _, _ = system
    note = create(owner)
    path = '/api/notebook/notes/' + note['id']
    assert owner.post(path + '/publication-requests', publication_body(note)).status_code == 200
    assert owner.post(path + '/revisions', revision_body(note, proposal_content('general'))).status_code == 409
    publish(reviewer, note)
    assert owner.post(path + '/revisions', revision_body(note, proposal_content('scheme'))).status_code == 409
    exported = owner.client.get('/api/notebook/export', params={'note_id': note['id']}).json()
    extra = {**exported['notes'][0]['revisions'][0], **proposal_content('general'), 'revision': 2}
    exported['notes'][0]['revisions'].append(extra)
    assert import_workspace(owner, exported).status_code == 409
    assert owner.client.get(path).json()['note']['revision'] == 1


def test_retracted_case_cannot_be_reopened_with_a_different_revision(system):
    _, owner, reviewer, _, _ = system
    note = create(owner, proposal_content('general'))
    identifier = submit(owner, note)
    publish(reviewer, note)
    private = revise(owner, note, {**proposal_content('general'), 'title': 'Saved before withdrawal'})
    packet = read_request(owner, identifier)
    result = owner.post('/api/notebook/research-requests/' + identifier + '/retraction', {
        'packet_sha256': packet['packet_sha256'], 'idempotency_key': str(uuid4())})
    assert result.status_code == 200, result.text
    assert combined(owner, private).status_code == 409
    current = owner.client.get('/api/notebook/notes/' + note['id']).json()['note']
    assert current['publication_status'] == 'private'  # Failed submission was atomic.
    assert queue(reviewer)['requests'] == []


def test_accepted_scheme_keeps_its_exact_target_and_blocks_a_preexisting_private_draft(system):
    from test_proposal_notes import submit as submit_scheme
    from test_protocol_proposals import review_body
    _, owner, reviewer, reader, _ = system
    note = create(owner, proposal_content('scheme'))
    first = combined(owner, note)
    assert first.status_code == 200, first.text
    publish(reviewer, note)
    packet = submit_scheme(owner, note).json()['proposal']
    draft = revise(owner, note, {**proposal_content('scheme'), 'title': 'Private pre-decision draft'})
    accepted = reviewer.post('/api/protocol/proposals/' + packet['id'] + '/reviews', review_body(packet))
    assert accepted.status_code == 200, accepted.text
    path = '/api/notebook/notes/' + note['id']
    assert not owner.client.get(path).json()['note']['can_edit']
    assert owner.post(path + '/publication-requests', publication_body(draft)).status_code == 409
    assert combined(owner, draft).status_code == 409
    assert submit_scheme(owner, draft).status_code == 409
    assert owner.post(path + '/revisions', revision_body(draft, proposal_content('scheme'))).status_code == 409
    current = owner.client.get('/api/protocol/proposals/' + packet['id']).json()['proposal']
    assert current['source_note'] == packet['source_note']
    assert reader.client.get(path, params={'revision': 1}).status_code == 200
    assert reader.client.get(path, params={'revision': 2}).status_code == 404


def test_bounded_identity_projection_preserves_flexible_legacy_extensions(system):
    from sqlalchemy import select
    from crucible import notebook, note_mutation_policy as policy
    app, owner, *_ = system
    values = [None, [], 'unstructured legacy data', {}, {'note_type': 'proposal'},
        {'note_type': 'proposal', 'proposal_kind': ['invalid']},
        *({'kem_specification': value} for value in (None, False, 0, 0.0, '', {}, [], 'false', {'large': 'x'*100000}))]
    for ext in values:
        note = create(owner, content(extensions=ext))
        with app.state.db.transaction() as session:
            projected = session.execute(select(*policy.identity_columns(notebook.NotebookRevision))
                .where(notebook.NotebookRevision.note_id == note['id'])).one()
            assert tuple(projected) == policy.identity({'extensions': ext})
            assert len(str(tuple(projected))) < 100


def test_newer_nomination_keeps_author_feedback_and_resubmission_separate(system):
    from published_note_fixtures import publish_fixture
    _, author, reviewer, other, _ = system
    first = create(author, proposal_content('general'))
    original = submit(author, first)
    publish(reviewer, first)
    packet = read_request(reviewer, original)
    result = reviewer.post('/api/notebook/research-requests/' + original + '/assessments',
                           decision(packet, outcome='changes_requested', public_feedback=True))
    assert result.status_code == 200, result.text
    second = revise(author, first, {**proposal_content('general'), 'title':'Updated comparison'})
    publish_fixture(author, second)
    body = request_body(second, purpose='general_proposal', title='Updated comparison')
    nomination = other.post('/api/notebook/research-requests', body)
    assert nomination.status_code == 200, nomination.text
    nominated = nomination.json()['request']['id']
    path = '/api/notebook/notes/' + first['id'] + '?revision=2'
    viewed = author.client.get(path).json()['note']
    assert viewed['proposal_revision']['revision'] == 1
    previous, = viewed['proposal_revision']['requests']
    assert previous['id'] == original and previous['status'] == 'changes_requested'
    current = next(row for row in viewed['revisions'] if row['revision'] == 2)
    assert current['requests'][0]['is_third_party'] is True
    submitted = author.post('/api/notebook/research-requests', {**body, 'idempotency_key':str(uuid4())})
    assert submitted.status_code == 200, submitted.text
    own = submitted.json()['request']['id']
    assert own != nominated
    rr = reviewer.client.get(path).json()['note']['proposal_revision']
    assert rr['revision'] == 2
    assert {row['id']: row.get('is_third_party', False) for row in rr['requests']} == {own:False, nominated:True}
