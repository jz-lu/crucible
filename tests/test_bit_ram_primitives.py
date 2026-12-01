"""Reproduce the separate bit-algorithm evidence, not just macro sums."""
import json
from pathlib import Path

import pytest

from scripts import check_attack_account_profiles, check_bit_ram_primitives

ROOT = Path(__file__).resolve().parents[1]


def test_primitive_evidence_replays():
    saved = json.loads((ROOT/'docs/evidence/bit-ram-primitives-20261130.json').read_text())
    assert check_bit_ram_primitives.check() == saved


def test_profile_substitutions_replay():
    saved = json.loads((ROOT/'docs/evidence/attack-account-profiles-20261130.json').read_text())
    assert check_attack_account_profiles.check() == saved


def test_checker_rejects_an_underbudget_primitive(monkeypatch):
    monkeypatch.setattr(check_bit_ram_primitives.budget, 'mul_bits', lambda width: 1)
    with pytest.raises(AssertionError, match='budget exceeded'):
        check_bit_ram_primitives.check()
