"""Mandatory final-image execution of every exact code-family worker."""
import json
import platform

import pytest

from crucible import code_hqc_v4 as hqc, code_mceliece_v2 as mc


@pytest.mark.parametrize('module,level', [(hqc,n) for n in range(1,68)]+[(mc,n) for n in range(1,64)])
def test_exact_installed_code_generator_once(module,level):
    assert (platform.system(),platform.machine())==('Linux','x86_64')
    identifier=module.profile_for_size(level)
    module.verify_artifact(identifier)
    result=module.generate(identifier)
    manifest=module.get_manifest(identifier)
    assert result.diagnostics['shared_secret_matches'] is True
    assert result.diagnostics['honest_trials']==1
    assert len(result.target)==32
    assert len(bytes.fromhex(result.public['public_key']))==manifest['encoding']['public_key_bytes']
    assert len(bytes.fromhex(result.public['ciphertext']))==manifest['encoding']['ciphertext_bytes']
    assert result.public['parameters']==manifest['parameters']
    assert result.public['artifact_sha256']==manifest['implementation']['artifact_sha256']
    assert result.target.hex() not in json.dumps(result.public)+repr(result)


@pytest.fixture(params=[hqc, mc], ids=["hqc67", "mceliece63"])
def hosted_code(request, tmp_path):
    """Real production admission settings in an isolated disposable database."""
    assert (platform.system(), platform.machine()) == ('Linux', 'x86_64')
    adapter = request.param
    from crucible import beta_access
    from crucible.app import create_app
    from crucible.config import Settings, approved_beta_releases
    from test_note_presentations import Actor, ORIGIN
    from test_people import add_user
    settings = Settings(f'sqlite:///{tmp_path / "code-native.db"}', b'c'*32,
        production=True, access_mode='beta', origins=(ORIGIN,), rate_limits=False,
        beta_releases=approved_beta_releases())
    app = create_app(settings, clock=lambda: 3600600.0, initialize=True)
    identifier = add_user(app, 'native-code')
    with app.state.db.transaction(write=True) as session:
        beta_access.set_membership(session, identifier, 'active', app.state.clock())
    actor = Actor(app, identifier)
    try:
        yield app, actor, adapter
    finally:
        actor.client.close()
        app.state.db.engine.dispose()


def test_hosted_code_pause_blocks_issuance_before_a_draw(hosted_code, monkeypatch):
    from sqlalchemy import func, select
    from crucible import generation
    from crucible.db import Challenge
    app, actor, adapter = hosted_code
    monkeypatch.setattr(adapter, 'generate', lambda *_: pytest.fail('A paused generator ran'))
    selection = {'scheme_id': adapter.SCHEME_ID, 'instance_size': 1}
    assert actor.post('/api/challenges', selection).status_code == 403
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Challenge)) == 0
        assert session.scalar(select(func.count()).select_from(generation.GenerationAttempt)) == 0


@pytest.fixture
def resumed_code(hosted_code, monkeypatch):
    # Exercise the unchanged native lifecycle on a disposable database after
    # lifting just this family's participation pause. Keep all other gates.
    from crucible import challenge_safety
    family = hosted_code[2].SCHEME_ID
    assert family in challenge_safety.PAUSED_SCHEMES
    monkeypatch.setattr(challenge_safety, 'LOCKED_SCHEMES', challenge_safety.LOCKED_SCHEMES - {family})
    return hosted_code


