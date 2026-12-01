"""Explicit candidate specification; no legacy sampler/KDF claims inherited."""
from . import rsa_v5 as rsa


def specification():
    from .protocol_specs import ProtocolSpec, canonical_spec
    profiles=rsa.manifests(); first=profiles[0]; native=profiles[30]
    source='/api/protocol/source?scheme_id=rsa-kem&version=5'
    correctness=first['correctness']
    result={
        'format':'crucible-kem-spec-v1','name':'RSA over an integer modulus','version':'5',
        'summary':'RFC 9690 RSA-KEM with KDF3/SHA-256; normal-size native RSA keys and reduced research configurations.',
        'algorithms':{
            'setup':'Select the exact stage and modulus length. Fixed e=65537; no shared modulus or secret setup.',
            'keygen':'For L<1024: '+first['algorithms']['keygen']+'. For L>=1024: '+native['algorithms']['keygen']+'. Verify exact product/factor lengths, distinctness and inverse relation. The small path has a shared 131072 candidate / 64 pair cap, with a 5-second deadline checked between Python operations. Native keygen is checked after return, not forcibly interrupted.',
            'encapsulate':first['algorithms']['encapsulate']+'. Require exact public-key width, odd L-bit N and e=65537; invalid input raises ValueError.',
            'decapsulate':first['algorithms']['decapsulate']+' Internal private keys are keygen outputs; structural validation is not arbitrary-factor primality certification. Python modular powers are variable-time; there is no exposed decapsulation oracle.',
        },
        'parameters':{'tier_meaning':'Stage ordinal on this release-specific progression, not security bits.',
            'supported_tiers':{'kind':'range','min':1,'max':50,'step':1},
            'mapping':'Stage s uses the s-th modulus length in '+str(list(rsa.MODULUS_BITS_BY_STAGE))+'. Stable profile ID rsa-v5-stage-s.',
            'distribution':'Below 1024 bits: '+first['distribution']+' At or above 1024: '+native['distribution'],
            'reuse':'Only the public exponent and profile are shared. Each issued instance uses fresh factors and encapsulation randomness. Retrieving an already issued instance returns that same instance.'},
        'encoding':{'public_key':first['encoding']['public_key']+'; N has ceil(L/8) bytes. Not DER or CMS.',
            'private_key':'Internal PrivateKey(p,q,d) with Python integers; no participant-upload or serialized private-key format. Private values remain internal to generation and agreement checking.',
            'ciphertext':'Exactly ceil(L/8) big-endian bytes; reject values outside [0,N-1].',
            'shared_secret':'32 bytes: SHA256(00000001 || I2OSP(z,ceil(L/8))); prefix is four binary bytes, otherInfo empty. KDF3 counter starts at one. No transcript/profile fields enter the hash.',
            'shared_secret_bytes':32},
        'correctness':{'kind':'statistical','failure_bound':correctness['failure_bound'],'failure_bound_exponent':128,
            'argument':correctness['argument'],
            'justification':{'kind':'model-based-analysis',
                'statement':'For all profiles, honest agreement failure <=2^-128 conditional on successful key generation and the declared output-validity premise.',
                'conditions':'Assume Pr[invalid prime key | successful key generation] <=2^-128 for each profile, faithful RNG/arithmetic/encoding. Never condition on successful agreement. Small-sampler error <=2^-175 per invocation suffices if keygen success probability >=2^-47; native-generator assurance and successful-issuance conditioning need review.',
                'derivation':'For valid prime keys CRT proves agreement for every z. Bound failure on invalid keys by one and apply total probability. This proves the implication, not the generator-validity premise. Native-library naming and sampled roundtrips are not proofs of that premise.',
                'configuration_coverage':'Every registered rsa-v5-stage-1 through rsa-v5-stage-50; both generator paths and their conditioning are explicit.'},
            'scope':correctness['scope']+' '+correctness['assumptions'],
            'evidence':'The output-validity premise is unproved across all generator/runtime configurations. Algebraic failure is zero for valid prime keys. Small-sampler composite acceptance <=2^-175 per bounded invocation; successful-issuance conditioning and native-backend analysis remain explicit. An optional exact primality audit checks the published public test keys only, not future generated keys. See docs/evidence/rsa-v5-20261130.json and the note.'},
        'security':{'notion':'Single honest public-instance complete shared-key recovery.',
            'model':'Classical attacker, one target and one output; all setup charged. Ideal-hash inversion reduction and a separately stated concrete SHA-256 transfer premise. No decryption oracle.',
            'claim':'For valid keys, recovery probability <= epsilon_inv(B_prime)+2^-256+delta under explicit inversion and hash-transfer premises. No numerical lower bound is assigned. The candidate bit-RAM trial-division model gives a separate constructive work/storage upper bound with success one.',
            'assumptions':first['assumption_context']},
        'implementation':{'url':source,'sha256':rsa.IMPLEMENTATION_SHA256,'runtime':first['implementation']['runtime'],
            'entrypoint':'keygen(profile_id); encapsulate(profile_id,public_key); decapsulate(profile_id,private_key,ciphertext)'},
        'references':[{'title':'Exact candidate source','url':source},*first['references']],
    }
    return canonical_spec(ProtocolSpec.model_validate(result))
