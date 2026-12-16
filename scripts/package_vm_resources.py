#!/usr/bin/env python3
"""Verify exact profile mappings and reproduce only the archived 4 December package.

Use package_reference_cohort.py for new website measurements.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import registry
from crucible.resource_publications import PROFILE_FIELDS, canonical, digest, validate_binding, _chart_resources, _name, _portable_integers

HANDOFF_SHA = '8bc39202d3a0320a4e39a883403fc69edda04752bd6163d7310bac3e6a0a047b'
DESTINATION = ROOT / 'crucible/data/reference_resources'
LEGACY = '35675cc05d0af204305a4b634e13772edd1f118eb796bb94e68a9189cdeac94e'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def checked(path, identity, size=None):
    raw = path.read_bytes()
    if sha(raw) != identity or size is not None and len(raw) != size:
        raise ValueError('Retained report differs: ' + path.name)
    return raw


def without_scientific_claims(resources):
    result=deepcopy(resources)
    for row in result['configurations']:
        row.pop('security',None); row.pop('correctness',None)
    return result


def archive_report(path, identity, size):
    checked(path, identity, size)
    with zipfile.ZipFile(path) as z:
        entries=z.infolist(); names=[_name(e.filename) for e in entries]
        if len(names)!=len(set(names)) or len(names)>15000 or sum(e.file_size for e in entries)>192*1024**2:
            raise ValueError('Unexpected evidence archive inventory')
        inventory=json.loads(z.read('report/inventory.json'))
        for row in inventory['files']:
            raw=z.read('report/'+_name(row['path']))
            if len(raw)!=row['bytes'] or sha(raw)!=row['sha256']:
                raise ValueError('Evidence archive member changed')
        return json.loads(z.read('report/batch.json')), json.loads(z.read('report/resources.json')), sha(z.read('report/inventory.json'))


def verify_rows(binding, resources, batch):
    validate_binding(binding)
    adapter=registry.adapter_for(binding['scheme_id'],binding['version'])
    profiles={m['profile_id']:m for m in registry.presentation_manifests(adapter)}
    mapped={p['configuration']:p['profile_id'] for p in binding['profiles']}
    if list(mapped.values()) != list(profiles):
        raise ValueError('Website profile order differs from the measurement binding')
    rows=resources['configurations']
    if len(rows)!=len(mapped) or set(mapped)!={r['configuration'] for r in rows}:
        raise ValueError('Incomplete or duplicated configuration route')
    if digest(batch['definition'])!=binding['definition_sha256'] or batch['definition']['specification_sha256']!=binding['specification_sha256']:
        raise ValueError('Measurement construction differs')
    if {'id':batch['implementation']['id'],'sha256':digest(batch['implementation'])}!=binding['implementation']:
        raise ValueError('Measurement implementation differs')
    declared={r['id']:r for r in batch['definition']['configurations']}
    for row in rows:
        manifest=profiles[mapped[row['configuration']]]
        parameters=deepcopy(manifest['parameters'])
        release=(binding['scheme_id'],binding['version'])
        # Each research ladder expands one independent parameter into a
        # full protocol. validate_binding checks every expanded value and the
        # release pin where one exists. Recompute the producer ID independently.
        input_names = {('mr39', 'mr39-ladder-v1'): 'm', ('csidh-kem', 'csidh-action-v1'): 'n',
                       ('qfesta-kem', 'qfesta-split-v1'): 'scale'}
        if release in input_names:
            name = input_names[release]
            if 'configuration_id' in parameters and parameters['configuration_id'] != row['configuration']:
                raise ValueError('Expanded configuration differs from website profile')
            parameters = {name: parameters[name]}
        elif release==('rsa-kem','5'):
            parameters={'modulus_bits':manifest['parameter_bits'],'public_exponent':int(parameters['e'],16)}
        elif release in {('teaching-dh-kem','7'),('dhkem-x25519','curve-compressed-v2')}:
            parameters['transcript_profile']=manifest['profile_id']
        elif release in {('ml-kem','fips203-oqs016-v1'),('frodokem','salted-oqs016-v1'),
                         ('hqc','20250822-oqs016-v1'),('classic-mceliece','20221023-oqs016-v1')}:
            # A published security-category label is not an algorithm input.
            parameters.pop('claimed_nist_category',None)
        identity=digest({'format':'crucible-configuration-v1','scheme':binding['scheme'],
            'release':binding['release'],'specification':binding['specification_sha256'],'parameters':parameters})
        if (row['scheme'],row['release'],row['configuration'])!=(binding['scheme'],binding['release'],identity) or canonical(row['parameters'])!=canonical(_portable_integers(parameters)):
            raise ValueError('Measured configuration differs from the exact website parameters')
        declaration=declared[row['configuration']]
        if canonical(row['parameters'])!=canonical(_portable_integers(declaration['parameters'])) or canonical(row['sizes_bytes'])!=canonical(_portable_integers(declaration['sizes'])):
            raise ValueError('Measured parameters or sizes differ from the frozen batch')
        for field in ('public_key', 'ciphertext', 'shared_secret', 'private_key'):
            if field == 'private_key' and 'private_key_bytes' not in manifest['encoding']:
                continue
            if row['sizes_bytes'][field] != manifest['encoding'][field + '_bytes']:
                raise ValueError('Encoding size differs from the actual website profile')
        if len(row['native_evidence'])!=1 or row['native_evidence'][0]['implementation']!=binding['implementation']:
            raise ValueError('Native evidence implementation differs')
        for op in ('keygen','encapsulate','decapsulate'):
            e=row['native_evidence'][0]
            if not e['computation'][op]['complete'] or e['computation'][op]['duration_ns']['n']!=100 or not e['memory_components'][op+':rss']['complete'] or e['memory_components'][op+':rss']['values']['n']!=5:
                raise ValueError('Incomplete timing or process RSS evidence')


def build_candidate(folder, handoff):
    def read(name):
        pin=handoff['files'][name]
        return json.loads(checked(folder/name,pin['sha256'],pin['bytes']))
    resources=read('resources.json'); mapping=read('intended-mapping.json')
    archive=handoff['files']['audited-report.zip']
    batch,archived,inventory=archive_report(folder/'audited-report.zip',archive['sha256'],archive['bytes'])
    # Operator JSON is pretty printed; compare canonical data, not formatting.
    if canonical(resources)!=canonical(without_scientific_claims(archived)): raise ValueError('Candidate report differs from its archive')
    if canonical(read('charts.json'))!=canonical(_chart_resources(resources)):
        raise ValueError('Candidate chart projection differs')
    adapter=registry.adapter_for(mapping['scheme_id'],mapping['website_version'])
    manifests={m['profile_id']:m for m in registry.presentation_manifests(adapter)}
    pairs=[]
    for row in mapping['configurations']:
        m=manifests[row['website_profile_id']]
        if m['parameters']!=row['parameters']: raise ValueError('Candidate tuple differs from actual website adapter')
        pairs.append({'profile_id':row['website_profile_id'],'configuration':row['producer_configuration_id'],
                      'protocol_sha256':digest({k:m.get(k) for k in PROFILE_FIELDS})})
    binding={'scheme_id':mapping['scheme_id'],'version':mapping['website_version'],
             'scheme':mapping['scheme_id'],'release':mapping['producer_release'],
             'definition_sha256':digest(batch['definition']),'specification_sha256':mapping['specification_sha256'],
             'implementation':{'id':mapping['implementation_id'],'sha256':mapping['implementation_sha256']},'profiles':pairs}
    provenance=read('provenance.json'); measurement=read('measurement-contract.json'); quality=read('quality-review.json')
    source={'kind':'packaged-reference','repository':'countableclouds/crucible-kems','commit':provenance['source_commit'],
            'machine_profile_sha256':provenance['profile_sha256'],'collection_plan_sha256':provenance['plan_sha256'],
            'measured_at':provenance['measured_at'],'raw_sha256':provenance['raw_sha256']}
    publication={'id':archive['sha256'],'source':source,'binding':binding,'measurement':measurement,
                 'provenance':provenance,'quality':quality,'measurement_status':'provisional',
                 'outcome':'complete','completeness':'complete','evidence_url':'/api/resource-publications/'+archive['sha256']+'/download'}
    data={'schema_revision':2,'state':'current','scheme_id':binding['scheme_id'],'version':binding['version'],
          'publication':publication,'resources':resources,'expected':None,'lifecycle':None,'historical':[],'selected_historical':False}
    return data, folder/'audited-report.zip', batch


def package(operator, output):
    index_raw=checked(operator/'release-resource-handoff-20261204.json',HANDOFF_SHA)
    handoff=json.loads(index_raw); entries=[]; copies=[]
    for group in handoff['groups']:
        ref=group['site_handoff']; file=operator/ref['path']
        h=json.loads(checked(file,ref['sha256'],ref['bytes'])); folder=file.parent
        if group['name']=='original':
            for row in h['entries']:
                data=json.loads(checked(folder/row['response']['path'],row['response']['sha256']))
                a=row['archive']; batch,resources,_=archive_report(folder/a['path'],a['sha256'],a['bytes'])
                projected=without_scientific_claims(resources)
                if canonical(projected)!=canonical(data['resources']): raise ValueError('Report differs from archive')
                chart=json.loads(checked(folder/row['chart_response']['path'],row['chart_response']['sha256']))
                if canonical(chart['resources'])!=canonical(_chart_resources(resources)):
                    raise ValueError('Operator chart projection differs')
                data.pop('local_preview_only',None)
                publication=data['publication']; publication['source']['kind']='packaged-reference'
                publication['measurement']=publication['binding'].pop('measurement')
                publication['quality']=deepcopy(h['quality'])
                verify_rows(publication['binding'],resources,batch)
                copies.append((data,folder/a['path'],row['default_candidate']))
        else:
            data,archive,batch=build_candidate(folder,h)
            verify_rows(data['publication']['binding'],data['resources'],batch)
            copies.append((data,archive,True))
    if len(copies)!=15 or sum(len(d['resources']['configurations']) for d,_,_ in copies)!=450:
        raise ValueError('Expected complete frozen 15-report / 450-configuration handoff')
    # Historical replay may only populate a new, separate output directory.
    output.mkdir(exist_ok=False)
    for filename in ('rsa-v5.json', LEGACY + '.zip'):
        shutil.copyfile(DESTINATION / filename, output / filename)
    for data,archive,default in copies:
        publication=data['publication']; identity=publication['id']
        publication['release_review']={'kind':'source-packaged-operator-reference','handoff_sha256':HANDOFF_SHA,
            'binding_validation':'passed against actual website profiles','admission_granted':False,
            'scope':'Provisional typical-cost and feasibility evidence; no qualification, precise ranking or operation error bound.'}
        raw=canonical(data)+b'\n'
        (output/(identity+'.json')).write_bytes(raw)
        if archive.resolve()!=(output/(identity+'.zip')).resolve(): shutil.copyfile(archive,output/(identity+'.zip'))
        entries.append({'id':identity,'scheme_id':data['scheme_id'],'version':data['version'],
            'implementation':publication['binding']['implementation'],'default':default,
            'document':identity+'.json','document_sha256':sha(raw),'document_bytes':len(raw),
            'archive':identity+'.zip','archive_bytes':archive.stat().st_size,
            'metadata':{k:deepcopy(publication[k]) for k in ('id','source','completeness','outcome','measurement_status')}
                       | {'binding':{k:deepcopy(publication['binding'][k]) for k in ('scheme_id','version','implementation')},
                          'evidence_url':publication['evidence_url']}})
    legacy=(output/'rsa-v5.json').read_bytes(); old=json.loads(legacy)
    entries.append({'id':LEGACY,'scheme_id':'rsa-kem','version':'5','implementation':old['publication']['binding']['implementation'],
        'default':False,'document':'rsa-v5.json','document_sha256':sha(legacy),'document_bytes':len(legacy),
        'archive':LEGACY+'.zip','archive_bytes':(output/(LEGACY+'.zip')).stat().st_size,
        'metadata':{k:deepcopy(old['publication'][k]) for k in ('id','source','outcome')}
                   | {'completeness':'complete','binding':{k:deepcopy(old['publication']['binding'][k]) for k in ('scheme_id','version','implementation')},
                      'evidence_url':old['publication']['evidence_url']}})
    supersession=checked(ROOT/'docs/evidence/reference-superseded-workflows-20261204.json',
        'e6d393512a3c37468f0166a5b82cae92268f95dbfa9d142d75b3539bc24f2f8b')
    result={'format':'crucible-packaged-references-v1','source_handoff_sha256':HANDOFF_SHA,'entries':entries,
            'superseded_workflows':json.loads(supersession)['entries']}
    (output/'index.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(json.dumps({'reports':15,'configurations':450,'history_preserved':LEGACY,'operator_reports_unchanged':True}))


if __name__=='__main__':
    if len(sys.argv)!=3: raise SystemExit('Pass the 4 December handoff and a NEW replay directory')
    package(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
