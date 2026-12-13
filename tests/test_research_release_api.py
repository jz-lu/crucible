"""Actual packaged foundations in a portable, isolated HTTP fixture."""
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from crucible import beta_access, notebook, registry
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import User
from test_note_presentations import Actor, ORIGIN


def test_selected_research_and_native_measurements_are_served_privately(tmp_path, monkeypatch):
    root = Path(notebook.__file__).resolve().parents[1]
    monkeypatch.setattr(registry, 'ADAPTERS', {key: value for key, value in registry.ADAPTERS.items()
                       if key[0] in {'rsa-kem', 'teaching-dh-kem'} or key in {
                           ('frodokem', 'anchor-research-v3'), ('dhkem-x25519', 'curve-compressed-v2')}})
    monkeypatch.setattr(registry, 'CURRENT', {'rsa-kem': '5', 'teaching-dh-kem': '7',
                       'frodokem': 'anchor-research-v3', 'dhkem-x25519': 'curve-compressed-v2'})
    settings = Settings(f"sqlite:///{tmp_path / 'research.db'}", b't' * 32,
        production=True, access_mode='beta', origins=(ORIGIN,), rate_limits=False,
        note_presentation_bindings_path=str(root / 'crucible/data/scheme_note_bindings.json'))
    app = create_app(settings, clock=lambda: 3600600.0, initialize=True)
    try:
        identifier = str(uuid4())
        with app.state.db.transaction(write=True) as session:
            session.add(User(id=identifier, handle='research-release-reader', password_hash='unused', created_at=3600600))
            session.flush()
            beta_access.set_membership(session, identifier, 'active', 3600600)
        reader = Actor(app, identifier)
        collection = {n['id']: n for n in notebook.curated_collection()}
        research = json.loads((root / 'docs/release-notes-20261201/receipt.json').read_text())['featured']
        foundations = [row['id'] for row in json.loads((root / 'docs/scheme-foundations-20261203.json').read_text())['notes']]
        assert {note['id'] for note in notebook.curated_collection(include_archived=False)} == {
            'curated:' + identifier for identifier in [
                *research, *foundations, 'proposal-advice', 'research-resource-measurement', 'research-mr39', 'research-csidh-kem', 'research-qfesta-i']}
        bindings = json.loads((root / 'crucible/data/scheme_note_bindings.json').read_text())['releases']
        for scheme, version in registry.CURRENT.items():
            response = reader.client.get('/api/protocol/note-justifications', params={'scheme_id':scheme, 'version':version})
            assert response.status_code == 200, response.text
            packet = response.json()
            assert packet['scientific_adoption'] is False
            binding = next(row for row in bindings if (row['scheme_id'], row['version']) == (scheme, version))
            assert packet['note'] == binding['note']
            for role in ('security', 'correctness'):
                source = packet['scheme_arguments'][role]['reasoning_source']
                assert all(source[key] == binding['note'][key] for key in ('id', 'revision', 'content_sha256'))
                assert source['note_section'] == role
            if scheme == 'frodokem':
                assert packet['note']['id'] == 'curated:research-frodokem'
                assert set(packet['graph_models']) == {'frodo-lwe-anchor-core-svp-v3'}
            else:
                assert len(packet['attack_comparison']['estimates']) == 50
            for model in packet['graph_models'].values():
                argument = model['argument']
                conclusion = argument.get('resolved_conclusion_statement')
                assert conclusion or argument.get('conclusion')
                for statement in [*([conclusion] if conclusion else []), *(u['statement'] for u in argument['dependencies'])]:
                    pin = statement['source']
                    source = next(r for r in collection[pin['id']]['revisions'] if r['revision'] == pin['revision'])
                    assert source['content_sha256'] == pin['content_sha256']
                    assert statement['definition'].strip()
                    assert any(s['id'] == statement['id'] for s in source['content']['statements'])
                    # Legacy statements are materialized on exact navigation;
                    # an explicit marker is optional, but may not be duplicated.
                    assert sum(s['body'].count('[[statement:' + statement['id'] + ']]')
                               for s in source['content']['sections']) <= 1
        response = reader.client.get('/api/protocol/resources', params={'scheme_id':'rsa-kem','version':'5','projection':'charts'})
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['state'] == 'current' and len(data['resources']['configurations']) == 50
        assert data['publication']['source']['kind'] == 'packaged-reference'
        path = '/api/resource-publications/' + data['publication']['id'] + '/download'
        evidence = reader.client.get(path)
        assert evidence.status_code == 200
        assert evidence.headers['x-content-sha256'] == data['publication']['id']
        with TestClient(app, base_url=ORIGIN) as anonymous:
            assert anonymous.get(path).status_code == 401
            assert anonymous.get('/api/protocol/resources?scheme_id=rsa-kem&version=5').status_code == 401
    finally:
        app.state.db.engine.dispose()
