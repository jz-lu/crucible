#!/usr/bin/env python3
"""Read-only cost-policy experiment using already recorded companion evidence.

This runs the companion's offline receipt validator, not any KEM or attack. It
does not assess security, grant approval, or import the application's registry.
Pass a trusted local crucible-schemes checkout, never an uploaded code directory.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import sys


PROFILE = "cfd590cdbeb351ee3f0b85093d9dee156b4b71202ad18a7eff94c66ade544d8b"
ANCHORS = (
    ("ml-kem", "fips203-oqs016-v1", "ML-KEM-512"),
    ("frodokem", "salted-oqs016-v1", "FrodoKEM-640-SHAKE"),
    ("hqc", "20250822-oqs016-v1", "HQC-1"),
    ("classic-mceliece", "20221023-oqs016-v1", "Classic-McEliece-348864"),
    ("sntrup", "1", "sntrup761"),
)
OPERATIONS = ("keygen", "encapsulate", "decapsulate")
COST_FIELDS = ("public_key_bytes", "ciphertext_bytes", "keygen_median_ns",
               "encapsulate_median_ns", "decapsulate_median_ns")
# Illustrative policy candidates, not current application limits or NIST rules.
ENVELOPES = {
    "small-messages-example": {"public_key_bytes": 4096, "ciphertext_bytes": 4096},
    "proposed-routine-byte-envelope": {
        "public_key_bytes": 1024 * 1024, "ciphertext_bytes": 64 * 1024},
}
TIMING_REVIEW_TRIGGERS = {"keygen_median_ns": 1_000_000_000,
                        "encapsulate_median_ns": 100_000_000,
                        "decapsulate_median_ns": 100_000_000}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exactly_one(items, label):
    items = list(items)
    if len(items) != 1:
        raise ValueError(f"Expected one exact {label}; found {len(items)}")
    return items[0]


def collect(repo: Path):
    # This is an explicit trusted source dependency; it performs consistency
    # checks over frozen records and never rebuilds or executes their packages.
    sys.path.insert(0, str(repo))
    from crucible_schemes.evidence import audit_run

    report_path = repo / "reports/resources.json"
    manifest = json.loads((repo / "reports/manifest.json").read_text())
    if digest(report_path) != manifest["sha256"]:
        raise ValueError("Companion resource export does not match its manifest")
    report = json.loads(report_path.read_text())
    source_files = {"reports/resources.json": digest(report_path),
                    "reports/manifest.json": digest(repo / "reports/manifest.json")}
    for relative in ("crucible_schemes/evidence.py", "crucible_schemes/catalogue.py",
                     "crucible_schemes/runners.py", "crucible_schemes/implementations.py",
                     "crucible_schemes/materialize.py"):
        source_files[relative] = digest(repo / relative)
    anchors, provenance = [], []
    for scheme, release, label in ANCHORS:
        row = exactly_one((row for row in report["configurations"]
            if row["scheme"] == scheme and row["release"] == release
            and (row["parameters"].get("parameter_set") == label
                 or (label == "sntrup761" and row["parameters"].get("p") == 761))), label)
        evidence = exactly_one((e for e in row["native_evidence"]
            if e["comparison_profile"] == PROFILE), f"{label} comparison profile")
        record_path = repo / evidence["record"]
        record = json.loads(record_path.read_text())
        audit = audit_run(record_path, check_local_artifacts=False)
        if audit["status"] != "measured" or evidence["status"] != "measured":
            raise ValueError(f"Incomplete evidence for {label}")
        if evidence["computation"] != record["summary"][row["configuration"]]["computation"]:
            raise ValueError(f"Exported timing summary does not match the audited record: {label}")
        if row["setup"]["delivery_bytes"] != 0:
            raise ValueError("This calibration expects named profiles with built-in public setup")
        anchor = {"label": label, "scheme": scheme, "release": release,
                  "configuration": row["configuration"], "parameters": row["parameters"],
                  "public_key_bytes": row["sizes_bytes"]["public_key"],
                  "ciphertext_bytes": row["sizes_bytes"]["ciphertext"],
                  "shared_secret_bytes": row["sizes_bytes"]["shared_secret"]}
        for op in OPERATIONS:
            sample = evidence["computation"][op]
            if not sample["complete"] or sample["planned"] != sample["recorded"]:
                raise ValueError(f"Missing planned {op} outcomes for {label}")
            if sample["agreement_failures"] or not sample["encoding_checks_passed"]:
                raise ValueError(f"Failed conformance observations for {label}")
            anchor[f"{op}_median_ns"] = sample["duration_ns"]["median"]
            anchor[f"{op}_samples"] = sample["duration_ns"]["n"]
        anchors.append(anchor)
        source_files[evidence["record"]] = digest(record_path)
        provenance.append({"label": label, "record": evidence["record"],
            "receipt_sha256": record["receipt_sha256"],
            "payload_sha256": record["payload_sha256"],
            "package_id": record["package_id"], "implementation": evidence["implementation"],
            "build_sha256": evidence["build_sha256"], "audit": audit})
    return anchors, provenance, source_files, evidence["profile"]


def evaluate(anchors):
    evaluations = {}
    for name, limits in ENVELOPES.items():
        evaluations[name] = {"limits": limits, "results": [{
            "label": row["label"],
            "exceeded": [key for key, ceiling in limits.items() if row[key] > ceiling],
        } for row in anchors]}
    evaluations["illustrative-timing-review-triggers"] = {
        "limits": TIMING_REVIEW_TRIGGERS,
        "scope": "Matched recorded platform only. Review triggers, not exclusion, tail bounds or server SLAs.",
        "results": [{"label": row["label"], "exceeded": [
            k for k, ceiling in TIMING_REVIEW_TRIGGERS.items() if row[k] > ceiling]
        } for row in anchors]}
    dominated = [{"lower_measured_costs": a["label"], "higher_measured_costs": b["label"]}
        for a in anchors for b in anchors if a is not b
        and all(a[k] <= b[k] for k in COST_FIELDS)
        and any(a[k] < b[k] for k in COST_FIELDS)]
    ml, mc = (next(a for a in anchors if a["label"] == label)
              for label in ("ML-KEM-512", "Classic-McEliece-348864"))
    extra_key = mc["public_key_bytes"] - ml["public_key_bytes"]
    saved_ciphertext = ml["ciphertext_bytes"] - mc["ciphertext_bytes"]
    # Strictly less traffic: pk_mc + N*ct_mc < pk_ml + N*ct_ml.
    if extra_key <= 0 or saved_ciphertext <= 0:
        raise ValueError("The selected communication crossover no longer applies")
    first_saving = extra_key // saved_ciphertext + 1
    if not (mc["public_key_bytes"] + first_saving * mc["ciphertext_bytes"]
            < ml["public_key_bytes"] + first_saving * ml["ciphertext_bytes"]):
        raise ValueError("Incorrect communication crossover")
    return {"envelopes": evaluations, "cost_dominance_examples": dominated,
        "dominance_scope": "These five measured cost dimensions only; not equivalent security, mathematical foundations, or universal implementation performance.",
        "communication_crossover": {"first_exchange_count_with_less_total_bytes": first_saving,
            "lower_at_large_counts": mc["label"], "lower_at_small_counts": ml["label"],
            "scope": "One public key delivered once, N ciphertexts to that recipient; no certificates, framing or forward-secrecy comparison."}}


def security_diagnostics():
    """Exhaustive small games illustrating gaps in a recovery-only screen.

    These are mathematical counterexamples, not attacks on the anchor schemes,
    model-provider evaluations, or claims about real 8-bit security targets.
    """
    keys = range(256)
    # Encaps' ciphertext exposes one bit of the session key. D sees the offered
    # test key and guesses real iff its bit matches the ciphertext's exposed bit.
    real = sum((k & 1) == (k & 1) for k in keys)
    random = sum((offered & 1) == (k & 1) for k in keys for offered in keys)
    real_rate, random_rate = Fraction(real, 256), Fraction(random, 256**2)
    win = (real_rate + 1 - random_rate) / 2
    if win != Fraction(3, 4):
        raise ValueError("One-bit-leak game enumeration disagrees with its derivation")
    # An ignored trailing byte creates another accepted encoding of c*. The
    # CCA adversary may query (c*,1) when the challenge was (c*,0), obtaining K.
    # Equality with the offered key identifies real vs random except collisions.
    equal = sum(offered == k for k in keys for offered in keys)
    cca_random_rate = Fraction(equal, 256**2)
    cca_win = (1 + 1 - cca_random_rate) / 2
    if cca_win != Fraction(511, 512):
        raise ValueError("Alternate-encoding game disagrees with its derivation")
    return {
        "one_bit_leak": {"toy_key_bits": 8,
            "guessing_success": str(win),
            "advantage_win_minus_half": str(win - Fraction(1, 2)),
            "advantage_real_minus_random": str(real_rate - random_rate),
            "generalization": "Same 3/4 guessing success for any key length >=1; no full-key recovery required."},
        "ignored_ciphertext_suffix": {"toy_key_bits": 8,
            "decapsulation_queries": 1, "guessing_success": str(cca_win),
            "advantage_real_minus_random": str(1 - cca_random_rate),
            "generalization": "For k uniform shared-key bits, full-key recovery takes one allowed related-ciphertext query; distinguishing success is 1-2^(-k-1). Assumes the described suffix is ignored."},
        "small_correctness_sample": {
            "true_failure_probability": "1/1024", "independent_trials": 100,
            "probability_of_zero_failures_approx": float(Fraction(1023, 1024)**100),
            "scope": "Even a failure rate far above 2^-128 will often give 100 passing tests; round trips do not prove a negligible failure bound."},
        "scope": "Counterexample arithmetic only. No actual KEM, provider model, scientific reviewer, or admission gate was exercised by these games."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schemes-repo", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    repo = args.schemes_repo.resolve()
    anchors, provenance, files, profile = collect(repo)
    result = {"format": "crucible-admission-calibration-draft-v1",
        "scope": "Offline cost calibration; no new measurements, attack screens or admission decisions.",
        "source": {"repository": "https://github.com/countableclouds/crucible-schemes",
            "base_commit": subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
            "dirty_paths": subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"], text=True).splitlines(),
            "files_sha256": files},
        "generator_sha256": digest(Path(__file__)), "comparison_profile": PROFILE,
        "platform_and_method": profile, "anchors": anchors, "receipts": provenance,
        "evaluation": evaluate(anchors), "security_diagnostics": security_diagnostics(),
        "limitations": [
            "Four named category-1 reference profiles plus sntrup761 as an additional resource anchor; this does not certify their security or equalize their security margins.",
            "HQC is the pinned 2025-08-22 construction, not an automatic substitute for later specifications.",
            "Receipt audits check internal consistency and artifact identity, not independent remeasurement or host attestation.",
            "Single-thread Linux ARM64 guest with OS-managed frequency and unisolated background load; sample medians are not tail guarantees.",
            "Process RSS is not a per-operation working-memory bound. No algorithm-memory cutoff is calibrated here.",
            "The proposed limits are research-intake defaults for discussion, not NIST requirements or enabled service limits."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"anchors_audited": len(anchors), "comparison_profile": PROFILE,
        "output": str(args.output), "evaluation": result["evaluation"]}, indent=2))


if __name__ == "__main__":
    main()
