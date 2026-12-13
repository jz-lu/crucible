"""Actual first-level CLI packet, public-input solver, source and receipt.

Uses disposable ASGI accounts, not a live server or a private-key observation.
Sage is optional for the ordinary Python suite; the release evidence states
whether this complete path was actually run.
"""
from pathlib import Path
import shutil
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from scripts import crucible_cli as cli
from test_challenge_safety import safety_app
from test_note_presentations import ORIGIN

SAGE = shutil.which('sage')


@pytest.mark.skipif(SAGE is None, reason='This public-input reference solver requires SageMath')
@pytest.mark.parametrize('trial', range(3))
def test_first_frodo_challenge_through_the_cli_packet(safety_app, tmp_path, trial, monkeypatch):
    # This checks a historical tutorial on a disposable, pre-pause catalogue.
    # Real browser and CLI participation locks are covered in test_challenge_safety.
    from crucible import challenge_safety
    monkeypatch.setattr(challenge_safety, 'LOCKED_SCHEMES', challenge_safety.RETIRED_SCHEMES)
    app, actor, _, _ = safety_app
    with TestClient(app, base_url=ORIGIN) as anonymous:
        class Client:
            server = ORIGIN

            def request(self, path, body=None, *, auth=True, raw=False):
                response = (actor.post(path, body) if body is not None else
                            (actor.client if auth else anonymous).get(path))
                if response.status_code != 200:
                    raise cli.ClientError(response.json().get('detail', 'HTTP error'), 'http_'+str(response.status_code))
                return response.content if raw else response.json()

        client, root = Client(), tmp_path/'solver-workspace'
        report = cli.init_workspace(client, SimpleNamespace(scheme='frodokem', tier=None,
            stage=1, profile_id=None, path=str(root)))
        assert report['profile_id'] == 'frodo-lwe-v3-tier-1'
        package = cli.load_json(root/'challenge.json')
        assert package['challenge']['participation_locked'] is False
        # Explicitly choose the existing, reviewed example. The CLI never
        # executes uploaded or downloaded code merely by opening a packet.
        source = actor.client.get('/api/protocol/example?scheme_id=frodokem&version=anchor-research-v3')
        assert source.status_code == 200
        (root/'attack/solve.py').write_bytes(source.content)
        (root/'method.md').write_text('# LLL and Babai on the n=8 public key\n\n'
            'Use the published first-level Frodo solver: reduce the public lattice, '
            'recover the bounded secret, decode the message, re-encrypt to verify, '
            'and derive the full 16-byte shared key. SageMath; no server target read.\n')
        recipe = cli.load_json(root/cli.RECIPE_PATH)
        recipe.update(runtime='SageMath', argv=['sage', '-python', 'attack/solve.py', '{challenge}'])
        cli.save_json(root/cli.RECIPE_PATH, recipe)
        result = cli.run_solver(SimpleNamespace(path=str(root), command=[SAGE, '-python', 'attack/solve.py', 'challenge.json'],
            ai_model='', hardware='Disposable local CPU workflow check', workers=1, precomputation='None'))
        assert result['submitted'] is False
        args = SimpleNamespace(path=str(root), result='result.json', source=None, source_bundle=None)
        receipt = cli.submit(client, args)
        assert receipt['submission']['status'] == 'correct'
        assert cli.submit(client, args)['replayed'] is True
        source = actor.client.get('/api/methods/'+receipt['submission']['method_id']+'/source')
        assert source.status_code == 200
        assert {entry['path'] for entry in source.json()['files']} >= {'attack/solve.py', 'method.md'}
