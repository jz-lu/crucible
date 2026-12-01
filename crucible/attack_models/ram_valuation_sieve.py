"""Compact weighted prime-power divisibility covers for primitive polynomials.

The cover represents min(v_p(f(x)), cap) by weighted residue classes. It
handles repeated/ramified roots without listing all roots modulo p**cap.
Known-prime and primitive-polynomial preconditions are explicit; randomness
appears only in the already-accounted finite-field root extractor.
"""
from __future__ import annotations

from . import common as ram
from .ram_poly_roots import account as roots_account, extract_roots


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid valuation-cover parameter")
    return value


def _stride(value):
    return 1 << (value - 1).bit_length()


def valuation(value, prime, cap):
    """Capped exact valuation; zero has every finite capped valuation."""
    _integer(prime, 2)
    _integer(cap, 0)
    value = abs(value)
    if value == 0:
        return cap
    exponent = 0
    while exponent < cap and value % prime == 0:
        value //= prime
        exponent += 1
    return exponent


def setup_account(degree, prime_bits, coefficient_bits, valuation_cap, *,
                  prime_calls=1, split_attempts=128, draw_attempts=128):
    """Finite setup envelope for at most prime_calls primitive polynomials.

    All polynomials have degree <=degree and signed coefficient magnitudes
    below 2**coefficient_bits. Returned records are retained separately from
    the reused local workspace. Primality generation is a caller cost.
    """
    for value in (degree, coefficient_bits, valuation_cap, prime_calls,
                  split_attempts, draw_attempts):
        _integer(value)
    _integer(prime_bits, 2)
    d, b, c, v, q = degree, prime_bits, coefficient_bits, valuation_cap, prime_calls
    edges = d * v
    nodes = 1 + edges
    # Bound absolute Taylor coefficients before content division. The two
    # extra bits cover signs and arithmetic sentinels.
    integer_bits = c + d * b * v + d + (d + 1).bit_length() + 2
    storage = 16 * _stride(nodes + 1) * _stride(d + 1) * _stride(integer_bits)
    a = max(storage.bit_length(), (nodes * q).bit_length())
    integer_action = ram.divmod_bits(integer_bits) + 128 * (integer_bits + a + 1)
    # Horner translation by r+pY, content divisions (<=d successful rounds),
    # record construction, stack traffic and local control.
    edge_actions = 16 * (d + 1) ** 2
    transformations = q * edges * edge_actions * integer_action
    # Reduce integer coefficients, locate the nonzero leading term, and make
    # the residual polynomial monic before the finite-field call.
    normalization = q * nodes * (d + 1) * (
        integer_action + ram.pow_mod(b, b) + 128 * (b + a + 1))
    root_work = roots_account(d, b, calls=q * nodes,
                             split_attempts=split_attempts, draw_attempts=draw_attempts)
    initialization = q * (8 * storage + 128 * (a + integer_bits + d + 1))
    calls_bits = max(1, q.bit_length())
    outer = 16 * q * (calls_bits + 1) + 8 * calls_bits + 8
    work = transformations + normalization + root_work["work_bound"] + initialization + outer
    memory = storage + root_work["local_memory_bits"] + 64 * (a + integer_bits + 1)
    return {
        "model_id": ram.MODEL_ID,
        "kind": "bounded-compact-valuation-cover-setup",
        "degree": d, "prime_bits": b, "coefficient_bits": c, "valuation_cap": v,
        "prime_calls": q, "records_per_prime_bound": edges, "nodes_per_prime_bound": nodes,
        "integer_bits": integer_bits, "integer_action_bound": integer_action,
        "actions_per_edge_bound": edge_actions,
        "transformation_bound": transformations, "normalization_bound": normalization,
        "root_work_bound": root_work["work_bound"], "initialization_bound": initialization,
        "work_bound": work, "log2_work": ram.log2_int(work),
        "local_memory_bits": memory, "failure_bound": root_work["failure_bound"],
        "heuristic_assumptions": [],
        "limits": ["Known primes and primitive nonconstant inputs are caller preconditions.",
                   "Retaining all records across prime calls is additional storage.",
                   "No smoothness yield or complete factoring claim is made.",
                   "This conservative setup uses the bounded random-bit convention of root extraction."],
    }


