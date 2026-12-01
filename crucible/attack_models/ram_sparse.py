"""Finite bit-RAM budgets for a resident sparse GF(2) matrix/block product.

This is a reusable kernel, not an NFS attack or a linear-system solver. Its
cost includes indirect bit transfers, index arithmetic and loop control.
Padded slots permit addresses to be formed by fixed wiring of index bits,
bank tags and public lane offsets; no scan or wide unit-cost instruction is
introduced. See the accompanying note for the derivation and input contract.
"""
from __future__ import annotations

from dataclasses import dataclass

from .common import MODEL_ID, log2_int


def _integer(value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid public kernel dimension or iteration count")
    return value


def _bits_for_count(count):
    return max(1, (count - 1).bit_length())


def _stride(width):
    return 1 << (width - 1).bit_length()


@dataclass(frozen=True)
class CSRShape:
    rows: int
    columns: int
    entries: int
    block_bits: int

    def __post_init__(self):
        _integer(self.rows)
        _integer(self.columns)
        _integer(self.entries, 0)
        _integer(self.block_bits)

    @property
    def offset_bits(self):
        # Offsets include the sentinel value entries.
        return max(1, self.entries.bit_length())

    @property
    def column_bits(self):
        return _bits_for_count(self.columns)

    @property
    def bank_bits(self):
        return {
            "row_offsets": (self.rows + 1) * _stride(self.offset_bits),
            "column_indices": self.entries * _stride(self.column_bits),
            "input_block": self.columns * _stride(self.block_bits),
            "output_block": self.rows * _stride(self.block_bits),
        }

    @property
    def address_bits(self):
        # Two fixed bank-tag bits and a common public payload width. Gaps in
        # the address space are not initialized or accessed. Allocated slots
        # (including padding) are all counted in bank_bits.
        return 2 + _bits_for_count(max(self.bank_bits.values()))


def account(shape, *, iterations=1, validate_matrix=True):
    """Budget one or repeated resident products; shape is fixed publicly.

    Repeated products require a square matrix and swap the two vector banks.
    Inputs are already in RAM. Matrix construction and block generation are
    caller costs. Validation is paid once, since the matrix is immutable.
    For data-dependent dimensions a caller must select public capacity bounds
    and justify padding, or separately charge its uniform setup program.
    """
    if not isinstance(shape, CSRShape):
        raise TypeError("A public CSRShape is required")
    _integer(iterations)
    if type(validate_matrix) is not bool:
        raise ValueError("Validation selection must be Boolean")
    if iterations > 1 and shape.rows != shape.columns:
        raise ValueError("Repeated products require a square matrix")
    r, z, b = shape.rows, shape.entries, shape.block_bits
    p, q, a = shape.offset_bits, shape.column_bits, shape.address_bits
    # One entry: q index reads, b vector reads, b XORs, increment/compare/
    # branch/jump allowance <=16(a+1). One row also zeros and writes b bits,
    # reads an end offset, advances the row, and performs the final inner test.
    per_entry = q + 2 * b + 16 * a + 16
    per_row = 2 * b + p + 24 * a + 24
    setup_and_final_test = 20 * a + 40
    product = z * per_entry + r * per_row + setup_and_final_test
    # Check offset[0]=0, monotonicity, bounds, final offset=z, and all col<c.
    validation = (r * (p + 32 * a + 32) + z * (q + 24 * a + 24)
                  + p + 44 * a + 64) if validate_matrix else 0
    # Public iteration counter; bank exchange is fixed register wiring.
    iteration_bits = max(1, iterations.bit_length())
    iteration_control = (iterations * 16 * (iteration_bits + 1)
                         + 8 * iteration_bits + 8) if iterations > 1 else 0
    work = iterations * product + validation + iteration_control
    scratch = b + 12 * a + 32 + (iteration_bits if iterations > 1 else 0)
    memory = sum(shape.bank_bits.values()) + scratch
    payload = iterations * 2 * b * z
    return {
        "model_id": MODEL_ID,
        "kind": "resident-sparse-kernel-work-account",
        "status": "derived-component-bound; not independently reviewed",
        "shape": {"rows": r, "columns": shape.columns, "entries": z, "block_bits": b},
        "iterations": iterations,
        "offset_bits": p, "column_bits": q, "address_bits": a,
        "per_entry_bound": per_entry, "per_row_bound": per_row,
        "one_product_bound": product,
        "matrix_validation_bound": validation,
        "iteration_control_bound": iteration_control,
        "work_bound": work, "log2_work": log2_int(work),
        "memory_bits": memory, "log2_memory": log2_int(memory),
        "storage_banks": shape.bank_bits, "scratch_bits": scratch,
        "uncached_entry_payload_count": payload,
        "excess_over_entry_payload_bits": (log2_int(work) - log2_int(payload)
                                            if payload else None),
        "heuristic_assumptions": [],
        "attack_success_claim": None,
    }


def multiply(row_offsets, column_indices, block, block_bits):
    """Small executable specification; not a meter for Python instructions."""
    _integer(block_bits)
    rows, columns, entries = len(row_offsets) - 1, len(block), len(column_indices)
    shape = CSRShape(rows, columns, entries, block_bits)
    if (len(row_offsets) < 2 or row_offsets[0] != 0 or row_offsets[-1] != entries
            or any(type(v) is not int for v in row_offsets)
            or any(not 0 <= x <= y <= entries for x, y in zip(row_offsets, row_offsets[1:]))
            or any(type(j) is not int or not 0 <= j < columns for j in column_indices)
            or any(type(word) is not int or not 0 <= word < 1 << block_bits for word in block)):
        raise ValueError("Invalid CSR matrix or binary block")
    output = []
    cursor = 0
    for row in range(shape.rows):
        accumulator = 0
        end = row_offsets[row + 1]
        while cursor < end:
            accumulator ^= block[column_indices[cursor]]
            cursor += 1
        output.append(accumulator)
    return output
