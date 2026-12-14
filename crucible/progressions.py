"""Versioned human navigation over immutable protocol configurations.

A stage is an ordinal on one declared default progression, not a security unit
or an instance identifier. Membership and order are explicit review decisions:
changing either requires a new progression revision. Frozen protocol manifests
and their legacy ``instance_size`` fields are never rewritten here.
"""
from dataclasses import dataclass
import hashlib
import json


@dataclass(frozen=True)
class _Progression:
    profile_ids: tuple[str, ...]
    rule: str
    parameter_space: str
    endpoint: str
    status: str
    limitations: str
    version: str = "1"
    selected_profile_ids: tuple[str, ...] | None = None
    instance_sizes: tuple[int, ...] | None = None
    selection_basis: str = "Every currently registered configuration is a default stage; no parameter or evidence is changed."


def _ids(prefix, count):
    """Spell out one frozen membership list; count is not a platform quota."""
    return tuple(f"{prefix}{number}" for number in range(1, count + 1))


_MR39_SIZES = (9, 11, 14, 18, 23, 30, 39, 50, 64, 81)
_CSIDH_SIZES = tuple(range(11, 75))
_QFESTA_SIZES = (*range(10, 18), *range(18, 33, 2), *range(36, 65, 4), *range(72, 129, 8))
_DEFAULTS = {
    ("qfesta-kem", "qfesta-split-v1"): _Progression(
        tuple(f"qfesta-t{t}" for t in _QFESTA_SIZES),
        "Higher levels use longer paths between curves.",
        "The scale t runs from 10 to 128.",
        "Level 32 uses the 398-bit prime of QFESTA-128.",
        "All 32 settings use the same construction.",
        "Scale controls path length. Recovery difficulty is open.",
        instance_sizes=_QFESTA_SIZES,
    ),
    ("csidh-kem", "csidh-action-v1"): _Progression(
        tuple(f"csidh-n{n}" for n in _CSIDH_SIZES),
        "Each level uses one more prime and one more secret exponent.",
        "The number of odd primes ranges from 11 to 74.",
        "Level 64 uses a 511-bit field.",
        "All 64 configurations are included.",
        "The prime count measures size. Recovery costs can vary between levels.",
        instance_sizes=_CSIDH_SIZES,
    ),
    ("mr39", "mr39-ladder-v1"): _Progression(
        tuple(f"mr39-m{m}" for m in _MR39_SIZES),
        "Order the ten specified binary matrix dimensions by increasing side length m.",
        "k=floor(3201m²/6561), h=m²−k. All profiles use the same [39,7] Gabidulin code.",
        "Seeded m=81 profile with wire identifier 2.",
        "Provisional research progression from MR39 revision 4.",
        "Concrete hardness is unestimated at every stage.",
        instance_sizes=_MR39_SIZES,
    ),
    ("hqc", "staged-v51-research-v4"): _Progression(
        _ids("hqc-staged-v51-research-v4-tier-", 67),
        "All secret weights 1..67 with encryption/error weights ceil(76w/67); the declared three RS/RM repetition bands and ring rule retain the published endpoint.",
        "HQC v5.1 with tuple-specific message/code dimensions, exact seeded samplers and wire encodings.",
        "Published HQC-1 v5.1 construction at secret weight 67.",
        "Built-in beta selection with the owner's documented exact-specification correctness exception of 4 December 2026.",
        "Conditional model transfer is not a theorem. The endpoint reports about 2^-127.9 correctness failure under Model 2, covered by the reviewed conservative 2^-127 exception rather than the usual 2^-128 target. Independent full-size numerical reproduction remains unfinished. Security costs remain unestimated; levels do not promise equal difficulty or optimality.",
    ),
    ("classic-mceliece", "rate-research-v2"): _Progression(
        _ids("classic-mceliece-rate-research-v2-tier-", 63),
        "For t=2..64 choose the smallest m with n=8*ceil(3488*m*t/6144)<=2^m. Retain every one of the 63 exact tuples.",
        "Binary Goppa fields, extension polynomials, seeded support and native encodings vary under the exact published rule.",
        "The mceliece348864 tuple (m,n,t)=(12,3488,64).",
        "Built-in beta selection with mathematical honest correctness under explicit implementation premises.",
        "Approximate code-rate preservation is a design choice, not equal security. Reduced parameters inherit no standard category; numerical attack costs remain unestimated.",
    ),
    ("hqc", "modeled-research-v3"): _Progression(
        _ids("hqc-modeled-research-v3-tier-", 66),
        "All 66 secret weights w=1..66, with encryption/error weights ceil(75w/66). Each pair has the smallest supported code/ring passing its conditional correctness certificate.",
        "The 2025 HQC construction with full messages, seeds and salt; 45 supported RS/RM codecs and the smallest primitive-prime ring above each code length.",
        "The exact August 2025 HQC-1 parameter and wire-format reference at n=17669 and weights 66/75/75.",
        "Published historical endpoint with conditionally analyzed reduced configurations; current security calibration remains pending.",
        "The independent-noise surrogate's conservative transfer to correlated HQC noise is conjectural, especially for reduced settings. Communication minimality holds only in this fixed-weight codec search. The October 2026 revision and recent cryptanalysis prevent inheriting a current 128-bit security claim.",
    ),
    ("ml-kem", "compressed-research-v4"): _Progression(
        _ids("module-lwe-v4-tier-", 6),
        "Six natural power-of-two ring degrees: 8, 16, 32, 64, 128 and 256. All configurations remain on the default route.",
        "Vary degree only; retain ML-KEM-512's rank 2, modulus 3329, CBD noise parameters and ciphertext compression. Reduced degrees have explicit parameter/purpose hash domains.",
        "Exact FIPS 203 ML-KEM-512 at degree 256, with its published category-1 assessment.",
        "Standard endpoint with explicitly reduced research configurations and model-qualified correctness evidence.",
        "Lower degrees are not standardized ML-KEM and inherit no security category. Their attack costs remain unestimated. The common correctness target is conditional on the stated evidence model; six stages do not imply equal difficulty increments or global parameter optimality.",
    ),
    ("teaching-dh-kem", "7"): _Progression(
        _ids("dh-v7-tier-", 50),
        "The 50 existing certified groups, ordered by increasing field size. "
        "Their historical sampling follows the frozen rho/NFS reference; 50 is not a required stage count.",
        "Certified prime field p, prime-order subgroup q, generator g and the declared secret-exponent interval.",
        "The existing 3072-bit field reference configuration.",
        "Reviewed configurations; progression and short-exponent fidelity remain qualified.",
        "The attack reference is incomplete. Short exponents change the secret distribution and require their own justification. "
        "These registered groups do not enumerate every admissible group or establish an optimal parameter frontier.",
    ),
    ("rsa-kem", "5"): _Progression(
        _ids("rsa-v5-stage-", 50),
        "The 50 existing modulus lengths from 32 through 3072 bits, ordered by length. "
        "Their historical sampling follows the restricted rho/NFS grid with native sizes rounded upward to even lengths; 50 is not a required stage count.",
        "RSA-KEM/KDF3-SHA256, e=65537, balanced factors. Native cryptography/OpenSSL generation from 1024 bits; ordinary random-candidate sampling below it.",
        "3072-bit RSA-KEM with a 32-byte KDF3/SHA-256 output.",
        "Standard KEM algorithm; reduced research configurations and a qualified attack reference.",
        "The grid is not an exhaustive security estimate or global optimum. Small stages are deliberately weak. Keygen backend changes at stage 31; timings must disclose that boundary. Prior-release recoveries and resource measurements do not transfer.",
    ),
    ("rsa-kem", "4"): _Progression(
        _ids("rsa-v4-tier-", 50),
        "The 50 existing modulus lengths from 32 through 3072 bits, ordered by length. "
        "Their historical sampling follows the frozen rho/NFS reference; 50 is not a required stage count.",
        "Balanced certified-prime modulus generation, modulus length and the fixed exponent e=65537.",
        "The existing 3072-bit modulus reference configuration.",
        "Reviewed configurations under a restricted factoring reference.",
        "Other factoring attacks and prime-generation distributions are outside the reference. "
        "The selected lengths do not enumerate every valid modulus length or establish global efficiency.",
    ),
    ("dhkem-x25519", "curve-compressed-v2"): _Progression(
        _ids("ec-compressed-v2-tier-", 50),
        "The 50 existing certified prime-order curves, ordered by group order. "
        "Their historical sampling follows a generic-rho reference; 50 is not a required stage count.",
        "Certified short-Weierstrass field and curve parameters, prime group order and generator, with full-range scalars and compressed points.",
        "The existing curve near the 128-bit generic-rho reference.",
        "Reviewed curve configurations under a generic attack reference.",
        "Curve-specific attacks and broader curve selection are not covered by generic rho. "
        "These are distinct research curves, not resized X25519; additional curves require separate certificates and review.",
    ),
    ("ml-kem", "packed-research-v3"): _Progression(
        _ids("module-lwe-v3-tier-", 11),
        "Ten default stages selected from 11 reviewed degree/rank configurations, ordered by increasing total dimension, "
        "with the smallest prime modulus satisfying the declared worst-case correctness rule. The intermediate configuration remains available.",
        "Polynomial degree n, module rank, modulus q, noise law and encoding; the current path fixes the declared noise and lossless encoding.",
        "The existing n=256, rank=3, q=24593 research configuration.",
        "Selected dimension path; joint parameter optimization unresolved.",
        "The flattened-LWE estimate omits ring/module and full-KEM effects; small settings remain unestimated. "
        "The ten-stage presentation does not enumerate every admissible setting. A fixed negligible failure bound could support other reviewed parameter tradeoffs.",
        selected_profile_ids=tuple(identifier for identifier in _ids("module-lwe-v3-tier-", 11)
                                   if identifier != "module-lwe-v3-tier-7"),
        selection_basis="Preserve the first configuration, every unestimated configuration, the first estimated configuration and the endpoint. "
        "Among remaining interior configurations, leave configuration 7 accessible off the default path: removing it creates the smallest merged adjacent reference gap, "
        "25.112 to 63.364. This is navigation sampling under an incomplete model, not evidence of equal difficulty or low scientific value.",
    ),
    ("frodokem", "anchor-research-v3"): _Progression(
        _ids("frodo-lwe-v3-tier-", 80),
        "Every matrix dimension n=8 through 640 in increments of 8, retaining the published Frodo640 parameter anchor.",
        "The current path varies matrix dimension while fixing the Frodo640 modulus, noise law, native message and salted transform.",
        "The published Frodo640 parameter anchor at n=640.",
        "Natural dimension progression with a common statistical correctness bound.",
        "All 80 settings meet the common failure bound; their actual failure probabilities need not be equal. "
        "The first 16 settings are unestimated. The lattice reference is not full-KEM security and this fixed-parameter path is not a global optimum.",
    ),
    ("sntrup", "4"): _Progression(
        _ids("sntrup-v4-configuration-", 18),
        "Increasing prime degrees p=1 mod4; w=max(1,floor(288p/653)); first prime q=1 mod6 in [16w+1,16p] making X^p-X-1 irreducible. Degrees without such q are omitted.",
        "The published sntrup653 weight density, an explicit linear modulus cap, and certified prime/irreducible rings. No attack estimate selects the tuples.",
        "The published sntrup653 tuple (653,4621,288).",
        "Natural research parameter progression with exact mathematical agreement; native conformance checked separately.",
        "The modulus cap is a design choice. Gaps and changing moduli do not imply monotone hardness, optimal communication or standardized smaller parameter sets. No numerical attack-cost curve is asserted.",
        selection_basis="All 18 frozen configurations remain in the parameter study. This navigation metadata grants no recovery participation; the family is locked.",
    ),
    ("sntrup", "3"): _Progression(
        _ids("sntrup-v3-tier-", 27),
        "Twenty-five default stages selected from the 27 existing certified tuples, which were selected from 103 candidates under the declared hybrid-inclusive planning reference. "
        "Both intermediate configurations remain available.",
        "Polynomial degree p, modulus q and weight w satisfying the declared ring, sampling and correctness constraints.",
        "The published sntrup653 tuple (653,4621,288).",
        "Finite candidate selection under a restricted attack model.",
        "The classical free-memory model is incomplete. The candidate set and selected targets are bounded design choices; "
        "the count is not universal and irregular parameter or encoding steps are expected.",
        selected_profile_ids=tuple(identifier for identifier in _ids("sntrup-v3-tier-", 27)
                                   if identifier not in {"sntrup-v3-tier-17", "sntrup-v3-tier-24"}),
        selection_basis="Preserve all unestimated introductory configurations, the first estimated configuration and both endpoints. "
        "Successively leave interior configurations 17 and 24 off the default path, choosing the smallest merged adjacent reference gap: "
        "34.651 to 44.019, then 96.506 to 107.454. Both remain accessible; these incomplete model references are not comparable security guarantees.",
    ),
    ("hqc", "growth-research-v2"): _Progression(
        _ids("hqc-growth-research-v2-tier-", 27),
        "Twenty-five default stages through equal weights w=wr=we from 1 through 27, choosing the smallest qualifying ring/code within the supported codec search. "
        "Weights 24 and 26 remain accessible as intermediate configurations.",
        "Secret, encryption and error weights, ring length and error-correcting code; this path fixes equal weights and the declared message size.",
        "Weight 27 at the current supported decoder/proof boundary.",
        "Partial progression; security frontier uncalibrated.",
        "Weight is not a security estimate. The current perfect-correctness search is restricted; it does not cover all HQC tradeoffs "
        "or reach a calibrated 128-bit endpoint. A common nonzero failure bound may permit a different reviewed path.",
        selected_profile_ids=tuple(identifier for identifier in _ids("hqc-growth-research-v2-tier-", 27)
                                   if identifier not in {"hqc-growth-research-v2-tier-24", "hqc-growth-research-v2-tier-26"}),
        selection_basis="Preserve the endpoints; successively leave weights 26 and 24 off the default path by choosing the smallest merged relative weight gap "
        "(27/25, then 25/23). Weight is a native parameter, not an estimated attack cost. Every weight remains available.",
    ),
    ("classic-mceliece", "length-research-v1"): _Progression(
        _ids("classic-mceliece-length-research-v1-tier-", 50),
        "The 50 existing byte-aligned code lengths from 840 through 3488, ordered by length with m=12 and t=64 fixed. "
        "Their historical sampling follows elementary Prange trial counts; 50 is not a required stage count.",
        "Field degree m, code length n and Goppa degree/error weight t; the current path varies only n.",
        "The published 348864 parameter anchor.",
        "Shortened-code path; joint parameter efficiency unresolved.",
        "Prange trials omit improved decoding, structural attacks and work per trial. "
        "Changing m, n and t jointly requires further implementation and attack review; changing the stage count alone would not resolve this limitation.",
    ),
}


