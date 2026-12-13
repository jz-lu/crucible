"""Keep the challenge participation policy independent of saved history.

A pause blocks new work across every release while keeping earned credit and
published records. Only the original, explicitly retired families lose history.
The cleanup command has its own fixed scope and never follows a new pause.
"""

RETIRED_SCHEMES = frozenset({
    'rsa-kem', 'teaching-dh-kem', 'dhkem-x25519', 'ml-kem', 'sntrup',
})
PAUSED_SCHEMES = frozenset({'classic-mceliece', 'frodokem', 'hqc'})
LOCKED_SCHEMES = RETIRED_SCHEMES | PAUSED_SCHEMES
REASON = 'deployed_scheme'
MESSAGE = ('Crucible does not host attack challenges for this scheme because it '
           'protects widely deployed systems.')
PAUSE_MESSAGE = 'Challenges are paused because this scheme is used in deployed products.'


def locked(scheme_id):
    return scheme_id in LOCKED_SCHEMES


def retired_schemes():
    """Use only the retired subset for record visibility and past scores."""
    return RETIRED_SCHEMES & LOCKED_SCHEMES


def admission(scheme_id):
    """Report the existing lock reason to older clients as well."""
    result = {'admitted': False, 'reason': REASON}
    if scheme_id in PAUSED_SCHEMES:
        result['history_retained'] = True
    return result


def message(scheme_id):
    return PAUSE_MESSAGE if scheme_id in PAUSED_SCHEMES else MESSAGE
