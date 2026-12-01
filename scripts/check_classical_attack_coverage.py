#!/usr/bin/env python3
"""Audit representative current attack accounts without changing frozen curves.

These are fresh substitutions into the existing baselines, not competitive
estimates or certifications of their proofs. Exact manifests are retained.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crucible import registry
from crucible.attack_models import classical, codes, common, lattice, rsa_standard


TARGETS = (
    ("rsa-kem", "5", "GNFS for large ordinary moduli; rho/ECM/QS portfolio below that regime"),
    ("sntrup", "3", "NTRU lattice and hybrid key/message-recovery attacks for the exact tuple"),
    ("ml-kem", "compressed-research-v4", "Primal lattice recovery, BDD and hybrid attacks; distinguish recovery from distinguishing"),
    ("classic-mceliece", "length-research-v1", "Optimized ISD plus the 2026 GIJS/Weis structural key-recovery claims"),
    ("teaching-dh-kem", "7", "Finite-field NFS and interval discrete-log methods; charge group setup"),
    ("dhkem-x25519", "curve-compressed-v2", "Pollard rho, efficient group arithmetic and explicit collision assumptions"),
    ("frodokem", "anchor-research-v3", "Primal lattice and hybrid recovery for the exact finite noise distribution"),
    ("hqc", "modeled-research-v3", "Modern ISD variants, quasi-cyclic structure and exact recovery conversion"),
)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def evidence():
    rows = []
    for scheme, version, missing in TARGETS:
        adapter = registry.adapter_for(scheme, version)
        profiles = adapter.manifests()
        # Audit the final registered presentation configuration, not a claim
        # that attack cost is monotone over the entire family.
        profile = profiles[-1]
        family = (classical if scheme in {"teaching-dh-kem", "dhkem-x25519"}
                  else codes if scheme in {"hqc", "classic-mceliece"} else lattice)
        account = (rsa_standard.estimate(profile["id"]) if (scheme, version) == ("rsa-kem", "5")
                   else family.estimate(scheme, version, profile))
        assert sum(account["breakdown"].values()) == account["work_bound"]
        rows.append({
            "scheme_id": scheme, "version": version, "profile_id": profile["id"],
            "registered_profile_count": len(profiles),
            "presentation_sha256": digest(profile),
            "execution_manifest_sha256": digest(adapter.get_manifest(profile["id"])),
            "parameters": profile.get("parameters", account.get("parameters", {})),
            "baseline_algorithm": account["algorithm"],
            "baseline_log2_bit_operations": common.log2_int(account["work_bound"]),
            "baseline_work_bound": str(account["work_bound"]),
            "baseline_memory_bits": str(account["memory_bits"]),
            "stronger_comparison_to_investigate": missing,
            "competitive_estimate": None, "best_known_gap_bits": None,
            "status": "attack-coverage-gap; no replacement or best-known certification",
        })
    files = ("scripts/check_classical_attack_coverage.py", "crucible/registry.py",
             "crucible/attack_models/common.py", "crucible/attack_models/classical.py",
             "crucible/attack_models/lattice.py", "crucible/attack_models/codes.py",
             "crucible/attack_models/rsa_standard.py")
    return {
        "format": "crucible-classical-attack-coverage-audit-v1", "as_of": "2026-11-30",
        "scope": "Eight representative final registered configurations, freshly recomputed; no archived catalogue rewrite.",
        "model_id": common.MODEL_ID, "unit": "log2 bit operations",
        "profiles": rows,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": [
            "A large baseline alone does not measure its gap to the best applicable attack.",
            "Research tuples and games must be checked before importing standard-parameter estimates.",
            "Core-SVP, gate counts, FLOP-equivalents and conventional security bits are different units.",
            "The 2026 McEliece paper was screened at abstract level; its full proof was not reviewed here.",
            "Fresh endpoint arithmetic does not repair historical manifest or source mismatches.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = evidence()
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("Attack coverage audit changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"configurations_checked": len(result["profiles"]),
                      "curves_changed": False}))


if __name__ == "__main__":
    main()
