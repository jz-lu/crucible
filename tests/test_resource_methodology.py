"""Ordinary note links resolve to retained, hash-verified measurement evidence."""
import hashlib
import json
import re

from crucible import notebook, reference_resources as ref
from scripts import package_resource_methodology as package
from test_resource_publications import system


def test_methodology_is_current_without_changing_any_existing_note():
    outputs=package.plan()
    assert all((package.ROOT/name).read_text()==text for name,text in outputs.items())
    content=package.authored()
    assert 'provisional' in content['sections'][0]['body']
    assert 'neither the earlier\nfixed-work campaign nor the current machine epoch is qualified' in content['body']
    assert 'ai-written' in content['tags']
    assert '[Technical details](#technical-details)' in content['sections'][-1]['body']
    assert content['body'].startswith('## Technical details\n')
    assert not re.search(r'\]\((?!https?://|/api/|#)[^)]+\)',json.dumps(content))
    saved=json.loads((package.ROOT/'web/map/notes.json').read_text())
    note=next(n for n in saved['notes'] if n['id']==package.IDENTIFIER)
    latest=note['revisions'][-1]
    assert notebook._hash({k:v for k,v in latest.items() if k in notebook.CONTENT_FIELDS})==notebook._hash(content)


def test_every_retained_evidence_link_is_exact_and_downloadable(system):
    _,client=system
    content=package.authored()
    checksums=set(re.findall(r'/api/protocol/resource-methodology/evidence/([a-f0-9]{64})',json.dumps(content)))
    assert len(checksums)==6
    for checksum in checksums:
        response=client.get('/api/protocol/resource-methodology/evidence/'+checksum)
        assert response.status_code==200
        assert response.headers['x-content-sha256']==checksum
        assert response.headers['content-disposition'].startswith('attachment;')
        assert hashlib.sha256(response.content).hexdigest()==checksum
        assert response.headers['content-type'].split(';')[0] in {'application/json','text/plain'}
    assert client.get('/api/protocol/resource-methodology/evidence/'+'0'*64).status_code==404
    assert client.get('/api/protocol/resources?scheme_id=dhkem-x25519&version=1&publication_id=').status_code==404
