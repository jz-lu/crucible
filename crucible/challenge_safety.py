"""Participation policy, separate from scientific and implementation admission.

These families retain their definitions, source and measurements. Participation,
recovery records and recovery points are retired across all releases. The bounded
operator cleanup removes the stored attempts separately; read/write and scoring
guards apply immediately. This does not change native manifests or claim that
the constructions are broken.
"""

LOCKED_SCHEMES = frozenset({
    'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'ml-kem', 'sntrup',
})
REASON = 'deployed_scheme'
MESSAGE = ('Crucible does not host attack challenges for this scheme because it '
           'protects widely deployed systems.')


def locked(scheme_id):
    return scheme_id in LOCKED_SCHEMES
