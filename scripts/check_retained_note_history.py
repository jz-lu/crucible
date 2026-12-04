"""Recheck archived launch packages at their exact source, then retain history.

Historical receipts certify the retained source, not today's larger runtime.
The new image receives the complete native release gate independently.
"""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.package_scheme_dossiers import preserve_history

RETAINED = '09958b267fa1d60ac7a159702f91ae9e1960cc2d'
EVIDENCE = 'a62f5e58edd57e205556591988f02f56fec7cec4'
RESEARCH_RETAINED = 'da48baade8cd764676e73cd4ab539a9a707c5773'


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
            preserve_history(old, current)
            for name in ('inputs.json', 'input-bindings.json', 'receipt.json'):
                relative = 'docs/release-notes-20261201/' + name
                if (tree / relative).read_bytes() != (ROOT / relative).read_bytes():
                    raise ValueError('Retained research source or receipt changed: ' + relative)
            print(json.dumps({'status': 'passed', 'historical_research_source': RESEARCH_RETAINED,
                'retained_notes': len(old['notes']), 'historical_revisions_unchanged': True,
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
            preserve_history(old, current)
            archived = current['extensions']['editorial_selection']['archived']
            # The updated procedural guide intentionally returned to discovery.
            # Every other historical note stays archived; preserve_history above
            # still verifies every old revision, including the guide, exactly.
            assert {note['id'] for note in old['notes']} - set(archived) == {'proposal-advice'}
            receipt = json.loads((tree / ('docs/evidence/note-runtime-' + EVIDENCE + '.json')).read_text())
            for name in receipt['files']:
                relative = 'crucible/data/' + name
                assert (tree / relative).read_bytes() == (ROOT / relative).read_bytes()
            print(json.dumps({'status':'passed','historical_source':RETAINED,
                'retained_notes':len(old['notes']),'historical_native_evidence_unchanged':True,
                'current_native_verification':'separate mandatory release-image gate'}))
        finally:
            subprocess.run(['git', '-C', str(ROOT), 'worktree', 'remove', str(tree)], check=True)
    check_selected_research(current)


if __name__ == '__main__':
    main()
