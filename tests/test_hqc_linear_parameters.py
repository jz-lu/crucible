from fractions import Fraction

import pytest

from crucible.hqc_model_correctness import model_bound
from scripts.hqc_linear_parameters import (
    alpha_power, at_weight, gf_multiply, model1_bound, rm_encode_byte, rs_encode, rs_generator,
)


def test_ray_reaches_current_published_dimensions_and_all_smaller_points_fit():
    end = at_weight(67)
    assert (end.n, end.w, end.wr, end.k, end.delta) == (17669, 67, 76, 16, 15)
    assert (end.key_bytes, end.ciphertext_bytes) == (2241, 4433)
    for w in range(1, 68):
        c = at_weight(w)
        assert c.n > c.code_length and 0 < c.k < c.n1 < 256
        assert c.w <= c.wr < c.n
        # Independent primitive-root enumeration, not the selection helper.
        assert len({pow(2, j, c.n) for j in range(c.n - 1)}) == c.n - 1


def test_conditional_bounds_match_existing_fixed_message_analysis_where_applicable():
    for w in range(63, 68):
        c = at_weight(w)
        assert c.k == 16
        prior = model_bound(c.n, c.w, c.wr, c.wr, c.n1, 3)
        current = model1_bound(c)
        assert current['bound'] == prior['bound']
        assert current['tie_correction'] == prior['deterministic_tie_correction']


def test_all_smaller_points_meet_conditional_target_but_endpoint_is_not_silently_admitted():
    for w in range(1, 67):
        c = at_weight(w)
        assert c.perfect or model1_bound(c)['bound'] <= Fraction(1, 1 << 128)
    assert model1_bound(at_weight(67))['bound'] > Fraction(1, 1 << 128)
    assert [w for w in range(1, 68) if at_weight(w).perfect] == list(range(1, 13)) + [14]


def test_gf_primitive_element_and_every_rs_generator_root():
    assert gf_multiply(0x57, 0x83) == 0xc1  # independent AES-field example
    assert len({alpha_power(j) for j in range(255)}) == 255
    for delta in range(1, 16):
        g = rs_generator(delta)
        assert g[-1] == 1 and len(g) == 2*delta + 1
        for j in range(1, 2*delta + 1):
            root, value = alpha_power(j), 0
            for coefficient in reversed(g):
                value = gf_multiply(value, root) ^ coefficient
            assert value == 0
    assert rs_generator(15) == (74,81,224,114,221,115,110,88,91,151,139,151,84,184,21,242,
                               97,199,87,113,104,184,197,111,89,81,156,71,128,217,1)


def test_small_systematic_encoding_has_all_generator_roots_and_preserves_message():
    c = at_weight(1)
    for byte in range(256):
        message = bytes([byte])
        encoded = rs_encode(c, message)
        assert len(encoded) == 3 and encoded[2:] == message
        for j in (1, 2):
            root, value = alpha_power(j), 0
            for coefficient in reversed(encoded):
                value = gf_multiply(value, root) ^ coefficient
            assert value == 0


def test_rm_affine_functions_have_the_published_distance_and_bit_convention():
    words = [int.from_bytes(rm_encode_byte(m),'little') for m in range(256)]
    assert len(set(words)) == 256
    assert words[0] == 0 and words[128] == (1 << 128)-1
    assert rm_encode_byte(1) == b'\x55'*16
    assert all(word.bit_count()==64 for i,word in enumerate(words) if i not in (0,128))
    for a in range(256):
        for b in (1,2,4,8,16,32,64,128):
            assert words[a] ^ words[b] == words[a^b]


def test_invalid_domains_are_explicit():
    at_weight(1)  # cached integer must not allow a Boolean alias
    for value in (True, 0, 68, 1.0):
        with pytest.raises(ValueError):
            at_weight(value)
    with pytest.raises(ValueError):
        rs_encode(at_weight(1), b'')
