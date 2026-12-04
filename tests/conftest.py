"""Explicit synthetic lifecycle fixtures; never an application policy bypass."""
import pytest


@pytest.fixture
def allow_synthetic_challenges(monkeypatch):
    """Retain isolated generation/receipt regressions for historical families.

    Not autouse. Production and ordinary development always enforce policy;
    test_challenge_safety independently exercises that policy without this fixture.
    """
    from crucible import challenge_safety
    monkeypatch.setattr(challenge_safety, 'LOCKED_SCHEMES', frozenset())
