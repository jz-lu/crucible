"""Finite screening variant: enumerate long-modulus hits instead of every line.

The original positive-box stage remains as a comparison. This variant retains
complete scoring for primitive pairs, omitting only nonprimitive contributions.
One next event per long record is merged in a charged binary heap.
"""
from __future__ import annotations

from . import common as ram
from .ram_lattice_sieve import heap_operation_bound, hit_bound, iterator_account
from .ram_sieve import SieveShape, aggregate_account
from .ram_valuation_sieve import line_setup_account
from .rsa_nfs_screen import account as eager_account, prime_bin_capacity
from .rsa_nfs_polynomial import bonus_preparation_bound


def _stride(value):
    return 1 << (value - 1).bit_length()


def account(modulus_bits, degree, bound_log2, side_log2, *, scale=32,
            split_attempts=128, draw_attempts=128, polynomial_strategy="monic"):
    baseline = eager_account(modulus_bits, degree, bound_log2, side_log2,
                             scale=scale, split_attempts=split_attempts,
                             draw_attempts=draw_attempts, polynomial_strategy=polynomial_strategy)
    ell, beta, d = side_log2, bound_log2, degree
    length, w = 1 << ell, ell + 1
    key_bits = ell + 2  # 2L is the inactive heap sentinel.
    sides = {}
    iterator_memory = 0
    memory = baseline["memory_bits"]
    for name, polynomial_degree in (("rational", 1), ("algebraic", d)):
        original = baseline["sides"][name]
        norm_bits, h = original["norm_bit_capacity"], original["score_bits"]
        all_records = original["record_capacity"]
        u = max(1, all_records.bit_length())
        bonus = int(original.get("line_bonus_descriptor", False))
        small_records = large_records = hits = weighted = preparation = 0
        long_hits = long_work = 0
        heap_work = heap_operation_bound(u, key_bits)
        for j in range(1, beta):
            count = prime_bin_capacity(j) * polynomial_degree
            cap = (norm_bits - 1) // j
            for depth in range(1, cap + 1):
                if j * depth <= ell:
                    small_records += count
                    k = min(w, depth * (j + 1))
                    each_hits = 1 << max(0, ell - j * depth)
                    hits += count * each_hits
                    weighted += count * each_hits * k
                    # An explicit kind flag guards long/inactive slots in the
                    # small-record capacity. Its dispatch/control is charged.
                    preparation += count * (line_setup_account(w, h, u, k) + 16 * u + 16)
                if depth * (j + 1) > ell:
                    large_records += count
                    k = min(norm_bits, depth * (j + 1))
                    lower_modulus = max(length + 1, 1 << (j * depth))
                    each_hits = hit_bound(length, lower_modulus)
                    long_hits += count * each_hits
                    iterator = iterator_account(k, ell)
                    iterator_memory = max(iterator_memory, iterator["local_memory_bits"])
                    transfers = 64 * (k + h + u + w + 1)
                    # A p|b test and exact score update; extracting the a
                    # coordinate is already in the iterator selection budget.
                    event = (2 * ram.divmod_bits(iterator["working_bits"]) + 7 * h
                             + 64 * (u + w + k + 1) + heap_work)
                    long_work += count * (
                        iterator["setup_work_bound"] + transfers
                        + (each_hits + 1) * (iterator["selection_work_bound"] + transfers)
                        + each_hits * event + heap_work)
        if bonus:
            hits += length
            weighted += length
            preparation += bonus_preparation_bound(ell, h, u)
        kernel = aggregate_account(SieveShape(ell, h, small_records + bonus),
                                   hits=hits, weighted_step_bits=weighted)
        # Inspect each heap even on empty lines; no scan of all long records.
        heap_line_tests = length * 16 * (u + key_bits + 1) + 32 * (u + key_bits + 1)
        work = original["cover_setup_bound"] + original["record_initialization_bound"]
        work += length * (kernel["work_bound"] + preparation) + long_work + heap_line_tests
        old_kernel = aggregate_account(SieveShape(ell, h, all_records + bonus),
                                       hits=0, weighted_step_bits=0)
        # Retain the existing global record banks. A kind bit, two short-vector
        # coordinates and flags, plus padded heap keys/record IDs are additional.
        additional_memory = all_records + large_records * (2 * _stride(norm_bits) + 2)
        additional_memory += 2 * _stride(large_records) * (_stride(key_bits) + _stride(u))
        memory += kernel["memory_bits"] - old_kernel["memory_bits"] + additional_memory
        sides[name] = {
            "norm_bit_capacity": norm_bits, "score_bits": h,
            "all_record_capacity": all_records, "small_record_capacity": small_records,
            "long_record_capacity": large_records, "long_event_bound": long_hits,
            "small_hits_per_line_bound": hits,
            "cover_setup_bound": original["cover_setup_bound"],
            "record_initialization_bound": original["record_initialization_bound"],
            "small_normalization_per_line_bound": preparation,
            "small_kernel_per_line_bound": kernel["work_bound"],
            "long_event_setup_selection_merge_bound": long_work,
            "heap_line_test_bound": heap_line_tests,
            "work_bound": work, "log2_work": ram.log2_int(work),
            "additional_record_heap_memory_bits": additional_memory,
        }
        if polynomial_strategy == "eisenstein":
            sides[name]["line_bonus_descriptor"] = bool(bonus)
    common_keys = ("prime_generation_bound", "weight_generation_bound",
                   "base_polynomial_bound", "threshold_certificate_bound",
                   "threshold_mask_scan_bound", "outer_line_control_bound")
    work = sum(side["work_bound"] for side in sides.values())
    work += sum(baseline[key] for key in common_keys)
    memory += iterator_memory
    result = {
        "model_id": ram.MODEL_ID, "kind": "finite-positive-box-smooth-pair-event-screen",
        "status": "derived-stage-bound; not independently reviewed",
        "parameters": baseline["parameters"], "sides": sides,
        **{key: baseline[key] for key in common_keys},
        "work_bound": work, "log2_work": ram.log2_int(work),
        "memory_bits": memory, "log2_memory": ram.log2_int(memory),
        "root_failure_bound": baseline["root_failure_bound"],
        "log2_root_failure_bound": baseline["log2_root_failure_bound"],
        "eager_log2_work": baseline["log2_work"],
        "saved_work_bits": baseline["log2_work"] - ram.log2_int(work),
        "heuristic_assumptions": [], "relation_count_claim": None, "complete_attack": False,
        "limits": [
            "All primitive pairs remain classified exactly conditional on successful root extraction.",
            "Long congruences may omit nonprimitive hits, with no false positive introduced.",
            "One next event per long record is retained; the full event stream is not stored.",
            "Relation reconstruction, consuming line masks, useful dependencies and recovery remain outside.",
            "This is a finite algorithm improvement, not an assumption of average root density.",
        ],
    }
    if polynomial_strategy == "eisenstein":
        result["polynomial_construction"] = baseline["polynomial_construction"]
        result["limits"].append(
            "Irreducibility and the exceptional-prime chart are proved for the explicit polynomial; "
            "F is a homogeneous norm numerator, with integral model A^(d-1)*F.")
    return result
