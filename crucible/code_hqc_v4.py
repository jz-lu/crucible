"""HQC v5.1 staged research construction; historical versions remain immutable."""
from pathlib import Path
import hashlib
from .code_generators import Adapter, GenerationLimit, Unavailable as GenerationUnavailable

SCHEME_ID, SCHEME_VERSION = 'hqc', 'staged-v51-research-v4'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SIZE_PARAMETER = {
    'name': 'Challenge level', 'meaning': 'One exact HQC v5.1 research parameter tuple; not security bits',
    'mapping': 'All secret weights w=1..67; encryption/error weights ceil(76w/67). The reviewed table selects three explicit RM repetition bands and a natural RS dimension/ring rule, ending at HQC-1 v5.1. The exact code_native_profiles.json table and linked note define the rule and boundary choices. No attack estimate defines the progression.',
    'comparison_scope': 'scheme-version',
}
CORRECTNESS_SPEC = {
    'kind': 'statistical', 'failure_bound_exponent': 127, 'policy_id': 'crucible-honest-agreement-128-v2',
    'failure_bound': 'Under the stated premises, joint probability of completion and honest rejection or unequal keys <=2^-127 across this release. This is not the usual 2^-128 target. The endpoint Model-2 report is approximately 2^-127.9; no rounding to 128.',
    'argument': 'Weights 1..10 have zero mathematical disagreement by the deterministic support/decoder argument. Weights 11..66 have the conditional Model-1 <=2^-128 bound with the finite-word adjustment. At weight 67, the published HQC v5.1 Model-2 analysis reports approximately 2^-127.9; its conservative <=2^-127 envelope is an explicit premise, not an independently reproduced exact tail certificate. The weakest envelope is stated here; stronger configuration-specific claims remain in each manifest and exact note.',
    'scope': 'Let A be completion of the bounded honest generation attempt and F be honest Decaps rejection (including implicit-rejection fallback) or unequal shared keys. The claimed bound is Pr[A and F] <= B. Among completed attempts only Pr[F|A] <= B/Pr[A] follows without an additional completion argument. Entropy errors, sampler exhaustion and external resource aborts are excluded mathematical completion outcomes. The present native transport does not identify every underlying error cause: a nonzero generation exit fails closed as an implementation incident and quarantines the profile. The service does not retry a disagreement; served challenge transcripts are additionally conditioned on agreement. No per-key or adaptive chosen-ciphertext failure-oracle claim is made.',
    'assumptions': 'An explicit premise that finite seeded expansion preserves the stated failure envelope, together with the joint decoder-tail transfer premises for reduced configurations; the exact published Model-2 envelope and its applicability at the endpoint; faithful arithmetic, codec, rejection and sampling implementation. Empirical honest agreement does not establish negligible failure probabilities.',
    'evidence_status': 'Exact finite support argument at weights 1..10; model-qualified evidence at 11..66; external published endpoint analysis under explicit premises. Exact-spec correctness exception remains a separate admission decision.',
    'implementation_checks': 'All 67 operation adapters passed independent arithmetic/codec checks, Linux ASan/UBSan and source inventory checks. Exact endpoint KATs match upstream. All 67 bounded CPQ1 generators passed one unconditioned honest draw in retained run 47307382688; no statistical tail or C-program proof is claimed.',
}
DESCRIPTION = {
    'name': 'HQC', 'parameter_label': 'binary ring length', 'size_parameter': SIZE_PARAMETER,
    'correctness_envelope': CORRECTNESS_SPEC,
    'public_key': 'Exact v5.1 seeded public key encoding: public seed and n-bit syndrome, lowercase hexadecimal in JSON',
    'ciphertext': 'Exact tuple-specific v5.1 u/v/salt ciphertext encoding, lowercase hexadecimal in JSON; unused padding bits obey the retained native format',
    'transform': 'HQC v5.1 salted KEM transform and 32-byte shared secret; reduced configurations use the exact reviewed shortened native message/codec, with no application KDF',
    'distribution': 'One key generation and one encapsulation from the pinned v5.1 native implementation, with OS entropy, full declared seed and salt sizes, and the tuple-specific native message dimension. The native samplers and their documented finite-word behavior are retained. Key-generation/resource failures stop the attempt without a challenge; the current transport conservatively reports nonzero native exits as implementation incidents, without claiming to distinguish entropy failure from sampler exhaustion. No retry depends on whether Decaps agrees.',
    'algorithms': {
        'keygen': 'Execute pinned HQC v5.1 KeyGen at the exact (n,w) tuple using the retained seeded support sampling and public ring product. Keep the private seed/key internal; expose only the native public key.',
        'encapsulate': 'Sample the native message and salt; derive the v5.1 encapsulation randomness and supports at wr=we=ceil(76w/67). Form u and the truncated/noisy concatenated RS/RM encoding v; return the exact serialized ciphertext and v5.1 shared key. The linked source and note define byte framing, domains, polynomial arithmetic and each decoder parameter.',
        'decapsulate': 'Execute the same tuple-specific v5.1 ring arithmetic, nearest-RM and RS decoder, re-encryption check and implicit-rejection path. A rejection or unequal honest key is a failed correctness check, never a reason to generate another draw.',
    },
    'security_claim': 'Conditional passive full-key recovery claim under the exact seeded message-recovery and key-and-coins hash-transfer premises in the bound note. A per-configuration reduction to quasi-cyclic syndrome decoding is not supplied. No new numerical attack-work estimate, IND-CCA theorem, monotone security ladder or inherited security category is asserted for reduced parameters.',
    'assumptions': 'The exact seeded message-recovery experiment and key-and-coins hash-transfer premise, including native message, support and public-transcript restrictions. The note does not reduce these per-configuration premises to standard quasi-cyclic syndrome-decoding assumptions; a syndrome equation alone is not such a reduction. The endpoint is the published v5.1 anchor, not evidence that every smaller tuple meets its claimed security level.',
    'correctness_evidence': CORRECTNESS_SPEC['evidence_status'],
    'implementation_checks': CORRECTNESS_SPEC['implementation_checks'],
    'references': [
        {'title': 'HQC v5.1 specification', 'url': 'https://pqc-hqc.org/doc/hqc_specifications_v5.1.pdf'},
        {'title': 'Exact public implementation and parameter source', 'url': 'https://github.com/countableclouds/crucible-kems/tree/d479d6630d6b63009bd455bd70274d212c03b739'},
    ],
}
_adapter = Adapter(__file__, SCHEME_ID, SCHEME_VERSION, DESCRIPTION)
get_manifest, manifests, generate = _adapter.get_manifest, _adapter.manifests, _adapter.generate
artifact_manifest, verify_artifact = _adapter.artifact_manifest, _adapter.verify_artifact
profile_for_size = _adapter.profile_for_size


def source_bytes():
    return Path(__file__).read_bytes()
