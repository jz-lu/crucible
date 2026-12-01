"""Finite bit-RAM account for weighted arithmetic-progression accumulation.

This deterministic resident-input kernel is useful for logarithmic sieves.
It neither generates roots/prime powers nor assumes a smooth-number yield.
Small strides use a charged amortized carry chain rather than a full-width
addition at each hit. See the companion note for the program and proof.
"""
from __future__ import annotations

from dataclasses import dataclass

from .common import MODEL_ID, log2_int


def _integer(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid sieve dimension or census")
    return value


def _stride(width):
    return 1 << (width - 1).bit_length()


@dataclass(frozen=True)
class SieveShape:
    length_log2: int
    score_bits: int
    progressions: int

    def __post_init__(self):
        _integer(self.length_log2)
        _integer(self.score_bits, 1)
        _integer(self.progressions)

    @property
    def length(self):
        return 1 << self.length_log2

    @property
    def index_bits(self):
        # The sentinel and last next index can be in [L,2L).
        return self.length_log2 + 1

    @property
    def counter_bits(self):
        return max(1, self.progressions.bit_length())

    @property
    def bank_bits(self):
        return {
            "starts": self.progressions * _stride(self.index_bits),
            "steps": self.progressions * _stride(self.index_bits),
            "weights": self.progressions * _stride(self.score_bits),
            "scores": self.length * _stride(self.score_bits),
        }

    @property
    def address_bits(self):
        return 2 + max(1, (max(self.bank_bits.values()) - 1).bit_length())


def hit_count(length_log2, start, step):
    """Exact census, computed by the estimator, not free attacker division."""
    _integer(length_log2)
    _integer(start)
    _integer(step, 1)
    length = 1 << length_log2
    if start >= 2 * length or step > length:
        raise ValueError("Progression is outside its declared word contract")
    return 0 if start >= length else 1 + (length - 1 - start) // step


def aggregate_account(shape, *, hits, weighted_step_bits):
    """Use actual totals or caller-proved upper bounds on H and sum(H_i*d_i).

    d_i here is the BIT LENGTH of the i-th step. Descriptor generation,
    normalization, final score scanning and relation reconstruction are not
    included. The score array is cleared here and all its accesses are charged.
    Score overflow causes an explicit abort; on success the scores are exact.
    """
    if not isinstance(shape, SieveShape):
        raise TypeError("A public SieveShape is required")
    _integer(hits)
    _integer(weighted_step_bits)
    if not hits <= weighted_step_bits <= hits * shape.index_bits:
        raise ValueError("Inconsistent hit/step-width census")
    if hits > shape.progressions * shape.length:
        raise ValueError("Too many hits for the declared number of progressions")
    length, h, k = shape.length, shape.score_bits, shape.progressions
    w, u = shape.index_bits, shape.counter_bits
    clearing = length * (h + 8)
    updates = hits * (7 * h + 9) + 5 * weighted_step_bits
    descriptors_and_control = k * (8 * w + h + 16 * u + 32)
    setup_and_final = 32 * (w + u + h + 1) + 8 * u + 8
    work = clearing + updates + descriptors_and_control + setup_and_final
    scratch = 2 * h + 4 * w + 2 * u + 32
    memory = sum(shape.bank_bits.values()) + scratch
    payload = hits * 7 * h
    return {
        "model_id": MODEL_ID,
        "kind": "resident-progression-sieve-work-account",
        "status": "derived-component-bound; not independently reviewed",
        "shape": {"length_log2": shape.length_log2, "score_bits": h, "progressions": k},
        "index_bits": w, "counter_bits": u, "address_bits": shape.address_bits,
        "hits_bound": hits, "weighted_step_bits_bound": weighted_step_bits,
        "clearing_bound": clearing, "update_bound": updates,
        "descriptors_and_control_bound": descriptors_and_control,
        "setup_and_final_bound": setup_and_final,
        "work_bound": work, "log2_work": log2_int(work),
        "storage_banks": shape.bank_bits, "scratch_bits": scratch,
        "memory_bits": memory, "log2_memory": log2_int(memory),
        "same_traversal_score_payload": payload,
        "excess_over_score_payload_bits": log2_int(work) - log2_int(payload) if payload else None,
        "heuristic_assumptions": [],
        "attack_success_claim": None,
    }


def account(length_log2, score_bits, descriptors):
    """Exact descriptor census for small examples and executable witnesses."""
    descriptors = list(descriptors)
    shape = SieveShape(length_log2, score_bits, len(descriptors))
    hits = weighted = 0
    for start, step, weight in descriptors:
        _integer(weight)
        if weight >= 1 << score_bits:
            raise ValueError("Unrepresentable score weight")
        count = hit_count(length_log2, start, step)
        hits += count
        weighted += count * step.bit_length()
    return aggregate_account(shape, hits=hits, weighted_step_bits=weighted)


def accumulate(length_log2, score_bits, descriptors):
    """Small mathematical specification; does not meter Python operations."""
    descriptors = list(descriptors)
    account(length_log2, score_bits, descriptors)
    output = [0] * (1 << length_log2)
    for start, step, weight in descriptors:
        for index in range(start, len(output), step):
            output[index] += weight
            if output[index] >= 1 << score_bits:
                raise OverflowError("Score overflow: no successful output")
    return output
