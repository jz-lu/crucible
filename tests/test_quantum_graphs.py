"""Quantum figures retain exact analysis, source revisions and access rules."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from crucible import registry
from crucible.attack_models import quantum_catalogue as catalogue
from test_note_presentations import hosted, content, binding
from test_note_sections import binding_url, publish
from test_notebook import create, revise
from test_notebook_moderation import withdraw

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def portable_presentation_catalogue(monkeypatch):
    """These access/binding tests use the real portable DH/RSA adapters.

    Full native catalogue validation remains a separate release-image gate.
    Keep adapter artifact validation enabled in this disposable test process.
    """
    schemes = {"teaching-dh-kem", "rsa-kem"}
    monkeypatch.setattr(registry, "ADAPTERS", {
        key: adapter for key, adapter in registry.ADAPTERS.items() if key[0] in schemes})
    monkeypatch.setattr(registry, "CURRENT", {
        key: version for key, version in registry.CURRENT.items() if key in schemes})


def test_display_catalogue_is_exact_projection_of_the_full_reproducible_account():
    full = json.loads((ROOT / "docs/evidence/dh-rsa-quantum-phase-kickback-20261130.json").read_text())
    assert catalogue.build(full) == json.loads(catalogue.PATH.read_text())
    for scheme, version in (("teaching-dh-kem", "7"), ("rsa-kem", "4"), ("rsa-kem", "5")):
        adapter = registry.adapter_for(scheme, version)
        row = catalogue.for_release(scheme, version, expected_manifests=adapter.manifests())
        assert len(row["estimates"]) == 50
        assert row["models"][0]["status"] == "candidate-for-review"
        assert row["models"][0]["unit"] == "log2 Toffoli gates"
        if version == "5":
            assert row["premise_ids"] == ["key-generation-validity"]
        manifests = deepcopy(adapter.manifests())
        manifests[0]["name"] = "A changed manifest"
        with pytest.raises(ValueError, match="exact registered profiles"):
            catalogue.for_release(scheme, version, expected_manifests=manifests)
    assert catalogue.for_release("rsa-kem", "future") is None


def attach(hosted, *, bad_hash=False):
    _, owner, reviewer, _, manifest, _, explanation = hosted
    row = catalogue.for_release("rsa-kem", registry.CURRENT["rsa-kem"])
    note = content()
    note["statements"] = [{"id": name, "label": "Q-" + str(index), "title": "Fixture quantum premise",
        "definition": "An explicitly illustrative quantum premise."} for index, name in enumerate(row["premise_ids"], 1)]
    note["sections"] = [{"id": "attack", "title": "Quantum attack", "body": "An illustrative test proof."}]
    note["arguments"] = [{"id": "quantum-recovery", "title": "Quantum bound", "conclusion": "The test claim.",
        "scope": "A test fixture, not independent scientific approval.",
        "status": "conditional" if row["premise_ids"] else "unconditional",
        "section_id": "attack", "dependencies": [{"statement": {"statement_id": name},
            "configuration_ids": [p["profile_id"] for p in row["estimates"]]}
            for name in row["premise_ids"]]}]
    note["extensions"]["quantum_analysis_sha256"] = "0" * 64 if bad_hash else row["analysis_sha256"]
    created = create(owner, note)
    pin = {key: created[key] for key in ("id", "revision", "content_sha256")}
    value = binding(explanation)
    value["releases"][0]["graph_models"][row["models"][0]["id"]] = {
        "note": pin, "metric": "quantum", "kind": "quantum-gate-upper-bound",
        "section_id": "attack", "argument_id": "quantum-recovery"}
    manifest.write_text(json.dumps(value))
    return created, note


def test_quantum_curve_requires_published_exact_note_and_survives_later_removal(hosted):
    _, owner, reviewer, reader, _, _, _ = hosted
    assert "quantum_attack_comparison" not in reader.client.get(binding_url()).json()
    first, draft = attach(hosted)
    assert owner.client.get(binding_url()).status_code == 404
    publish(owner, reviewer, first)
    response = reader.client.get(binding_url())
    assert response.status_code == 200, response.text
    packet = response.json()
    assert len(packet["quantum_attack_comparison"]["estimates"]) == 50
    assert packet["scientific_adoption"] is False
    identifier = packet["quantum_attack_comparison"]["models"][0]["id"]
    assert packet["graph_models"][identifier]["source"]["revision"] == first["revision"]
    # A later published rewrite removes every graph section and argument.
    newer = content()
    second = revise(owner, first, newer)
    publish(owner, reviewer, second)
    assert reader.client.get(binding_url()).json() == packet
    assert withdraw(reviewer, first).status_code == 200
    assert reader.client.get(binding_url()).status_code == 404


def test_quantum_curve_rejects_note_that_does_not_pin_its_analysis(hosted):
    _, owner, reviewer, reader, _, _, _ = hosted
    first, _ = attach(hosted, bad_hash=True)
    publish(owner, reviewer, first)
    assert reader.client.get(binding_url()).status_code == 404
