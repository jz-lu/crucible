"""Selected research keeps exact content links and does not invent review."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from crucible import notebook
from scripts.package_research_notes import package
from scripts.package_scheme_foundations import package as package_foundations
from scripts.package_scheme_foundations import load_authored

ROOT = Path(__file__).resolve().parents[1]


def inputs():
    return json.loads((ROOT / 'docs/release-notes-20261201/inputs.json').read_text())


def workspace():
    return json.loads((ROOT / 'web/map/notes.json').read_text())


def test_reading_packages_reproduce_without_operator_deployment_tools():
    # The application image intentionally omits deploy/. A fresh interpreter
    # prevents imports cached by the checkout's tests from hiding that boundary.
    program = '''
import importlib.abc
import sys

class NoDeploymentTools(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "deploy" or fullname.startswith("deploy."):
            raise ModuleNotFoundError("Operator deployment tools are not in the application image")

sys.meta_path.insert(0, NoDeploymentTools())
from scripts import package_scheme_foundations, package_resource_methodology, package_mr39_note
for package in (package_scheme_foundations, package_resource_methodology, package_mr39_note):
    for name, expected in package.plan().items():
        assert (package.ROOT / name).read_text() == expected, name
assert not any(name == "deploy" or name.startswith("deploy.") for name in sys.modules)
'''
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith('CRUCIBLE_') and key not in {'DATABASE_URL', 'OPENAI_API_KEY'}}
    completed = subprocess.run([sys.executable, '-B', '-c', program], cwd=ROOT,
                               env=environment, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_selected_exact_closure_is_reproducible_and_history_is_unchanged():
    original = workspace()
    # Replay the historical importer against its historical destinations. The
    # RSA/DH foundation adoption has since appended revisions; the importer
    # deliberately refuses to replace those newer identities in a live corpus.
    historical = deepcopy(original)
    saved_receipt = json.loads((ROOT / 'docs/release-notes-20261201/receipt.json').read_text())
    last_imported = {}
    for row in saved_receipt['mappings']:
        pin = row['packaged']
        identifier = pin['id'].removeprefix('curated:')
        last_imported[identifier] = max(last_imported.get(identifier, 0), pin['revision'])
    for note in historical['notes']:
        if note['id'] in last_imported:
            note['revisions'] = note['revisions'][:last_imported[note['id']]]
    bindings = json.loads((ROOT / 'docs/release-notes-20261201/input-bindings.json').read_text())
    with pytest.raises(ValueError, match='research identity already differs'):
        package(original, inputs(), bindings, include_proposal_guide=True)
    updated, actual, receipt = package(historical, inputs(), bindings, include_proposal_guide=True)
    # The frozen December 1 research package predates restoring the procedural
    # guide to discovery. That later editorial choice changes no research body.
    frozen, _, frozen_receipt = package(historical, inputs(), bindings)
    assert frozen['extensions']['editorial_selection']['archived'].pop('proposal-advice')
    assert frozen == updated and frozen_receipt == receipt
    # Later authored revisions have their own exact predecessors. The original
    # importer still reproduces its receipt and retained revision prefixes;
    # the current foundation package is reproducible from that retained history.
    for note in updated['notes']:
        if note['id'] in last_imported:
            retained = next(n for n in original['notes'] if n['id'] == note['id'])
            assert retained['revisions'][:len(note['revisions'])] == note['revisions']
    foundations = json.loads((ROOT / 'docs/scheme-foundations-20261203.json').read_text())
    authored = load_authored(ROOT, foundations)
    prior_map = json.loads((ROOT / 'web/map/catalogue.json').read_text())
    final_bindings = json.loads((ROOT / 'crucible/data/scheme_note_bindings.json').read_text())
    current, _, current_bindings = package_foundations(original, prior_map, final_bindings, foundations, authored)
    assert current == original
    assert current_bindings == json.loads((ROOT / 'crucible/data/scheme_note_bindings.json').read_text())
    assert receipt == saved_receipt
    assert len(receipt['featured']) == 13 and len(receipt['mappings']) == 15
    assert receipt['independent_scientific_review'] is False
    all_ids = {n['id'] for n in original['notes']}
    archived = original['extensions']['editorial_selection']['archived']
    assert all_ids - set(archived) == set(receipt['featured']) | {
        'proposal-advice', 'research-resource-measurement', 'research-mr39', 'research-csidh-kem', 'research-qfesta-i'} | set(authored)
    assert len(notebook._bytes(original)) <= notebook.MAX_CURATED_BYTES
    for row in receipt['mappings']:
        pin = row['packaged']
        note = next(n for n in original['notes'] if 'curated:' + n['id'] == pin['id'])
        revision = note['revisions'][pin['revision'] - 1]
        content = {k: v for k, v in revision.items() if k in notebook.CONTENT_FIELDS}
        assert notebook._hash(content) == pin['content_sha256']


def test_packager_rejects_changed_content_and_missing_dependencies():
    data = inputs()
    damaged = deepcopy(data)
    damaged['records'][0]['content']['body'] += '\nChanged.'
    with pytest.raises(ValueError, match='hash mismatch'):
        package(workspace(), damaged, {})
    damaged = deepcopy(data)
    damaged['records'][0]['dependencies'].append({'id': 'missing', 'revision': 1, 'content_sha256': '0' * 64})
    with pytest.raises(ValueError, match='missing research dependencies'):
        package(workspace(), damaged, {})


def test_packaged_notes_have_no_loopback_links_or_preview_identity():
    data = workspace()
    selected = set(inputs()['selection'].values())
    raw = json.dumps([note for note in data['notes'] if note['id'] in selected])
    assert '127.0.0.1' not in raw and 'localhost:' not in raw
    assert 'preview_researcher' not in raw
