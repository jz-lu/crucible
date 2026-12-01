"""RSA-KEM with KDF3/SHA-256, RFC 9690 Appendix A; reference release 5.

The KEM algorithm and KDF follow the standard at every configuration. Moduli
below normal deployment sizes are explicitly research parameters, not RFC
security recommendations. Key generation uses cryptography/OpenSSL at >=1024
bits; smaller configurations use ordinary random-candidate prime sampling,
never the archived structured Pocklington sampler. Probable-prime assurance
is explicitly separate from the algebraic proof for valid prime keys. Exact
primality verification is documented as an unselected, slower alternative.

The public-key container N||010001 is a research transport encoding, not DER/CMS.
This reference uses variable-time Python RSA exponentiation. RFC algorithm
conformance and known-answer checks do not certify side-channel-safe software.
Historical release-4 artifacts and keys are intentionally incompatible.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import math
from pathlib import Path
import secrets
import time

from cryptography.hazmat.primitives.asymmetric import rsa as native_rsa

SCHEME_ID = 'rsa-kem'
SCHEME_VERSION = '5'
EXPONENT = 65537
SHARED_SECRET_BYTES = 32
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
MODULUS_BITS_BY_STAGE = (
    32,42,52,62,72,81,91,101,111,121,141,164,190,217,247,279,313,350,389,430,
    474,521,571,623,678,735,796,859,925,994,1068,1142,1222,1302,1388,1476,
    1566,1662,1760,1862,1966,2074,2186,2302,2422,2544,2670,2802,2936,3072,
)
MAX_GENERATION_SECONDS = 5.0
MAX_CANDIDATES = 131072
MAX_PAIR_ATTEMPTS = 64
MILLER_RABIN_ROUNDS = 96
NATIVE_MIN_BITS = 1024
SIZE_PARAMETER = {
    'name':'Stage', 'symbol':'s', 'unit':'stage', 'comparison_scope':'scheme-version',
    'meaning':'Position in the declared modulus-size progression, not a security level',
    'mapping':'50 increasing RSA modulus lengths, 32 through 3072 bits; native sizes rounded upward to even lengths. The retained rho/NFS reference is incomplete; small configurations are research parameters.',
}


INITIAL_SECURITY_MODEL = {
    'id':'classical-baseline-v2', 'name':'Initial classical rho/NFS reference',
    'status':'heuristic-reference',
    'formula':'min(L/4, 128 F(L)/F(3072)), F(L)=(L ln 2)^(1/3) [ln(L ln 2)]^(2/3)',
    'scope':'Parameter-selection heuristic only, not a finite-size attack bound or security lower bound.',
    'modulus_mapping':'Frozen historical grid; native sizes rounded upward to even bit lengths in release 5.',
    'limitations':[
        'Omits ECM, quadratic sieve, finite-size constants, distribution effects and routes bypassing factoring.',
        'The grid does not prove full-KEM security, cost equivalence between schemes or an optimal parameter selection.',
        'A separately specified bit-RAM attack bound has different units and a constructive proof; it is not this heuristic curve.',
    ],
    'references':[{'title':'NIST SP 800-57 Part 1 Rev. 5, Table 2: historical strength comparison',
                   'url':'https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-57pt1r5.pdf'}],
}


@dataclass(frozen=True)
class Profile:
    id: str
    instance_size: int
    parameter_bits: int

    @property
    def width(self):
        return (self.parameter_bits + 7) // 8


_PROFILES = {f'rsa-v5-stage-{s}':Profile(f'rsa-v5-stage-{s}', s, n)
             for s,n in enumerate(MODULUS_BITS_BY_STAGE,1)}


def _profile(profile_id):
    if not isinstance(profile_id,str) or profile_id not in _PROFILES:
        raise ValueError('Unknown RSA parameter profile')
    return _PROFILES[profile_id]


class PrimeGenerationLimit(ValueError):
    """A bounded key search failed; no challenge was issued."""


@dataclass
class _Budget:
    remaining: int = MAX_CANDIDATES
    deadline: float = field(default_factory=lambda:time.monotonic()+MAX_GENERATION_SECONDS)

    def check(self):
        if time.monotonic() >= self.deadline:
            raise PrimeGenerationLimit('RSA key generation exceeded its time allowance')

    def spend(self):
        self.check()
        if self.remaining <= 0:
            raise PrimeGenerationLimit('RSA candidate allowance exhausted')
        self.remaining -= 1


_SMALL_PRIMES = tuple(p for p in range(3,1000,2)
                      if all(p % d for d in range(3,math.isqrt(p)+1,2)))


def _is_probable_prime(n, budget):
    if type(n) is not int or n < 2:
        return False
    if n == 2:
        return True
    if n % 2 == 0:
        return False
    for p in _SMALL_PRIMES:
        if n == p:
            return True
        if n % p == 0:
            return False
    if n < 1 << 32:
        # Exact deterministic Miller-Rabin for n < 2^32 (bases 2,7,61).
        bases = (2,7,61)
    else:
        bases = None
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for i in range(len(bases) if bases is not None else MILLER_RABIN_ROUNDS):
        budget.check()
        a = bases[i] % n if bases is not None else 2 + secrets.randbelow(n-3)
        if a == 0:
            continue
        x = pow(a,d,n)
        if x in (1,n-1):
            continue
        for _ in range(s-1):
            x = x*x % n
            if x == n-1:
                break
        else:
            return False
    return True


def _small_prime(bits,budget):
    while True:
        budget.spend()
        p = (1 << (bits-1)) | (secrets.randbelow(1 << (bits-2)) << 1) | 1
        if math.gcd(EXPONENT,p-1) == 1 and _is_probable_prime(p,budget):
            return p


@dataclass(frozen=True,repr=False)
class PrivateKey:
    """Internal keygen output, never a participant-uploaded private-key format."""
    p: int
    q: int
    d: int

    def __repr__(self):
        return 'PrivateKey(<redacted>)'


def keygen(profile_id):
    profile = _profile(profile_id)
    budget = _Budget()
    if profile.parameter_bits >= NATIVE_MIN_BITS:
        numbers = native_rsa.generate_private_key(EXPONENT,profile.parameter_bits).private_numbers()
        p,q,d = numbers.p,numbers.q,numbers.d
    else:
        for _ in range(MAX_PAIR_ATTEMPTS):
            p = _small_prime((profile.parameter_bits+1)//2,budget)
            q = _small_prime(profile.parameter_bits//2,budget)
            if p != q and (p*q).bit_length() == profile.parameter_bits:
                break
        else:
            raise PrimeGenerationLimit('RSA key-pair allowance exhausted')
        d = pow(EXPONENT,-1,math.lcm(p-1,q-1))
    budget.check()
    if ((p*q).bit_length() != profile.parameter_bits or p == q or
            sorted((p.bit_length(),q.bit_length())) != [profile.parameter_bits//2,(profile.parameter_bits+1)//2] or
            EXPONENT*d % math.lcm(p-1,q-1) != 1):
        raise ValueError('RSA backend returned a key outside the declared configuration')
    private = PrivateKey(p,q,d)
    return _encode(profile,p*q)+EXPONENT.to_bytes(3,'big'),private


def _encode(profile,value):
    return value.to_bytes(profile.width,'big')


def _public_values(profile,public_key):
    if not isinstance(public_key,bytes) or len(public_key) != profile.width+3:
        raise ValueError('Public key must be modulus-width N followed by 010001')
    n = int.from_bytes(public_key[:-3],'big')
    if n.bit_length() != profile.parameter_bits or n%2 != 1 or public_key[-3:] != b'\x01\x00\x01':
        raise ValueError('Invalid RSA public-key encoding or parameters')
    return n,EXPONENT


def _ciphertext_value(profile,n,ciphertext):
    if not isinstance(ciphertext,bytes) or len(ciphertext) != profile.width:
        raise ValueError('Ciphertext must use the exact modulus width')
    c = int.from_bytes(ciphertext,'big')
    if c >= n:
        raise ValueError('Ciphertext is outside [0,N-1]')
    return c


def kdf3(z_bytes,length=SHARED_SECRET_BYTES):
    """KDF3/SHA-256: four-byte counter starts at 1; empty otherInfo.

    Bounded general output supports independent multi-block conformance tests;
    registered challenges use exactly 32 bytes. RFC 9690 Appendix D uses 16.
    """
    if not isinstance(z_bytes,bytes) or not z_bytes or len(z_bytes) > 384:
        raise ValueError('Expected a bounded fixed-width RSA secret encoding')
    if type(length) is not int or not 1 <= length <= 4096:
        raise ValueError('Unsupported KDF output length')
    return b''.join(hashlib.sha256(i.to_bytes(4,'big')+z_bytes).digest()
                    for i in range(1,(length+31)//32+1))[:length]


def encapsulate(profile_id,public_key):
    profile = _profile(profile_id)
    n,e = _public_values(profile,public_key)
    z = secrets.randbelow(n)
    return _encode(profile,pow(z,e,n)), kdf3(_encode(profile,z))


def decapsulate(profile_id,private_key,ciphertext):
    profile = _profile(profile_id)
    if not isinstance(private_key,PrivateKey):
        raise ValueError('Expected internal RSA private key')
    p,q,d = private_key.p,private_key.q,private_key.d
    if any(type(x) is not int for x in (p,q,d)) or min(p,q) <= 2 or p%2 == 0 or q%2 == 0 or p == q:
        raise ValueError('Invalid private factors')
    n = p*q
    if (n.bit_length() != profile.parameter_bits or
            sorted((p.bit_length(),q.bit_length())) != [profile.parameter_bits//2,(profile.parameter_bits+1)//2] or
            not 0 < d < n or EXPONENT*d % math.lcm(p-1,q-1) != 1):
        raise ValueError('Private key does not match the configuration')
    c = _ciphertext_value(profile,n,ciphertext)
    return kdf3(_encode(profile,pow(c,d,n)))


def _initial_security_estimate(profile):
    def f(n):
        x = n*math.log(2)
        return x**(1/3)*math.log(x)**(2/3)
    return {'bits':round(min(profile.parameter_bits/4,128*f(profile.parameter_bits)/f(3072)),6),
            'target_bits':round(8+120*(profile.instance_size-1)/49,6),'model_id':'classical-baseline-v2'}


def _encoding(profile):
    return {'integers':'fixed-width big-endian; lowercase hexadecimal in JSON',
            'integer_bytes':profile.width,'exponent_bytes':3,
            'public_key':'N || 010001; a research transport, not DER',
            'public_key_bytes':profile.width+3,'ciphertext':'I2OSP(c, integer_bytes)',
            'ciphertext_bytes':profile.width,'shared_secret':'exactly 64 hexadecimal characters (32 bytes)',
            'shared_secret_bytes':SHARED_SECRET_BYTES}


def _kdf_spec():
    return {'name':'KDF3','hash':'SHA-256','counter_bytes':4,'counter_start':1,
            'framing':'SHA-256(uint32be(1) || I2OSP(z, integer_bytes)) for the 32-byte output',
            'other_info':'empty','fields':['fixed-width secret integer z'],
            'output_bytes':SHARED_SECRET_BYTES,'standard':'RFC 9690 Appendix A and B.1'}


def serialize(profile_id,public_key,ciphertext):
    profile = _profile(profile_id)
    n,e = _public_values(profile,public_key)
    _ciphertext_value(profile,n,ciphertext)
    return {'scheme_id':SCHEME_ID,'version':SCHEME_VERSION,'profile_id':profile.id,
            'instance_size':profile.instance_size,'parameter_bits':profile.parameter_bits,
            'parameters':{'N':_encode(profile,n).hex(),'e':e.to_bytes(3,'big').hex()},
            'public_key':public_key.hex(),'ciphertext':ciphertext.hex(),
            'encoding':_encoding(profile),'kdf':_kdf_spec(),
            'initial_security_estimate':_initial_security_estimate(profile),
            'implementation_sha256':IMPLEMENTATION_SHA256}


@dataclass(frozen=True,repr=False)
class GeneratedChallenge:
    public: dict
    target: bytes
    diagnostics: dict

    def __repr__(self):
        return 'GeneratedChallenge(public=<public>, target=<redacted>)'


def generate(profile_id):
    pk,sk = keygen(profile_id)
    ct,key = encapsulate(profile_id,pk)
    recovered = decapsulate(profile_id,sk,ct)
    return GeneratedChallenge(serialize(profile_id,pk,ct),key,
        {'correctness_checked':True,'shared_secret_matches':hmac.compare_digest(key,recovered),
         'honest_trials':1,'implementation_sha256':IMPLEMENTATION_SHA256})


def get_manifest(profile_id):
    p = _profile(profile_id)
    native = p.parameter_bits >= NATIVE_MIN_BITS
    return {'id':p.id,'profile_id':p.id,'scheme_id':SCHEME_ID,'version':SCHEME_VERSION,
        'name':f'RSA-KEM · Stage {p.instance_size}','instance_size':p.instance_size,
        'parameter_bits':p.parameter_bits,'modulus_bits':p.parameter_bits,'parameter_label':'modulus bits',
        'parameters':{'e':'010001'},'shared_secret_bytes':32,'encoding':_encoding(p),'kdf':_kdf_spec(),
        'initial_security_estimate':_initial_security_estimate(p),'size_parameter':dict(SIZE_PARAMETER),
        'educational':True,
        'security_claim':'RSA-KEM/KDF3 algorithm, with deliberately weak research sizes below deployment recommendations. The restricted rho/NFS reference is not a security guarantee. This variable-time reference is not a production cryptographic library.',
        'assumption_context':'RSA inversion under the declared key-generation distribution, and the standard KDF security model; factoring suffices for inversion, but equivalence is not asserted.',
        'distribution':('cryptography/OpenSSL RSA key generation at the requested modulus size and e=65537; its library-defined factor distribution, not a uniform-prime claim.' if native else
            'Uniform odd candidates of ceil(n/2) and floor(n/2) bits; exponent compatibility, primality screens, distinct factors and exact modulus length. Exact deterministic screens for factors below 2^32; otherwise 96 independent Miller-Rabin bases. No prescribed large factor of p-1 or q-1. Shared candidate/time limits condition successful output.') + ' No additional proved-primality gate is applied. Generator error and successful-issuance conditioning remain explicit in the correctness premise. Encapsulation samples z uniformly in [0,N-1]. No correctness-conditioned retries.',
        'algorithms':{'keygen':('cryptography/OpenSSL generate_private_key(65537,n)' if native else 'Random-candidate prime sampling with bounded Miller-Rabin checks; d=e^-1 mod lcm(p-1,q-1)')+'; pk=I2OSP(N,w)||010001; sk=(p,q,d)',
            'encapsulate':'z uniform in [0,N-1]; c=z^e mod N; ct=I2OSP(c,w); K=KDF3-SHA256(I2OSP(z,w),32), empty otherInfo',
            'decapsulate':'Check private-key consistency and ciphertext range/width; z=c^d mod N; K=KDF3-SHA256(I2OSP(z,w),32). Invalid input raises ValueError.'},
        'correctness':{'kind':'statistical','failure_bound':'<=2^-128 conditional on the explicit generator-output validity premise','failure_bound_exponent':128,
            'argument':'For valid distinct primes and ed=1 mod lcm(p-1,q-1), Fermat and CRT give (z^e)^d=z for every z in [0,N-1], including nonunits. Identical fixed-width encodings and KDF3 give identical keys. If invalid prime keys occur with conditional probability <=2^-128 among successfully generated keys, honest disagreement is at most that probability.',
            'scope':'All configurations, conditional on successful key generation before encapsulation. Exact arithmetic and encoding. Generation aborts are separate from agreement failures.',
            'assumptions':'The output-validity premise Pr[invalid prime key | successful keygen] <=2^-128 is not fully established here for every backend/configuration. Tests do not prove it. Exact primality verification is a documented alternative, not the selected procedure.',
            'evidence_status':'RFC 9690 Appendix D vector and independent conformance checks; see release review.',
            'implementation_checks':'tests/test_rsa_v5.py; scripts/check_rsa_v5.py'},
        'admission':{'status':'research-reference','official_ranked':False,'reason':'Local implementation; normal release validation still applies.'},
        'implementation':{'source':'crucible/rsa_v5.py','source_sha256':IMPLEMENTATION_SHA256,'version':'5',
            'runtime':'Python standard library; cryptography/OpenSSL for normal-size keygen; variable-time Python modular exponentiation'},
        'references':[{'title':'RFC 9690 RSA-KEM, Appendix A; KDF3 in B.1; known-answer example D', 'url':'https://www.rfc-editor.org/rfc/rfc9690.html'},
            {'title':'RSA key generation in cryptography','url':'https://cryptography.io/en/50.0.0/hazmat/primitives/asymmetric/rsa/'},
            {'title':'Deterministic 32-bit Miller-Rabin, Theorem 3','url':'https://ceur-ws.org/Vol-1326/020-Forisek.pdf'},
            {'title':'Miller-Rabin primality testing, Handbook of Applied Cryptography, Chapter 4','url':'https://cacr.uwaterloo.ca/hac/about/chap4.pdf'}]}


def manifests():
    return [get_manifest(p) for p in _PROFILES]
