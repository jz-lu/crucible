#!/usr/bin/env python3
"""Append the reviewed VM methodology as an ordinary, immutable research note."""
from copy import deepcopy
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible import notebook
from scripts.package_scheme_dossiers import preserve_history
from scripts import reference_readings as readings

IDENTIFIER = 'research-resource-measurement'
GENERATOR = 'crucible-reference-measurement-note-v1'
SOURCE_SHA256 = 'b15df6ac90a6a7e4c65038b5cb9d6c54d14a2151bfff840f69f413953c2b0875'


def reading_prose(text):
    # This exact source uses editor line wrapping, not deliberate hard breaks.
    # The ordinary reader preserves line breaks, so unwrap prose and continued
    # list items here. Retain the original source and all technical text intact.
    blocks = []
    for block in text.split('\n\n'):
        if block.startswith(('- ', '* ')):
            blocks.append(re.sub(r'\n[ \t]+(?=\S)', ' ', block))
        else:
            blocks.append(' '.join(line.strip() for line in block.splitlines()))
    return '\n\n'.join(blocks)


def provisional(root=ROOT):
    manifest = json.loads((root/'docs/evidence/resource-methodology-source-20261204.json').read_text())
    raw = (root/'docs/resource-methodology-20261204/REFERENCE-MEASUREMENT-NOTE.md').read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256 or manifest['note_sha256'] != SOURCE_SHA256:
        raise ValueError('The reviewed methodology source changed')
    text = raw.decode()
    # The retained source is a handoff draft. The reading note describes the
    # reviewed collection without asserting a deployment or machine qualification.
    start = text.index('Crucible studies schemes')
    text = text[:text.index('**Draft,')] + (
        'These provisional estimates cover eight research schemes, a separate '
        'Diffie–Hellman implementation and six published baselines: 450 parameter '
        'and implementation combinations in 15 reports. Every plotted value '
        'was independently rebuilt from the retained observations.\n\n') + text[start:]
    text = text.replace('This draft is not a claim that new estimates are live on Crucible.',
                        'Inclusion in this note does not certify machine stability.')
    for row in manifest['links']:
        path = root/'crucible/data/resource_methodology'/(row['sha256']+Path(row['filename']).suffix)
        data = path.read_bytes()
        if len(data) != row['bytes'] or hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('Methodology evidence changed')
        target = '/api/protocol/resource-methodology/evidence/'+row['sha256']
        old = row['authored_href']
        # Companion files are downloads, not site-relative rendered pages.
        # Preserve the requested section in the label, rather than appending a
        # fragment to an attachment that a browser cannot navigate.
        def replace(match):
            section = {'representative-scheme-pilot-after-machine-approval':'Representative scheme pilot',
                       'fixed-work-qualification':'Fixed-work qualification'}.get(old.partition('#')[2])
            label = match[1] + (' — '+section if section else '') + ' (download)'
            return '['+label+']('+target+')'
        text = re.sub(r'\[([^\]]+)\]\('+re.escape(old)+r'\)', replace, text)
    human, detail = text.split('## Technical details', 1)
    chunks = re.split(r'^## (.+)\n', human, flags=re.M)
    intro = chunks[0].split('\n',1)[1].strip()
    sections = [{'id':'purpose','title':'What the graphs tell us','body':reading_prose(intro)}]
    for i in range(1,len(chunks),2):
        title = chunks[i]; body = chunks[i+1].strip()
        body = body.replace('([Technical details](#technical-details))','[Technical details](#technical-details)')
        sections.append({'id':re.sub(r'[^a-z0-9]+','-',title.lower()).strip('-'),'title':title,'body':reading_prose(body)})
    content = {'title':"What Crucible’s resource estimates tell us",'claim':'Communication, computation and memory on one reference machine, with the evidence and limits of the comparison.',
        'conditions':'','body':'## Technical details'+detail,'sections':sections,'statements':[],'arguments':[],
        'tags':['ai-written','comparison'],'kind':'research-note','references':[], 'artifacts':[],
        'extensions':{'measurement_methodology':{'generator':GENERATOR,'source_sha256':SOURCE_SHA256,
            'source_commit':manifest['source_commit'],'measurement_status':'provisional'},
            'research_note':{'schema_version':1,'role':'comparison','origin':'crucible-compilation',
                'scheme_ids':[],'prepared_by':'AI-written research prepared with Codex.',
                'evidence_scope':'Audited observations; not a machine qualification or precision guarantee.'}}}
    notebook.NoteContent.model_validate(content)
    return content


READING_SOURCE = 'faa3abcf183d077f0373d74cf4f8c04a97009da9682f998de971db6b562adf52'
PRIOR_CONTENT = '2315de2598df4c4f52f3a31610955821048b92191e71b34b95b08000974c92c2'


