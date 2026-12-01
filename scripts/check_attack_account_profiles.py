#!/usr/bin/env python3
"""Check the DH/RSA appendix's finite profile substitutions, entirely offline."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import dh_v7, rsa_v5
from crucible.attack_models import classical, common, rsa_standard


def require(value, label):
    if not value:
        raise AssertionError(label)


def check():
    rows = []
    for stage in range(1, 51):
        profile = dh_v7._profile(f'dh-v7-tier-{stage}')
        M = dh_v7.exponent_upper_bound(profile)
        b,h = profile.p.bit_length(), M.bit_length()
        n = b+h+1
        root = math.isqrt(M+1)
        m = root + (root*root != M+1)
        J = (M+1+m-1)//m
        ib = max(1,(m-1).bit_length())
        r = b+ib
        s = 1 << ((r-1).bit_length())
        a = (2*m*s).bit_length()
        B = 42+28+len(profile.id.encode('ascii'))+6*profile.width
        require(len(b'crucible/teaching-dh-kem/v7/shared-secret\0') == 42, 'Domain length')
        require(b>=h>=17 and n>=50, 'Profile prerequisites')
        require(m<=profile.q and (J-1)*m<=M and J*m>=M+1, 'Search coverage')
        require(a<=n and h+1<=2*a, 'Counter/address allocation')
        require(a==m.bit_length()+(r-1).bit_length()+1, 'Fixed slot-address layout')
        require(n<=1 << (b-2), 'Address-width inequality prerequisite')
        require(8*B<=24*n, 'Main-bank transcript capacity')
        c = n.bit_length()
        layout = 80*n*(c+1)+384*n+16384
        shape = 96*(h+3)**2
        root_steps = (h+2)//2
        # Sqrt rounds + ceil decisions + N increment + division + fixed flags.
        raw_shape = root_steps*(27*(h+2)+4)+40*(h+2)+common.divmod_bits(h+2)+32
        require(raw_shape<=shape, 'Root/division setup')
        require(layout<=32*n*n and shape<=32*n*n, 'Setup allocation')
        account = classical.estimate('teaching-dh-kem','7',dh_v7.get_manifest(profile.id))
        require(account['work_bound']==sum(account['breakdown'].values()), 'Component sum')
        require(account['parameters']['hash_input_bytes']==B, 'Hash input size')
        require(account['memory_bits']==2*m*s+256*n+16384, 'Storage formula')
        require(account['breakdown']['input_output_and_control']==8*(2*profile.width+B+32)+64*n*n, 'Setup/IO row')
        rows.append({'scheme':'finite-field-dh','stage':stage,'profile_id':profile.id,
                     'main_word_bits':n,'address_bits':a,'hash_input_bytes':B,
                     'configuration_setup':shape,'layout_setup':layout,
                     'setup_allowance':64*n*n,'memory_bits':account['memory_bits']})
    for stage in range(1,51):
        profile = rsa_v5._profile(f'rsa-v5-stage-{stage}')
        L = profile.parameter_bits
        n = L+18
        setup = 392*n+16384
        require(n>=50 and setup<=64*n*n, 'RSA setup/control')
        require(8*(profile.width+4)<=2*n, 'RSA message allocation')
        account = rsa_standard.estimate(profile.id)
        require(account['work_bound']==sum(account['breakdown'].values()), 'RSA sum')
        require(account['memory_bits']==256*n+16384, 'RSA storage')
        require(account['hash_input_bytes']==profile.width+4, 'RSA hash')
        rows.append({'scheme':'rsa','stage':stage,'profile_id':profile.id,
                     'main_word_bits':n,'hash_input_bytes':profile.width+4,
                     'setup_control':setup,'setup_allowance':64*n*n,
                     'memory_bits':account['memory_bits']})
    # Finite arithmetic envelope substitutions supplement the all-width proof.
    # Covers every operand width used by the current profiles and their padding.
    max_width = max(row['main_word_bits'] for row in rows)
    for w in range(1,max_width+1):
        c = w.bit_length()
        require(w*(6*w+5+16*(c+1))+2*w<=common.mul_bits(w), 'MUL envelope')
        require(w*(19*(w+1)+16*(c+1)+4)+4*w+4<=common.divmod_bits(w), 'DIV envelope')
        require(w*(48*(w+1)+3*w+16*(c+1))+2*w<=common.mul_mod(w), 'MODMUL envelope')
    paths = ['scripts/check_attack_account_profiles.py','docs/attack-cost-accounting.txt',
             'crucible/attack_models/common.py','crucible/attack_models/classical.py',
             'crucible/attack_models/rsa_standard.py','crucible/dh_v7.py','crucible/rsa_v5.py']
    return {'format':'crucible-attack-account-profiles-v1','model_id':common.MODEL_ID,
            'profile_count':len(rows),'primitive_envelope_widths':[1,max_width],
            'profiles':rows,
            'limitations':['Profile substitutions and formula checks, not execution of full-size attacks.',
                           'Memory/control ledgers are mathematical arguments in the pinned appendix.'],
            'sources':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--check',type=Path)
    args=parser.parse_args()
    report=check()
    if args.check and json.loads(args.check.read_text())!=report:
        raise SystemExit('Saved profile audit differs from this run')
    if args.output:
        args.output.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(json.dumps({'profiles':report['profile_count'],'inequalities_passed':True}))
