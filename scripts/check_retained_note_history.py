"""Recheck archived launch packages at their exact source, then retain history.

Historical receipts certify the retained source, not today's larger runtime.
The new image receives the complete native release gate independently.
"""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.package_scheme_dossiers import contents, preserve_history

RETAINED = '09958b267fa1d60ac7a159702f91ae9e1960cc2d'
EVIDENCE = 'a62f5e58edd57e205556591988f02f56fec7cec4'
RESEARCH_RETAINED = 'da48baade8cd764676e73cd4ab539a9a707c5773'
SEED_RETIREMENT = 'docs/retired-seed-notes-20261204.json'
SEED_RETIREMENT_SHA256 = '6ef97a763d8de85b5e245ebc4a220ace4dcaf78528a727cd441c2b57f722cb9f'


def retired_seed_pins():
    raw = (ROOT / SEED_RETIREMENT).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SEED_RETIREMENT_SHA256:
        raise ValueError('The exact owner-authorized seed retirement changed')
    manifest = json.loads(raw)
    if manifest['format'] != 'crucible-unused-seed-retirement-v1' or len(manifest['notes']) != 36:
        raise ValueError('Invalid seed retirement manifest')
    return {note['id']: {revision['revision']: revision['sha256'] for revision in note['revisions']}
            for note in manifest['notes']}


def preserve_developed_history(old, current):
    """Retire only the exact unused seeds; keep all other history checks intact."""
    retired = retired_seed_pins()
    if any(note['id'] in retired for note in current['notes']):
        raise ValueError('Retired unused seeds must not return to the served corpus')
    retained = []
    for note in old['notes']:
        if note['id'] not in retired:
            retained.append(note)
            continue
        for revision in note['revisions']:
            raw = json.dumps(contents(revision), ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode()
            if retired[note['id']].get(revision['revision']) != hashlib.sha256(raw).hexdigest():
                raise ValueError('A retired seed differs from its exact approved revision')
    preserve_history({**old, 'notes': retained}, current)
    return retained


def check_selected_research(current):
    """Reproduce the frozen December selection without reapplying its curation.

    Later note revisions and discoveries are allowed; changing or removing an
    original revision, input, or packaging receipt is not.
    """
    subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', RESEARCH_RETAINED, 'HEAD'], check=True)
    with tempfile.TemporaryDirectory(prefix='crucible-retained-research-check-') as temporary:
        tree = Path(temporary) / 'source'
        subprocess.run(['git', '-C', str(ROOT), 'worktree', 'add', '--detach', str(tree), RESEARCH_RETAINED],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            subprocess.run([sys.executable, '-B', 'scripts/package_research_notes.py',
                '--bindings', 'docs/release-notes-20261201/input-bindings.json',
                '--include-proposal-guide', '--check'], cwd=tree, check=True, timeout=180)
            old = json.loads((tree / 'web/map/notes.json').read_text())
            retained = preserve_developed_history(old, current)
            for name in ('inputs.json', 'input-bindings.json', 'receipt.json'):
                relative = 'docs/release-notes-20261201/' + name
                if (tree / relative).read_bytes() != (ROOT / relative).read_bytes():
                    raise ValueError('Retained research source or receipt changed: ' + relative)
            print(json.dumps({'status': 'passed', 'historical_research_source': RESEARCH_RETAINED,
                'retained_notes': len(retained), 'historical_revisions_unchanged': True,
                'unused_seed_retirement_sha256': SEED_RETIREMENT_SHA256,
                'current_editorial_selection': 'preserved without reapplying historical packaging'}))
        finally:
            subprocess.run(['git', '-C', str(ROOT), 'worktree', 'remove', str(tree)], check=True)


def main():
    subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', RETAINED, 'HEAD'], check=True)
    with tempfile.TemporaryDirectory(prefix='crucible-retained-note-check-') as temporary:
        tree = Path(temporary) / 'source'
        subprocess.run(['git', '-C', str(ROOT), 'worktree', 'add', '--detach', str(tree), RETAINED],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            for arguments in (
                ['scripts/package_scheme_dossiers.py', '--receipt',
                 'docs/evidence/note-runtime-' + EVIDENCE + '.json', '--source-revision', EVIDENCE, '--check'],
                ['scripts/package_launch_guides.py', '--check'],
            ):
                subprocess.run([sys.executable, '-B', *arguments], cwd=tree, check=True, timeout=180)
            old = json.loads((tree / 'web/map/notes.json').read_text())
            current = json.loads((ROOT / 'web/map/notes.json').read_text())
            retained = preserve_developed_history(old, current)
            archived = current['extensions']['editorial_selection']['archived']
            # The updated procedural guide intentionally returned to discovery.
            # Every retained historical note stays archived; the exact unused
            # seed retirement is separately pinned above. Developed revisions,
            # including the guide, remain protected by preserve_history.
            assert {note['id'] for note in retained} - set(archived) == {'proposal-advice'}
            receipt = json.loads((tree / ('docs/evidence/note-runtime-' + EVIDENCE + '.json')).read_text())
            for name in receipt['files']:
                relative = 'crucible/data/' + name
                if name == 'ram_attack_curves.json':
                    # Later reviewed releases may append rows; every retained
                    # historical row, the model and its source pins stay exact.
                    old_catalogue = json.loads((tree / relative).read_text())
                    current_catalogue = json.loads((ROOT / relative).read_text())
                    assert all(current_catalogue['releases'].get(identity) == row
                               for identity, row in old_catalogue['releases'].items())
                    assert current_catalogue['computation_model'] == old_catalogue['computation_model']
                    assert current_catalogue['source_sha256'] == old_catalogue['source_sha256']
                else:
                    assert (tree / relative).read_bytes() == (ROOT / relative).read_bytes()
            print(json.dumps({'status':'passed','historical_source':RETAINED,
                'retained_notes':len(retained),'historical_native_evidence_unchanged':True,
                'unused_seed_retirement_sha256':SEED_RETIREMENT_SHA256,
                'current_native_verification':'separate mandatory release-image gate'}))
        finally:
            subprocess.run(['git', '-C', str(ROOT), 'worktree', 'remove', str(tree)], check=True)
    check_selected_research(current)


if __name__ == '__main__':
    main()
