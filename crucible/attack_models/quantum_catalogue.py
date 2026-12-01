"""Frozen quantum plot accounts, served only through exact note bindings.

No circuit generation or cryptanalysis runs in a page request. The comparison
is a vector of logical resources, never a quantum/classical weighted sum.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from . import quantum
from .catalogue import _read, _verify_sources

PATH = Path(__file__).resolve().parents[1] / "data/quantum_attack_curves.json"
ROOT = PATH.parents[2]
SOURCE_PATHS = frozenset({
    "crucible/attack_models/quantum.py", "crucible/attack_models/quantum_arithmetic.py",
    "crucible/attack_models/quantum_efficient.py", "crucible/attack_models/quantum_inplace.py",
    "crucible/attack_models/common.py", "scripts/build_quantum_curves.py",
})
FORMAT = "crucible-quantum-attack-comparison-v1"


def build(evidence):
    """Offline projection of the checked, complete resource accounts."""
    if evidence["model"] != quantum.MODEL:
        raise ValueError("Quantum model differs from the checked evidence")
    sources = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(SOURCE_PATHS)}
    releases = {}
    for point in evidence["accounts"]:
        identity = point["scheme_id"] + "@" + point["version"]
        row = releases.setdefault(identity, {
            "format": FORMAT, "scheme_id": point["scheme_id"], "version": point["version"],
            "computation_model_id": quantum.MODEL_ID,
            "computation_model_sha256": quantum.canonical_sha256(quantum.MODEL),
            "source_sha256": sources, "evidence_sha256": quantum.canonical_sha256(evidence),
            "status": "candidate-for-review", "models": [], "estimates": [],
            "explanation": "Conservative logical-circuit upper bounds for shared-key recovery with at least 50% success under the linked conditions. Not best-known attack costs, proven security levels or physical runtime.",
        })
        model_id = point["algorithm"]
        if not row["models"]:
            row["models"].append({
                "id": model_id, "label": "Finite quantum recovery bound",
                "unit": "log2 Toffoli gates", "computation_model_id": quantum.MODEL_ID,
                "status": "candidate-for-review", "success_target": "1/2",
                "scope": "One fresh honest shared-secret recovery; all setup and bounded repetitions included.",
                "assumptions": point["conditions"], "sources": point["sources"],
                "limitations": ["A conservative baseline, not the cheapest known attack.",
                    "Ideal logical circuits; no estimate of physical qubits or elapsed time.",
                    "Classical work, memory, other gates and depth are accounted separately in the source note."],
            })
        row["estimates"].append({
            "profile_id": point["profile_id"], "manifest_sha256": point["profile_sha256"],
            "model_id": model_id, "bits": point["log2_toffoli_gates"],
            "toffoli_bound": str(point["toffoli_gates"]),
            "logical_qubits": str(point["logical_qubits"]),
            "logical_qubits_log2": quantum.ram.log2_int(point["logical_qubits"]),
            "classical_work_bound": str(point["classical_bit_operations"]),
            "classical_memory_bits": str(point["classical_memory_bits"]),
            "success_lower_bound": point["success_lower_bound"],
            "computation_model_id": quantum.MODEL_ID,
        })
    for row in releases.values():
        row["premise_ids"] = ["key-generation-validity"] if (row["scheme_id"], row["version"]) == ("rsa-kem", "5") else []
        row["analysis_sha256"] = quantum.canonical_sha256(row)
    return {"format": "crucible-quantum-plot-catalogue-v1", "model": quantum.MODEL, "releases": releases}


@lru_cache(maxsize=12)
def _validated(path, modified, size, scheme_id, version):
    data = _read(path, modified, size)
    if data.get("format") != "crucible-quantum-plot-catalogue-v1" or data.get("model") != quantum.MODEL:
        raise ValueError("Unrecognized quantum accounting contract")
    row = data["releases"].get(scheme_id + "@" + version)
    if row is None:
        return None
    if (row.get("analysis_sha256") != quantum.canonical_sha256({k: v for k, v in row.items() if k != "analysis_sha256"})
            or row.get("scheme_id") != scheme_id or row.get("version") != version
            or row.get("computation_model_sha256") != quantum.canonical_sha256(quantum.MODEL)
            or row.get("computation_model_id") != quantum.MODEL_ID):
        raise ValueError("Quantum analysis identity mismatch")
    models = {m["id"]: m for m in row["models"]}
    if len(models) != 1 or any(m.get("unit") != "log2 Toffoli gates" or m.get("computation_model_id") != quantum.MODEL_ID
                              or m.get("success_target") != "1/2" for m in models.values()):
        raise ValueError("Incompatible quantum resource units")
    seen = set()
    for point in row["estimates"]:
        if point["profile_id"] in seen or point["model_id"] not in models or point.get("computation_model_id") != quantum.MODEL_ID:
            raise ValueError("Ambiguous quantum point")
        seen.add(point["profile_id"])
        gates, qubits = int(point["toffoli_bound"]), int(point["logical_qubits"])
        if (min(gates, qubits, int(point["classical_work_bound"]), int(point["classical_memory_bits"])) <= 0
                or point["bits"] != quantum.ram.log2_int(gates)
                or point["logical_qubits_log2"] != quantum.ram.log2_int(qubits)):
            raise ValueError("Invalid quantum resource account")
    return row


def for_release(scheme_id, version, *, expected_manifests=None, path=None):
    path = Path(path or PATH)
    if not path.exists():
        return None
    stat = path.stat()
    row = _validated(str(path.resolve()), stat.st_mtime_ns, stat.st_size, scheme_id, str(version))
    if row is None:
        return None
    _verify_sources(row.get("source_sha256"), SOURCE_PATHS)
    if expected_manifests is not None:
        expected = {}
        for manifest in expected_manifests:
            identifier = manifest.get("profile_id") or manifest.get("id")
            if (not identifier or identifier in expected or manifest.get("scheme_id") != scheme_id
                    or str(manifest.get("version")) != str(version)):
                raise ValueError("Invalid expected quantum manifest")
            expected[identifier] = quantum.canonical_sha256(manifest)
        if expected != {p["profile_id"]: p["manifest_sha256"] for p in row["estimates"]}:
            raise ValueError("Quantum evidence does not match the exact registered profiles")
    return deepcopy(row)


def presentation(row):
    return {key: row[key] for key in ("format", "scheme_id", "version", "computation_model_id",
        "analysis_sha256", "status", "explanation", "models", "estimates")}
