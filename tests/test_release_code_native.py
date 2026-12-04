"""Bounded offline staging only; fixtures are inert ELF-shaped byte strings."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import stat
import zipfile

import pytest

from test_release_pipeline import release


def sample(extra=(),worker=None):
    worker=worker or b'\x7fELF\x02\x01\x01'+b'\0'*11+b'\x3e\0'+b'not-executable'
    name='hqc/hqc-staged-v51-research-v4-tier-1'
    member='build/export/'+name.split('/')[1]+'/worker'
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        archive.writestr(member,worker)
        for key,value in extra:archive.writestr(key,value)
    raw=stream.getvalue()
    pin={'artifact_id':1,'size':len(raw),'sha256':release.digest(raw),'files':[
        {'path':name,'member':member,'size':len(worker),'sha256':release.digest(worker),'mode':0o555}]}
    return raw,pin,worker


def test_reviewed_inventory_matches_both_independent_adapter_receipts():
    from crucible import code_hqc_v4,code_mceliece_v2
    layer=release.code_native_addition(release.policy())
    files={f['path']:f for a in layer['archives'] for f in a['files']}
    assert len(files)==130
    for module in (code_hqc_v4,code_mceliece_v2):
        for identifier,worker in module.artifact_manifest()['native_build']['workers'].items():
            item=files[module.SCHEME_ID+'/'+identifier]
            assert item['sha256']==worker['worker_sha256'] and item['size']==worker['worker_bytes']
            assert item['member']==worker['member']
    assert layer['directory']=='.native/code-generators'


@pytest.mark.parametrize('change', [
    lambda l:l.update(directory='.native/sntrup'),lambda l:l.update(base_image='another'),
    lambda l:l.update(run_id=1),lambda l:l.update(source_revision='0'*40),
    lambda l:l['archives'].pop(),lambda l:l['archives'][0]['files'].pop(),
    lambda l:l['archives'][0]['files'][0].update(path='../escape'),
    lambda l:l['archives'][0]['files'][0].update(mode=0o777),
    lambda l:l['archives'][0].update(size=65*1024*1024),
])
def test_changed_inventory_or_qualification_fails_closed(change):
    contract=deepcopy(release.policy());change(contract['code_native_addition'])
    with pytest.raises(release.ReleaseError):release.code_native_addition(contract)


def test_exact_elf_payload_only_and_archive_digest_precedes_parsing():
    raw,pin,worker=sample([('evidence/ignored.txt',b'not a runtime file')])
    assert release.code_native_payload(raw,pin)=={pin['files'][0]['path']:worker}
    with pytest.raises(release.ReleaseError,match='reviewed bytes'):
        release.code_native_payload(raw+b'changed',pin)
    changed=deepcopy(pin);changed['files'][0]['sha256']='0'*64
    with pytest.raises(release.ReleaseError,match='worker differs'):
        release.code_native_payload(raw,changed)


@pytest.mark.parametrize('name',['../escape','/absolute','build\\escape'])
def test_unsafe_ignored_paths_are_still_rejected(name):
    raw,pin,_=sample([(name,b'x')])
    with pytest.raises(release.ReleaseError,match='archive path'):
        release.code_native_payload(raw,pin)


def test_links_duplicate_members_and_wrong_architecture_are_rejected():
    link=zipfile.ZipInfo('evidence/link');link.external_attr=(stat.S_IFLNK|0o777)<<16
    raw,pin,_=sample([(link,b'elsewhere')])
    with pytest.raises(release.ReleaseError,match='file type'):release.code_native_payload(raw,pin)
    with pytest.warns(UserWarning,match='Duplicate name'):
        raw,pin,_=sample([('evidence/x',b'a'),('evidence/x',b'b')])
    with pytest.raises(release.ReleaseError,match='inventory'):release.code_native_payload(raw,pin)
    raw,pin,_=sample(worker=b'not-an-ELF')
    with pytest.raises(release.ReleaseError,match='ELF64'):release.code_native_payload(raw,pin)


def test_staging_refuses_replacement_and_does_not_extract_or_execute(tmp_path,monkeypatch):
    raw,pin,worker=sample([('evidence/unused',b'ignored')])
    layer={'archives':[pin]};contract={'code_native_addition':layer}
    policy=tmp_path/'policy.json';policy.write_text(json.dumps(contract))
    monkeypatch.setattr(release,'POLICY_PATH',policy)
    monkeypatch.setattr(release,'code_native_addition',lambda c:c['code_native_addition'])
    output=tmp_path/'output';(output/'context').mkdir(parents=True)
    (output/'prepared.json').write_text(json.dumps({'runtime_contract_sha256':release.digest(policy.read_bytes())}))
    archives=tmp_path/'archives';archives.mkdir();(archives/'1.zip').write_bytes(raw)
    receipt=release.stage_code_native(output,archives)
    destination=output/'context/code-native-addition'/pin['files'][0]['path']
    assert destination.read_bytes()==worker and stat.S_IMODE(destination.stat().st_mode)==0o555
    assert not (output/'context/code-native-addition/evidence').exists()
    assert receipt['executed'] is False and receipt['published'] is False
    with pytest.raises(release.ReleaseError,match='fresh code-native staging'):
        release.stage_code_native(output,archives)
    policy.write_text(policy.read_text()+'\n')
    with pytest.raises(release.ReleaseError,match='contract changed'):
        release.stage_code_native(output,archives)


def test_workflow_downloads_with_read_only_job_token_and_no_registry_authority():
    text=(release.ROOT/'.github/workflows/release-beta.yml').read_text()
    block=text.split('      - name: Stage the exact reviewed code-family generators\n')[1].split('      - name: Obtain one-hour private registry credential')[0]
    assert 'GH_TOKEN: ${{ github.token }}' in block
    assert 'secrets.' not in block and 'DIGITALOCEAN_' not in block
    assert 'RLIMIT_FSIZE' in block and 'timeout=180' in block and 'stage-code-native' in block


def test_installed_paths_require_nonwritable_owned_directories_and_files(tmp_path,monkeypatch):
    _,pin,worker=sample()
    other=deepcopy(pin['files'][0]);other['path']='classic-mceliece/classic-mceliece-rate-research-v2-tier-1'
    files=[pin['files'][0],other]
    layer={'directory':'.native/code-generators','archives':[{'files':files}]}
    monkeypatch.setattr(release,'code_native_addition',lambda _:layer)
    directory=tmp_path/layer['directory'];directory.mkdir(parents=True,mode=0o755)
    for item in files:
        path=directory/item['path'];path.parent.mkdir(mode=0o755,exist_ok=True)
        path.write_bytes(worker);path.chmod(0o555)
    original=Path.stat
    def root_owned(path,*args,**kwargs):
        observed=original(path,*args,**kwargs)
        if path==directory or directory in path.parents:
            values=list(observed);values[4]=0;return os.stat_result(values)
        return observed
    monkeypatch.setattr(Path,'stat',root_owned)
    assert release.verify_code_native_addition(tmp_path,{})['status']=='passed'
    for path in (directory,directory/'hqc',directory/files[0]['path']):
        previous=stat.S_IMODE(path.stat().st_mode);path.chmod(0o777)
        with pytest.raises(release.ReleaseError):release.verify_code_native_addition(tmp_path,{})
        path.chmod(previous)
