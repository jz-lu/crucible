"""Curated display evidence for exact research releases.

This companion neither changes frozen challenge manifests nor estimates unknown
configurations. Existing manifest references remain authoritative. A consumer
may use a supplemental point only when that exact profile has no frozen value
for the requested metric. Qualitative models deliberately have no points.

The word ``bits`` in a point is the logarithm of its identified model's work
quantity, not a universal security level, proven lower bound or measured time.
"""
from copy import deepcopy


FORMAT = "crucible-security-references-v1"


def _source(title, url):
    return {"title": title, "url": url}


def _metric(explanation, *, models=(), estimates=()):
    return {"explanation": explanation, "models": list(models), "estimates": list(estimates)}


_SHOR = _source(
    "Shor: polynomial-time quantum factorization and discrete logarithms",
    "https://arxiv.org/abs/quant-ph/9508027v2")
_EC_SHOR = _source(
    "Roetteler et al.: quantum circuits for prime-field elliptic-curve discrete logarithms",
    "https://arxiv.org/abs/1706.06752v3")
_KYBER = _source(
    "Kyber v3.02: Table 4, primal Core-SVP estimates (2021-08-04)",
    "https://pq-crystals.org/kyber/data/kyber-specification-round3-20210804.pdf#page=21")
_FIPS = _source(
    "FIPS 203: ML-KEM parameter sets, Table 2; changes from Kyber, Appendix C",
    "https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf#page=48")
_FRODO = _source(
    "FrodoKEM security analysis: Table 6 and sections 7.2.2–7.2.3",
    "https://cic.iacr.org/p/2/3/25/pdf#page=25")


def _shor_metric(problem, *, elliptic_curve=False):
    return _metric(
        "A sufficiently capable quantum computer can use Shor's algorithm for "
        + problem + ", giving a polynomial-time recovery route. No configuration-specific "
        "quantum resource estimate is published here; an empty curve does not mean zero cost.",
        models=[{
            "id": "shor-polynomial-quantum-v1",
            "label": "Polynomial-time quantum recovery route",
            "unit": "Qualitative; no numerical work estimate",
            "scope": "The underlying " + problem + " problem for this exact release. "
                     "Recovering the private algebraic value is sufficient to compute the public-transcript KDF.",
            "assumptions": [
                "The quantum computation and reversible arithmetic can be executed with adequate accuracy.",
                "This is an algorithmic assessment; no physical device, error-correction budget or execution time is specified.",
            ],
            "limitations": [
                "Polynomial time is not zero work or a numerical security-bit estimate.",
                "Logical gates, logical qubits, physical qubits and wall-clock time require different explicit resource models.",
                "No curve is obtained by halving the classical reference.",
            ],
            "sources": [_SHOR, *([_EC_SHOR] if elliptic_curve else [])],
        }])


def _kyber_model(metric):
    return {
        "id": "kyber2021-primal-core-svp-" + metric,
        "label": "Published 2021 primal Core-SVP reference (" + metric + ")",
        "unit": "log2 Core-SVP work",
        "scope": "Only the n=256, q=3329, k=2, eta1=3, eta2=2, du=10, dv=4 endpoint. "
                 "Table 4 uses BKZ block size 406 and lattice dimension 999. "
                 "The correspondence is to the underlying lattice parameters, not to the complete ML-KEM transform.",
        "assumptions": [
            "One SVP call at BKZ block size beta, with cost 2^(0.292 beta) classically "
            "or 2^(0.265 beta) for the published quantum Grover-sieving model; exponential-memory access is free.",
            "The paper's heuristic treatment of the compression contribution applies to its attack analysis.",
        ],
        "limitations": [
            "Historical primal-only model; not a current exhaustive best-attack estimate or a proven lower bound.",
            "The original Kyber transform differs from ML-KEM. This parameter correspondence transfers no full-KEM security proof.",
            "Core-SVP exponents are not physical gate counts or measured time. The same table's refined classical gate estimate uses a different model.",
            "NIST category 1 is not converted into a universal 128-bit scalar, and no value is extrapolated to reduced degrees.",
        ],
        "sources": [_KYBER, _FIPS],
    }