def test_hosted_code_release_issues_one_real_draw_with_only_exact_public_bytes(resumed_code, monkeypatch):
    from sqlalchemy import func, select
    from crucible import generation, registry
    from crucible.db import AdapterVersion, Challenge, ProfileIncident
    app, actor, adapter = resumed_code
    assert registry.CURRENT[adapter.SCHEME_ID] == adapter.SCHEME_VERSION
    manifest = adapter.get_manifest(adapter.profile_for_size(1))
    actual, draws = adapter.generate, []
    def observe(profile_id):
        result = actual(profile_id)
        draws.append(result)
        return result
    monkeypatch.setattr(adapter, 'generate', observe)
    old_version = ('modeled-research-v3' if adapter is hqc else 'length-research-v1')
    old_manifest = registry.adapter_for(adapter.SCHEME_ID, old_version).manifests()[0]
    old_profile = old_manifest['id']
    from crucible.app import generation_admission
    assert generation_admission(app.state.settings, old_manifest,
        current_version=adapter.SCHEME_VERSION) == {'admitted': False, 'reason': 'archived_release'}
    for body, status in [
        ({'scheme_id': adapter.SCHEME_ID, 'instance_size': 0}, 422),
        ({'scheme_id': adapter.SCHEME_ID, 'instance_size': len(adapter.manifests()) + 1}, 404),
        ({'scheme_id': adapter.SCHEME_ID, 'scheme_version': adapter.SCHEME_VERSION,
          'profile_id': old_profile}, 404),
        ({'scheme_id': adapter.SCHEME_ID, 'scheme_version': old_version,
          'profile_id': old_profile}, 409),
    ]:
        assert actor.post('/api/challenges', body).status_code == status
    assert draws == []
    # Exercise default selection of the newly current release, not a forced
    # version or a replacement generator.
    request = {'scheme_id': adapter.SCHEME_ID, 'instance_size': 1}
    response = actor.post('/api/challenges', request)
    assert response.status_code == 200, response.text
    challenge = response.json()['challenge']
    assert challenge['scheme_version'] == adapter.SCHEME_VERSION and challenge['scoring_eligible']
    downloaded = actor.client.get(challenge['download_url'])
    assert downloaded.status_code == 200
    assert len(draws) == 1 and draws[0].diagnostics['shared_secret_matches'] is True
    package = downloaded.json()
    assert package['format'] == 'crucible-challenge-v1'
    assert package['scheme_manifest'] == manifest
    assert package['challenge'] == challenge
    assert (challenge['scheme_id'], challenge['scheme_version'], challenge['profile_id']) == (
        adapter.SCHEME_ID, adapter.SCHEME_VERSION, manifest['id'])
    assert challenge['public'] == package['challenge']['public'] == draws[0].public
    for name in ('public_key', 'ciphertext'):
        assert len(bytes.fromhex(challenge['public'][name])) == manifest['encoding'][name+'_bytes']
    assert draws[0].target.hex() not in response.text + downloaded.text
    assert not {'target', 'answer', 'private_key', 'secret_key'} & challenge['public'].keys()
    duplicate = actor.post('/api/challenges', request)
    assert duplicate.status_code == 200 and duplicate.json()['challenge']['id'] == challenge['id']
    assert len(draws) == 1
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Challenge)) == 1
        assert session.scalar(select(func.count()).select_from(ProfileIncident)) == 0
        attempt, = session.scalars(select(generation.GenerationAttempt)).all()
        assert (attempt.outcome, attempt.disposition) == ('agreement', 'issued')
        baseline = session.get(AdapterVersion, (adapter.SCHEME_ID, adapter.SCHEME_VERSION))
        assert (baseline.source_sha256, baseline.artifact_sha256) == (
            manifest['implementation']['source_sha256'], manifest['implementation']['artifact_sha256'])


@pytest.mark.parametrize('failure', ['disagreement', 'resource-limit', 'implementation-fault'])
def test_hosted_code_failure_never_silently_retries_or_issues(resumed_code, monkeypatch, failure):
    from dataclasses import replace
    from sqlalchemy import func, select
    from crucible import code_generators, generation
    from crucible.db import Challenge, ProfileIncident
    app, actor, adapter = resumed_code
    actual, draws = adapter.generate, []
    def one_draw_then_fault(profile_id):
        result = actual(profile_id)  # Exact installed worker, never a substitute generator.
        draws.append(result)
        if failure == 'resource-limit':
            raise code_generators.GenerationLimit('Synthetic post-draw resource-limit fixture')
        if failure == 'implementation-fault':
            raise code_generators.Unavailable('Synthetic post-draw implementation-fault fixture')
        return replace(result, diagnostics={**result.diagnostics, 'shared_secret_matches': False})
    monkeypatch.setattr(adapter, 'generate', one_draw_then_fault)
    request = {'scheme_id': adapter.SCHEME_ID, 'scheme_version': adapter.SCHEME_VERSION,
               'profile_id': adapter.profile_for_size(1)}
    response = actor.post('/api/challenges', request)
    assert response.status_code == 503
    assert len(draws) == 1 and draws[0].target.hex() not in response.text
    expected = {'disagreement': ('agreement_failure_under_review', 'quarantined'),
                'resource-limit': ('generation_abort', 'unissued'),
                'implementation-fault': ('implementation_fault', 'unissued')}[failure]
    with app.state.db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Challenge)) == 0
        attempt, = session.scalars(select(generation.GenerationAttempt)).all()
        assert (attempt.outcome, attempt.disposition) == expected
        assert session.scalar(select(func.count()).select_from(ProfileIncident)) == (0 if failure == 'resource-limit' else 1)
    if failure != 'resource-limit':
        assert actor.post('/api/challenges', request).status_code == 503
        assert len(draws) == 1
