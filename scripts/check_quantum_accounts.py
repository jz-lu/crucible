#!/usr/bin/env python3
"""Regenerate exact-profile quantum candidate accounts; no live state or execution.

Run the separate quantum test suite for circuit/controller witnesses. This script
checks all profile substitutions and provenance, not mathematical truth by hash.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import dh_v7, rsa_v4, rsa_v5
from crucible.attack_models import quantum as q
from crucible.attack_models import classical


SOURCES = (
    "crucible/attack_models/quantum.py", "crucible/attack_models/quantum_arithmetic.py",
    "crucible/attack_models/common.py", "docs/quantum-attack-accounting.txt",
    "scripts/check_quantum_accounts.py", "tests/test_quantum_attack_accounts.py",
)


def check():
    rows = []
    for scheme, version, adapter in (("teaching-dh-kem", "7", dh_v7),
                                     ("rsa-kem", "4", rsa_v4), ("rsa-kem", "5", rsa_v5)):
        for profile in adapter.manifests():
            account = q.estimate(scheme, version, profile)
            phase = account["phase_plan"]
            estimates = 2 * phase["levels"] * phase["operators"]
            tail = Fraction(2 * estimates, 1 << (phase["repetitions_per_quadrature"] // 512))
            if tail > Fraction(1, 8):
                raise AssertionError("Insufficient measurement repetitions")
            if (account["quantum_operations"] != account["logical_gate_count"] + account["measurements"] + account["resets"]
                    or account["logical_gate_count"] != sum(account["logical_gate_counts"].values())):
                raise AssertionError("Incomplete quantum operation census")
            if scheme == "teaching-dh-kem" or version == "4":
                classical_account = classical.estimate(scheme, version, profile)
                if account["hash_input_bytes"] < classical_account["parameters"]["hash_input_bytes"]:
                    raise AssertionError("Transcript hash omitted bytes")
            n = int(profile["parameters"]["p"], 16).bit_length() if scheme == "teaching-dh-kem" else profile["parameter_bits"]
            if account["classical_register_width"] < 4 * (n + phase["levels"]):
                raise AssertionError("Undersized classical registers")
            rows.append(account)
    identities = {(row["scheme_id"], row["version"], row["profile_id"]) for row in rows}
    if len(identities) != len(rows):
        raise AssertionError("Repeated configuration")
    return {"format": "crucible-quantum-candidate-catalogue-v1", "model": q.MODEL,
            "source_sha256": {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in SOURCES},
            "scope": "Analytical candidates and finite profile substitutions; no hosted adoption or large quantum execution.",
            "accounts": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", type=Path, help="Compare an existing artifact with current sources and profiles")
    args = parser.parse_args()
    result = check()
    if args.check and json.loads(args.check.read_text()) != result:
        raise SystemExit("Quantum candidate artifact differs from current accounts or sources.")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"profiles_checked": len(result["accounts"]),
                      "model_id": q.MODEL_ID, "status": "candidate-for-review",
                      "output": str(args.output) if args.output else None}))


if __name__ == "__main__":
    main()
