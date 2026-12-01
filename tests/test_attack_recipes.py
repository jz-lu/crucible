import copy
import hashlib
import json

import pytest

from crucible.attack_recipes import RECIPE_PATH
from crucible.method_sources import SourceBundle, canonical_bundle
from scripts import crucible_cli as cli


def recipe():
    return {"format": "crucible-attack-recipe-v1", "runtime": "CPython 3.12.9",
            "entrypoint": "attack/solver.py", "argv": ["python3", "attack/solver.py", "{challenge}"],
            "dependency_files": ["attack/requirements.lock"], "input_format": "crucible-challenge-v1",
            "output_format": "candidate-json-stdout-v1"}


def bundle(value=None):
    return {"format": "crucible-source-v1", "files": [
        {"path": "attack/solver.py", "content": "# This test never executes submitted code.\n"},
        {"path": "attack/requirements.lock", "content": "# No dependencies in this fixture.\n"},
        {"path": RECIPE_PATH, "content": json.dumps(recipe() if value is None else value)},
        {"path": "method.md", "content": "# Fixture\nUse the original public input.\n"}]}


def test_recipe_and_dependency_bytes_are_bound_without_changing_legacy_identity(tmp_path):
    payload = bundle()
    canonical, digest = canonical_bundle(SourceBundle.model_validate(payload))
    assert digest == hashlib.sha256(cli.encode({"format": payload["format"],
        "files": sorted(payload["files"], key=lambda f: f["path"])})).hexdigest()
    for item in payload["files"]:
        target = tmp_path / item["path"]; target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"])
    # The recipe chooses a nondefault entrypoint and includes its lockfile.
    assert canonical_bundle(SourceBundle.model_validate(cli.source_bundle(tmp_path, [])))[1] == digest
    for changed_file in [1, 2]:
        changed = copy.deepcopy(payload)
        changed["files"][changed_file]["content"] += "\n"
        assert canonical_bundle(SourceBundle.model_validate(changed))[1] != digest
    legacy = {"format": "crucible-source-v1", "files": payload["files"][:1]}
    assert canonical_bundle(SourceBundle.model_validate(legacy))[1] == hashlib.sha256(cli.encode(legacy)).hexdigest()


@pytest.mark.parametrize("field,value", [
    ("format", "future-v2"), ("runtime", ""), ("runtime", "secret\ncommand"),
    ("runtime", 3), ("entrypoint", "../escape"), ("entrypoint", "attack/missing.py"),
    ("argv", ["python3", "attack/solver.py"]),
    ("argv", ["python3", "attack/solver.py", "prefix{challenge}"]),
    ("argv", ["python3", "attack/solver.py", "{challenge}", "{challenge}"]),
    ("argv", ["python3", "attack/solver.py", "{challenge}", "\x00"]),
    ("argv", ["python3", "attack/solver.py", "{challenge}", "a" * 513]),
    ("dependency_files", ["attack/missing.lock"]),
    ("dependency_files", ["attack/requirements.lock"] * 2),
    ("dependency_files", ["attack/solver.py"]),
    ("input_format", "live-current-challenge"), ("output_format", "execute"),
    ("extra", True),
])
def test_service_and_standalone_client_reject_same_invalid_recipes(field, value):
    candidate = recipe(); candidate[field] = value
    payload = bundle(candidate)
    with pytest.raises(ValueError):
        SourceBundle.model_validate(payload)
    with pytest.raises(cli.ClientError):
        cli.attack_recipe(payload["files"][2]["content"], {f["path"] for f in payload["files"]})


@pytest.mark.parametrize("content", ['{"format":"a","format":"b"}', '[' * 2000 + '0' + ']' * 2000,
                                      ' ' * 16385 + '{}'])
def test_duplicate_oversized_or_deep_recipes_fail_closed(content):
    payload = bundle(); payload["files"][2]["content"] = content
    with pytest.raises(ValueError):
        SourceBundle.model_validate(payload)
    with pytest.raises(cli.ClientError):
        cli.attack_recipe(content)


def test_recipe_cannot_follow_symlinked_dependency_or_include_unselected_secrets(tmp_path):
    payload = bundle()
    for item in payload["files"]:
        target = tmp_path / item["path"]; target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"])
    (tmp_path / '.env').write_text('PRIVATE_VALUE=do-not-upload')
    result = cli.source_bundle(tmp_path, [])
    assert 'PRIVATE_VALUE' not in json.dumps(result)
    lock = tmp_path / 'attack/requirements.lock'; lock.unlink(); lock.symlink_to(tmp_path / '.env')
    with pytest.raises(cli.ClientError, match='symbolic'):
        cli.source_bundle(tmp_path, [])
