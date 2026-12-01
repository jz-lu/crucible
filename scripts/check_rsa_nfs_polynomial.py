#!/usr/bin/env python3
"""Check deterministic irreducibility certificates, norms and exceptional charts."""
from __future__ import annotations
import argparse
import hashlib
import json
from math import gcd
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models.rsa_nfs_polynomial import (
    capacities, construct, exceptional_bonus, norm_intervals,
)
from crucible.attack_models.ram_valuation_sieve import valuation


def check():
    rng = random.Random(2026120201)
    polynomials = adjusted = primitive_pairs = other_pairs = integer_model_pairs = factors = 0
    for n, d in ((16, 2), (20, 2), (28, 3), (40, 4), (64, 5), (128, 9), (3072, 9)):
        ell = min(4, (n - 1) // (d + 1) - 3)
        beta = 70 if n == 3072 else 16
        profile = capacities(n, d, beta, ell)
        trials = 5 if n == 3072 else 30
        for index in range(trials):
            modulus = (1 << (n - 1)) | rng.getrandbits(n - 1) | 1
            if modulus % 3 == 0:
                modulus = modulus + 2 if modulus + 2 < 1 << n else modulus - 2
            if index == 0:
                modulus = (1 << (n - 1)) + 1
                if modulus % 3 == 0:
                    modulus += 2
            if index == 1:
                modulus = (1 << n) - 1
                if modulus % 3 == 0:
                    modulus -= 2
            assert modulus.bit_length() == n
            p = construct(modulus, d)
            m, f, leading = p["m"], p["coefficients"], p["leading_coefficient"]
            assert profile["m_minimum"] <= m <= profile["m_maximum"]
            assert max(f) <= profile["coefficient_capacity"]
            assert sum(f) <= profile["coefficient_sum_capacity"]
            assert f[-2] % 2 == 1 and gcd(f[0], 6) == 1
            assert all(c % 3 == 0 for c in f[1:]) and f[-1] % 9 != 0
            assert sum(c * m ** i for i, c in enumerate(f)) == modulus
            assert p["derivative_at_m"] == sum(i * c * m ** (i - 1) for i, c in enumerate(f) if i)
            assert 0 < p["derivative_at_m"] * m <= d * modulus
            if p["proper_factor"]:
                assert 1 < p["proper_factor"] < modulus and modulus % p["proper_factor"] == 0
                factors += 1
            else:
                assert gcd(p["derivative_at_m"], modulus) == 1
            # Monic integral model for beta=A*alpha.
            monic = [f[i] * leading ** (d - 1 - i) for i in range(d)] + [1]
            assert sum(c * (leading * m) ** i for i, c in enumerate(monic)) == leading ** (d - 1) * modulus
            length = 1 << ell
            intervals = norm_intervals(p, length)
            for b in range(length, 2 * length):
                for a in range(length, 2 * length):
                    numerator = sum(c * a ** i * b ** (d - i) for i, c in enumerate(f))
                    rational = b * m - a
                    assert intervals["rational"]["minimum"] <= rational <= intervals["rational"]["maximum"]
                    assert intervals["algebraic"]["minimum"] <= numerator <= intervals["algebraic"]["maximum"]
                    two, three = valuation(numerator, 2, numerator.bit_length()), valuation(numerator, 3, numerator.bit_length())
                    expected_two = valuation(b, 2, b.bit_length())
                    if gcd(a, b) == 1:
                        assert three == int(b % 3 == 0)
                        if b % 2 == 0:
                            assert two == expected_two
                        primitive_pairs += 1
                    else:
                        assert three >= int(b % 3 == 0)
                        if b % 2 == 0:
                            assert two >= expected_two
                        other_pairs += 1
                    # The bonus never exceeds these primes' full score.
                    assert exceptional_bonus(b, 32) <= 32 * two + 50 * three
                    if a == length and b == length:
                        integer_norm = sum(c * (leading * a) ** i * b ** (d - i)
                                           for i, c in enumerate(monic))
                        assert integer_norm == leading ** (d - 1) * numerator
                        integer_model_pairs += 1
            polynomials += 1
            adjusted += p["parity_adjusted"]
    example = capacities(3072, 9, 70, 70)
    files = ("crucible/attack_models/rsa_nfs_polynomial.py", "scripts/check_rsa_nfs_polynomial.py",
             "crucible/attack_models/rsa_nfs_sieve.py", "crucible/attack_models/common.py")
    return {
        "format": "crucible-small-eisenstein-nfs-polynomial-v1",
        "checks": {"polynomials": polynomials, "parity_adjusted": adjusted,
                   "primitive_pairs": primitive_pairs, "nonprimitive_pairs": other_pairs,
                   "integral_model_norm_pairs": integer_model_pairs, "early_proper_factors": factors},
        "illustrative_3072_bit_capacities": example,
        "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in files},
        "limits": ["Irreducibility follows from the displayed Eisenstein proof, not a factorization heuristic.",
                   "All score claims use the homogeneous numerator F=A*Norm(a-b*alpha).",
                   "No smoothness yield, useful dependency or complete RSA attack is claimed."],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", type=Path)
    group.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = check()
    if args.check:
        if json.loads(args.check.read_text()) != result:
            raise SystemExit("NFS polynomial evidence changed; inspect before regeneration")
    else:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    profile = result["illustrative_3072_bit_capacities"]
    print(json.dumps({"checks": result["checks"], "coefficient_bits": profile["coefficient_bits"],
                      "rational_bits": profile["rational_bits"], "algebraic_bits": profile["algebraic_bits"]}))


if __name__ == "__main__":
    main()
