"""Release-image gate: actual curated bindings against the actual native runtime.

Run this suite in the reviewed Linux image with the candidate source installed.
It creates only a disposable test database, never imports fixture publications,
and never replaces registry manifests or bypasses implementation verification.
"""
import base64
from dataclasses import replace
import json
from pathlib import Path
from uuid import uuid4

from crucible import beta_access, notebook, registry
from crucible.app import create_app
from crucible.config import load_settings
from crucible.db import User
from test_note_presentations import Actor, ORIGIN

# Release checks are mounted at /tests, separately from the installed package.
ROOT = Path(notebook.__file__).resolve().parents[1]


def test_all_packaged_hosted_bindings_have_exact_context_and_native_accounts(tmp_path, monkeypatch):
    path = ROOT / "crucible/data/scheme_note_bindings.json"
    manifest = json.loads(path.read_text())
    # Keep the image's reviewed native-worker paths. Isolate only application
    # service settings; clearing every CRUCIBLE_* variable breaks native builds.
    for name in ("OPENAI_API_KEY", "CRUCIBLE_NOTE_PRESENTATION_BINDINGS", "CRUCIBLE_BETA_RELEASES",
                 "CRUCIBLE_GITHUB_CLIENT_ID", "CRUCIBLE_GITHUB_CLIENT_SECRET",
                 "CRUCIBLE_SMTP_USERNAME", "CRUCIBLE_SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"CRUCIBLE_MAIL_BACKEND":"disabled", "CRUCIBLE_GITHUB_ENABLED":"false",
                        "CRUCIBLE_PUBLICATION_SCREENING_MODE":"disabled",
                        "CRUCIBLE_PUBLICATION_SCREENING_WORKER":"false",
                        "CRUCIBLE_ALLOW_SELF_REVIEW":"false", "CRUCIBLE_LOCAL_NOTE_CORPUS_ONLY":"false",
                        "CRUCIBLE_REVIEWER_IDS":"", "CRUCIBLE_ACCESS_ADMIN_IDS":""}.items():
        monkeypatch.setenv(name,value)
    monkeypatch.setenv("CRUCIBLE_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://native-check-only.invalid/test")
    monkeypatch.setenv("CRUCIBLE_SECRET", base64.b64encode(b"t" * 32).decode())
    monkeypatch.setenv("CRUCIBLE_ORIGIN", ORIGIN)
    # Exercise production defaults, then use only a disposable local database.
    settings = replace(load_settings(), rate_limits=False,
                       database_url=f"sqlite:///{tmp_path / 'read-only-release-check.db'}")
    assert settings.note_presentation_bindings_path == str(path)
    app = create_app(settings, clock=lambda: 3600600.0, initialize=True)
    try:
        identifier = str(uuid4())
        with app.state.db.transaction(write=True) as session:
            session.add(User(id=identifier, handle="release-check-reader", password_hash="unused-test-only", created_at=3600600.0))
            session.flush()
            beta_access.set_membership(session, identifier, "active", 3600600.0)
        reader = Actor(app, identifier)
        capabilities = reader.client.get("/api/session").json()["capabilities"]
        assert capabilities["curated_notes"] and capabilities["note_justifications"] and capabilities["ram_attack_comparison"]
        assert not capabilities["statement_workflow_trial"] and not capabilities["local_note_justifications"]
        assert not any(route.path.startswith("/api/notebook/statement-workflow") for route in app.routes)
        collection = {note["id"]: note for note in notebook.curated_collection()}
        # Exact candidate bindings remain readable without entering navigation
        # or changing the scientific_adoption flag checked for every response.
        assert len(manifest["releases"]) == 15
        ram_releases = {('dhkem-x25519', 'curve-compressed-v2'), ('rsa-kem', '4'),
                        ('rsa-kem', '5'), ('teaching-dh-kem', '7'),
                        ('csidh-kem', 'csidh-action-v1'), ('qfesta-kem', 'qfesta-split-v1')}
        canonical_scopes = {
            ('csidh-kem', 'csidh-action-v1'): {
                'profiles': 64,
                'model_id': 'csidh-classical-envelope-bit-ram-v1',
                'section_id': 'ram-csidh-envelope',
                'argument_id': 'ram-csidh-envelope',
                'dependencies': {
                    'ram-csidh-action-boundary': ('A-5', 64),
                    'ram-csidh-h-coll': ('A-6', 48),
                    'ram-csidh-grh-coverage': ('A-7', 5)},
            },
            ('qfesta-kem', 'qfesta-split-v1'): {
                'profiles': 32,
                'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                'section_id': 'ram-qfesta-mitm',
                'argument_id': 'ram-qfesta-mitm',
                'dependencies': {
                    'ram-qfesta-h-ta': ('A-5', 32),
                    'ram-qfesta-decoder-boundary': ('A-6', 32),
                    'ram-qfesta-h-sep': ('A-7', 21)},
            },
        }
        total = ram_total = 0
        for binding in manifest["releases"]:
            response = reader.client.get("/api/protocol/note-justifications", params={
                "scheme_id": binding["scheme_id"], "version": binding["version"]})
            assert response.status_code == 200, (binding["scheme_id"], response.text)
            packet = response.json()
            assert packet["note"] == binding["note"] and packet["scientific_adoption"] is False
            selected = next(r for r in collection[packet["note"]["id"]]["revisions"]
                            if r["revision"] == packet["note"]["revision"])
            assert selected["content_sha256"] == packet["note"]["content_sha256"]
            content = selected["content"]
            ram_notes = [model.get('note', binding['note']) for model in binding['graph_models'].values()
                         if model['metric'] == 'ram']
            # Literature estimates for the other schemes have no constructive
            # RAM account. Absence must remain explicit rather than fabricating
            # a curve to satisfy a blanket assumption about all bindings.
            assert bool(ram_notes) == ((binding['scheme_id'], binding['version']) in ram_releases)
            for pin in ram_notes:
                source = next(r for r in collection[pin['id']]['revisions'] if r['revision'] == pin['revision'])
                assert source['content_sha256'] == pin['content_sha256']
                assert packet["attack_comparison"]["analysis_sha256"] == source['content']["extensions"]["ram_analysis_sha256"]
            profiles = {m["id"] for m in registry.adapter_for(binding["scheme_id"], binding["version"]).manifests()}
            if ram_notes:
                assert {p["profile_id"] for p in packet["attack_comparison"]["estimates"]} == profiles
                expected = canonical_scopes.get((binding['scheme_id'], binding['version']))
                if expected:
                    assert len(profiles) == expected['profiles']
                    assert list(packet["graph_models"]) == [expected['model_id']]
                    model = packet["graph_models"][expected['model_id']]
                    assert model["section_id"] == expected['section_id']
                    assert model["argument"]["id"] == expected['argument_id']
                    assert model["argument"]["status"] == "conditional"
                    assert {use["statement"]["id"]: (use["statement"]["label"], len(use["configuration_ids"]))
                            for use in model["argument"]["dependencies"]} == expected['dependencies']
                    assert {card["id"]: (card["label"], len(card["profile_ids"]))
                            for card in model["assumptions"]} == expected['dependencies']
                ram_total += len(profiles)
            else:
                assert 'attack_comparison' not in packet
            total += len(profiles)
            for argument in [*packet["scheme_arguments"].values(),
                             *(model["argument"] for model in packet["graph_models"].values())]:
                assert argument["origin"] == "canonical" and argument["scientific_adoption"] is False
                assert "presentation" not in argument
                conclusion = argument.get('resolved_conclusion_statement')
                assert conclusion or argument.get('conclusion')
                statements = [*([conclusion] if conclusion else []), *(use["statement"] for use in argument["dependencies"])]
                for statement in statements:
                    pin = statement['source']
                    source = next(r for r in collection[pin['id']]['revisions'] if r['revision'] == pin['revision'])
                    assert source['content_sha256'] == pin['content_sha256'] and pin['statement'] == statement['id']
                    assert statement['definition'].strip()
                    assert any(s['id'] == statement['id'] for s in source['content']['statements'])
                    assert sum(section["body"].count("[[statement:" + statement["id"] + "]]")
                               for section in source['content']["sections"]) <= 1
        assert total == 683
        assert ram_total == 296
    finally:
        app.state.db.engine.dispose()
