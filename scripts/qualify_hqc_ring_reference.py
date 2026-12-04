#!/usr/bin/env python3
"""Cross-check native cyclic products with independent integer polynomial arithmetic.

Consumes completed offline qualification workers. No native install or timing.
Every distinct ring size is checked; hashes establish which source was tested.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def product(a,b,n):
    value=0
    while b:
        low=b&-b
        value^=a<<(low.bit_length()-1)
        b^=low
    return (value&((1<<n)-1))^(value>>n)


def qualify(folder):
    base=json.loads((folder/'qualification.json').read_text())
    seen=set();records=[]
    probe=ROOT/'scripts/hqc_ring_probe.c'
    for row in base['rows']:
        n=row['n']
        if n in seen:continue
        seen.add(n)
        work=folder/f"w{row['weight']:02d}-r{row['repetitions']}"
        receipt=(work/'build.json').read_bytes()
        if sha256(receipt).hexdigest()!=row['build_receipt_sha256']:
            raise ValueError('Changed build receipt')
        built=json.loads(receipt)
        for name,h in built['compiled_source_sha256'].items():
            if sha256((work/name).read_bytes()).hexdigest()!=h:
                raise ValueError('Changed compiled source: '+name)
        executable=work/'ring-oracle'
        if executable.exists():raise ValueError('Refusing to overwrite a previous ring probe')
        compiler=shutil.which('cc')
        if compiler is None:raise ValueError('No local C compiler')
        subprocess.run([compiler,'-std=c11','-O1','-Wall','-Wextra','-Werror','-fsanitize=undefined',
                        '-I',str(work),str(work/'gf2x.c'),str(probe),'-o',str(executable)],
                       check=True,capture_output=True,timeout=90)
        checked=subprocess.run([str(executable)],capture_output=True,timeout=30,
                               env={**os.environ,'UBSAN_OPTIONS':'halt_on_error=1'})
        if checked.returncode or checked.stderr:raise RuntimeError('Native arithmetic probe failed')
        width=(n+7)//8
        if len(checked.stdout)!=12*width:raise ArithmeticError('Malformed arithmetic transcript')
        for case in range(4):
            a,b,c=(int.from_bytes(checked.stdout[(3*case+j)*width:(3*case+j+1)*width],'little')
                   for j in range(3))
            if max(a,b,c).bit_length()>n:raise ArithmeticError('Nonzero padding')
            if c!=product(a,b,n):raise ArithmeticError(f'Ring multiplication differs at n={n}, case={case}')
            if case==0 and c!=1:raise ArithmeticError('X^n did not reduce to one')
        records.append({'n':n,'cases':4,'transcript_sha256':sha256(checked.stdout).hexdigest(),
                        'native_source_sha256':built['compiled_source_sha256']['gf2x.c'],
                        'parameters_sha256':built['compiled_source_sha256']['parameters.h']})
    result={'format':'crucible-hqc-native-ring-crosscheck-v1','sanitizers':'undefined',
            'parent_qualification_sha256':sha256((folder/'qualification.json').read_bytes()).hexdigest(),
            'source_sha256':{p:sha256((ROOT/p).read_bytes()).hexdigest() for p in
                             ('scripts/qualify_hqc_ring_reference.py','scripts/hqc_ring_probe.c')},
            'scope':'Four independent arithmetic fixtures per distinct ring length; no side-channel, DFR or performance claim.',
            'rows':records}
    (folder/'ring-qualification.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qualification',type=Path,required=True)
    args=parser.parse_args()
    result=qualify(args.qualification.resolve())
    print(f"Verified {len(result['rows'])} distinct native ring lengths.")