_FRODO_QUANTUM_MODEL = {
    "id": "frodo-qrw-core-svp-quantum-v1",
    "label": "Published quantum random-walk Core-SVP reference",
    "unit": "log2 modeled lattice work",
    "scope": "Only the n=640 Frodo endpoint. The value 123.0 is the smallest raw "
             "underlying-LWE estimate among Table 6's Q-RW-Sieve attack rows "
             "(uSVP 123.0, BDD 124.0, dual 129.3 and dual-sieve-FFT 128.3).",
    "assumptions": [
        "The paper's Gaussian-LWE approximation, BKZ/GSA and Core-SVP model apply.",
        "Quantum random-walk sieving includes the paper's dimensions-for-free and arithmetic-vector overhead, "
        "with free quantum memory and unlimited coherent circuit depth.",
    ],
    "limitations": [
        "An underlying lattice-attack reference, not a quantum IND-CCA bound or a security lower bound.",
        "The reduction-adjusted 119 value from another table is not used; it describes a different claim.",
        "Quantum-memory and circuit-depth feasibility need separate assessment; this is not physical gate count or wall time.",
        "No extrapolation to smaller dimensions, and no replacement of the differently modeled frozen classical curve.",
    ],
    "sources": [_FRODO],
}


_REFERENCES = {
    ("teaching-dh-kem", "7"): {
        "classical": _metric(
            "Every configuration has a frozen subgroup-rho, interval-search and normalized "
            "number-field-sieve reference. These are limited classical attack models, not "
            "a security lower bound or a measured runtime; fixed-group preprocessing needs separate accounting."),
        "quantum": _shor_metric("finite-field discrete logarithms"),
    },
    ("rsa-kem", "5"): {
        "classical": _metric("Frozen balanced-factor rho and normalized number-field-sieve reference, inherited as a parameter-size heuristic only. Other factoring and inversion routes, finite-size costs and KDF security are outside this reference. New keys do not use the archived structured-prime sampler."),
        "quantum": _shor_metric("integer factorization"),
    },
    ("rsa-kem", "4"): {
        "classical": _metric(
            "Every configuration has a frozen balanced-factor rho and normalized number-field-sieve "
            "reference. It omits other factoring and inversion routes and does not certify this "
            "structured prime distribution or the full KEM."),
        "quantum": _shor_metric("integer factorization"),
    },
    ("dhkem-x25519", "curve-compressed-v2"): {
        "classical": _metric(
            "Every configuration has a frozen generic discrete-log reference, log2(q)/2 for its "
            "actual prime group order. Curve-specific algorithms, constants, memory tradeoffs "
            "and implementation attacks are outside that reference."),
        "quantum": _shor_metric("prime-field elliptic-curve discrete logarithms", elliptic_curve=True),
    },
    ("ml-kem", "compressed-research-v4"): {
        "classical": _metric(
            "The exact ML-KEM-512 endpoint has a published historical lattice-parameter attack reference. "
            "Reduced degrees have no calibrated estimate here; they do not inherit the endpoint's "
            "security or a scaled version of its number.",
            models=[_kyber_model("classical")],
            estimates=[{"profile_id": "module-lwe-v4-tier-6", "model_id": "kyber2021-primal-core-svp-classical", "bits": 118}]),
        "quantum": _metric(
            "A published quantum primal Core-SVP reference is available for the exact endpoint's "
            "lattice parameters. This model has no reviewed values for the five reduced-degree "
            "configurations, and it is not a full-KEM security bound.",
            models=[_kyber_model("quantum")],
            estimates=[{"profile_id": "module-lwe-v4-tier-6", "model_id": "kyber2021-primal-core-svp-quantum", "bits": 107}]),
    },
    ("frodokem", "anchor-research-v3"): {
        "classical": _metric(
            "The frozen lattice estimator supplies references for dimensions 136 through 640. "
            "Dimensions 8 through 128 encounter its small-block floor or unsupported regime, "
            "so their blank values are intentionally uncalibrated. The native message-space "
            "enumeration count uses different units and is not substituted for lattice work."),
        "quantum": _metric(
            "The published n=640 endpoint has a quantum random-walk sieving reference for the "
            "underlying LWE problem. Other research dimensions have not been assessed under "
            "this model; the single endpoint does not define an interpolated curve.",
            models=[_FRODO_QUANTUM_MODEL],
            estimates=[{"profile_id": "frodo-lwe-v3-tier-80", "model_id": "frodo-qrw-core-svp-quantum-v1", "bits": 123.0}]),
    },
    ("sntrup", "3"): {
        "classical": _metric(
            "Fourteen configurations have references from the pinned non-hybrid and hybrid attack "
            "search. The first thirteen small configurations are outside its supported calibration "
            "or hit a block-size floor. Exhaustive-input counts are reported separately, not used "
            "to fill these gaps with incompatible work units."),
        "quantum": _metric(
            "No reviewed quantum attack-cost model is attached to these exact research tuples and "
            "samplers. The existing classical hybrid reference cannot be converted by simply "
            "halving its exponent; missing values remain unknown."),
    },
    ("hqc", "modeled-research-v3"): {
        "classical": _metric(
            "The endpoint reproduces the August 2025 HQC-1 construction, historically submitted "
            "for NIST category 1. The October 2026 specification raises weights after new "
            "cryptanalysis; this release does not inherit that newer calibration. "
            "Attack-cost estimates for the endpoint and reduced configurations are still pending.",
            models=[{
                "id": "hqc2025-endpoint-reassessment-v1",
                "label": "Historical endpoint; current assessment pending",
                "unit": "Qualitative; no numerical work estimate",
                "scope": "The exact 2025 HQC-1 endpoint and its reduced research tuples, not the changed 2026 parameter sets.",
                "assumptions": ["An applicable attack assessment must use this release's actual weights, samplers and decoding problem."],
                "limitations": [
                    "A historical NIST category is not a current scalar attack-cost estimate.",
                    "The conditional honest-correctness calculation is not a confidentiality estimate or a security lower bound.",
                ],
                "sources": [
                    _source("HQC specification, 2025-08-22", "https://pqc-hqc.org/doc/hqc_specifications_2025_08_22.pdf"),
                    _source("HQC specification, 2026-10-12: updated parameters and attack analysis", "https://pqc-hqc.org/doc/hqc_specifications_2026_10_12.pdf"),
                ],
            }]),
        "quantum": _metric(
            "No reviewed quantum cost estimate is published for this exact research release. "
            "The historical endpoint category and the newer HQC parameter assessment are "
            "not numerical quantum estimates for these configurations."),
    },
    ("classic-mceliece", "length-research-v1"): {
        "classical": _metric(
            "Current attack-cost calibration is pending for this fixed-field, fixed-degree "
            "shortening study. Elementary Prange support-hit trials omit per-trial cost, "
            "improved decoding and structural attacks, so they are not plotted as security bits.",
            models=[{
                "id": "mceliece-structural-reassessment-20261017",
                "label": "Decoding and structural-attack assessment pending",
                "unit": "Qualitative; no numerical work estimate",
                "scope": "The registered Goppa-code distribution at m=12,t=64 and lengths 840 through 3488.",
                "assumptions": [
                    "Direct syndrome decoding and recovery of equivalent private structure must both be assessed.",
                    "Conditional structural-attack estimates require explicit heuristic, success, memory and preprocessing assumptions.",
                ],
                "limitations": [
                    "A public-code distinguisher is not by itself recovery of the shared key.",
                    "The published endpoint is an anchor, not a validated current 128-bit estimate for this study.",
                    "Do not equate Prange trials, arithmetic operations and measured attack time.",
                ],
                "sources": [
                    _source("Classic McEliece specification, 2022-10-23", "https://classic.mceliece.org/mceliece-spec-20221023.pdf"),
                    _source("Ghoshal et al.: structural distinction and heuristic recovery", "https://eprint.iacr.org/2026/1630"),
                    _source("Weis: improved structural recovery with explicit heuristic assumptions", "https://eprint.iacr.org/2026/1984"),
                ],
            }]),
        "quantum": _metric(
            "No reviewed quantum attack-cost model is attached to these exact shortened-code "
            "configurations. Quantum decoding estimates would need their own resource and "
            "success model alongside the relevant structural attacks."),
    },
}



