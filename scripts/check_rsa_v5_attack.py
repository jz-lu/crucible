#!/usr/bin/env python3
"""Reproduce exact analytic RSA v5 bit-RAM accounts; never execute large attacks."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from crucible import rsa_v5
from crucible.attack_models import rsa_standard, common


def evidence():
    return {'format':'crucible-rsa-v5-bit-ram-account-v1',
            'status':'manually reasoned conditional upper bounds; not formal verification or best-known attacks',
            'sources':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in (
                'crucible/rsa_v5.py','crucible/attack_models/rsa_standard.py','crucible/attack_models/common.py','scripts/check_rsa_v5_attack.py')},
            'model':common.MODEL,
            'profiles':[rsa_standard.estimate(p['id']) for p in rsa_v5.manifests()]}


def catalogue():
    from crucible.attack_models.catalogue import digest
    source=evidence()
    identifier='ram-rsa-kdf3-trial-division-v1'
    model={'id':identifier,'section_id':'attack','label':'Trial-division recovery baseline',
           'unit':'log2 bit operations','computation_model_id':common.MODEL_ID,
           'scope':'One valid honest release-5 RSA instance; success one (hence at least 50%). All attacker setup, factoring, inversion and KDF work included.',
           'assumptions':[],
           'limitations':['Deliberately slow constructive upper bound, not best-known attack cost or a security lower bound. Valid prime keys and the specified bit-RAM machine are the theorem scope.'],
           'sources':[{'title':'RSA v5 attack account and proof','path':'docs/examples/rsa-note.json'}]}
    row={'scheme_id':'rsa-kem','version':'5','models':[model], 'estimates':[],
         'computation_model_sha256':digest(common.MODEL),'source_sha256':source['sources']}
    for manifest, account in zip(rsa_v5.manifests(),source['profiles'],strict=True):
        row['estimates'].append({**account,'model_id':identifier,
            'computation_model_id':common.MODEL_ID,'manifest_sha256':digest(manifest),
            'work_bound':str(account['work_bound']),'memory_bits':str(account['memory_bits']),
            'breakdown':{k:str(v) for k,v in account['breakdown'].items()},
            'bits':account['log2_work'],'memory_log2_bits':account['log2_memory'],
            'assumptions':[],'success_lower_bound':'1/2','analysis_success_statement':'1',
            'success_status':'proved-for-valid-honest-inputs'})
    row['analysis_sha256']=digest(row)
    return {'format':'crucible-ram-attack-catalogue-v1','status':source['status'],
            'computation_model':common.MODEL,'source_sha256':source['sources'],
            'releases':{'rsa-kem@5':row}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--check',type=Path)
    parser.add_argument('--catalogue',action='store_true')
    args=parser.parse_args(); result=catalogue() if args.catalogue else evidence()
    if args.check:
        if json.loads(args.check.read_text())!=result: raise SystemExit('Account or source identity differs')
    elif args.output: args.output.write_text(json.dumps(result,indent=2)+'\n')
    else: parser.error('Use --output or --check')
    print('Reproduced 50 work and peak-storage accounts, with exact source identities.')
