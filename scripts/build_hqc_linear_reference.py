#!/usr/bin/env python3
"""Build an isolated HQC parameter oracle from pinned upstream Git objects.

No download, native installation, registration or resource collection. Output
must be a fresh directory. All generated files and source origins are recorded.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.hqc_linear_parameters import UPSTREAM, at_weight, alpha_power, rs_generator

CE_INTERFACE_SHA256 = '7dcf514c1aefdbdc20cba8eddf203c8ba7e757e0a408af0fa05f301d7009c6ac'


def source_files(source):
    env={**os.environ,'GIT_NO_LAZY_FETCH':'1','GIT_TERMINAL_PROMPT':'0'}
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args],env=env)
    if git('rev-parse','HEAD').decode().strip()!=UPSTREAM:
        raise ValueError('Expected the exact HQC v5.1 source revision')
    names=git('ls-tree','-r','--name-only',UPSTREAM).decode().splitlines()
    selected=[name for name in names if re.fullmatch(r'(src/(common|ref)|lib/fips202)/[^/]+\.[ch]',name)]
    selected+=['src/common/hqc-1/hqc-kem.h','src/ref/hqc-1/parameters.h',
               'src/ref/hqc-1/reed_solomon.h','LICENSE']
    # Reading Git objects deliberately ignores local portability edits. Lazy
    # network fetching is disabled; an incomplete source checkout fails.
    return {name:git('show',UPSTREAM+':'+name) for name in selected}


def replace_define(text,name,value):
    pattern=rf'(?m)^(#define\s+{re.escape(name)}\s+)\S+'
    changed,count=re.subn(pattern,lambda m:m[1]+str(value),text)
    if count!=1:
        raise ValueError('Expected one definition of '+name)
    return changed


def parameter_header(original,c):
    result=original.decode()
    values={'PARAM_N':c.n,'PARAM_N1':c.n1,'PARAM_N2':128*c.repetitions,
            'PARAM_N1N2':c.code_length,'PARAM_OMEGA':c.w,'PARAM_OMEGA_E':c.wr,
            'PARAM_OMEGA_R':c.wr,'PARAM_K':c.k,'PARAM_T':c.delta,'PARAM_G':2*c.delta+1,
            'PARAM_N_MU':str((1<<32)//c.n)+'ULL',
            'UTILS_REJECTION_THRESHOLD':((1<<24)//c.n)*c.n}
    if c.w!=67 or c.repetitions!=3:
        # These macros are metadata only; smaller research points do not
        # inherit a label of 128-bit security from the published endpoint.
        values.update(PARAM_SECURITY=0,PARAM_SECURITY_BYTES=0,PARAM_DFR_EXP=0)
    for name,value in values.items():result=replace_define(result,name,value)
    result,count=re.subn(r'#define RS_POLY_COEFS [\s\S]*?(?=\n#define SEED_BYTES)',
                        '#define RS_POLY_COEFS '+', '.join(map(str,rs_generator(c.delta)))+'\n',result)
    if count!=1:raise ValueError('Unexpected RS generator layout')
    return result.encode()


def rs_header(original,c):
    result=original.decode()
    arrays={
        'alpha_ij_pow':('uint16_t',[[alpha_power((i+1)*j) for j in range(1,c.n1)]
                                  for i in range(2*c.delta)]),
        'eval_alpha_pow':('uint8_t',[[alpha_power(-(2*c.delta+i)*j) for j in range(1,c.delta+1)]
                                   for i in range(c.k)]),
    }
    for name,(kind,rows) in arrays.items():
        literal=f'static const {kind} {name}[{len(rows)}][{len(rows[0])}] = {{\n'
        literal+=''.join('    {'+', '.join(map(str,row))+'},\n' for row in rows)+'};'
        result,count=re.subn(rf'static const {kind} {name}\[[\s\S]*?\n?\}};',lambda _:literal,result,count=1)
        if count!=1:raise ValueError('Unexpected table layout for '+name)
    return result.encode()


def build(source,output,c,*,sanitizers='none',target='oracle',interface=None):
    if c!=at_weight(c.w,repetitions=c.repetitions):raise ValueError('Unrecognized candidate')
    if sanitizers not in ('none','undefined','address,undefined'):
        raise ValueError('Unsupported sanitizer choice')
    if target not in ('oracle','adapter-check'):
        raise ValueError('Unknown functional target')
    interface_bytes = None
    if target == 'adapter-check':
        if interface is None:
            raise ValueError('Adapter check requires the pinned common interface header')
        interface_bytes = Path(interface).read_bytes()
        if sha256(interface_bytes).hexdigest() != CE_INTERFACE_SHA256:
            raise ValueError('Common operation interface changed')
    elif interface is not None:
        raise ValueError('The core oracle does not use an adapter interface')
    if output.exists():raise ValueError('Output must be a fresh, isolated directory')
    original=source_files(source)
    output.mkdir(parents=True)
    result={}
    for name,data in original.items():
        basename=name.rsplit('/',1)[-1]
        if basename in result:raise ValueError('Ambiguous source basename')
        result[basename]=data
    for name in ('hqc.h','parsing.h','vector.h'):
        if result[name].count(b'#include <immintrin.h>\n')!=1:
            raise ValueError('Unexpected portable header')
        result[name]=result[name].replace(b'#include <immintrin.h>\n',b'')
    result['parameters.h']=parameter_header(result['parameters.h'],c)
    result['reed_solomon.h']=rs_header(result['reed_solomon.h'],c)
    api=result['hqc-kem.h'].decode()
    api=replace_define(api,'CRYPTO_PUBLICKEYBYTES',str(c.key_bytes)+'U')
    api=replace_define(api,'CRYPTO_CIPHERTEXTBYTES',str(c.ciphertext_bytes)+'U')
    if c.w!=67 or c.repetitions!=3:
        api=api.replace('"HQC-1"',f'"Crucible HQC offline w{c.w} r{c.repetitions}"')
    result['hqc-kem.h']=api.encode()
    if target == 'oracle':
        result['oracle.c']=(ROOT/'scripts/hqc_linear_oracle.c').read_bytes()
    else:
        # This ID belongs only to this functional fixture. A producer descriptor
        # will bind the final adapter to its actual construction/configuration ID.
        result['construction.h'] = b'#define EXPECTED_CONFIGURATION "offline-functional-fixture"\n'
        result['ce_kem.h'] = interface_bytes
        for name in ('hqc_linear_adapter.c','hqc_linear_adapter_check.c'):
            result[name] = (ROOT/'scripts'/name).read_bytes()
    for name,data in result.items():(output/name).write_bytes(data)
    compiler=shutil.which('cc')
    if compiler is None:raise ValueError('A local C compiler is required')
    flags=['-std=c11','-O2','-Wall','-Wextra','-Werror','-I',str(output)]
    if sanitizers!='none':flags+=['-g','-O1','-fsanitize='+sanitizers,'-fno-omit-frame-pointer']
    executable=output/'oracle'
    command=[compiler,*flags,*[str(output/name) for name in sorted(result) if name.endswith('.c')],
             '-o',str(executable)]
    compiled=subprocess.run(command,capture_output=True,timeout=180)
    (output/'build.log').write_bytes(compiled.stdout+compiled.stderr)
    if compiled.returncode:raise RuntimeError('Native oracle compilation failed; see isolated build.log')
    receipt={'format':'crucible-hqc-linear-reference-build-v1','upstream':UPSTREAM,
             'candidate':{'w':c.w,'wr':c.wr,'n':c.n,'k':c.k,'delta':c.delta,'repetitions':c.repetitions},
             'sanitizers':sanitizers,'compiler':subprocess.check_output([compiler,'--version']).decode().strip(),
             'original_source_sha256':{p:sha256(b).hexdigest() for p,b in original.items()},
             'compiled_source_sha256':{p:sha256(b).hexdigest() for p,b in result.items()},
             'executable_sha256':sha256(executable.read_bytes()).hexdigest(),
             'scope':'offline functional oracle; no native deployment or resource qualification'}
    if target != 'oracle':
        receipt['target'] = target
        receipt['randomness'] = 'Deterministic test provider; not a production or measurement binary'
    (output/'build.json').write_text(json.dumps(receipt,sort_keys=True,indent=2)+'\n')
    return executable


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--weight',type=int,required=True)
    parser.add_argument('--repetitions',type=int,default=3)
    parser.add_argument('--sanitizers',choices=['none','undefined','address,undefined'],default='none')
    parser.add_argument('--target',choices=['oracle','adapter-check'],default='oracle')
    parser.add_argument('--interface',type=Path)
    args=parser.parse_args()
    print(build(args.source.resolve(),args.output.resolve(),
                at_weight(args.weight,repetitions=args.repetitions),sanitizers=args.sanitizers,
                target=args.target,interface=args.interface))