def build_cover(coefficients, prime, cap, getbits, *, split_attempts=128,
                draw_attempts=128, root_oracle=None):
    """Construct weighted residue records, or report explicit root failure.

    root_oracle is only for exhaustive test comparison; production uses the
    bounded finite-field extractor. Host big integers are a specification,
    not unit-cost machine instructions.
    """
    _integer(prime, 2)
    _integer(cap)
    if (len(coefficients) < 2 or coefficients[-1] == 0
            or any(type(c) is not int for c in coefficients)
            or all(c % prime == 0 for c in coefficients)):
        raise ValueError("Expected a nonconstant polynomial primitive modulo the prime")
    degree = len(coefficients) - 1
    stack = [(list(coefficients), 0, 1, 0, 0)]
    records = []
    levels = {}
    node_count = integer_actions = root_actions = 0
    maximum_bits = max(abs(c).bit_length() for c in coefficients)

    def add(x, y):
        nonlocal integer_actions, maximum_bits
        integer_actions += 1
        value = x + y
        maximum_bits = max(maximum_bits, abs(value).bit_length())
        return value

    def multiply(x, y):
        nonlocal integer_actions, maximum_bits
        integer_actions += 1
        value = x * y
        maximum_bits = max(maximum_bits, abs(value).bit_length())
        return value

    while stack:
        polynomial, residue, modulus, depth, accumulated = stack.pop()
        node_count += 1
        reduced = []
        for c in polynomial:
            integer_actions += 1
            reduced.append(c % prime)
        while reduced and reduced[-1] == 0:
            reduced.pop()
        assert reduced
        residual_degree = len(reduced) - 1
        levels[depth] = levels.get(depth, 0) + residual_degree
        if residual_degree == 0 or accumulated >= cap:
            continue
        inverse = pow(reduced[-1], prime - 2, prime)
        reduced = [c * inverse % prime for c in reduced]
        if root_oracle is None:
            extracted = extract_roots(reduced, prime, getbits,
                                      split_attempts=split_attempts, draw_attempts=draw_attempts)
            root_actions += extracted["field_actions"]
            if extracted["status"] != "ok":
                return {"status": "root-finding-exhausted", "records": None,
                        "cause": extracted["status"]}
            roots = extracted["roots"]
        else:
            roots = root_oracle(reduced, prime)
        for root in roots:
            # Horner polynomial composition by root+prime*Y.
            translated = [0]
            for coefficient in reversed(polynomial):
                following = [0] * (len(translated) + 1)
                for i, value in enumerate(translated):
                    following[i] = add(following[i], multiply(root, value))
                    following[i + 1] = add(following[i + 1], multiply(prime, value))
                following[0] = add(following[0], coefficient)
                while len(following) > 1 and following[-1] == 0:
                    following.pop()
                translated = following
            content = 0
            while True:
                quotients, remainders = [], []
                for value in translated:
                    integer_actions += 1
                    quotient, remainder = divmod(value, prime)
                    quotients.append(quotient)
                    remainders.append(remainder)
                if any(remainders):
                    break
                content += 1
                translated = quotients
            assert 1 <= content <= residual_degree
            child_degree = max(i for i, c in enumerate(translated) if c % prime)
            assert child_degree <= content
            new_residue = add(residue, multiply(modulus, root))
            new_modulus = multiply(modulus, prime)
            records.append({"residue": new_residue, "modulus": new_modulus,
                            "multiplicity": min(content, cap - accumulated),
                            "depth": depth + 1, "content": content,
                            "child_residual_degree": child_degree})
            if accumulated + content < cap and child_degree:
                stack.append((translated, new_residue, new_modulus, depth + 1,
                              accumulated + content))
    assert all(weight <= degree for weight in levels.values())
    assert len(records) <= degree * cap and node_count <= 1 + degree * cap
    return {"status": "ok", "records": records, "nodes": node_count,
            "degree_by_depth": levels, "integer_actions": integer_actions,
            "root_field_actions": root_actions, "maximum_integer_bits": maximum_bits}


def covered_valuation(records, value):
    return sum(row["multiplicity"] for row in records
               if value % row["modulus"] == row["residue"])


def line_descriptors(records, prime, line, lower, length_log2, prime_weight):
    """Exact specification of normalization, including moduli above the line.

    Returns normalized descriptors for ram_sieve; their construction and
    line-to-line residue updates are charged separately by line_setup_account.
    The p|line case is skipped. For the intended monic polynomial, primitive
    pairs then have valuation zero. For a general primitive nonmonic polynomial
    this skip supplies only an undercount, unless its leading coefficient is
    also a unit modulo p.
    """
    _integer(prime, 2)
    _integer(line)
    _integer(lower, 0)
    _integer(length_log2, 0)
    _integer(prime_weight, 0)
    length = 1 << length_log2
    result = []
    for row in records:
        modulus = row["modulus"]
        start = (line * row["residue"] - lower) % modulus
        step = modulus if modulus <= length else length
        if line % prime == 0 or start >= length:
            start = length
        result.append((start, step, row["multiplicity"] * prime_weight))
    return result


def line_setup_account(index_bits, score_bits, record_counter_bits, record_bits):
    """Per-record line preparation, with independent residue/prime counters.

    The record stores p, b mod p, r, q=p^e, (b*r-lower) mod q and a weight.
    Each of the five integer fields has record_bits capacity. No division or
    modular multiplication is used per line: counters advance by modular add.
    An existence flag and record_counter_bits-bit width tag select one of the
    fixed public programs. The 24u term includes tag reads and its branches.
    """
    for value in (index_bits, score_bits, record_counter_bits, record_bits):
        _integer(value)
    w, h, u, k = index_bits, score_bits, record_counter_bits, record_bits
    return 56 * k + 16 * max(k, w) + 8 * w + 2 * h + 24 * u + 96
