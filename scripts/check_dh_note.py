#!/usr/bin/env python3
"""Reproduce bounded evidence for the finite-field DH note, entirely offline.

Uses public parameters and deliberately public test exponents, never a hosted
challenge or database. This is conformance evidence, not a security experiment.
Run from the repository root: python scripts/check_dh_note.py --output FILE
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import dh_v7 as dh
from scripts.generate_dh_v6_parameters import generate as regenerate


def require(condition, message):
    if not condition:
        raise ValueError(message)


@lru_cache(maxsize=None)
def check_certificate(certificate):
    """Separate checker for the embedded public proof, not another prime source."""
    n = certificate.value
    if certificate.factor is None:
        require(2 <= n < 65536, "Unbounded base certificate")
        require(all(n % k for k in range(2, math.isqrt(n) + 1)), "Composite leaf")
    else:
        q = check_certificate(certificate.factor)
        require(n == 2 * certificate.multiplier * q + 1, "Incorrect factorization")
        require(q * q > n, "Insufficient certified factor")
        require(pow(2, n - 1, n) == 1, "Fermat condition failed")
        require(math.gcd(pow(2, (n - 1) // q, n) - 1, n) == 1, "GCD condition failed")
    return n


def reference_key(profile_id, p, q, g, public_key, ciphertext, shared):
    width = (p.bit_length() + 7) // 8
    enc = lambda value: value.to_bytes(width, "big")
    fields = [profile_id.encode("ascii"), enc(p), enc(q), enc(g), public_key,
              ciphertext, enc(shared)]
    message = b"crucible/teaching-dh-kem/v7/shared-secret\x00"
    for field in fields:
        message += len(field).to_bytes(4, "big") + field
    return hashlib.sha256(message).digest()


def check():
    rows, total_cases, rejected = [], 0, 0
    vector = None
    for stage in range(1, 51):
        profile = dh._profile(f"dh-v7-tier-{stage}")
        p, q, g = profile.p, profile.q, profile.g
        require(check_certificate(profile.certificate) == p, "Field certificate mismatch")
        require(profile.certificate.factor.value == q, "Subgroup certificate mismatch")
        require(g != 1 and pow(g, q, p) == 1, "Incorrect subgroup generator")
        h = 2
        while pow(h, (p - 1) // q, p) == 1:
            h += 1
        require(g == pow(h, (p - 1) // q, p), "Generator selection mismatch")
        upper = dh.exponent_upper_bound(profile)
        baseline = dh._INITIAL_ESTIMATES[stage]["bits"]
        require(upper == min(q - 1, (1 << math.ceil(2 * baseline + 32)) - 1),
                "Exponent interval mismatch")
        enc = lambda value: value.to_bytes((p.bit_length() + 7) // 8, "big")
        for x, r in [(1, 1), (1, upper), (upper, 1), (upper, upper), (2, upper - 1)]:
            public_key, ciphertext = enc(pow(g, x, p)), enc(pow(g, r, p))
            shared = pow(int.from_bytes(public_key, "big"), r, p)
            require(shared == pow(int.from_bytes(ciphertext, "big"), x, p), "Agreement failed")
            expected = reference_key(profile.id, p, q, g, public_key, ciphertext, shared)
            require(dh.decapsulate(profile.id, x, ciphertext) == expected, "Byte-level mismatch")
            require(dh._kdf(profile, public_key, ciphertext, shared) == expected, "KDF mismatch")
            public = dh.serialize(profile.id, public_key, ciphertext)
            require(public["public_key"] == public_key.hex() and public["ciphertext"] == ciphertext.hex(),
                    "Public encoding mismatch")
            total_cases += 1
        # Valid width alone is not sufficient: identity, -1 and out-of-field fail.
        for malformed in [b"", b"\x00" * (profile.width + 1), enc(0), enc(1), enc(p - 1), enc(p)]:
            try:
                dh.decapsulate(profile.id, 1, malformed)
            except ValueError:
                rejected += 1
            else:
                raise ValueError("Malformed ciphertext accepted")
        for private in [0, upper + 1, True]:
            try:
                dh.decapsulate(profile.id, private, enc(g))
            except ValueError:
                rejected += 1
            else:
                raise ValueError("Malformed private exponent accepted")
        rows.append({"stage": stage, "profile_id": profile.id,
                     "field_bits": p.bit_length(), "subgroup_bits": q.bit_length(),
                     "exponent_bound_bits": upper.bit_length(), "full_range": upper == q - 1,
                     "public_key_bytes": profile.width, "ciphertext_bytes": profile.width,
                     "shared_secret_bytes": 32, "reference_bits": dh._initial_estimate(profile)["bits"]})
        if stage == 1:
            x, r = 7, 11  # Public examples, deliberately not sampled secrets.
            pk, ct = enc(pow(g, x, p)), enc(pow(g, r, p))
            z = pow(g, x * r, p)
            key = reference_key(profile.id, p, q, g, pk, ct, z)
            vector = {"purpose": "Public conformance vector; never an hourly challenge",
                      "profile_id": profile.id, "p": str(p), "q": str(q), "g": str(g),
                      "x": x, "r": r, "public_key_hex": pk.hex(), "ciphertext_hex": ct.hex(),
                      "shared_element_hex": enc(z).hex(), "shared_key_hex": key.hex()}
    for stage in [1, 10, 25]:
        value = regenerate(stage)
        profile = dh._profile(f"dh-v7-tier-{stage}")
        require(tuple(int(value[k]) for k in ("p", "q", "g")) == (profile.p, profile.q, profile.g),
                "Regenerated public setup differs")
    return {"format": "crucible-dh-note-evidence-v1", "scheme_id": dh.SCHEME_ID,
            "version": dh.SCHEME_VERSION,
            "source_sha256": {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
                              for path in ["crucible/dh_v7.py", "scripts/generate_dh_v6_parameters.py",
                                           "crucible/progressions.py", "scripts/check_dh_note.py"]},
            "checked": {"certified_profiles": len(rows), "deterministic_agreement_cases": total_cases,
                        "rejected_malformed_cases": rejected, "regenerated_setup_stages": [1, 10, 25]},
            "limitations": ["Same Python arithmetic/hash runtime, not independently verified software.",
                            "Deterministic edge cases, not an exhaustive execution or randomness audit.",
                            "No attack-cost, timing, quantum-resource or KEM-security claim."],
            "profiles": rows, "public_test_vector": vector}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = check()
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["checked"]))