def authored(root=ROOT):
    """Make the cited reports follow the reviewed plots, without a special viewer."""
    manifest, reports = readings.comparison()
    raw = (root / 'docs/examples/reference-comparison-reading.md').read_bytes()
    if hashlib.sha256(raw).hexdigest() != READING_SOURCE:
        raise ValueError('Changed comparison note source')
    human, details = raw.decode().split('\n## Research details\n')
    chunks = re.split(r'^## (.+)\n', human, flags=re.M)
    sections = [{'id': slug, 'title': chunks[2 * i + 1], 'body': chunks[2 * i + 2].strip()}
                for i, slug in enumerate(('traffic', 'operations', 'variation', 'limits'))]
    if len(chunks) != 9:
        raise ValueError('Expected four sections in the comparison note')
    body = (details.strip() + '\n\n### Collection identities\n\n'
            f"- Comparison: {manifest['sha256']}\n"
            f"- Collection plan: {manifest['plan_sha256']}\n"
            f"- Machine profile: {manifest['profile_sha256']}\n"
            f"- Source: https://github.com/countableclouds/crucible-kems/tree/{manifest['source_commit']}")
    content = {
        'title': chunks[0].strip().removeprefix('# '),
        'claim': 'How to compare message sizes, operation times and memory across 11 implementations on one machine.',
        'conditions': '', 'body': body, 'sections': sections, 'statements': [], 'arguments': [],
        'tags': ['ai-written', 'comparison'], 'kind': 'research-note',
        'references': [readings.citation(reports[key]) for key in readings.TITLES], 'artifacts': [],
        'extensions': {
            'measurement_methodology': {'generator': GENERATOR, 'source_sha256': READING_SOURCE,
                'source_commit': manifest['source_commit'], 'measurement_status': 'same-machine',
                'comparison_sha256': manifest['sha256']},
            'research_note': {'schema_version': 1, 'role': 'comparison', 'origin': 'crucible-compilation',
                'scheme_ids': [], 'prepared_by': 'AI-written research prepared with Codex.',
                'evidence_scope': 'Observed costs on the reference VM. No precision or security guarantee.'}}}
    notebook.NoteContent.model_validate(content)
    return content


def plan(root=ROOT):
    original = json.loads((root/'web/map/notes.json').read_text())
    result = deepcopy(original)
    note, = (n for n in result['notes'] if n['id'] == IDENTIFIER)
    history = note['revisions']
    earlier = provisional(root)
    if (len(history) not in (2, 3) or notebook._hash(earlier) != PRIOR_CONTENT
            or {k: v for k, v in history[1].items() if k in notebook.CONTENT_FIELDS} != earlier
            or any(r['extensions']['measurement_methodology']['generator'] != GENERATOR for r in history)):
        raise ValueError('Expected the original methodology editions')
    content = authored(root)
    new = {'revision': 3, 'createdAt': readings.edition_time(), **content}
    if len(history) == 2:
        history.append(new)
    elif history[-1] != new:
        raise ValueError('A published methodology revision cannot be overwritten')
    result['extensions']['editorial_selection']['archived'].pop(IDENTIFIER,None)
    notebook.validate_curated_workspace(result);preserve_history(original,result)
    spec=importlib.util.spec_from_file_location('methodology_map',root/'web/map/build.py')
    builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    catalogue=json.loads((root/'web/map/catalogue.json').read_text())
    projection=builder.project(catalogue,result)
    browser={**result,'revision_hashes':{n['id']:{str(r['revision']):builder.content_hash(r) for r in n['revisions']} for n in result['notes']}}
    compact=lambda value:json.dumps(value,ensure_ascii=True,separators=(',',':'),allow_nan=False)
    return {'docs/examples/resource-measurement-note.json':json.dumps(content,indent=2,ensure_ascii=False)+'\n',
        'web/map/notes.json':compact(result)+'\n',
        'web/map/notes-data.js':'// Generated; edit notes.json.\nwindow.CRUCIBLE_NOTES = '+compact(browser)+';\n',
        'web/map/catalogue.js':'// Generated projection.\nwindow.CRUCIBLE_LANDSCAPE = '+compact(projection)+';\n'}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check',action='store_true');args=parser.parse_args()
    outputs=plan();changed=[name for name,text in outputs.items() if not (ROOT/name).exists() or (ROOT/name).read_text()!=text]
    if args.check and changed:raise SystemExit('Methodology package differs: '+', '.join(changed))
    if not args.check:
        for name in changed:(ROOT/name).write_text(outputs[name])
    print('Reference methodology packaged; every older note revision retained.')


if __name__=='__main__':main()
