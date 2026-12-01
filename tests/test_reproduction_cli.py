"""Standalone replay client against disposable app records, without live access."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import crucible_cli as cli
from test_api import Actor
from test_reproduction import replay_system, recorded, url


@pytest.fixture
def replay_client(replay_system, tmp_path, monkeypatch):
    app, now, _ = replay_system
    _, challenge, receipt, candidate = recorded(app)
    now[0] = challenge["ends_at"]
    reader = Actor(app)
    reader.register("replay_reader")
    class Transport:
        server = "http://127.0.0.1:8018"
        requests = []
        tamper = None
        def request(self, path, body=None):
            self.requests.append((path, body))
            response = reader.client.get(path) if body is None else reader.post(path, body)
            if response.status_code != 200:
                raise cli.ClientError("The reproduction request was rejected.")
            value = response.json()
            return self.tamper(path, value) if self.tamper else value
    transport = Transport()
    monkeypatch.setattr(cli, "Client", lambda *args: transport)
    root = tmp_path / "reproduction"
    def invoke(*args):
        return cli.main(["--server", transport.server, "--config", str(tmp_path / "unused-config"),
                         "--json", *map(str, args)])
    return transport, receipt, candidate, root, invoke


def test_download_then_explicit_key_check_never_executes_or_issues(replay_client, capsys):
    transport, receipt, candidate, root, invoke = replay_client
    assert invoke("reproduce", receipt["id"], "--path", root) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["code_executed"] is False and output["source_available"] is True
    assert (root / "source/attack/solve.py").read_text() == "print('participant code, stored only')"
    assert (root / "challenge.json").stat().st_mode & 0o777 == 0o600
    assert (root / "source/attack/solve.py").stat().st_mode & 0o111 == 0
    assert not (root / "result.json").exists()
    (root / "candidate.txt").write_text(candidate)
    assert invoke("verify-reproduction", "--path", root) == 0
    output = capsys.readouterr().out
    assert candidate not in output
    check = json.loads(output)
    assert check["candidate_matches"] is True and check["scoring_effect"] == "none"
    assert check["solver_execution_verified"] is False
    assert candidate not in (root / "reproduction-check.json").read_text()
    assert not any(path == "/api/challenges" or path.endswith("/submit") for path, _ in transport.requests)


@pytest.mark.parametrize("tamper", ["challenge", "fingerprint", "source", "traversal", "collision", "parent", "size"])
def test_bad_or_unsafe_replay_creates_no_workspace(replay_client, capsys, tamper):
    transport, receipt, _, root, invoke = replay_client
    def change(path, value):
        if path.endswith("/reproduction"):
            if tamper == "challenge": value["challenge_package"]["challenge"]["public"] = {"changed": True}
            if tamper == "fingerprint": value["challenge_sha256"] = "0" * 64
            if tamper == "size": value["source"]["total_bytes"] += 1
        elif path.endswith("/source"):
            if tamper == "source": value["files"][0]["content"] += "changed"
            if tamper == "traversal": value["files"][0]["path"] = "../escape"
            if tamper == "collision": value["files"].append({**value["files"][0], "path": "ATTACK/solve.py"})
            if tamper == "parent": value["files"].append({"path": "attack", "content": "file is parent"})
        return value
    transport.tamper = change
    assert invoke("reproduce", receipt["id"], "--path", root) == 1
    assert not root.exists()


def test_replay_refuses_existing_directory_and_off_origin_source_url(replay_client, capsys):
    transport, receipt, _, root, invoke = replay_client
    transport.tamper = lambda path, value: ({**value, "source": {**value["source"], "url": "https://elsewhere.invalid/secret"}}
                                          if path.endswith("/reproduction") else value)
    assert invoke("reproduce", receipt["id"], "--path", root) == 0
    before = len(transport.requests)
    assert invoke("reproduce", receipt["id"], "--path", root) == 1
    assert len(transport.requests) == before
    assert all(path.startswith("/api/") for path, _ in transport.requests)


def test_candidate_check_binds_origin_inputs_and_sanitizes_response(replay_client, capsys):
    transport, receipt, candidate, root, invoke = replay_client
    assert invoke("reproduce", receipt["id"], "--path", root) == 0
    capsys.readouterr()
    (root / "candidate.txt").write_text(json.dumps({"candidate": candidate}))
    before = len(transport.requests)
    assert invoke("verify-reproduction", "--path", root, "--server", "https://elsewhere.invalid") == 1
    assert len(transport.requests) == before
    transport.tamper = lambda path, value: {**value, "unexpected_private": candidate}
    assert invoke("verify-reproduction", "--path", root) == 0
    assert candidate not in capsys.readouterr().out
    assert candidate not in (root / "reproduction-check.json").read_text()
    changed = json.loads((root / "challenge.json").read_text())
    changed["challenge"]["public"]["tampered"] = True
    cli.save_json(root / "challenge.json", changed)
    before = len(transport.requests)
    assert invoke("verify-reproduction", "--path", root) == 1
    assert len(transport.requests) == before


def test_actual_pinned_solver_replays_original_public_inputs(replay_system, tmp_path, monkeypatch):
    app, now, _ = replay_system
    author, reader = Actor(app), Actor(app)
    author.register("original_solver")
    reader.register("independent_replay")
    source = (Path(__file__).resolve().parents[1] / "scripts/solve_teaching_frontier.py").read_text()
    method = author.method()
    recipe = {"format": "crucible-attack-recipe-v1", "runtime": "CPython " + sys.version.split()[0],
              "entrypoint": "attack/solve.py", "argv": ["python3", "attack/solve.py", "{challenge}"],
              "dependency_files": [], "input_format": "crucible-challenge-v1", "output_format": "hex-shared-secret-stdout-v1"}
    assert author.post(f'/api/methods/{method["id"]}/source', {"format": "crucible-source-v1",
        "files": [{"path": "attack/solve.py", "content": source},
                  {"path": "attack/reproduce.json", "content": json.dumps(recipe)}]}).status_code == 200
    challenge = author.post("/api/challenges", {"scheme_id": "teaching-dh-kem", "instance_size": 1}).json()["challenge"]
    receipt = author.post(f'/api/challenges/{challenge["id"]}/submit', author.answer(challenge, method)).json()["submission"]
    now[0] = challenge["ends_at"]
    class Transport:
        server = "http://127.0.0.1:8018"
        def request(self, path, body=None):
            response = reader.client.get(path) if body is None else reader.post(path, body)
            assert response.status_code == 200, response.text
            return response.json()
    root = tmp_path / "independent"
    args = cli.parser().parse_args(["reproduce", receipt["id"], "--path", str(root)])
    assert cli.reproduce(Transport(), args)["recipe_available"] is True
    # Explicitly run the reviewed local reference in a fresh process. The client
    # never obtains a target secret or executes the fetched code itself.
    saved_recipe = cli.attack_recipe((root / 'source/attack/reproduce.json').read_text(),
                                    {'attack/solve.py', 'attack/reproduce.json'})
    command = [str(root / 'challenge.json') if arg == '{challenge}' else arg for arg in saved_recipe['argv']]
    command[0] = sys.executable  # Test uses its already provisioned runtime.
    solved = subprocess.run(command, cwd=root / 'source',
                            capture_output=True, timeout=10, check=True)
    (root / "candidate.txt").write_bytes(solved.stdout)
    args = cli.parser().parse_args(["verify-reproduction", "--path", str(root)])
    assert cli.verify_reproduction(Transport(), args)["candidate_matches"] is True
