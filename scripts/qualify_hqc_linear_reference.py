#!/usr/bin/env python3
"""Qualify each point of one offline HQC proposal, without installing it.

Builds pinned portable reference code in a fresh output directory and checks
full KEM behavior plus independently encoded bytes. No resource timing mode.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.build_hqc_linear_reference import build
from scripts.hqc_linear_parameters import UPSTREAM, at_weight, rm_encode_byte, rs_encode


def execute(executable,*args):
    result = subprocess.run([str(executable),*args],capture_output=True,timeout=120,
                            env={**os.environ,'UBSAN_OPTIONS':'halt_on_error=1',
                                 'ASAN_OPTIONS':'detect_leaks=0:abort_on_error=1'})
    if result.returncode or result.stderr:
        raise RuntimeError(f'Oracle failed: exit={result.returncode}; stderr={result.stderr[:2000]!r}')
    return result.stdout


def qualify(source,output,shape,sanitizers):
    if output.exists():
        raise ValueError('Qualification output must be a fresh directory')
    if shape not in ('fixed-three','staged'):
        raise ValueError('Unknown offline parameter shape')
    output.mkdir(parents=True)
    records=[]
    for weight in range(1,68):
        repeat=3 if shape=='fixed-three' else (1 if weight<=6 else 2 if weight<=30 else 3)
        c=at_weight(weight,repetitions=repeat)
        folder=output/f'w{weight:02d}-r{repeat}'
        executable=build(source,folder,c,sanitizers=sanitizers)
        kem=json.loads(execute(executable))
        if (kem['keys'],kem['exchanges'],kem['fallback_checks'])!=(10,30,30):
            raise ArithmeticError('Unexpected KEM oracle coverage')
        encoded=execute(executable,'codec')
        width=c.n1+c.code_length//8
        if len(encoded)!=256*width:
            raise ArithmeticError('Wrong codec output length')
        for value in range(256):
            message=bytes((value+17*j)&255 for j in range(c.k))
            expected_rs=rs_encode(c,message)
            expected_rm=b''.join(rm_encode_byte(symbol)*repeat for symbol in expected_rs)
            if encoded[value*width:(value+1)*width]!=expected_rs+expected_rm:
                raise ArithmeticError(f'Independent codec mismatch at w={weight}, message={value}')
        receipt={'weight':weight,'repetitions':repeat,'n':c.n,'rs_length':c.n1,
                 'rs_dimension':c.k,'rs_delta':c.delta,**kem,
                 'independent_codec_messages':256,
                 'rs_delta_error_interval_checks':256*c.n1,
                 'codec_output_sha256':sha256(encoded).hexdigest(),
                 'build_receipt_sha256':sha256((folder/'build.json').read_bytes()).hexdigest()}
        (folder/'functional.json').write_text(json.dumps(receipt,sort_keys=True,indent=2)+'\n')
        records.append(receipt)
        print(f'Checked w={weight}, repetitions={repeat}',file=sys.stderr,flush=True)
    sources=('scripts/hqc_linear_parameters.py','scripts/build_hqc_linear_reference.py',
             'scripts/hqc_linear_oracle.c','scripts/qualify_hqc_linear_reference.py')
    result={'format':'crucible-hqc-proposal-native-functional-v1',
            'status':'offline-candidate-no-admission','shape':shape,'upstream':UPSTREAM,
            'sanitizers':sanitizers,'endpoint_exception_granted':False,
            'security_estimate':None,'resource_measurements':None,
            'scope':'Deterministic KEM, exact fallback, independent codec bytes and finite decoder error fixtures. Not a program proof, DFR validation, side-channel review or native release qualification.',
            'source_sha256':{p:sha256((ROOT/p).read_bytes()).hexdigest() for p in sources},
            'rows':records}
    (output/'qualification.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--shape',choices=['fixed-three','staged'],required=True)
    parser.add_argument('--sanitizers',choices=['none','undefined','address,undefined'],default='undefined')
    args=parser.parse_args()
    result=qualify(args.source.resolve(),args.output.resolve(),args.shape,args.sanitizers)
    print(f"Qualified {len(result['rows'])} offline functional configurations.")
