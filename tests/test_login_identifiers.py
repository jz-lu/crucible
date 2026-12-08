"""Email is an alias only after it has been independently verified."""
from pathlib import Path

import pytest
from sqlalchemy import select

from crucible import beta_access as beta, password_recovery
from crucible.db import User
from test_api import Actor
from test_password_recovery import system

PASSWORD='correct horse battery staple'


@pytest.mark.parametrize('identifier',['existing_researcher','Existing_Researcher',
    'verified@example.org',' verified@EXAMPLE.ORG '])
def test_verified_email_and_username_sign_in_to_same_account(system,identifier):
    app,owner,visitor,user_id,*_=system
    result=visitor.post('/api/auth/login',{'handle':identifier,'password':PASSWORD})
    assert result.status_code==200,result.text
    assert result.json()['user']['id']==user_id
    with app.state.db.transaction() as session:
        assert len(session.scalars(select(User)).all())==1


def test_invited_or_unverified_email_does_not_authenticate_or_disclose_an_account(system):
    app,owner,visitor,user_id,clock,settings=system
    with app.state.db.transaction(write=True) as session:
        beta.create_invitation(session,settings,'unfinished@example.org',clock[0])
    for identifier in ['unfinished@example.org','unknown@example.org','other_name','Verified@example.org']:
        response=visitor.post('/api/auth/login',{'handle':identifier,'password':PASSWORD})
        assert response.status_code==401
        assert response.json()['detail']=='Email, username or password is incorrect.'
    # A verified mailbox is not a passwordless sign-in credential.
    assert visitor.post('/api/auth/login',{'handle':'verified@example.org','password':'wrong password longer'}).status_code==401


def test_recovery_by_verified_email_is_generic_and_shares_username_cooldown(system):
    app,owner,visitor,user_id,clock,settings=system
    for identifier in ['verified@example.org','existing_researcher','unknown@example.org']:
        result=visitor.post('/api/auth/password/reset/start',{'handle':identifier})
        assert result.status_code==200 and result.json()==password_recovery.GENERIC_RESULT
    assert len(list(Path(settings.mail_outbox_dir).glob('*.eml')))==1


def test_suspension_cannot_be_bypassed_by_switching_identifiers(system):
    app,owner,visitor,user_id,clock,settings=system
    with app.state.db.transaction(write=True) as session:
        beta.set_suspension(session,user_id,True,clock[0])
    for identifier in ['verified@example.org','existing_researcher']:
        assert visitor.post('/api/auth/login',{'handle':identifier,'password':PASSWORD}).status_code==403
        assert visitor.post('/api/auth/password/reset/start',{'handle':identifier}).json()==password_recovery.GENERIC_RESULT
    assert not list(Path(settings.mail_outbox_dir).glob('*.eml'))


@pytest.mark.parametrize('identifier',['a','two words','x\n@example.org','a@nodot','a..b@example.org'])
def test_invalid_identifier_rejected_without_account_creation(system,identifier):
    app,owner,visitor,*_=system
    assert visitor.post('/api/auth/login',{'handle':identifier,'password':PASSWORD}).status_code==422
    assert visitor.post('/api/auth/password/reset/start',{'handle':identifier}).status_code==422
    with app.state.db.transaction() as session:
        assert len(session.scalars(select(User)).all())==1