def for_release(scheme_id, version, profiles):
    """Return a fresh description of the declared progression, or ``None``.

    Exact membership and legacy ordinal checks make accidental insertion,
    removal or renumbering fail closed. Caller ordering is immaterial: the
    immutable declared list determines navigation. Historical and named
    reference releases receive no invented default progression.
    """
    definition = _DEFAULTS.get((scheme_id, version))
    if definition is None:
        return None
    expected = definition.profile_ids
    if not expected or len(expected) != len(set(expected)):
        raise ValueError("Default progression has invalid configuration membership")
    by_id = {}
    for profile in profiles:
        if not isinstance(profile, dict):
            raise ValueError("Default progression requires configuration manifests")
        identifier = profile.get("id")
        if not isinstance(identifier, str) or identifier in by_id:
            raise ValueError("Default progression requires unique configuration IDs")
        if (profile.get("scheme_id") != scheme_id or profile.get("version") != version
                or profile.get("profile_id", identifier) != identifier):
            raise ValueError("Default progression configuration identity differs from its release")
        by_id[identifier] = profile
    if set(by_id) != set(expected):
        raise ValueError("Default progression membership changed; a reviewed progression revision is required")
    sizes = definition.instance_sizes or range(1, len(expected) + 1)
    for number, identifier in zip(sizes, expected, strict=True):
        original = by_id[identifier].get("instance_size")
        if type(original) is not int or original != number:
            raise ValueError("Frozen configuration selector changed; do not rewrite protocol manifests")
    selected = definition.selected_profile_ids or expected
    if (len(selected) != len(set(selected)) or not set(selected).issubset(expected)
            or tuple(identifier for identifier in expected if identifier in set(selected)) != selected
            or selected[0] != expected[0] or selected[-1] != expected[-1]):
        raise ValueError("Default stages must be an ordered configuration subset retaining both endpoints")
    membership = {"scheme_id": scheme_id, "scheme_version": version,
                  "progression_version": definition.version,
                  "configuration_ids": expected, "stage_configuration_ids": selected}
    return {
        "id": f"{scheme_id}/{version}/default-progression/v{definition.version}",
        "name": "Default progression",
        "version": definition.version,
        "stage_count": len(selected),
        "configuration_count": len(expected),
        "available_configuration_count": len(expected),
        "membership_sha256": hashlib.sha256(json.dumps(membership, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "additional_configuration_ids": [identifier for identifier in expected if identifier not in set(selected)],
        "stages": [{"number": number, "profile_id": identifier}
                   for number, identifier in enumerate(selected, 1)],
        "rule": definition.rule,
        "parameter_space": definition.parameter_space,
        "endpoint": definition.endpoint,
        "status": definition.status,
        "limitations": definition.limitations,
        "selection_basis": definition.selection_basis,
    }
