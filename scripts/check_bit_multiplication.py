#!/usr/bin/env python3
"""Reproduce the fixed-register multiplication note, not a runtime benchmark."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models import bit_multiplication as mul, common


def check():
    checks = []
    rng = random.Random(20261130)
    for width in (1, 2, 3, 4, 5, 8, 16, 17, 31, 32, 33, 64, 128, 256):
        if width <= 5:
            cases = [(a, b) for a in range(1 << width) for b in range(1 << width)]
            selection = "all operand pairs"
        else:
            maximum = (1 << width) - 1
            edge = sorted({0, 1, 2, maximum, maximum - 1,
                           1 << (width // 2), (1 << (width // 2)) - 1,
                           maximum ^ ((1 << (width // 2)) - 1)})
            cases = [(a, b) for a in edge for b in edge]
            cases += [(rng.getrandbits(width), rng.getrandbits(width)) for _ in range(128)]
            selection = "edge/carry/sign cases plus 128 seeded pairs"
        circuit = mul.Circuit(width)
        got = circuit.evaluate_cases(cases)
        assert got == [a * b for a, b in cases], width
        account = mul.account(width)
        assert len(circuit.instructions) == account["boolean_operations"]
        assert 2 + 2 * width + len(circuit.instructions) == account["retained_wire_bits"]
        checks.append({"width": width, "pairs": len(cases), "selection": selection,
                       "gates": len(circuit.instructions)})
    accounts = []
    for width in (32, 64, 128, 256, 512, 1024, 1536, 2048, 3072, 4096):
        row = mul.account(width)
        n = row["padded_bits_each"]
        k = (n // 16).bit_length() - 1
        assert row["boolean_operations"] == (5309 * 3 ** k - 128 * n - 29) // 2
        row["existing_schoolbook_upper_bound"] = common.mul_bits(width)
        row["same_width_schoolbook_circuit"] = 6 * width * width + 5 * width
        accounts.append(row)
    return {
        "format": "crucible-fixed-register-multiplication-evidence-v1",
        "as_of": "2026-11-30",
        "model_id": mul.MODEL_ID, "algorithm_id": mul.ALGORITHM_ID,
        "status": "intermediate execution lemma; not an adopted attack curve",
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in ("crucible/attack_models/bit_multiplication.py",
                                       "scripts/check_bit_multiplication.py",
                                       "crucible/attack_models/common.py")},
        "finite_checks": checks, "accounts": accounts,
        "limitations": [
            "Tests supplement the algebraic all-width proof; they do not prove it.",
            "Gate count excludes runtime compiler/interpreter work.",
            "The retain-all-wires storage implementation is explicit, not optimal.",
            "No modular-reduction, complete factoring or near-best-known claim.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = check()
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("Multiplication evidence changed; inspect before regenerating")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Verified {sum(r['pairs'] for r in result['finite_checks'])} operand pairs, "
          "14 materialized widths and 10 analytical accounts.")
