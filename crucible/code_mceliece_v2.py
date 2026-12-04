"""Rate-anchored Classic McEliece progression with exact native encodings."""
from pathlib import Path
import hashlib
from .code_generators import Adapter, GenerationLimit, Unavailable as GenerationUnavailable

SCHEME_ID, SCHEME_VERSION = 'classic-mceliece', 'rate-research-v2'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SIZE_PARAMETER = {
    'name': 'Challenge level', 'meaning': 'One exact rate-anchored binary Goppa-code tuple; not security bits',
    'mapping': 'For every t=2..64 choose the smallest m>=2 with n=8*ceil(3488*m*t/6144)<=2^m. This preserves the endpoint parity fraction up to byte alignment. The table pins each binary field and extension polynomial, seeded support encoding and all native byte sizes. The last tuple is (m,n,t)=(12,3488,64); no attack estimate chooses the tuples.',
    'comparison_scope': 'scheme-version',
}
CORRECTNESS_SPEC = {
    'kind': 'perfect', 'failure_bound': '0',
    'policy_id': 'crucible-honest-agreement-128-v2',
    'argument': 'Key generation selects an irreducible degree-t Goppa polynomial, distinct support avoiding its roots, and a nonsingular systematic block. The square-free binary Goppa code has minimum distance at least 2t+1. For an exact weight-t error, the faithful decoder returns that unique error and passes weight/syndrome checks, so the final KEM hash inputs agree. A finite implementation test is not a proof of the whole C program.',
    'scope': 'Fresh honest completed KeyGen/Encaps/Decaps. Honest rejection or implicit-rejection fallback counts as failure. Entropy failures, bounded key-generation/FixedWeight exhaustion and external resource aborts are excluded completion outcomes, not successful exchanges. The current native transport does not identify all underlying error causes: a nonzero generation exit fails closed as an implementation incident and quarantines the profile. No retry is conditioned on observed agreement.',
    'assumptions': 'The pinned irreducible-field and extension-polynomial certificates, binary Goppa distance/decoder theorem, faithful seeded sampling, arithmetic, canonical serialization and rejection implementation.',
    'evidence_status': 'Mathematical zero-failure argument with explicit implementation premises; finite independent-reference and endpoint conformance evidence.',
    'implementation_checks': 'All 63 native operation configurations passed independent reference comparisons, Linux ASan/UBSan and boundary/entropy/exhaustion checks. Three complete endpoint transcripts match a separately compiled upstream implementation (not claimed official KATs). All 63 bounded CPQ1 generators passed one honest draw in run 47307382688.',
}
DESCRIPTION = {
    'name': 'Classic McEliece', 'parameter_label': 'binary code length', 'size_parameter': SIZE_PARAMETER,
    'public_key': 'Canonical row-major packed systematic parity-check matrix; exact per-row byte width and padding for the tuple, lowercase hexadecimal in JSON',
    'ciphertext': 'Canonical packed syndrome of the sampled exact weight-t error; native padding rules, lowercase hexadecimal in JSON',
    'transform': 'Exact retained Classic McEliece KEM hashing with 32-byte shared key and implicit rejection; no application KDF',
    'distribution': 'Fresh OS entropy seeds the pinned field, irreducible Goppa-polynomial, support and systematic-block construction; Encaps samples the exact specified FixedWeight distribution. Key generation and FixedWeight sampling each have the retained finite attempt limit; exhaustion stops generation. Native nonzero exits are conservatively recorded as implementation incidents; the service does not separately identify entropy failure versus exhaustion. Native seed expansion, canonical support serialization and finite-width mappings remain part of this exact implementation, not an ideal uniformity claim.',
    'algorithms': {
        'keygen': 'Expand a fresh seed using the pinned construction; construct the irreducible Goppa polynomial and distinct support, derive the binary parity-check matrix, and require an invertible systematic block. Serialize its public nonidentity block and the canonical private support/control data. Bound the native retry loop as specified; exhaustion aborts.',
        'encapsulate': 'Use the retained FixedWeight sampler for an exact weight-t vector, compute its syndrome under the systematic public matrix, serialize canonical syndrome bits, and hash the exact native KEM framing to the 32-byte key. No reduced seed-entropy substitute is used.',
        'decapsulate': 'Decode using the exact binary extension fields and Goppa private key; validate recovered weight, syndrome and canonical padding, then select the recovered error or the native private fallback for implicit rejection and hash the specified KEM framing. Honest rejection or unequal keys is a failed correctness check without a retry.',
    },
    'security_claim': 'Conditional passive full-key recovery under the exact public-code, fixed-weight syndrome and hash-model premises in the note. Reduced tuples inherit no published security category. No new numerical attack-work estimate or complete chosen-ciphertext security reduction is asserted.',
    'assumptions': 'Hardness for this exact seeded Goppa public-key distribution and its correlated weight-t syndrome transcript, plus the declared hash model. Solving unconstrained binary linear equations is not the assumed hard problem; finding the required sparse error is. Canonical seeded formats and shortened fields are part of the claim.',
    'correctness_evidence': CORRECTNESS_SPEC['evidence_status'],
    'implementation_checks': CORRECTNESS_SPEC['implementation_checks'],
    'references': [
        {'title': 'Classic McEliece specification', 'url': 'https://classic.mceliece.org/mceliece-spec-20221023.pdf'},
        {'title': 'Exact public implementation and rate progression', 'url': 'https://github.com/countableclouds/crucible-kems/tree/d479d6630d6b63009bd455bd70274d212c03b739'},
    ],
}
_adapter = Adapter(__file__, SCHEME_ID, SCHEME_VERSION, DESCRIPTION)
get_manifest, manifests, generate = _adapter.get_manifest, _adapter.manifests, _adapter.generate
artifact_manifest, verify_artifact = _adapter.artifact_manifest, _adapter.verify_artifact
profile_for_size = _adapter.profile_for_size


def source_bytes():
    return Path(__file__).read_bytes()
