"""Trusted release history must not enlarge participant import authority."""
from copy import deepcopy
import json

import pytest
from fastapi import HTTPException

from crucible import notebook


def workspace(count=1):
    return {"format": notebook.FORMAT, "views": [], "notes": [
        {"id": f"fixture-{index}", "revisions": [{
            "revision": 1, "createdAt": 1, "title": "A bounded note",
            "claim": "", "conditions": "", "body": "a" * 110000, "tags": [],
        }]} for index in range(count)]}


def test_curated_history_can_grow_without_expanding_participant_import(tmp_path):
    value = workspace(20)
    assert notebook.MAX_WORKSPACE_BYTES < len(notebook._bytes(value)) < notebook.MAX_CURATED_BYTES
    assert notebook.validate_curated_workspace(value) is value
    with pytest.raises(HTTPException) as denied:
        notebook._workspace(value)
    assert denied.value.status_code == 422
    path = tmp_path / "curated.json"
    path.write_text(json.dumps(value))
    identity = notebook._file_identity(path.stat())
    loaded = notebook._curated_workspace(str(path), identity)
    assert loaded == value
    before = deepcopy(value)
    assert notebook._curated_workspace(str(path), identity) is loaded
    assert value == before


@pytest.mark.parametrize("damage", ["body", "sequence", "control", "prototype"])
def test_curated_history_keeps_the_same_content_and_revision_checks(damage):
    value = workspace()
    revision = value["notes"][0]["revisions"][0]
    if damage == "body":
        revision["body"] = "a" * 120001
    elif damage == "sequence":
        revision["revision"] = 2
    elif damage == "control":
        revision["body"] = "bad\x00text"
    else:
        value["extensions"] = {"__proto__": "bad"}
    for validate in (notebook._workspace, notebook.validate_curated_workspace):
        with pytest.raises(HTTPException) as invalid:
            validate(value)
        assert invalid.value.status_code == 422


def test_curated_budget_bounds_both_logical_content_and_raw_file(tmp_path, monkeypatch):
    value = workspace()
    raw = notebook._bytes(value)
    monkeypatch.setattr(notebook, "MAX_CURATED_BYTES", len(raw) - 1)
    with pytest.raises(HTTPException):
        notebook.validate_curated_workspace(value)
    path = tmp_path / "oversized.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="limit"):
        notebook._curated_workspace(str(path), notebook._file_identity(path.stat()))
    monkeypatch.setattr(notebook, "MAX_CURATED_BYTES", len(raw))
    assert notebook.validate_curated_workspace(value) == value
    path.write_bytes(raw + b" " * 10)
    with pytest.raises(ValueError, match="limit"):
        notebook._curated_workspace(str(path), notebook._file_identity(path.stat()))


def test_curated_read_still_rejects_changed_file_identity(tmp_path):
    path = tmp_path / "notes.json"
    path.write_bytes(notebook._bytes(workspace()))
    identity = notebook._file_identity(path.stat())
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="changed"):
        notebook._curated_workspace(str(path), identity)
