"""Invitation protocol compatibility across the old, bridge and final images."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from crucible import beta_access as beta, invitations
from crucible.config import Settings, load_settings
from crucible.security import token_hash
from test_beta_invitations import beta_system
from test_beta_signup_links import create, claim


def test_bridge_reads_v2_invitation_created_by_final(beta_system):
    system=beta_system
    link,token,_=create(system)
    old=claim(system,token)
    with system.db.transaction(write=True) as session:
        row=session.scalar(select(beta.BetaInvitation).where(beta.BetaInvitation.token_hash==token_hash(old)))
        future=beta._signup_token(system.settings,'signup-recipient-v2',
            link['id']+'\0'+row.id+'\0'+row.email,'cri_')
        row.token_hash=token_hash(future)
        row.send_count=2;row.failed_attempts=1
        deadline=row.expires_at
    assert claim(system,token)==future
    with system.db.transaction() as session:
        row=beta.validate_registration_invitation(session,future,system.now[0])
        assert invitations.invitation_token(session,system.settings,row)==future
        assert (row.send_count,row.failed_attempts,row.expires_at)==(2,1,deadline)
        assert session.get(beta.BetaMembership,system.users['alice']) is None


def test_bridge_keeps_legacy_issuance_until_old_replicas_retire(beta_system):
    system=beta_system
    link,token,_=create(system)
    issued=claim(system,token)
    expected=beta._signup_token(system.settings,'signup-recipient',link['id']+'\0alice@example.org','cri_')
    assert issued==expected
    system.settings.registration_rollout_compatibility=True
    assert claim(system,token)==issued


def test_phase_a_issuance_and_retry_cross_compatibility_replicas(beta_system):
    system=beta_system
    link,token,_=create(system)
    active=SimpleNamespace(**vars(system.settings),registration_rollout_compatibility=True)
    with system.db.transaction(write=True) as session:
        row,url=beta.signup_invitation(session,active,token,'alice@example.org',system.now[0])
        issued=url.split('token=',1)[1]
        expected=beta._signup_token(active,'signup-recipient-v2',link['id']+'\0'+row.id+'\0'+row.email,'cri_')
        assert issued==expected
    # A pre-activation bridge replica still understands a v2 row from its peer.
    assert claim(system,token)==issued
    with system.db.transaction() as session:
        row=beta.validate_registration_invitation(session,issued,system.now[0])
        assert invitations.invitation_token(session,system.settings,row)==issued
        assert row.redeemed_at is None and row.send_count==row.failed_attempts==0


def test_bridge_setting_defaults_off_and_requires_literal_boolean(monkeypatch,tmp_path):
    assert Settings('sqlite://',b'b'*32).registration_rollout_compatibility is False
    with pytest.raises(RuntimeError):
        Settings('sqlite://',b'b'*32,registration_rollout_compatibility='true')
    monkeypatch.setenv('CRUCIBLE_ENV','development')
    monkeypatch.setenv('CRUCIBLE_DATA_DIR',str(tmp_path))
    monkeypatch.setenv('DATABASE_URL','sqlite://')
    monkeypatch.setenv('CRUCIBLE_REGISTRATION_ROLLOUT_COMPATIBILITY','yes')
    with pytest.raises(RuntimeError,match='CRUCIBLE_REGISTRATION_ROLLOUT_COMPATIBILITY'):
        load_settings()
