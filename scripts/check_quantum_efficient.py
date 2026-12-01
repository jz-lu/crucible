#!/usr/bin/env python3
"""Freeze the tighter logical accounts, with exact source/profile identities.

Offline finite accounting checks; this does not run a large quantum attack,
independently review the mathematics, or change a hosted admission decision.
"""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import dh_v7, rsa_v4, rsa_v5
from crucible.attack_models import quantum_efficient as q
from crucible.attack_models import quantum as first

SOURCES = (
    "crucible/attack_models/quantum_efficient.py", "crucible/attack_models/quantum_inplace.py",
    "crucible/attack_models/quantum.py", "crucible/attack_models/quantum_arithmetic.py",
    "crucible/attack_models/common.py", "docs/quantum-phase-kickback-accounting.txt",
    "scripts/check_quantum_efficient.py", "tests/test_quantum_efficient.py",
    "tests/test_quantum_attack_accounts.py",
)
EVIDENCE = ROOT / "docs/evidence/dh-rsa-quantum-phase-kickback-20261130.json"


def check():
    rows = []
    for scheme, version, adapter in (("teaching-dh-kem", "7", dh_v7),
                                     ("rsa-kem", "4", rsa_v4), ("rsa-kem", "5", rsa_v5)):
        for profile in adapter.manifests():
            row = q.estimate(scheme, version, profile)
            plan = row["phase_plan"]
            e, b, t, o = (2 * plan["bootstrap_levels"], plan["gradient_bits"],
                          plan["phase_register_bits"], plan["operators"])
            assert Fraction(2 * e, 1 << (plan["bootstrap_repetitions"] // 512)) <= Fraction(1, 1024)
            assert Fraction(16 * o * t, 1 << b) <= Fraction(1, 256)  # 4*pi <16
            assert Fraction(o, 128) + Fraction(1, 256) < Fraction(1, 32)
            if scheme == "rsa-kem":
                p = Fraction(plan["per_trial_success_lower_bound"])
                assert Fraction(63, 64) * (1 - (1 - p) ** plan["attempts"]) > Fraction(1, 2)
            assert row["toffoli_gates"] == sum(row["toffoli_breakdown"].values())
            assert row["logical_gate_count"] == sum(row["logical_gate_counts"].values())
            assert row["quantum_operations"] == row["logical_gate_count"] + row["measurements"] + row["resets"]
            assert row["classical_bit_operations"] == sum(row["classical_breakdown"].values())
            assert row["profile_sha256"] == first.canonical_sha256(profile)
            assert row["model_sha256"] == first.canonical_sha256(q.MODEL)
            rows.append(row)
    assert len({(r["scheme_id"], r["version"], r["profile_id"]) for r in rows}) == len(rows)
    return {"format": "crucible-quantum-candidate-catalogue-v1", "model": q.MODEL,
            "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES},
            "scope": "Tighter analytical candidates with finite profile substitutions; no hosted adoption or large quantum execution.",
            "accounts": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = check()
    if args.check and json.loads(args.check.read_text()) != result:
        raise SystemExit("Tighter quantum artifact differs from current accounts or sources.")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"profiles_checked": len(result["accounts"]), "model_id": q.MODEL_ID,
                      "status": "candidate-for-review", "output": str(args.output) if args.output else None}))


if __name__ == "__main__":
    main()