# Classical bit-RAM curve nominations accepted for implementation (2026-12-28).
# Exact integer work/memory and premise scope are pinned by the published notes:
# CSIDH-KEM note 74fc60f3-94b9-4201-a66e-0a45fbd8366f rev 2;
# QFESTA Split note 5be6fa6e-1042-4e1b-938a-a3d608aaa414 rev 2.
# CSIDH-KEM: primary conditional envelope for all 64 profiles; optional unconditional A0_tile model documented (no attached estimates: hosted format allows one estimate per profile)
_REFERENCES[('csidh-kem', 'csidh-action-v1')] = {'classical': {'explanation': 'All 64 registered profiles carry exact-integer crucible-bit-ram-v1 classical '
                              'attack-work upper bounds for one fresh honest exchange. The primary series is '
                              'the conditional envelope E(n) = min(W_A0_tile(n), W_A1_k2(n)) with '
                              'per-profile premise scope: 48 profiles (n=16-63) depend on the unproved '
                              'one-box premise (H_coll)_n(7/50), 5 profiles (n=11-15) are discharged under '
                              'PARI/GRH-conditional class-group output, and 11 profiles (n=64-74) are '
                              'unconditional. An optional fully unconditional A0_tile model (success >= '
                              '0.502900, max gap 10.0523 bits at n=29) is documented as a second model '
                              'record; the attached 64 points use the primary envelope model because the '
                              'hosted format allows one estimate per profile. These are constructive upper '
                              'bounds, not security lower bounds. Units are log2 bit operations and are not '
                              'comparable to Core-SVP or other cost models without conversion.',
               'models': [{'id': 'csidh-classical-envelope-bit-ram-v1',
                           'label': 'Classical bit-RAM attack-cost envelope for CSIDH-KEM '
                                    '(crucible-bit-ram-v1)',
                           'unit': 'log2 bit operations',
                           'scope': 'All 64 registered profiles csidh-n11..csidh-n74 of '
                                    'csidh-kem@csidh-action-v1; one fresh honest exchange, passive recovery '
                                    'of the complete 32-byte shared key, model crucible-bit-ram-v1 (unit '
                                    'log2 bit operations; peak storage reported separately in the supporting '
                                    'note), success >= 1/2. Per-profile premise scope: unconditional at '
                                    'n=64-74; exhaustive-coverage discharge conditional on '
                                    'PARI/GRH-conditional class-group output at n=11-15; conditional on the '
                                    'single unproved one-box premise (H_coll)_n(7/50) at n=16-63.',
                           'assumptions': ['Exact integer budgets in crucible-bit-ram-v1 with all '
                                           'target-specific setup, transcript I/O and the final SHA3-256 '
                                           'charged; primary karatsuba_montgomery arithmetic column '
                                           '(schoolbook column stored as reference).',
                                           'n=16-63 (48 profiles): conditional on the unproved one-box '
                                           'premise (H_coll)_n(7/50), Pr_{a<-[-5,5]^n}[N(a)>=1] >= 43/50 for '
                                           'the recorded boxes; conditional-row success >= 1408949/1638400 = '
                                           '0.859954.',
                                           'n=11-15 (5 profiles): (H_coll)_n discharged by exhaustive finite '
                                           'coverage conditional on the PARI quadclassunit class-group '
                                           'output (GRH-conditional; n=13 weighted epsilon_H = 6.273e-6; '
                                           'n=11,12,14,15 epsilon_H = 0).',
                                           'n=64-74 (11 profiles): unconditional subject only to the '
                                           "scheme's registered action-arithmetic correctness boundary and "
                                           'primality status.',
                                           'No hardness or random-oracle assumption; budgets use the '
                                           'rigorous class-number upper bound H_up(p) inside A1_k2 boxes '
                                           '(B_L B_R >= 2 H_up), never exact class numbers; h_est and N_eff '
                                           '= min(11^n, h_est) are display-only heuristic references.',
                                           'Primality of all 64 p is unconditional via stored Lucas N+1 '
                                           'certificates (64/64 verified; 1,265/1,265 rejected '
                                           'smallest-prime-rule candidates witnessed composite).'],
                           'limitations': ['Constructive upper bound, not a lower bound on security and not '
                                           'an optimality claim over all attacks.',
                                           'Envelope E(n) = min(W_A0_tile(n), W_A1_k2(n)): A1_k2 wins '
                                           'n=11-63 (53 profiles), A0_tile wins n=64-74 (11 profiles); '
                                           'maximum step gap 3.2416 bits at n=63 vs the heuristic '
                                           '2*sqrt(N_eff) step-count reference; same-model conversion to '
                                           'competing literature attacks remains unpinned.',
                                           'Optimizers are deterministic heuristic candidate searches with '
                                           'exact budgets rechecked; exact-h rows are an uncharged '
                                           'sensitivity and are not in this series.',
                                           'No interpolation or off-profile values; not comparable to '
                                           'Core-SVP or other cost models without conversion.',
                                           'Peak storage log2 M is reported separately in the supporting '
                                           'note, not as a second axis; exact integer W and M are pinned in '
                                           'the published note and its artifacts.'],
                           'sources': [{'title': 'Classical bit-RAM attack estimate for CSIDH-KEM '
                                                 '(csidh-action-v1): tiled box MITM and conditional '
                                                 'action-box envelope — revision 2',
                                        'url': 'https://crucible.fail/#notebook?note=74fc60f3-94b9-4201-a66e-0a45fbd8366f&revision=2&sha256=17b9780aa488fe8d2ac05b15f2a1b63251ded2e116b659ce0e962e85b3e7309f'},
                                       {'title': 'CSIDH: An Efficient Post-Quantum Commutative Group Action '
                                                 '(ASIACRYPT 2018; ePrint 2018/383)',
                                        'url': 'https://eprint.iacr.org/2018/383'},
                                       {'title': 'HyperSolver: Asymptotically and Concretely Accelerating '
                                                 'the Delfs–Galbraith Attack using Isogeny Ladders (ePrint '
                                                 '2026/1823)',
                                        'url': 'https://eprint.iacr.org/2026/1823'}]},
                          {'id': 'csidh-classical-a0tile-bit-ram-v1',
                           'label': 'Unconditional tiled box meet-in-the-middle A0_tile for CSIDH-KEM '
                                    '(crucible-bit-ram-v1)',
                           'unit': 'log2 bit operations',
                           'scope': 'Same experiment and model and all 64 registered profiles; deterministic '
                                    'coordinate-wise direct-sum tiling MITM over a covered subset I = prod '
                                    'I_i subset [-5,5]^n with |U_i||V_i| = c_i; success >= '
                                    '5307932847/10554638336 = 0.502900 over uniform honest secrets at every '
                                    'profile; unconditional.',
                           'assumptions': ["Unconditional: only the scheme's registered action-arithmetic "
                                           'correctness boundary and primality status; no (H_coll), no H_up, no '
                                           'class number, and no collision or distribution premise on phi.',
                                           'All target-specific setup, transcript I/O and final SHA3-256 '
                                           'charged; exact integer W and M at all 64 profiles.'],
                           'limitations': ['Unconditional baseline; up to 10.0523 bits above the heuristic '
                                           '2*sqrt(N_eff) step-count reference in the middle (n=29), i.e. '
                                           '0.0523 bits above the 10-bit review threshold; not the headline '
                                           'competitive estimate.',
                                           'Constructive upper bound, not a lower bound on security; no '
                                           'interpolation; not comparable to other cost models without '
                                           'conversion.',
                                           'The hosted security_references format allows only one estimate '
                                           'per profile per metric; the 64 attached estimates use the '
                                           'primary envelope model. This unconditional model is included as '
                                           'a documented option; plotting it instead (or as a separate '
                                           'selection) is a curation choice.'],
                           'sources': [{'title': 'Classical bit-RAM attack estimate for CSIDH-KEM '
                                                 '(csidh-action-v1): tiled box MITM and conditional '
                                                 'action-box envelope — revision 2',
                                        'url': 'https://crucible.fail/#notebook?note=74fc60f3-94b9-4201-a66e-0a45fbd8366f&revision=2&sha256=17b9780aa488fe8d2ac05b15f2a1b63251ded2e116b659ce0e962e85b3e7309f'},
                                       {'title': 'CSIDH: An Efficient Post-Quantum Commutative Group Action '
                                                 '(ASIACRYPT 2018; ePrint 2018/383)',
                                        'url': 'https://eprint.iacr.org/2018/383'},
                                       {'title': 'HyperSolver: Asymptotically and Concretely Accelerating '
                                                 'the Delfs–Galbraith Attack using Isogeny Ladders (ePrint '
                                                 '2026/1823)',
                                        'url': 'https://eprint.iacr.org/2026/1823'}]}],
               'estimates': [{'profile_id': 'csidh-n11',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 40.6703},
                             {'profile_id': 'csidh-n12',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 42.3858},
                             {'profile_id': 'csidh-n13',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 43.9625},
                             {'profile_id': 'csidh-n14',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 45.7239},
                             {'profile_id': 'csidh-n15',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 48.7315},
                             {'profile_id': 'csidh-n16',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 50.473},
                             {'profile_id': 'csidh-n17',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 52.3453},
                             {'profile_id': 'csidh-n18',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 53.7358},
                             {'profile_id': 'csidh-n19',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 55.3212},
                             {'profile_id': 'csidh-n20',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 57.3347},
                             {'profile_id': 'csidh-n21',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 58.7146},
                             {'profile_id': 'csidh-n22',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 60.478},
                             {'profile_id': 'csidh-n23',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 62.5799},
                             {'profile_id': 'csidh-n24',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 64.2338},
                             {'profile_id': 'csidh-n25',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 67.3626},
                             {'profile_id': 'csidh-n26',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 69.2473},
                             {'profile_id': 'csidh-n27',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 71.0881},
                             {'profile_id': 'csidh-n28',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 72.7155},
                             {'profile_id': 'csidh-n29',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 74.522},
                             {'profile_id': 'csidh-n30',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 76.6118},
                             {'profile_id': 'csidh-n31',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 78.2758},
                             {'profile_id': 'csidh-n32',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 80.1472},
                             {'profile_id': 'csidh-n33',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 82.3945},
                             {'profile_id': 'csidh-n34',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 84.0822},
                             {'profile_id': 'csidh-n35',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 85.914},
                             {'profile_id': 'csidh-n36',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 87.7891},
                             {'profile_id': 'csidh-n37',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 89.5692},
                             {'profile_id': 'csidh-n38',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 91.517},
                             {'profile_id': 'csidh-n39',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 93.4151},
                             {'profile_id': 'csidh-n40',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 95.5046},
                             {'profile_id': 'csidh-n41',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 97.4281},
                             {'profile_id': 'csidh-n42',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 99.2743},
                             {'profile_id': 'csidh-n43',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 103.2236},
                             {'profile_id': 'csidh-n44',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 104.9719},
                             {'profile_id': 'csidh-n45',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 106.782},
                             {'profile_id': 'csidh-n46',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 108.8041},
                             {'profile_id': 'csidh-n47',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 110.8531},
                             {'profile_id': 'csidh-n48',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 112.8261},
                             {'profile_id': 'csidh-n49',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 115.1181},
                             {'profile_id': 'csidh-n50',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 117.3372},
                             {'profile_id': 'csidh-n51',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 118.877},
                             {'profile_id': 'csidh-n52',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 120.9116},
                             {'profile_id': 'csidh-n53',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 123.2166},
                             {'profile_id': 'csidh-n54',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 125.0444},
                             {'profile_id': 'csidh-n55',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 127.0675},
                             {'profile_id': 'csidh-n56',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 129.2826},
                             {'profile_id': 'csidh-n57',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 131.2492},
                             {'profile_id': 'csidh-n58',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 133.3337},
                             {'profile_id': 'csidh-n59',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 135.5678},
                             {'profile_id': 'csidh-n60',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 137.5009},
                             {'profile_id': 'csidh-n61',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 139.5463},
                             {'profile_id': 'csidh-n62',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 141.7992},
                             {'profile_id': 'csidh-n63',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 143.6768},
                             {'profile_id': 'csidh-n64',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 145.5363},
                             {'profile_id': 'csidh-n65',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 147.3135},
                             {'profile_id': 'csidh-n66',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 149.0522},
                             {'profile_id': 'csidh-n67',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 150.826},
                             {'profile_id': 'csidh-n68',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 152.5672},
                             {'profile_id': 'csidh-n69',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 154.3277},
                             {'profile_id': 'csidh-n70',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 156.0778},
                             {'profile_id': 'csidh-n71',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 157.8454},
                             {'profile_id': 'csidh-n72',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 159.6012},
                             {'profile_id': 'csidh-n73',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 161.3682},
                             {'profile_id': 'csidh-n74',
                              'model_id': 'csidh-classical-envelope-bit-ram-v1',
                              'bits': 163.1047}]},
 'quantum': {'explanation': 'No reviewed quantum attack-cost curve is attached to this exact release and '
                            'profiles. The published classical bit-RAM bounds do not convert into a quantum '
                            'estimate, and an empty quantum curve does not mean zero cost.',
             'models': [],
             'estimates': []}}

