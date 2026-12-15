"""Immutable curated-note generation, separate from HTTP provenance readers."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from scripts import build_display_notes as builder
from crucible import notebook, registry

ROOT = Path(__file__).resolve().parents[1]


def content(body="An explicit local claim."):
    return {
        "title": "A test note", "claim": "The test records a precise change.",
        "conditions": "Isolated fixture; no scientific authority.", "body": body,
        "tags": [], "kind": "test", "references": [], "artifacts": [],
        "extensions": {"display_evidence": {"generator": builder.GENERATOR}},
    }


def test_append_is_idempotent_and_preserves_earlier_revision():
    workspace = {"format": "crucible-theory-local-v1", "notes": [], "views": []}
    first = builder.append_revision(workspace, "fixture", content(), now=10)
    original = deepcopy(first)
    assert builder.append_revision(workspace, "fixture", content(), now=20) is first
    second = builder.append_revision(workspace, "fixture", content("A revised explicit claim."), now=30)
    assert workspace["notes"][0]["revisions"][0] == original
    assert second["revision"] == 2 and second["createdAt"] == 30
    assert builder.content_hash(first) != builder.content_hash(second)
    copied = {**first, "revision": 99, "createdAt": 999}
    assert builder.content_hash(copied) == builder.content_hash(first)


def test_existing_unrelated_identity_is_never_adopted():
    old = {"id": "fixture", "revisions": [{"revision": 1, "createdAt": 1, **content()}]}
    old["revisions"][0]["extensions"] = {"authored": True}
    workspace = {"notes": [old]}
    before = deepcopy(workspace)
    with pytest.raises(ValueError, match="collision"):
        builder.append_revision(workspace, "fixture", content(), now=10)
    assert workspace == before


def test_rebuilding_an_exact_source_does_not_replace_its_later_authored_dossier():
    workspace = {"notes": []}
    original = builder.append_revision(workspace, "fixture", content(), now=10)
    dossier = builder.append_revision(workspace, "fixture", content("A later authored dossier."), now=20)
    before = deepcopy(workspace)
    assert builder.append_revision(workspace, "fixture", content(), now=30) is original
    assert workspace == before and workspace["notes"][0]["revisions"][-1] is dossier
    changed = builder.append_revision(workspace, "fixture", content("New source evidence."), now=40)
    assert changed["revision"] == 3 and changed["createdAt"] == 40
    assert workspace["notes"][0]["revisions"][:2] == before["notes"][0]["revisions"]


def test_profile_projection_preserves_absence_null_and_exact_large_integers():
    profiles = [{"id": "a", "parameters": {"p": 2**90}, "stage_context": None},
                {"id": "b", "parameters": {"p": 2**90}}]
    projected = builder.profile_projection(profiles, {"a": {}, "b": {}})
    assert builder.expand_profiles(projected) == profiles
    portable = builder.portable_numbers(projected)
    restored = builder.expand_profiles(portable)
    assert restored[0]["parameters"]["p"] == {"integer_decimal": str(2**90)}
    assert "stage_context" not in restored[1]


def test_every_archived_snapshot_is_exact_and_current_scheme_bindings_survive():
    workspace = json.loads((ROOT / "web/map/notes.json").read_text())
    catalogue = json.loads((ROOT / "web/map/catalogue.json").read_text())
    generated, copied_catalogue, bindings = builder.generate(workspace, catalogue, now=1)
    assert generated == workspace  # No timestamp-induced revisions on a repeat.
    assert copied_catalogue == catalogue
    assert bindings == json.loads((ROOT / "crucible/data/display_note_bindings.json").read_text())
    assert len(bindings["releases"]) == 8
    assert builder.digest(bindings["releases"]) == builder.ARCHIVED_RELEASES_SHA256
    notes = {"curated:" + note["id"]: note for note in generated["notes"]}
    for binding in bindings["releases"]:
        revision = notes[binding["note"]["id"]]["revisions"][binding["note"]["revision"] - 1]
        snapshot_path = ROOT / "crucible/data/display_evidence" / binding["snapshot_file"]
        raw = snapshot_path.read_bytes()
        assert builder.digest(json.loads(raw)) == binding["evidence_sha256"]
        assert builder.canonical(json.loads(raw)) == raw
        assert "snapshot" not in revision["extensions"]["display_evidence"]
        assert len(revision["body"]) < 40000
        snapshot = json.loads(raw)
        for claim in snapshot["assumption_sheet"]["claims"]:
            assert claim["precise_statement"] in revision["body"]
            assert claim["scope"] in revision["body"]
        assert binding["timing_report_sha256"] == builder.digest(snapshot["timing_report"])
    assert len((json.dumps(generated, ensure_ascii=False, indent=2) + "\n").encode()) < notebook.MAX_CURATED_BYTES


def test_check_mode_does_not_write(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("--check attempted a file mutation")
    monkeypatch.setattr(Path, "write_text", forbidden)
    monkeypatch.setattr(builder, "source_snapshot", forbidden)
    builder.build(check=True)
    builder.build(check=True, guide_only=True)


def test_no_historical_note_or_local_build_can_stand_in_for_a_current_scheme():
    workspace = json.loads((ROOT / "web/map/notes.json").read_text())
    bindings = json.loads((ROOT / "crucible/data/display_note_bindings.json").read_text())
    presentations = json.loads((ROOT / "crucible/data/scheme_note_bindings.json").read_text())
    builder.check_release_pins(workspace, bindings, presentations)
    current = next(item for item in presentations["releases"]
                   if item["scheme_id"] == "rsa-kem" and item["version"] == registry.CURRENT["rsa-kem"])
    # The previous RSA release remains available. It cannot fill a current gap.
    without = deepcopy(presentations)
    without["releases"].remove(current)
    with pytest.raises(ValueError, match="Missing current scheme"):
        builder.check_release_pins(workspace, bindings, without)
    current["note"] = {k: bindings["releases"][0]["note"][k] for k in current["note"]}
    with pytest.raises(ValueError, match="archived compilation"):
        builder.check_release_pins(workspace, bindings, presentations)
    bindings["releases"].pop()
    with pytest.raises(ValueError, match="archived display"):
        builder.check_release_pins(workspace, bindings, presentations)


def test_previous_edition_of_same_scheme_cannot_fill_current_release():
    workspace = json.loads((ROOT / "web/map/notes.json").read_text())
    bindings = json.loads((ROOT / "crucible/data/display_note_bindings.json").read_text())
    presentations = json.loads((ROOT / "crucible/data/scheme_note_bindings.json").read_text())
    editions = {row["version"]: row for row in presentations["releases"] if row["scheme_id"] == "hqc"}
    editions[registry.CURRENT["hqc"]]["note"] = editions["modeled-research-v3"]["note"]
    with pytest.raises(ValueError, match="different release"):
        builder.check_release_pins(workspace, bindings, presentations)


def test_contributor_examples_parse_with_the_shipped_cli():
    import re
    import shlex
    from scripts import crucible_cli

    parser = crucible_cli.parser()
    for path in ("README.md", "docs/agent-workflow.txt", "docs/bounties.txt",
                 "docs/attack-source-options.txt", "docs/proposal-guide.txt"):
        examples = []
        for line in (ROOT / path).read_text().replace("\\\n", " ").splitlines():
            command = re.match(r"^\s*python3? \S*crucible_cli\.py (.+)$", line)
            if command:
                examples.append(command[1])
            elif path == "docs/proposal-guide.txt" and line.startswith(("  notebook ", "  proposal ")):
                examples.append(line.strip())
        assert examples, path
        for example in examples:
            # Only parse the examples. Do not connect, save files or run commands.
            args = shlex.split(example)
            parser.parse_args(["1" if token in {"N", "V"} else token for token in args])
        if path in {"README.md", "docs/agent-workflow.txt", "docs/proposal-guide.txt"}:
            publish = next(i for i, line in enumerate(examples) if line.startswith("notebook request-publication "))
            submit = next(i for i, line in enumerate(examples) if line.startswith("proposal submit-note "))
            assert publish < submit, path


def test_guide_refresh_preserves_release_evidence_history_and_editorial_selection():
    workspace = json.loads((ROOT / "web/map/notes.json").read_text())
    bindings = json.loads((ROOT / "crucible/data/display_note_bindings.json").read_text())
    original, original_bindings = deepcopy(workspace), deepcopy(bindings)
    updated, refreshed = builder.generate_guide(workspace, bindings, now=1)
    assert workspace == original and bindings == original_bindings
    assert updated == workspace and refreshed == bindings
    assert refreshed["releases"] == original_bindings["releases"]
    assert updated["extensions"] == original["extensions"]
    guide = next(note for note in updated["notes"] if note["id"] == "proposal-advice")
    assert "ai-written" in guide["revisions"][-1]["tags"]
    assert guide["revisions"][-1]["sections"] == json.loads((ROOT / "docs/proposal-guide-sections.json").read_text())
    assert guide["revisions"][-1]["body"] == (ROOT / "docs/proposal-guide.txt").read_text()


def test_proposal_advice_covers_process_and_content_changes_with_a_distinct_kem_path():
    snapshot = builder.guide_snapshot()
    note = builder.note_content(snapshot, [], guide=True)
    assert note["body"] == (ROOT / "docs/proposal-guide.txt").read_text()
    for label in ("Pipeline or process change", "Content or visualization change",
                  "Scheme proposal", "Enable challenge scoring"):
        assert label in note["body"]
    assert "KEM scheme-proposal path" in note["body"]
    assert "correctness.justification" in note["body"]
    assert "tier_design.parameter_selection" in note["body"]
    assert "not points merely for writing a note" in note["body"]
    assert "pipeline or process changes" in note["claim"]
    assert "recommendation does not itself publish, activate or award" in note["claim"]
    assert "Reconsidering and retracting proposals" in note["body"]
    assert "explicitly retract" in note["claim"]
    assert "Criticism cannot automatically retract" in note["body"]
    # Publication applies to the reviewed revision; new drafts stay private.
    assert "need separate publication approval" in note["body"]
    assert "Private participant sharing is retired" in note["body"]
    assert "standalone technical_review request is retired" in note["body"]
    assert "grant notebook bearer access" in note["body"]


def test_readme_tracks_release_levels_participation_and_points():
    from crucible import challenge_safety, config, scoring

    text = (ROOT / "README.md").read_text()
    table = text.split("## Challenge stages and the included KEMs", 1)[1].split("## Development", 1)[0]
    actual = [line.split("|")[2:5] for line in table.splitlines() if line.startswith("| ") and "`" in line]
    public = set(config.approved_beta_releases())
    runtime = json.loads((ROOT / "deploy/release-runtime.json").read_text())
    profiles = {(row["scheme_id"], row["version"]): row["profiles"] for row in runtime["releases"]}
    expected = set()
    for scheme, version in registry.CURRENT.items():
        key = f"{scheme}@{version}"
        status = ("Retired" if scheme in challenge_safety.RETIRED_SCHEMES else
                  "Paused" if scheme in challenge_safety.PAUSED_SCHEMES else "Open")
        if status == "Open":
            assert key in public
        expected.add((f"`{key}`", str(profiles[scheme, version]), status))
    assert len(actual) == len(expected)
    assert {tuple(cell.strip() for cell in row) for row in actual} == expected
    assert f"{len(expected)} current releases with {sum(int(r[1]) for r in expected)} settings" in text
    assert f"earns {scoring.FRONTIER_POINTS} points" in text
    assert f"docs/scoring-{scoring.POLICY_ID.rsplit('-', 1)[1]}.txt" in text
    assert "proposal submit --path" not in text
    assert "proposal submit-note NOTE_UUID --revision N --sha256 NOTE_SHA256 --json" in text
