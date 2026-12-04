"""Local image identities across classic Docker and containerd stores."""
from copy import deepcopy
import json

import pytest

from deploy import release


MANIFEST = 'sha256:' + 'a' * 64
CONFIG = 'sha256:' + 'b' * 64


def containerd():
    descriptor = {'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                  'digest': MANIFEST, 'size': 6298}
    build = {'containerimage.digest': MANIFEST, 'containerimage.descriptor': descriptor}
    inspected = {'Id': MANIFEST,
                 'Descriptor': {**descriptor, 'annotations': {'config.digest': CONFIG}}}
    return build, inspected


def test_classic_build_keeps_its_config_identity():
    assert release.checked_config_digest({'containerimage.config.digest': CONFIG}, {'Id': CONFIG}) == CONFIG


def test_containerd_config_is_not_confused_with_manifest_or_mutated():
    build, inspected = containerd()
    original = deepcopy(build)
    assert release.checked_config_digest(build, inspected) == CONFIG
    assert build == original and CONFIG != MANIFEST


@pytest.mark.parametrize('change', ['id', 'observed_manifest', 'built_manifest', 'index', 'missing_config', 'invalid_config'])
def test_containerd_identity_mismatch_fails_closed(change):
    build, inspected = containerd()
    if change == 'id': inspected['Id'] = CONFIG
    elif change == 'observed_manifest': inspected['Descriptor']['digest'] = CONFIG
    elif change == 'built_manifest': build['containerimage.digest'] = CONFIG
    elif change == 'index':
        build['containerimage.descriptor']['mediaType'] = 'application/vnd.oci.image.index.v1+json'
        inspected['Descriptor']['mediaType'] = 'application/vnd.oci.image.index.v1+json'
    elif change == 'missing_config': inspected['Descriptor'].pop('annotations')
    elif change == 'invalid_config': inspected['Descriptor']['annotations']['config.digest'] = 'not-a-digest'
    with pytest.raises(release.ReleaseError):
        release.checked_config_digest(build, inspected)


def test_conflicting_builder_and_daemon_configs_fail_closed():
    build, inspected = containerd()
    build['containerimage.config.digest'] = MANIFEST
    with pytest.raises(release.ReleaseError, match='differs'):
        release.checked_config_digest(build, inspected)


def test_recorded_containerd_config_survives_receipt_serialization(tmp_path):
    build, inspected = containerd()
    receipt = {'local_image_id': MANIFEST,
               'image_config_digest': release.checked_config_digest(build, inspected),
               'build_metadata_sha256': release.digest(release.canonical(build))}
    path = tmp_path / 'build-metadata.json'
    path.write_text(json.dumps(build))
    assert release.recorded_config_digest(tmp_path, receipt) == CONFIG
    # The maintained publish-only promotion path parses and reserializes receipts.
    release.write_json(path, build)
    assert release.recorded_config_digest(tmp_path, receipt) == CONFIG
    build['containerimage.descriptor']['size'] += 1
    release.write_json(path, build)
    with pytest.raises(release.ReleaseError, match='changed'):
        release.recorded_config_digest(tmp_path, receipt)


def test_recorded_identity_requires_verified_evidence(tmp_path):
    build, _ = containerd()
    release.write_json(tmp_path / 'build-metadata.json', build)
    with pytest.raises(release.ReleaseError, match='changed'):
        release.recorded_config_digest(tmp_path, {'local_image_id': MANIFEST, 'image_config_digest': CONFIG})
    release.write_json(tmp_path / 'build-metadata.json', {'containerimage.config.digest': CONFIG})
    assert release.recorded_config_digest(tmp_path, {}) == CONFIG  # Retained older receipts.
    with pytest.raises(release.ReleaseError, match='differs'):
        release.recorded_config_digest(tmp_path, {'image_config_digest': MANIFEST})
