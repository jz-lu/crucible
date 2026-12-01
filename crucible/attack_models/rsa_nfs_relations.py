"""Bounded, verified integer-factorization relations for the RSA NFS design.

This extends exact screening, not its unproved yield. An SPF sieve marks
nonprimitive pairs; charged contribution lists retain prime exponents. A
finite quota is copied and verified. Algebraic labels are residue-root
labels, not a theorem that the resulting field elements are squares.
"""
from __future__ import annotations

import heapq
from math import gcd

from . import common as ram
from .ram_lattice_sieve import OrderedHits
from .ram_sieve import SieveShape, aggregate_account, accumulate
from .ram_valuation_sieve import build_cover
from .rsa_nfs_event_screen import account as screen_account
from .rsa_nfs_polynomial import construct, norm_intervals
from .rsa_nfs_screen import prime_bin_capacity
from .rsa_nfs_sieve import integer_log_weight, threshold_certificate


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid relation-collection parameter")
    return value


def _stride(width):
    return 1 << (width - 1).bit_length()


def primitive_filter_account(bound_log2, side_log2):
    beta, ell = _integer(bound_log2, 2), _integer(side_log2)
    length, w = 1 << ell, ell + 1
    m = max(beta + 1, ell + 1)
    size, v = 1 << m, m + 1
    h, u = w.bit_length(), w.bit_length()
    # Least-prime-factor Eratosthenes, including cold initialization.
    spf_work = size * (v + 8) + size * 32 * (v + 1)
    spf_work += size * m * 64 * (v + 1) + 128 * (v + 1)
    # Two passes (rational and algebraic) over the same verified SPF table.
    prime_enumeration = 2 * (1 << beta) * 32 * (v + 1) + 64 * (v + 1)
    prepare_line = w * (2 * ram.divmod_bits(v) + 128 * (v + w + h + u + 1))
    prepare_line += 64 * (v + w + h + u + 1)
    # Sum n_p^2 over primes p|a,b; all inequalities are unconditional.
    hits = min(w * length * length,
               3 * length * length // 4 + 2 * length * (ell + 1))
    weighted = min(w * hits,
                   3 * length * length + length * ell * (ell + 3) + 2 * length * w)
    empty = aggregate_account(SieveShape(ell, h, w), hits=0, weighted_step_bits=0)
    marker_work = length * (prepare_line + empty["work_bound"])
    marker_work += (7 * h + 9) * hits + 5 * weighted
    mask_work = length * length * (2 * h + 8)
    memory = size * _stride(v) + empty["memory_bits"] + 16 * (v + 1) + w * _stride(w)
    return {
        "spf_length_log2": m, "spf_word_bits": v, "marker_score_bits": h,
        "marker_descriptor_capacity": w,
        "spf_work_bound": spf_work, "prime_enumeration_bound": prime_enumeration,
        "line_preparation_bound": prepare_line,
        "marker_hits_bound": hits, "marker_weighted_step_bits_bound": weighted,
        "marker_work_bound": marker_work, "mask_combination_bound": mask_work,
        "work_bound": spf_work + prime_enumeration + marker_work + mask_work,
        "memory_bits": memory,
    }


def account(modulus_bits, degree, bound_log2, side_log2, *, scale=32,
            split_attempts=128, draw_attempts=128, relation_limit=None, extra_rows=0,
            kernel_surplus=1):
    """Complete bounded factorization-list collection, with no yield premise.

    Default stop quota is actual labels + extra_rows + kernel_surplus. Extra
    rows are constraints; surplus columns reserve kernel dimension separately.
    A smaller fixed quota gives no automatic kernel guarantee.
    """
    screen = screen_account(
        modulus_bits, degree, bound_log2, side_log2, scale=scale,
        split_attempts=split_attempts, draw_attempts=draw_attempts,
        polynomial_strategy="eisenstein")
    n, d, beta, ell = modulus_bits, degree, bound_log2, side_log2
    length, w = 1 << ell, ell + 1
    primes = sum(prime_bin_capacity(j) for j in range(1, beta))
    rows = (d + 1) * primes + 3  # negative rational sign; infinity at 2 and 3
    u = rows.bit_length()
    extra_rows = _integer(extra_rows, 0)
    kernel_surplus = _integer(kernel_surplus)
    quota = rows + extra_rows + kernel_surplus if relation_limit is None else _integer(relation_limit)
    if quota > rows + extra_rows + kernel_surplus:
        raise ValueError("Explicit quota exceeds the declared default capacity")
    norm_sum = sum(side["norm_bit_capacity"] for side in screen["sides"].values())
    largest = max(side["norm_bit_capacity"] for side in screen["sides"].values())
    t = largest.bit_length()
    entries = quota * norm_sum
    output_pointer_bits = entries.bit_length()
    quota_bits = quota.bit_length()
    primitive = primitive_filter_account(beta, ell)
    sides = {}
    label_setup = primes * 128 * (d + 1) * (u + beta + 2)
    tracing_work = tracing_memory = 0
    for name, side in screen["sides"].items():
        total = side["norm_bit_capacity"]
        exponent_bits = total.bit_length()
        bonus = int(side.get("line_bonus_descriptor", False))
        short = side["small_record_capacity"]
        long = side["long_record_capacity"]
        # The one combined bonus score can produce two prime-label entries.
        line_nodes = side["small_hits_per_line_bound"] + long + bonus * length
        pointer = line_nodes.bit_length()
        visits = length * (side["small_hits_per_line_bound"] + bonus * length)
        visits += side["long_event_bound"]
        label_setup += side["all_record_capacity"] * (
            ram.divmod_bits(total) + 64 * (d + 1) * (total + u + beta + 2))
        # Three pointer transfers (read head, write next, replace head), row
        # and exponent writes. The append counter uses amortized carry chains.
        append = visits * (3 * pointer + u + exponent_bits + 16)
        append += length * (8 * pointer + 16)
        clearing = length * length * (pointer + 8)
        metadata = 4 * (u + exponent_bits + 1) * (
            length * (short + 2 * bonus) + side["long_event_bound"])
        work = append + clearing + metadata
        memory = line_nodes * (_stride(pointer) + _stride(u) + _stride(exponent_bits))
        memory += length * _stride(pointer)
        memory += side["all_record_capacity"] * (_stride(u) + _stride(exponent_bits))
        memory += 32 * (pointer + u + exponent_bits + w + 1)
        sides[name] = {
            "line_node_capacity": line_nodes, "pointer_bits": pointer,
            "exponent_bits": exponent_bits, "trace_entries_bound": visits,
            "append_work_bound": append, "head_clearing_bound": clearing,
            "metadata_load_bound": metadata, "work_bound": work,
            "memory_bits": memory,
        }
        tracing_work += work
        tracing_memory += memory
    pointer_max = max(s["pointer_bits"] for s in sides.values())
    copy_per_entry = 128 * (pointer_max + u + t + output_pointer_bits + w + 1)
    copy_work = entries * copy_per_entry
    copy_work += quota * 128 * (quota_bits + output_pointer_bits + w + 1)
    # Reject oversized lists/exponents before using them as iteration counts.
    # Labels, p|b / a=br mod p, and both integer products are verified.
    verify_per_relation = (norm_sum + 3 * d + 8) * ram.mul_bits(largest)
    verify_per_relation += norm_sum * (
        4 * ram.divmod_bits(largest) + 256 * (largest + u + t + output_pointer_bits + 1))
    verify_per_relation += (2 * w + 2) * ram.divmod_bits(w)
    verify_per_relation += 256 * (d + 1) * (largest + w + 1)
    verification = quota * verify_per_relation
    output_memory = entries * (_stride(u) + _stride(t))
    output_memory += (quota + 1) * _stride(output_pointer_bits) + 2 * quota * _stride(w)
    labels_memory = rows * (2 * _stride(beta + 1) + 2)
    scratch = 64 * (n + largest + pointer_max + output_pointer_bits + quota_bits + d + 1)
    work = screen["work_bound"] - screen["prime_generation_bound"]
    work += primitive["work_bound"] + label_setup + tracing_work + copy_work + verification
    memory = screen["memory_bits"] + primitive["memory_bits"] + tracing_memory
    memory += output_memory + labels_memory + scratch
    return {
        "model_id": ram.MODEL_ID, "kind": "bounded-verified-nfs-integer-relations",
        "status": "derived-stage-bound; not independently reviewed",
        "parameters": {**screen["parameters"], "relation_limit": relation_limit,
                       "extra_rows": extra_rows,
                       **({'kernel_surplus': kernel_surplus} if kernel_surplus != 1 else {})},
        "factor_label_capacity": rows, "relation_quota_capacity": quota,
        "quota_policy": ("actual-label-count-plus-extra-rows-plus-surplus"
                         if relation_limit is None and kernel_surplus != 1 else
                         "actual-label-count-plus-extra-rows-plus-one"
                         if relation_limit is None and extra_rows else
                         "one-more-than-actual-label-count" if relation_limit is None else "fixed-quota"),
        "output_entry_capacity": entries, "primitive_filter": primitive,
        "traces": sides, "label_setup_bound": label_setup,
        "screen_without_trial_prime_generation_bound":
            screen["work_bound"] - screen["prime_generation_bound"],
        "relation_copy_bound": copy_work, "relation_verification_bound": verification,
        "work_bound": work, "log2_work": ram.log2_int(work),
        "memory_bits": memory, "log2_memory": ram.log2_int(memory),
        "additional_work_bits": ram.log2_int(work) - screen["log2_work"],
        "root_failure_bound": screen["root_failure_bound"],
        "log2_root_failure_bound": screen["log2_root_failure_bound"],
        "heuristic_assumptions": [], "relation_yield_claim": None,
        "complete_attack": False,
        "success_condition": "A proper factor is found early, or the box contains the stop quota of primitive pairs smooth on both sides, and root extraction succeeds.",
        "limits": [
            "A quota shortfall is an explicit failure, not silently retried.",
            "The default quota guarantees a binary dependency for these label rows, without a rank heuristic; computing it is additional work.",
            "Root labels and integer norm factorizations do not establish that an algebraic product is a square.",
            "Quadratic characters, complete solver, algebraic recovery and finite useful-relation yield remain outside.",
            "The huge peak storage is a stated theoretical allowance, not a practical hardware proposal.",
        ],
    }


def spf_table(length_log2):
    """Small executable specification of the charged Eratosthenes program."""
    _integer(length_log2, 2)
    length = 1 << length_log2
    table = [0] * length
    visits = 0
    for p in range(2, length):
        if table[p]:
            continue
        table[p] = p
        for index in range(2 * p, length, p):
            visits += 1
            if table[index] == 0:
                table[index] = p
    return table, visits


def primitive_descriptors(line, side_log2, spf):
    length = 1 << side_log2
    if not length <= line < 2 * length:
        raise ValueError("Line is outside the positive box")
    factors, remaining = [], line
    while remaining > 1:
        p = spf[remaining]
        if p < 2 or remaining % p:
            raise ValueError("Invalid least-prime-factor table")
        if not factors or factors[-1] != p:
            factors.append(p)
        remaining //= p
    descriptors = []
    for p in factors:
        start = (-length) % p
        descriptors.append((start if start < length else length, min(p, length), 1))
    return descriptors


class _LineLists:
    """One reused head bank and an append-only node pool, not lists per hit."""
    def __init__(self, length, capacity):
        self.null = capacity
        self.heads = [capacity] * length
        self.nodes = []

    def append(self, cell, label, multiplicity):
        if not 0 <= cell < len(self.heads) or multiplicity <= 0:
            raise ValueError("Invalid trace contribution")
        if len(self.nodes) >= self.null:
            raise OverflowError("Proved line-trace capacity exceeded")
        self.nodes.append((self.heads[cell], label, multiplicity))
        self.heads[cell] = len(self.nodes) - 1

    def entries(self, cell):
        pointer = self.heads[cell]
        while pointer != self.null:
            pointer, label, multiplicity = self.nodes[pointer]
            yield (label, multiplicity)


def verify_relation(polynomial, relation, labels, side_log2, norm_capacities):
    """Bounded validation of the copied factorization lists and residue labels."""
    length = 1 << side_log2
    a, b = relation["a"], relation["b"]
    if (type(a) is not int or type(b) is not int
            or not length <= a < 2 * length or not length <= b < 2 * length
            or gcd(a, b) != 1):
        return False
    f, m = polynomial["coefficients"], polynomial["m"]
    degree = len(f) - 1
    z, power = f[-1], b
    for i in range(degree - 1, -1, -1):
        z = z * a + f[i] * power
        if i:
            power *= b
    values = {"rational": b * m - a, "algebraic": z}
    for name, expected in values.items():
        limit = norm_capacities[name]
        entries = relation[name]
        if not 0 < expected < 1 << limit or len(entries) >= limit:
            return False
        total, product = 0, 1
        for label, multiplicity in entries:
            if (type(label) is not int or not 0 <= label < len(labels)
                    or type(multiplicity) is not int or not 1 <= multiplicity < limit):
                return False
            total += multiplicity
            if total >= limit:
                return False
            item = labels[label]
            if item["side"] != name or item["prime"] < 2:
                return False
            p = item["prime"]
            if item["kind"] == "projective":
                if b % p or p not in (2, 3):
                    return False
            elif b % p == 0 or (a - b * item["root"]) % p:
                return False
            for _ in range(multiplicity):
                product *= p
                if product >= 1 << limit:
                    return False
        if product != expected:
            return False
    return True


def collect(modulus, degree, bound_log2, side_log2, getbits, *, scale=32,
            split_attempts=128, draw_attempts=128, relation_limit=None, extra_rows=0,
            kernel_surplus=1, collection_strategy='traced'):
    """Small arithmetic witness of the bounded collector; not a Python meter."""
    _integer(modulus)
    if collection_strategy not in ('traced', 'selected'):
        raise ValueError('Unknown relation-collection strategy')
    traced = collection_strategy == 'traced'
    budget = account(modulus.bit_length(), degree, bound_log2, side_log2,
                     scale=scale, split_attempts=split_attempts,
                     draw_attempts=draw_attempts, relation_limit=relation_limit,
                     extra_rows=extra_rows, kernel_surplus=kernel_surplus)
    polynomial = construct(modulus, degree)
    if polynomial["proper_factor"] is not None:
        return {"status": "factor", "factor": polynomial["proper_factor"], "relations": []}
    length, bound = 1 << side_log2, 1 << bound_log2
    spf, spf_visits = spf_table(max(side_log2 + 1, bound_log2 + 1))
    labels = [
        {"side": "rational", "kind": "sign", "prime": 0, "root": 0},
        {"side": "algebraic", "kind": "projective", "prime": 2, "root": 0},
        {"side": "algebraic", "kind": "projective", "prime": 3, "root": 0},
    ]
    sides, certificates = {}, {}
    intervals = norm_intervals(polynomial, length)
    capacities = {name: s["norm_bit_capacity"] for name, s in screen_account(
        modulus.bit_length(), degree, bound_log2, side_log2,
        scale=scale, split_attempts=split_attempts, draw_attempts=draw_attempts,
        polynomial_strategy="eisenstein")["sides"].items()}
    for name, coefficients in (("rational", [-polynomial["m"], 1]),
                               ("algebraic", polynomial["coefficients"])):
        interval = intervals[name]
        certificates[name] = threshold_certificate(
            interval["minimum"], interval["maximum"], bound, scale)
        assert certificates[name]["certified"]
        short, long, heap = [], [], []
        for p in range(2, bound + 1):
            if spf[p] != p:
                continue
            cap, power = 0, 1
            while power * p < 1 << capacities[name]:
                cap += 1
                power *= p
            if cap == 0:
                continue
            cover = build_cover(coefficients, p, cap, getbits,
                                split_attempts=split_attempts, draw_attempts=draw_attempts)
            if cover["status"] != "ok":
                return {"status": "root-finding-exhausted", "relations": []}
            # At most degree roots per prime; sequential search is charged.
            root_labels = []
            for row in cover["records"]:
                root = row["residue"] % p
                label = next((index for residue, index in root_labels if residue == root), None)
                if label is None:
                    label = len(labels)
                    labels.append({"side": name, "kind": "finite", "prime": p, "root": root})
                    root_labels.append((root, label))
                tagged = (p, row["residue"], row["modulus"], row["multiplicity"],
                          label, integer_log_weight(p, scale))
                if row["modulus"] <= length:
                    short.append(tagged)
                else:
                    index = len(long)
                    iterator = OrderedHits(row["residue"], row["modulus"], side_log2)
                    long.append((tagged, iterator))
                    following = next(iterator, None)
                    if following:
                        a, b = following
                        heapq.heappush(heap, (b, index, a))
        sides[name] = (short, long, heap)
    assert len(labels) <= budget["factor_label_capacity"]
    if not traced:
        from .rsa_nfs_selected_relations import factor_base_groups, factor_pair
        factor_groups = factor_base_groups(labels)
    quota = len(labels) + extra_rows + kernel_surplus if relation_limit is None else relation_limit
    relations = []
    census = {"spf_visits": spf_visits, "marker_hits": 0, "marker_weighted_step_bits": 0,
              "primitive_candidates": 0, "retained": 0,
              "trace_entries": {name: 0 for name in sides},
              "peak_line_nodes": {name: 0 for name in sides}, "long_events": 0}
    if not traced:
        census['selected_factorization'] = {
            'trial_divisions': 0, 'successful_divisions': 0, 'label_checks': 0}
    marker_bits = budget["primitive_filter"]["marker_score_bits"]
    for b in range(length, 2 * length):
        descriptors = primitive_descriptors(b, side_log2, spf)
        marker = accumulate(side_log2, marker_bits, descriptors)
        for start, step, _ in descriptors:
            hits = 0 if start >= length else 1 + (length - 1 - start) // step
            census["marker_hits"] += hits
            census["marker_weighted_step_bits"] += hits * step.bit_length()
        scores, pools = {}, {}
        for name, (short, long, heap) in sides.items():
            scores[name] = [0] * length
            if traced:
                pools[name] = _LineLists(length, budget["traces"][name]["line_node_capacity"])
            for p, residue, q, multiplicity, label, weight in short:
                if b % p == 0:
                    continue
                start = (b * residue - length) % q
                for cell in range(start, length, q):
                    scores[name][cell] += multiplicity * weight
                    if traced:
                        pools[name].append(cell, label, multiplicity)
            while heap and heap[0][0] == b:
                _, index, a = heapq.heappop(heap)
                (p, _, _, multiplicity, label, weight), iterator = long[index]
                census["long_events"] += 1
                if b % p:
                    scores[name][a - length] += multiplicity * weight
                    if traced:
                        pools[name].append(a - length, label, multiplicity)
                following = next(iterator, None)
                if following:
                    next_a, next_b = following
                    assert next_b > b
                    heapq.heappush(heap, (next_b, index, next_a))
            if name == "algebraic":
                two = (b & -b).bit_length() - 1
                for label, multiplicity, weight in (
                        (1, two, scale), (2, int(b % 3 == 0), integer_log_weight(3, scale))):
                    if multiplicity:
                        for cell in range(length):
                            scores[name][cell] += multiplicity * weight
                            if traced:
                                pools[name].append(cell, label, multiplicity)
            if traced:
                census["trace_entries"][name] += len(pools[name].nodes)
                census["peak_line_nodes"][name] = max(
                    census["peak_line_nodes"][name], len(pools[name].nodes))
        for cell in range(length):
            if marker[cell]:
                continue
            census["primitive_candidates"] += 1
            if any(scores[name][cell] < certificates[name]["threshold"] for name in sides):
                continue
            if traced:
                relation = {"a": length + cell, "b": b,
                            **{name: list(pools[name].entries(cell)) for name in sides}}
            else:
                try:
                    relation, factor_census = factor_pair(
                        polynomial, length + cell, b, factor_groups, capacities)
                except ValueError:
                    return {"status": "verification-failed", "relations": []}
                for key, value in factor_census.items():
                    census['selected_factorization'][key] += value
            if not verify_relation(polynomial, relation, labels, side_log2, capacities):
                return {"status": "verification-failed", "relations": []}
            relations.append(relation)
            census["retained"] += 1
            if len(relations) == quota:
                return {"status": "quota-reached", "relations": relations, "labels": labels,
                        "quota": quota, "census": census, "polynomial": polynomial}
    return {"status": "quota-shortfall", "relations": relations, "labels": labels,
            "quota": quota, "census": census, "polynomial": polynomial}
