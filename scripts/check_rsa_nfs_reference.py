#!/usr/bin/env python3
"""Check the GNFS reference arithmetic and elementary conditional lemmas.

No network, factoring of live challenges, curve adoption or security proof.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crucible import rsa_v5
from crucible.attack_models import rsa_nfs_reference as nfs


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def check_lemmas():
    # Independent Table 1 entries from the original EMVCo PDF. Using the
    # rounded 71.3 as an exact anchor fails the 2048-bit rounding check.
    printed = ((829, 71.3), (1024, 78.9), (1536, 95.5), (1984, 107.5), (2048, 109.0))
    for bits, expected in printed:
        assert round(nfs.reference(bits)["log2_flop_equivalents"], 1) == expected
    for bits in (True, -1, 32, 828, 3073, 4096, 1024.0):
        assert nfs.reference(bits) is None

    # Exhaust all unit square-root fibres, rather than testing only selected
    # successful factors. Counts independently check the CRT argument.
    fibres = roots_checked = 0
    for p, q in combinations((3, 5, 7, 11, 13, 17, 19), 2):
        modulus = p * q
        by_square = {}
        for x in range(modulus):
            if math.gcd(x, modulus) == 1:
                by_square.setdefault(x * x % modulus, []).append(x)
        for y in range(modulus):
            if math.gcd(y, modulus) != 1:
                continue
            roots = by_square[y * y % modulus]
            assert len(roots) == 4
            factors = [nfs.split_square_congruence(modulus, x, y) for x in roots]
            assert sum(f is not None for f in factors) == 2
            assert all(f is None or f in (p, q) for f in factors)
            assert nfs.split_square_congruence(modulus, y, y) is None
            fibres += 1
            roots_checked += len(roots)

    # Deliberately synthetic finite ledger; never attached to a real profile.
    phases = [{"work": 10, "memory": 8, "failure_upper": Fraction(1, 3)}]
    budget = nfs.conditional_pipeline_budget(
        phases, root_work=3, root_memory=4, attempts=2,
        recovery_work=7, recovery_memory=2, retained_bits=5)
    assert budget["success_lower_bound"] == "1/2"
    assert budget["work_bound"] == 23 and budget["memory_bits"] == 23
    assert budget["premises_verified"] is False
    one_try = nfs.conditional_pipeline_budget(
        phases, root_work=3, root_memory=4, attempts=1,
        recovery_work=7, recovery_memory=2)
    assert one_try["success_lower_bound"] == "1/3"
    assert not one_try["meets_half_success_conditionally"]
    assert nfs.sensitivity(829)["anchored_scaling_coefficient_shifts_bits"]["3.114"] == 0
    return {"published_table_rows": len(printed), "unit_root_fibres": fibres,
            "square_roots_checked": roots_checked, "synthetic_budget_cases": 2}


def evidence():
    checks = check_lemmas()
    profiles = []
    for manifest in rsa_v5.manifests():
        profile = rsa_v5._profile(manifest["id"])
        profiles.append({
            "profile_id": manifest["id"], "stage": profile.instance_size,
            "modulus_bits": profile.parameter_bits,
            "manifest_sha256": digest(manifest),
            "gnfs_reference": nfs.reference(profile.parameter_bits),
            "comparison_status": "not-yet-normalized-to-bit-ram-or-half-success",
            "best_known_gap_bits": None,
        })
    covered = [p for p in profiles if p["gnfs_reference"] is not None]
    assert len(profiles) == 50 and len(covered) == 23
    assert [p["stage"] for p in covered] == list(range(28, 51))
    assert all(not p["gnfs_reference"]["eligible_for_attack_bound_curve"] for p in covered)
    files = ("crucible/attack_models/rsa_nfs_reference.py",
             "scripts/check_rsa_nfs_reference.py", "crucible/rsa_v5.py")
    return {
        "format": "crucible-rsa-gnfs-research-reference-v1",
        "as_of": "2026-11-30", "scheme_id": "rsa-kem", "version": "5",
        "eligible_for_attack_bound_curve": False,
        "source": {"url": nfs.REPORT_URL, "pdf_sha256": nfs.REPORT_SHA256,
                   "sections": "2.4, 3, Table 1; report dated 2025",
                   "record_url": nfs.RECORD_URL},
        "anchor": {"bits": nfs.ANCHOR_BITS, "core_years": nfs.ANCHOR_CORE_YEARS,
                   "hertz": nfs.ANCHOR_HZ, "flops_per_cycle": nfs.FLOPS_PER_CYCLE,
                   "seconds_per_year_reconstruction_convention": nfs.SECONDS_PER_YEAR,
                   "gates_per_flop_hardware_proxy": nfs.GATES_PER_FLOP_PROXY,
                   "scaling_coefficient": nfs.COEFFICIENT},
        "reference_examples": [{"modulus_bits": n, **nfs.reference(n)}
                               for n in (829, 1024, 1536, 1984, 2048, 3072)],
        "endpoint_sensitivity": nfs.sensitivity(3072),
        "profiles": profiles, "checks": checks,
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in files},
        "limits": [
            "The reported core years are approximate; decimals reproduce a formula only.",
            "A FLOP-equivalent is not an executed instruction count.",
            "600 hardware gates per FLOP is not a proven bit-RAM work conversion.",
            "Above 2048 bits this extends the report's method beyond its printed table.",
            "The 2026 GPU reports do not supply a comparable bit-RAM re-anchoring.",
            "No probability tail, complete storage account, or 5–10-bit guarantee is supplied.",
            "Synthetic lemma checks neither instantiate nor verify the GNFS premises.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", type=Path)
    group.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = evidence()
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("GNFS research evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"checks": result["checks"], "profiles": 50,
                      "gnfs_references": 23, "curve_adopted": False}))


if __name__ == "__main__":
    main()
