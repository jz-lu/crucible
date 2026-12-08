"""Password identity lookup: existing handles or exact verified mailboxes only."""
import re

from pydantic import Field, field_validator
from sqlalchemy import select

from . import beta_access
from .db import User
from .schemas import Input


class LoginIdentifier(Input):
    # Retain the wire key for old clients; registration still uses Credentials.
    handle: str = Field(min_length=3, max_length=254)

    @field_validator('handle')
    @classmethod
    def normalize(cls, value):
        value = value.strip()
        if '@' in value:
            return beta_access.normalize_email(value)
        if not re.fullmatch(r'[A-Za-z0-9_]{3,32}', value):
            raise ValueError('Enter your email address or Crucible username.')
        return value.lower()


class LoginCredentials(LoginIdentifier):
    password: str = Field(min_length=12, max_length=128)


def user_query(identifier):
    if '@' in identifier:
        return select(User).join(beta_access.VerifiedMailbox,
            beta_access.VerifiedMailbox.user_id == User.id).where(beta_access.VerifiedMailbox.email == identifier)
    return select(User).where(User.handle == identifier)