# QFESTA Split: optimized meet-in-the-middle for all 32 tiers; t>=56 conditional on (H_ta)+decoder boundary, t<=52 additionally on (H_sep)
_REFERENCES[('qfesta-kem', 'qfesta-split-v1')] = {'classical': {'explanation': 'All 32 registered profiles carry exact-integer crucible-bit-ram-v1 classical '
                              'attack-work upper bounds for one fresh honest exchange, from the specified '
                              'meet-in-the-middle attack on the second ciphertext record. The optimized '
                              'column is the primary series; peak storage is reported separately in the '
                              "supporting note. The 11 profiles t>=56 depend only on the protocol's "
                              'independent-tape premise (H_ta) and its honest decoder/walk round-trip '
                              'boundary; the 21 toy-scale profiles t<=52 additionally depend on the scoped '
                              'premise (H_sep). These are constructive upper bounds, not security lower '
                              'bounds.',
               'models': [{'id': 'qfesta-classical-mitm-bit-ram-v1',
                           'label': 'Classical meet-in-the-middle on the second ciphertext record '
                                    '(crucible-bit-ram-v1)',
                           'unit': 'log2 bit operations',
                           'scope': 'All 32 registered profiles qfesta-t10..qfesta-t128 of '
                                    'qfesta-kem@qfesta-split-v1; one fresh honest exchange, recovery of the '
                                    '49-byte shared key, model crucible-bit-ram-v1, all target-specific '
                                    'setup and transcript I/O charged, success >= 1/2. For t>=56 conditional '
                                    "only on the protocol's independent-tape premise (H_ta) and its honest "
                                    'decoder/walk round-trip boundary; for t<=52 (21 toy-scale tiers) '
                                    'additionally on the weak scoped distributional premise (H_sep; x-test '
                                    'verifier, cap 16).',
                           'assumptions': ['Exact integer budgets at every tier with startup, decoding, '
                                           'startup-trial tails, sorting, verification, transcript I/O and '
                                           'key derivation charged; peak storage reported separately in the '
                                           'supporting note, not as a second axis.',
                                           "t>=56 (11 profiles): conditional only on the protocol's "
                                           'independent-tape premise (H_ta) and its honest decoder/walk '
                                           'round-trip boundary; matched-pair tail and replay soundness are '
                                           'proved (Theorems TL and RV); success > 1/2 from the explicit '
                                           'failure tails (startup 8(2/3)^34 < 2^-16, decoder slot cap '
                                           '4(3/4)^64 < 2^-24.5, tail Markov <= 1/4, replay spurious '
                                           'acceptance <= 24 B_t^2/N_L).',
                                           't<=52 (21 toy-scale profiles): additionally conditional on the '
                                           'quantitative scoped premise (H_sep) with cap 16 and automorphic '
                                           'matched pairs; no t>=56 claim uses (H_sep).',
                                           'No hardness assumption; no unproved claim at t>=56 beyond the '
                                           "protocol's own conditions."],
                           'limitations': ['Constructive upper bound, not a lower bound on security and not '
                                           'an optimality claim over all attacks.',
                                           'Optimized column is the primary series; the baseline '
                                           'common.py-envelope column is an optional secondary series '
                                           '(163.448 at t=128) and is conditional on (H_sep) at t<=52.',
                                           'No interpolation or off-profile values; not comparable to '
                                           'Core-SVP or other cost models without conversion.',
                                           'Headroom audit: no cheap >=5-bit improvement; nearest converted '
                                           'competing lower bound (masked-torsion guess plus dim-8 SIDH) >= '
                                           '2^163.795 lies 5.15 bits above W at t=128.'],
                           'sources': [{'title': 'Classical bit-RAM attack estimate for QFESTA Split '
                                                 '(qfesta-split-v1) — revision 2',
                                        'url': 'https://crucible.fail/#notebook?note=5be6fa6e-1042-4e1b-938a-a3d608aaa414&revision=2&sha256=3a7368ce31ebc1d8e162c7f5c361419621ab27bbbf7b20d68dc02c50a1678cc0'},
                                       {'title': 'QFESTA: Efficient Algorithms and Parameters for '
                                                 'Isogeny-Based Encryption using Quaternion Algebras (ePrint '
                                                 '2023/1468)',
                                        'url': 'https://eprint.iacr.org/2023/1468'}]}],
               'estimates': [{'profile_id': 'qfesta-t10',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 35.6141},
                             {'profile_id': 'qfesta-t11',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 35.837},
                             {'profile_id': 'qfesta-t12',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 36.6306},
                             {'profile_id': 'qfesta-t13',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 38.2363},
                             {'profile_id': 'qfesta-t14',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 38.2868},
                             {'profile_id': 'qfesta-t15',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 39.6536},
                             {'profile_id': 'qfesta-t16',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 41.5961},
                             {'profile_id': 'qfesta-t17',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 41.5895},
                             {'profile_id': 'qfesta-t18',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 43.5047},
                             {'profile_id': 'qfesta-t20',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 45.4248},
                             {'profile_id': 'qfesta-t22',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 47.0398},
                             {'profile_id': 'qfesta-t24',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 50.4791},
                             {'profile_id': 'qfesta-t26',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 52.2936},
                             {'profile_id': 'qfesta-t28',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 54.1156},
                             {'profile_id': 'qfesta-t30',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 55.9506},
                             {'profile_id': 'qfesta-t32',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 59.1127},
                             {'profile_id': 'qfesta-t36',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 62.7869},
                             {'profile_id': 'qfesta-t40',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 67.8772},
                             {'profile_id': 'qfesta-t44',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 71.3513},
                             {'profile_id': 'qfesta-t48',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 76.2124},
                             {'profile_id': 'qfesta-t52',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 79.6413},
                             {'profile_id': 'qfesta-t56',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 84.7454},
                             {'profile_id': 'qfesta-t60',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 88.1147},
                             {'profile_id': 'qfesta-t64',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 92.9344},
                             {'profile_id': 'qfesta-t72',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 101.2687},
                             {'profile_id': 'qfesta-t80',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 109.4821},
                             {'profile_id': 'qfesta-t88',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 117.8182},
                             {'profile_id': 'qfesta-t96',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 126.0619},
                             {'profile_id': 'qfesta-t104',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 134.3168},
                             {'profile_id': 'qfesta-t112',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 142.3087},
                             {'profile_id': 'qfesta-t120',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 150.4767},
                             {'profile_id': 'qfesta-t128',
                              'model_id': 'qfesta-classical-mitm-bit-ram-v1',
                              'bits': 158.6427}]},
 'quantum': {'explanation': 'No reviewed quantum attack-cost curve is attached to this exact release and '
                            'profiles. The published classical bit-RAM bounds do not convert into a quantum '
                            'estimate, and an empty quantum curve does not mean zero cost.',
             'models': [],
             'estimates': []}}


def for_release(scheme_id, version):
    """Return fresh presentation evidence, or None for an unreviewed identity."""
    key = (scheme_id, str(version))
    metrics = _REFERENCES.get(key)
    if metrics is None:
        return None
    return {"format": FORMAT, "scheme_id": key[0], "version": key[1], "revision": 1,
            "metrics": deepcopy(metrics)}
