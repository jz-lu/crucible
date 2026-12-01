"""The two candidate notes must retain their exact mathematical dependencies."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from crucible import notebook, note_sections


ROOT = Path(__file__).resolve().parents[1]


def content(name):
    return json.loads((ROOT / f"docs/examples/{name}-quantum-note.json").read_text())


def test_separate_notes_preserve_their_evidence_identities():
    for name in ("arithmetic", "dh", "rsa"):
        note = content(name)
        assert notebook.NoteContent.model_validate(note).model_dump() == note
        assert note["extensions"]["curve_status"] == "candidate-not-adopted"
        for artifact in note["artifacts"]:
            assert hashlib.sha256((ROOT / artifact["path"]).read_bytes()).hexdigest() == artifact["sha256"]


def test_rsa_reuses_exact_shared_passages_without_silently_following_edits():
    shared, rsa = content("arithmetic"), content("rsa")
    dependency = next(ref for ref in rsa["references"] if ref["relation"] == "uses")
    pin = parse_qs(urlsplit(dependency["url"]).fragment.split("?", 1)[1])
    assert pin["sha256"] == [notebook._hash(shared)]
    assert int(pin["revision"][0]) > 0
    used = set()
    for url in re.findall(r"\]\((/\#notebook\?[^)]+)\)", rsa["body"]):
        target = parse_qs(urlsplit(url).fragment.split("?", 1)[1])
        if target.get("note") != pin["note"] or "passage" not in target:
            continue
        assert all(target[key] == pin[key] for key in ("note", "revision", "sha256"))
        resolved = note_sections.resolve_passage(shared, target["passage"][0])
        used.add(resolved["title"])
        assert resolved["definition"].startswith("## " + resolved["title"])
    assert used == {
        "Computation model", "Clean arithmetic on valid residues",
        "Preparing a reusable phase gradient", "Fourier precision and reconstruction",
        "Simultaneous resource census", "Classical control and memory",
    }


def test_frozen_quantum_catalogue_matches_current_sources_and_exact_profiles():
    from scripts.check_quantum_accounts import check
    saved = json.loads((ROOT / "docs/evidence/dh-rsa-quantum-candidates-20261130.json").read_text())
    assert check() == saved


def test_tighter_catalogue_matches_current_sources_and_exact_profiles():
    from scripts.check_quantum_efficient import EVIDENCE, check
    assert check() == json.loads(EVIDENCE.read_text())
