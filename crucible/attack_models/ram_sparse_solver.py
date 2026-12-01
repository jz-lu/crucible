"""A bounded randomized binary-kernel sampler in crucible-bit-ram-v1.

The witness uses scalar Wiedemann with a diagonal Gram preconditioner over
GF(2^s). No matrix rank or genericity assumption is made. Python arithmetic
implements the mathematical specification; the separate bit accounts charge
field arithmetic, sparse transfers, sequence synthesis and reconstruction.
See docs/ram-sparse-solver-proof.txt for the finite proof and its scope.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction

from .common import MODEL_ID, log2_int


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid public solver capacity")
    return value


def _stride(width):
    return 1 << (width - 1).bit_length()


def field_account(degree):
    s = _integer(degree)
    multiplication = 4 * s * s + 8 * s + 8
    return {"degree": s, "multiply_bits": multiplication,
        "inverse_bits": 2 * s * multiplication + s + 8,
        "binary_polynomial_gcd_bits": 128 * (s + 1) ** 3,
        "scratch_bits": 64 * (s + 1) ** 2}


def dense_layout(rows, columns, block_bits=None):
    """Packed dense tail, with one reused subset/bucket table.

    Default table size is <=columns/128 when columns>=256. The small-size
    fallback uses one-bit blocks. No table is indexed by an entire column.
    """
    c, n = _integer(rows, 0), _integer(columns)
    if not c:
        if block_bits is not None:
            raise ValueError("A block width requires a nonempty dense tail")
        return {"rows": 0, "block_bits": 0, "blocks": 0, "widths": [],
                "pattern_bits": 0, "pattern_bank_extent": 0,
                "table_entries": 0, "table_entries_over_blocks": 0}
    b = min(c, max(1, n.bit_length() - 8)) if block_bits is None else _integer(block_bits)
    if b > c or b > n.bit_length():
        raise ValueError("Dense block width exceeds its row/column capacity")
    widths = [min(b, c - i) for i in range(0, c, b)]
    groups = len(widths)
    return {"rows": c, "block_bits": b, "blocks": groups, "widths": widths,
        "pattern_bits": groups * n * _stride(b),
        "pattern_bank_extent": groups * (1 << (n - 1).bit_length()) * _stride(b),
        "table_entries": 1 << b,
        "table_entries_over_blocks": sum(1 << width for width in widths)}


def dense_products(layout, columns, field_bits, address_bits):
    """Forward bucket reduction and transpose subset-table lookup costs."""
    c, g = layout['rows'], layout['blocks']
    n, s, a = columns, field_bits, address_bits
    if not c:
        return {"forward_bound": 0, "transpose_bound": 0, "validation_bound": 0}
    cells = layout['table_entries_over_blocks']
    # Pattern transfers sum to n*c; field words and index/control are charged
    # once per block/column. Each reverse edge uses two field additions.
    entries = n * c + n * g * (4 * s + 32 * a + 32)
    forward = cells * (s + 16 * a + 16) + entries
    forward += (cells - g) * (5 * s + 32 * a + 32)
    forward += c * (2 * s + 32 * a + 32) + g * (64 * a + 64)
    transpose = entries + (cells - g) * (3 * s + 32 * a + 32)
    transpose += c * (s + 16 * a + 16) + g * (s + 32 * a + 32)
    validation = n * g * (layout['block_bits'] + 32 * a + 32)
    return {"forward_bound": forward, "transpose_bound": transpose,
            "validation_bound": validation}


def account(rows, columns, entry_capacity, *, field_bits=None, attempts=2,
            field_failure_bits=32, dense_rows=0, dense_block_bits=None):
    """Public capacities, resident column lists, and no rank promise.

    Offsets end at an actual entry count <= entry_capacity. Extra rows and
    columns may be zero-padded; restriction to original columns preserves a
    uniform original-kernel sample. Matrix construction is a caller cost.
    """
    r, n, z = _integer(rows), _integer(columns), _integer(entry_capacity, 0)
    if n <= r:
        raise ValueError("This binary dependency contract requires more columns than rows")
    tail = dense_layout(dense_rows, n, dense_block_bits)
    if dense_rows > r:
        raise ValueError("Dense tail exceeds the total row capacity")
    attempts, security = _integer(attempts), _integer(field_failure_bits)
    s = (128 * n - 1).bit_length() if field_bits is None else _integer(field_bits)
    f = field_account(s)
    mul, inv = f["multiply_bits"], f["inverse_bits"]
    tries = 2 * s * security
    p, q = max(1, z.bit_length()), max(1, (r - 1).bit_length())
    # At most 24 banks: five tag bits. Every slot has a public power-of-two
    # stride. The largest bank also covers temporary-array sentinels.
    matrix = (n + 1) * _stride(p) + z * _stride(q) + tail['pattern_bits']
    working = (12 * n + 2 * r + 4) * _stride(s) + n + f["scratch_bits"]
    working += tail['table_entries'] * _stride(s)
    largest = max((n + 1) * _stride(p), max(1, z) * _stride(q),
        (2 * n + 1) * _stride(s), (r + 1) * _stride(s), f["scratch_bits"], tries + 1,
        tail['pattern_bank_extent'], tail['table_entries'] * _stride(s))
    a = 5 + max(1, (largest - 1).bit_length())
    scratch = 128 * (a + s + 1)
    memory = matrix + working + scratch

    # M uses scatter-XOR; M^T uses gather-XOR from the SAME column lists.
    scatter = z * (q + 3 * s + 16 * a + 16)
    scatter += n * (s + p + 24 * a + 24) + r * (s + 16 * a + 16) + 64 * a + 64
    gather = z * (q + 2 * s + 16 * a + 16)
    gather += n * (2 * s + p + 24 * a + 24) + 32 * a + 48
    dense = dense_products(tail, n, s, a)
    scatter += dense['forward_bound']
    gather += dense['transpose_bound']
    diagonal = (n + r) * (mul + 3 * s + 16 * a + 16) + 32 * a + 32
    operator = scatter + gather + diagonal
    dot = n * (mul + 3 * s + 16 * a + 16) + 64 * a + 64
    axpy = n * (mul + 4 * s + 16 * a + 16) + s + 32 * a + 32

    validation = n * (p + 32 * a + 32) + z * (q + 24 * a + 24) + p + 44 * a + 64
    validation += dense['validation_bound']
    # One extra verification also covers the witness field constructor's
    # independent check after the successful search candidate.
    setup = (tries + 1) * (s * mul + (s // 2) * f["binary_polynomial_gcd_bits"]
        + 128 * (s + 1) ** 2 + 32 * (a + 1))
    cold = working + scratch + 256 * (n + r + (s + 1) ** 2 + 1) * (a + 1)
    sampling = (r + 3 * n) * (2 * s + 16 * a + 16) + n * (s + 8) + 64 * (a + 1)
    sequence = 2 * n * (operator + dot + s + 32 * a + 32)
    synthesis = 2 * n * ((2 * n + 2) * mul + inv + 12 * (n + 1) * s
        + 96 * (n + 1) * (a + 1) + 64 * (s + a + 1)) + 8 * (n + 1) * s
    reconstruction = n * (operator + axpy) + inv
    reconstruction += (n + 1) * (mul + 2 * s + 16 * a + 16) + n * s
    verification = n * (mul + 3 * s + 16 * a + 16) + scatter
    verification += r * (2 * s + 16 * a + 16) + n * (2 + 16 * a + 16) + 64 * (a + s + 1)
    control = 128 * (n + 1) * (a + s + 1)
    per_attempt = cold + sampling + sequence + synthesis + reconstruction + verification + control
    work = validation + setup + attempts * per_attempt + 64 * attempts * (a + 1)
    error = min(Fraction(1), Fraction(2 * r + 2 * n, 1 << s))
    field_error = Fraction(1, 1 << security)
    # For any nonzero binary linear functional on the original kernel,
    # exactly half its vectors have value one. Nonzero vectors are at least
    # this dense when columns > rows. Bad attempts are explicitly allowed.
    useful_one = max(Fraction(0), Fraction(1, 2) - error)
    useful = (1 - field_error) * (1 - (1 - useful_one) ** attempts)
    return {
        "model_id": MODEL_ID, "kind": "bounded-binary-kernel-sampler",
        "status": "derived-component-bound; not independently reviewed",
        "rows": r, "columns": n, "entry_capacity": z, "field_bits": s,
        "dense_tail": {**tail, **dense},
        "attempts": attempts, "field_candidates": tries, "address_bits": a,
        "offset_bits": p, "row_index_bits": q, "field_arithmetic": f,
        "one_scatter_bound": scatter, "one_gather_bound": gather,
        "one_operator_bound": operator, "one_dot_bound": dot,
        "matrix_validation_bound": validation, "field_setup_bound": setup,
        "one_attempt": {"cold_initialization": cold, "random_sampling": sampling,
            "scalar_sequence": sequence, "berlekamp_massey": synthesis,
            "reconstruction": reconstruction, "verification": verification,
            "remaining_control": control},
        "one_attempt_bound": per_attempt, "work_bound": work, "log2_work": log2_int(work),
        "matrix_bits": matrix, "working_bits": working, "scratch_bits": scratch,
        "memory_bits": memory, "log2_memory": log2_int(memory),
        "field_failure_bound": str(field_error), "coupling_error_per_attempt": str(error),
        "nonzero_dependency_success_lower_bound": str(useful),
        "nonzero_dependency_success_lower_bound_decimal": float(useful),
        "heuristic_assumptions": [], "complete_attack": False,
        "limits": ["Input construction and relation/character correctness are caller obligations.",
            "All returned vectors are verified binary dependencies; zero is an allowed sampler output.",
            "A binary dependency alone does not establish algebraic squarehood or a useful factor.",
            "This is a scalar construction, not a bound for a tuned block-Wiedemann implementation."]}


def polynomial_remainder(value, divisor):
    if divisor <= 0:
        raise ValueError("Nonzero binary divisor required")
    while value.bit_length() >= divisor.bit_length():
        value ^= divisor << (value.bit_length() - divisor.bit_length())
    return value


def polynomial_gcd(left, right):
    while right:
        left, right = right, polynomial_remainder(left, right)
    return left


def polynomial_multiply(left, right):
    value = 0
    while right:
        if right & 1:
            value ^= left
        left <<= 1
        right >>= 1
    return value


def irreducible(polynomial, degree):
    """Deterministic binary-polynomial test; no primality oracle."""
    _integer(degree)
    if type(polynomial) is not int or polynomial.bit_length() != degree + 1:
        return False
    x = polynomial_remainder(2, polynomial)
    power = x
    for i in range(1, degree + 1):
        power = polynomial_remainder(polynomial_multiply(power, power), polynomial)
        if i <= degree // 2 and polynomial_gcd(power ^ x, polynomial) != 1:
            return False
    return power == x


def construct_field(degree, random_bits, *, failure_bits=32):
    """Bounded independent monic-polynomial trials; None means exhaustion."""
    _integer(degree); _integer(failure_bits)
    for _ in range(2 * degree * failure_bits):
        value = random_bits(degree)
        if type(value) is not int or not 0 <= value < 1 << degree:
            raise ValueError("Random tape returned a non-fitting word")
        candidate = (1 << degree) | value
        if irreducible(candidate, degree):
            return BinaryField(degree, candidate)
    return None


class BinaryField:
    """Small witness arithmetic with field-operation counts, not Python timing."""
    def __init__(self, degree, modulus):
        if not irreducible(modulus, degree):
            raise ValueError("An irreducible binary modulus is required")
        self.degree, self.modulus = degree, modulus
        self.counts = Counter()

    def add(self, left, right):
        self.counts['add'] += 1
        return left ^ right

    def mul(self, left, right):
        self.counts['mul'] += 1
        return polynomial_remainder(polynomial_multiply(left, right), self.modulus)

    def inv(self, value):
        if not value:
            raise ValueError("Zero has no field inverse")
        self.counts['inv'] += 1
        result = 1
        # Public exponent: all s-1 high bits one, the last bit zero.
        for bit in range(self.degree - 1, -1, -1):
            result = self.mul(result, result)
            if bit > 0:
                result = self.mul(result, value)
        return result


def minimal_polynomial(sequence, field, dimension):
    """Massey recurrence, returned in ascending powers of the operator.

    The input is 2*dimension terms of a sequence of order <= dimension.
    The reverse polynomial retains its declared length even if its constant
    coefficient is zero (the singular case).
    """
    n = _integer(dimension)
    if len(sequence) != 2 * n:
        raise ValueError("Expected exactly twice the public dimension")
    c, b = [1] + [0] * n, [1] + [0] * n
    length, shift, old_discrepancy = 0, 1, 1
    for index, value in enumerate(sequence):
        discrepancy = value
        for j in range(1, length + 1):
            discrepancy = field.add(discrepancy, field.mul(c[j], sequence[index - j]))
        if not discrepancy:
            shift += 1
            continue
        previous = c.copy()
        quotient = field.mul(discrepancy, field.inv(old_discrepancy))
        for j, coefficient in enumerate(b):
            if j + shift <= n:
                c[j + shift] = field.add(c[j + shift], field.mul(quotient, coefficient))
            elif coefficient:
                raise ValueError("Sequence exceeds its declared order bound")
        if 2 * length <= index:
            length = index + 1 - length
            if length > n:
                raise ValueError("Sequence exceeds its declared order bound")
            b, old_discrepancy, shift = previous, discrepancy, 1
        else:
            shift += 1
    return list(reversed(c[:length + 1]))


class BinaryColumns:
    """Sparse columns plus an optional packed dense tail; labels cancel."""
    def __init__(self, rows, columns, *, dense_tail=(), block_bits=None):
        self.rows = _integer(rows)
        self.columns = tuple(tuple(column) for column in columns)
        self.size = len(self.columns)
        dense_tail = tuple(tuple(row) for row in dense_tail)
        self.sparse_rows = rows - len(dense_tail)
        if self.sparse_rows < 0 or not self.size or any(type(i) is not int or not 0 <= i < self.sparse_rows
            for column in self.columns for i in column):
            raise ValueError("Invalid sparse binary column lists")
        if any(len(row) != self.size or any(type(bit) is not int or bit not in (0, 1)
            for bit in row) for row in dense_tail):
            raise ValueError("Invalid dense binary tail")
        self.dense = dense_layout(len(dense_tail), self.size, block_bits)
        self.patterns, offset = [], 0
        for width in self.dense['widths']:
            self.patterns.append(tuple(sum(dense_tail[offset + bit][j] << bit
                for bit in range(width)) for j in range(self.size)))
            offset += width
        self.counts = Counter()

    def forward(self, vector):
        if len(vector) != self.size:
            raise ValueError("Wrong vector dimension")
        self.counts['forward'] += 1
        result = [0] * self.rows
        for value, column in zip(vector, self.columns):
            for row in column:
                result[row] ^= value
        offset = self.sparse_rows
        for width, patterns in zip(self.dense['widths'], self.patterns):
            buckets = [0] * (1 << width)
            for pattern, value in zip(patterns, vector):
                buckets[pattern] ^= value
            for bit in range(width - 1, -1, -1):
                total = 0
                for low in range(1 << bit):
                    high = buckets[low + (1 << bit)]
                    total ^= high
                    buckets[low] ^= high
                result[offset + bit] = total
            offset += width
        return result

    def transpose(self, vector):
        if len(vector) != self.rows:
            raise ValueError("Wrong transpose dimension")
        self.counts['transpose'] += 1
        result = []
        for column in self.columns:
            value = 0
            for row in column:
                value ^= vector[row]
            result.append(value)
        offset = self.sparse_rows
        for width, patterns in zip(self.dense['widths'], self.patterns):
            table = [0] * (1 << width)
            for bit in range(width):
                value = vector[offset + bit]
                for low in range(1 << bit):
                    table[low + (1 << bit)] = table[low] ^ value
            for j, pattern in enumerate(patterns):
                result[j] ^= table[pattern]
            offset += width
        return result


def kernel_sample(matrix, field, row_diagonal, column_diagonal, left, seed):
    """One bounded attempt. None is failure; a binary zero is a valid draw.

    D, E, u and v must be mutually independent uniform field words for the
    probability theorem. Explicit inputs permit exhaustive independent tests.
    """
    r, n = matrix.rows, matrix.size
    if len(row_diagonal) != r or any(len(x) != n for x in (column_diagonal, left, seed)):
        raise ValueError("Invalid sampler vector dimensions")
    if any(type(v) is not int or not 0 <= v < 1 << field.degree
        for vector in (row_diagonal, column_diagonal, left, seed) for v in vector):
        raise ValueError("Sampler words must fit the field")
    if not all(column_diagonal):
        return None

    def operator(vector):
        scaled = [field.mul(x, e) for x, e in zip(vector, column_diagonal)]
        product = matrix.forward(scaled)
        return matrix.transpose([field.mul(x, d) for x, d in zip(product, row_diagonal)])

    current, sequence = list(seed), []
    for i in range(2 * n):
        value = 0
        for u, x in zip(left, current):
            value = field.add(value, field.mul(u, x))
        sequence.append(value)
        if i + 1 < 2 * n:
            current = operator(current)
    polynomial = minimal_polynomial(sequence, field, n)
    if polynomial[0] != 0:
        return [0] * n
    if len(polynomial) < 2 or polynomial[1] == 0:
        return None
    scale = field.inv(polynomial[1])
    h = [field.mul(coefficient, scale) for coefficient in polynomial[1:]]
    candidate = [0] * n
    for coefficient in reversed(h):
        image = operator(candidate)
        candidate = [field.add(x, field.mul(coefficient, v)) for x, v in zip(image, seed)]
    result = [field.mul(x, e) for x, e in zip(candidate, column_diagonal)]
    if any(matrix.forward(result)):
        return None
    return [value & 1 for value in result]


def kernel_attempts(matrix, random_bits, *, attempts=2, field_failure_bits=32):
    """Generate a bounded number of verified draws, consuming one at a time.

    A caller may stop at its first useful vector. Retaining every draw or
    testing an application-specific usefulness predicate costs extra memory/
    work. None is explicit exhaustion/failure, never an unverified candidate.
    """
    _integer(attempts); _integer(field_failure_bits)
    r, n = matrix.rows, matrix.size
    if n <= r:
        raise ValueError("More columns than rows are required")
    degree = (128 * n - 1).bit_length()
    field = construct_field(degree, random_bits, failure_bits=field_failure_bits)
    if field is None:
        yield None
        return
    for _ in range(attempts):
        d, e, u, v = [[random_bits(degree) for _ in range(size)] for size in (r, n, n, n)]
        yield kernel_sample(matrix, field, d, e, u, v)
