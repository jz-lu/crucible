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


if __name__ == '__main__':
    main()
