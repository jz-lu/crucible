#!/usr/bin/env python3
"""Reproduce the RSA estimate-review note's arithmetic, not an attack curve.

NIST's conventional strength formula is deliberately kept in different fields
from Crucible bit-RAM work. No cost conversion or best-known gap is inferred.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crucible import rsa_v5
from crucible.attack_models import common, rsa_standard


NIST_URL = "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-56Br2.pdf#page=127"


def nist_reference(bits):
    """SP 800-56B Rev. 2, Appendix D; only its even >=2048-bit domain.

    Reproducing a size reference does not endorse a generator or construction.
    Use the document's printed coefficient 1.923, not a different asymptotic
    constant. The raw value and nearest-eight presentation are both retained.
    """
    if type(bits) is not int or bits < 2048 or bits % 2:
        return None
    x = bits * math.log(2)
    raw = (1.923 * x ** (1 / 3) * math.log(x) ** (2 / 3) - 4.69) / math.log(2)
    return {
        "model_id": "nist-sp800-56br2-appendix-d",
        "unit": "conventional security-strength reference bits",
        "unrounded": raw,
        "nearest_multiple_of_eight": 8 * math.floor(raw / 8 + 0.5),
        "bit_ram_conversion": None,
        "uncertainty_bits": None,
    }


def evidence():
    profiles = []
    for manifest in rsa_v5.manifests():
        identifier = manifest["id"]
        p = rsa_v5._profile(identifier)
        old = rsa_standard.estimate(identifier)
        # This is the existing account's recovery tail, not an NFS cost.
        tail = sum(v for k, v in old["breakdown"].items() if k != "trial_division")
        profiles.append({
            "profile_id": identifier,
            "stage": p.instance_size,
            "modulus_bits": p.parameter_bits,
            "manifest_sha256": hashlib.sha256(json.dumps(
                manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()).hexdigest(),
            "trial_division": {
                "unit": "log2 bit operations",
                "model_id": common.MODEL_ID,
                "log2_work": old["log2_work"],
                "work_bound": str(old["work_bound"]),
            },
            "existing_recovery_tail_bit_operations": str(tail),
            "nist_reference": nist_reference(p.parameter_bits),
            "competitive_bit_ram_estimate": None,
            "best_known_gap_bits": None,
            "comparison_status": "not-yet-comparable",
        })
    return {
        "format": "crucible-rsa-estimate-review-v1",
        "as_of": "2026-11-30",
        "scheme_id": "rsa-kem",
        "version": "5",
        "status": "research comparison; not eligible as an attack-bound curve",
        "quality_target": {"preferred_gap_bits": 5, "review_limit_bits": 10},
        "reference": {"url": NIST_URL, "section": "Appendix D, Table 4",
                      "source_reaffirmed": "2026-01-06"},
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in ("scripts/check_rsa_estimate_review.py",
                                       "crucible/rsa_v5.py",
                                       "crucible/attack_models/rsa_standard.py",
                                       "crucible/attack_models/common.py")},
        "profiles": profiles,
        "tolerance_factors": [{"bits": b, "work_ratio": 2 ** b} for b in (1, 5, 10)],
        "limitations": [
            "NIST reference bits are not this implementation's bit-RAM operations.",
            "Nearest-eight rounding is not a confidence interval or an attack-cost error bound.",
            "No extrapolation of the NIST formula to the 41 sub-2048-bit profiles.",
            "No numerical gap to the best applicable normalized attack has been established.",
            "The saved source identities establish reproducibility, not mathematical review.",
        ],
    }


def validate(result):
    # Independent published table values, not another copy of the formula.
    for bits, printed, decimals, strength in ((2048, 110.1, 1, 112), (3072, 131.97, 2, 128),
                                              (4096, 149.73, 2, 152), (6144, 178.42, 2, 176),
                                              (8192, 201.7, 1, 200)):
        row = nist_reference(bits)
        assert round(row["unrounded"], decimals) == printed, (bits, row)
        assert row["nearest_multiple_of_eight"] == strength
    assert all(nist_reference(n) is None for n in (True, 32, 1024, 2047, 2049))
    assert len(result["profiles"]) == 50
    assert len({p["profile_id"] for p in result["profiles"]}) == 50
    assert [p["stage"] for p in result["profiles"] if p["nist_reference"]] == list(range(42, 51))
    assert all(p["best_known_gap_bits"] is None and
               p["competitive_bit_ram_estimate"] is None for p in result["profiles"])
    assert math.log2(32) == 5 and math.log2(1024) == 10


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = evidence()
    validate(result)
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("RSA estimate review changed; inspect before regenerating")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print("Checked 50 exact profiles, five published reference rows and domain limits; "
          "no best-known-gap certification or replacement curve.")


if __name__ == "__main__":
    main()
