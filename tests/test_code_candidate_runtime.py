"""Mandatory final-image execution of every exact code-family worker."""
import json
import platform

import pytest

from crucible import code_hqc_v4 as hqc, code_mceliece_v2 as mc


@pytest.mark.parametrize('module,level', [(hqc,n) for n in range(1,68)]+[(mc,n) for n in range(1,64)])
def test_exact_installed_code_generator_once(module,level):
    assert (platform.system(),platform.machine())==('Linux','x86_64')
    identifier=module.profile_for_size(level)
    module.verify_artifact(identifier)
    result=module.generate(identifier)
    manifest=module.get_manifest(identifier)
    assert result.diagnostics['shared_secret_matches'] is True
    assert result.diagnostics['honest_trials']==1
    assert len(result.target)==32
    assert len(bytes.fromhex(result.public['public_key']))==manifest['encoding']['public_key_bytes']
    assert len(bytes.fromhex(result.public['ciphertext']))==manifest['encoding']['ciphertext_bytes']
    assert result.public['parameters']==manifest['parameters']
    assert result.public['artifact_sha256']==manifest['implementation']['artifact_sha256']
    assert result.target.hex() not in json.dumps(result.public)+repr(result)
