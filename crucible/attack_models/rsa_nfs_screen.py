"""Finite smooth-pair screening budget for the positive-box base-m design.

All prime powers and repeated roots are covered. No relation-density premise
is used for this stage. It emits per-line threshold masks, not factorized
relations, matrix dependencies or an RSA key. Those consumers remain costs.
"""
from __future__ import annotations

from fractions import Fraction

from . import common as ram
from .ram_sieve import SieveShape, aggregate_account
from .ram_valuation_sieve import line_setup_account, setup_account
from .rsa_nfs_polynomial import bonus_preparation_bound, capacities as polynomial_capacities


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid public NFS screening parameter")
    return value


def _stride(value):
    return 1 << (value - 1).bit_length()


def prime_bin_capacity(index):
    """Primes in [2**index,2**(index+1)); elementary binomial-coefficient bound."""
    _integer(index)
    if index == 1:
        return 2  # exactly 2 and 3
    return min(1 << (index - 1), (1 << (index + 1)) // index)


def prime_generation_bound(bound_log2):
    """Explicit deterministic trial test, a deliberately loose setup budget."""
    _integer(bound_log2, 2)
    bound = 1 << bound_log2
    limit = 1 << ((bound_log2 + 1) // 2)
    width = bound_log2 + 1
    # Test all 2<=j<=limit, but divide only when j<candidate. Every composite
    # candidate has a proper divisor <=sqrt(bound), while a prime has none.
    work = bound * limit * (ram.divmod_bits(width) + 32 * (width + 1))
    work += bound * 32 * (width + 1) + 64 * width + 64
    return work


def account(modulus_bits, degree, bound_log2, side_log2, *, scale=32,
            split_attempts=128, draw_attempts=128, polynomial_strategy="monic"):
    for value in (modulus_bits, degree, side_log2, scale, split_attempts, draw_attempts):
        _integer(value)
    _integer(degree, 2)
    _integer(bound_log2, 2)
    n, d, beta, ell, g = modulus_bits, degree, bound_log2, side_log2, scale
    polynomial = None
    if polynomial_strategy == "monic":
        if n < d * d + 2:
            raise ValueError("Uniform monic base-m construction requires n>=d^2+2")
        c = (n + d - 1) // d
        lower_m_exponent = (n - 1) // d
        rational_bits = c + ell + 1
        algebraic_bits = c + d * (ell + 1) + (d + 1).bit_length()
        # Actual target coefficient sum supplies the algebraic lower endpoint.
        rational_ratio_bits = c - lower_m_exponent + 2
        if (lower_m_exponent < 2
                or g * (beta - rational_ratio_bits) < rational_bits + 1
                or g * (beta - d) < algebraic_bits + 1
                or g * (lower_m_exponent - 1 + ell) <= rational_bits
                or g * d * ell <= algebraic_bits):
            raise ValueError("Uniform integer-score certificates are not established")
    elif polynomial_strategy == "eisenstein":
        polynomial = polynomial_capacities(n, d, beta, ell, scale=g)
        c = polynomial["coefficient_bits"]
        rational_bits = polynomial["rational_bits"]
        algebraic_bits = polynomial["algebraic_bits"]
    else:
        raise ValueError("Unknown proved polynomial construction")
    length, w = 1 << ell, ell + 1
    bins = [{"index": j, "prime_capacity": prime_bin_capacity(j)}
            for j in range(1, beta)]
    total_prime_capacity = sum(row["prime_capacity"] for row in bins)
    failure = Fraction(0)
    root_setup = transformations = weights_setup = 0
    local_setup_memory = 0
    sides = {}
    for name, norm_bits, polynomial_degree in (
            ("rational", rational_bits, 1), ("algebraic", algebraic_bits, d)):
        h = (g * norm_bits).bit_length()
        bonus = int(polynomial is not None and name == "algebraic")
        records = sum(row["prime_capacity"] * polynomial_degree * ((norm_bits - 1) // row["index"])
                      for row in bins)
        u = max(1, records.bit_length())
        hits = weighted = prepare_line = side_setup = 0
        side_failure = Fraction(0)
        for row in bins:
            j, primes = row["index"], row["prime_capacity"]
            cap = (norm_bits - 1) // j
            if cap == 0:
                continue
            setup = setup_account(polynomial_degree, j + 1, c, cap,
                                  prime_calls=primes, split_attempts=split_attempts,
                                  draw_attempts=draw_attempts)
            side_setup += setup["work_bound"]
            root_setup += setup["root_work_bound"]
            transformations += setup["transformation_bound"] + setup["normalization_bound"]
            side_failure += Fraction(setup["failure_bound"])
            local_setup_memory = max(local_setup_memory, setup["local_memory_bits"])
            for depth in range(1, cap + 1):
                count = primes * polynomial_degree
                # Only actual levels with p^depth<=2^norm_bits-1 are built.
                # The extra capacity is inactive, not a larger invalid modulus.
                k = min(norm_bits, depth * (j + 1))
                hit_bound = 1 << max(0, ell - j * depth)
                hits += count * hit_bound
                weighted += count * hit_bound * min(k, w)
                prepare_line += count * line_setup_account(w, h, u, k)
        if bonus:
            hits += length
            weighted += length  # step 1 has one occupied bit
            prepare_line += bonus_preparation_bound(ell, h, u)
        kernel = aggregate_account(SieveShape(ell, h, records + bonus),
                                   hits=hits, weighted_step_bits=weighted)
        width = max(norm_bits, w)
        initialize_record = (3 * ram.divmod_bits(width) + ram.mul_mod(width)
                             + 2 * ram.mod_add(width) + ram.mul_bits(h)
                             + 32 * width + 8 * h + ram.loop_control(u))
        initialization = records * (initialize_record + 8 * u) + 8 * records + 64 * (width + u + 1)
        # Records append sequentially. An existing-record bit and u-bit width
        # tag select a public fixed-width normalization body. Reading/branching
        # on this tag fits the 24u term in line_setup_account.
        record_memory = records * (5 * _stride(norm_bits) + _stride(h) + _stride(u) + 1)
        line_work = kernel["work_bound"] + prepare_line
        total = side_setup + initialization + length * line_work
        sides[name] = {
            "norm_bit_capacity": norm_bits, "score_bits": h,
            "record_capacity": records, "hits_per_line_bound": hits,
            "cover_setup_bound": side_setup, "record_initialization_bound": initialization,
            "normalization_per_line_bound": prepare_line,
            "kernel_per_line_bound": kernel["work_bound"],
            "work_bound": total, "log2_work": ram.log2_int(total),
            "memory_bits": record_memory + kernel["memory_bits"],
            "failure_bound": str(min(Fraction(1), side_failure)),
        }
        if polynomial is not None:
            sides[name]["line_bonus_descriptor"] = bool(bonus)
        failure += side_failure
    # Compute exact log weights once per prime, reusing them on both sides.
    for row in bins:
        power_bits = g * (row["index"] + 1) + 1
        weights_setup += row["prime_capacity"] * (
            2 * g.bit_length() * ram.mul_bits(power_bits) + 64 * power_bits)
    base_width = n + d + 2
    base_setup = (c + 1) * (
        d * (ram.mul_bits(base_width) + ram.loop_control(base_width))
        + 4 * ram.add_bits(base_width) + 2 * ram.mux_bits(base_width)
        + ram.loop_control(base_width))
    base_setup += (d + 1) * (ram.divmod_bits(base_width) + 3 * base_width
                             + ram.loop_control(base_width))
    base_setup += n + 64 * base_width
    if polynomial is not None:
        base_setup = polynomial["base_polynomial_bound"]
    certificate_width = g * algebraic_bits + 1
    certificate_setup = 8 * (g.bit_length() + 1) * ram.mul_bits(certificate_width)
    certificate_setup += 128 * (certificate_width + d * algebraic_bits + n)
    prime_setup = prime_generation_bound(beta)
    score_bits = sides["rational"]["score_bits"] + sides["algebraic"]["score_bits"]
    mask_scan = length * length * (9 * score_bits + 8)
    line_control = 16 * length * (w + 1) + 32 * w + 32
    work = sum(side["work_bound"] for side in sides.values())
    work += prime_setup + weights_setup + base_setup + certificate_setup + mask_scan + line_control
    memory = sum(side["memory_bits"] for side in sides.values()) + length + local_setup_memory
    memory += 128 * (n + certificate_width + w + total_prime_capacity.bit_length() + 1)
    failure = min(Fraction(1), failure)
    result = {
        "model_id": ram.MODEL_ID, "kind": "finite-positive-box-smooth-pair-screen",
        "status": "derived-stage-bound; not independently reviewed",
        "parameters": {"modulus_bits": n, "degree": d, "bound_log2": beta,
                       "side_log2": ell, "scale": g},
        "prime_capacity": total_prime_capacity, "sides": sides,
        "prime_generation_bound": prime_setup, "weight_generation_bound": weights_setup,
        "base_polynomial_bound": base_setup, "threshold_certificate_bound": certificate_setup,
        "threshold_mask_scan_bound": mask_scan, "outer_line_control_bound": line_control,
        "work_bound": work, "log2_work": ram.log2_int(work),
        "memory_bits": memory, "log2_memory": ram.log2_int(memory),
        "root_failure_bound": str(failure),
        "log2_root_failure_bound": (ram.log2_int(failure.numerator) -
                                   ram.log2_int(failure.denominator)) if failure else None,
        "heuristic_assumptions": [], "relation_count_claim": None,
        "complete_attack": False,
        "limits": [
            "This screens pairs; it does not reconstruct or factor their norms into relations.",
            "All primitive pairs are classified exactly conditional on successful root extraction.",
            "Nonprimitive pairs have no false positive, but may have false negatives; gcd filtering is a caller cost.",
            "Each line mask is made available to a consumer; consuming, retaining or acting on it is additional work.",
            "No irreducibility, useful-dependency, square-root or RSA recovery claim is made.",
            "This is a deliberately simple design, not a reconstruction of optimized lattice sieving.",
        ],
    }
    if polynomial is not None:
        result["parameters"]["polynomial_strategy"] = "eisenstein"
        result["polynomial_construction"] = {
            "strategy": polynomial["strategy"],
            "leading_exponent": polynomial["leading_exponent"],
            "coefficient_bits": polynomial["coefficient_bits"],
            "irreducibility": "proved by reversed Eisenstein at 3",
            "derivative_condition": "verified gcd is one, or a proper factor is returned",
        }
        result["limits"][-2] = (
            "Irreducibility and exceptional-prime scores are proved; useful dependencies, "
            "square-root recovery and a complete RSA attack remain outside.")
        result["limits"].append(
            "Algebraic scoring uses F=A*Norm(a-b*alpha); the integral model has norm A^(d-1)*F.")
    return result
