#!/usr/bin/env python3
"""Pin proposed public representations and test deterministic KEM fixtures.

This qualifies only the offline Python reference. It never builds a native
worker, registers parameters, collects resources or contacts the website.
"""
import argparse
from hashlib import sha256, shake_256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.mceliece_candidate_screen import first_field_polynomial
from scripts.mceliece_rate_path import proposed_path
from scripts.mceliece_seeded_reference import (
    Parameters, proposed_extension, seeded_keygen, encapsulate, decapsulate,
)


def stream(label):
    cursor = 0
    def read(size):
        nonlocal cursor
        data = shake_256(label).digest(cursor + size)[cursor:]
        cursor += size
        return data
    return read


def qualify():
    rows = []
    for candidate in proposed_path():
        f = first_field_polynomial(candidate.m)
        extension, counter = proposed_extension(candidate.m, candidate.t, f)
        params = Parameters(candidate.m, candidate.n, candidate.t, f, extension)
        label = ('Crucible offline McEliece rate-path fixture v1|' + candidate.key).encode()
        private = seeded_keygen(params, shake_256(label).digest(32))
        public = private.code.public_bytes()
        assert len(public) == candidate.sizes()['public_key_bytes']
        transcripts = []
        for index in range(3):
            ciphertext, secret = encapsulate(params, public, stream(label + b'|' + bytes([index])))
            assert len(ciphertext) == candidate.sizes()['ciphertext_bytes']
            assert decapsulate(private, ciphertext) == secret
            transcripts.append(sha256(public + ciphertext + secret).hexdigest())
        zero = bytes((params.r + 7) // 8)
        assert decapsulate(private, zero) == shake_256(b'\0' + private.fallback + zero).digest(32)
        rows.append({**candidate.row(), 'field_modulus_bits': f,
                     'extension_coefficients_low_first': list(extension),
                     'extension_search_counter': counter,
                     'extension_origin': 'published-20221023' if counter is None else 'deterministic-proposal-v1',
                     'fixture_keygen_attempts': private.attempts,
                     'fixture_public_sha256': sha256(public).hexdigest(),
                     'fixture_transcript_sha256': transcripts,
                     'canonical_zero_syndrome_implicit_rejection_checked': True})
        print('Checked', candidate.key, file=sys.stderr, flush=True)
    sources = ('scripts/mceliece_candidate_screen.py', 'scripts/mceliece_rate_path.py',
               'scripts/mceliece_goppa_reference.py', 'scripts/mceliece_seeded_reference.py',
               'scripts/qualify_mceliece_rate_reference.py')
    return {'format': 'crucible-mceliece-rate-reference-evidence-v1',
            'status': 'offline-reference-only-no-native-or-live-admission',
            'parameter_rule': 't=2..64; least m>=2 with n=8*ceil(3488*m*t/(768*8))<=2^m',
            'security_claim': None, 'resource_measurements': None,
            'scope': 'Exact field checks; one deterministic key and three honest KEM exchanges per tuple; not a program proof or statistical reliability estimate.',
            'private_key_representation': 'algebraic object; canonical Benes serialization not implemented',
            'padding_policy': 'narrowly decoded; noncanonical inputs rejected',
            'source_sha256': {p:sha256((ROOT / p).read_bytes()).hexdigest() for p in sources},
            'rows': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(qualify(), sort_keys=True, indent=2) + '\n')
