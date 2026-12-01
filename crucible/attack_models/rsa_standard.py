"""Complete trial-division recovery bound for candidate RSA-KEM release 5.

Separate from frozen release-4 models, so historical curve identities do not
change. This is a deliberately slow guaranteed attack, not a hardness bound.
"""
import hashlib

from .common import (MODEL_ID, add_bits, compare_bits, divmod_bits, loop_control,
                     mul_bits, pow_mod, sha256, log2_int)
from .. import rsa_v5


def estimate(profile_id):
    p=rsa_v5._profile(profile_id)
    bits=p.parameter_bits; k=bits//2; w=p.width
    trials=1 << (k-2)
    account={
        'trial_division':trials*(divmod_bits(bits)+compare_bits(bits)+loop_control(k)),
        'private_exponent':3*divmod_bits(bits+17)+2*mul_bits(bits+17)+pow_mod(17,17)+8*add_bits(bits+17),
        'inversion_and_verification':pow_mod(bits,bits)+pow_mod(bits,17),
        'kdf3_sha256':sha256(w+4),
        'input_output_and_control':8*(2*w+3+w+4+32)+64*(bits+18)**2,
    }
    work=sum(account.values()); memory=256*(bits+18)+16384
    return {'scheme_id':'rsa-kem','version':'5','profile_id':profile_id,
            'algorithm':'rsa-kdf3-trial-division-v1','model_id':MODEL_ID,
            'kind':'explicit-attack-work-upper-bound',
            'work_bound':work,'memory_bits':memory,'log2_work':log2_int(work),
            'log2_memory':log2_int(memory),'breakdown':account,
            'factor_bits':k,'trial_candidates':trials,'hash_input_bytes':w+4,
            'success_lower_bound':'1','conditions':['A valid honest two-prime RSA key from this exact profile; the defined bit-RAM operations and accounting implementation.'],
            'not_best_known':True}


def recover(profile_id,public_key,ciphertext):
    """Executable public-input witness, deliberately capped at 40-bit moduli.

    The meter charges macro upper bounds, not measured CPython instructions.
    No network, submission, secrets file or live instance is accessed here.
    """
    p=rsa_v5._profile(profile_id)
    if p.parameter_bits>40: raise ValueError('Only tiny public examples are executable')
    n,e=rsa_v5._public_values(p,public_key)
    c=rsa_v5._ciphertext_value(p,n,ciphertext)
    k=p.parameter_bits//2; attempts=0
    for factor in range((1 << (k-1))+1,1 << k,2):
        attempts+=1
        if n%factor==0: break
    else: raise ValueError('No honest factor in the declared range')
    other=n//factor
    phi=(factor-1)*(other-1)
    # e is the fixed prime 65537. A short-exponent modular power replaces
    # an otherwise unaccounted arbitrary-width inverse.
    u=pow(phi%e,e-2,e)
    t=(-u)%e
    d=(1+t*phi)//e
    z=pow(c,d,n)
    if pow(z,e,n)!=c: raise ValueError('Invalid RSA instance')
    account=estimate(profile_id)
    charged=dict(account['breakdown'])
    charged['trial_division']=attempts*(divmod_bits(p.parameter_bits)+compare_bits(p.parameter_bits)+loop_control(k))
    key=hashlib.sha256(bytes.fromhex('00000001')+z.to_bytes(p.width,'big')).digest()
    return key,{'work':sum(charged.values()),'breakdown':charged,'trial_candidates_used':attempts}
