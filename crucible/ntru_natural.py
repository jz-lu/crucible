"""Natural Streamlined NTRU Prime progression, immutable version 4.

Arithmetic selection keeps the published endpoint's weight density. No attack
estimator chooses parameters or certifies a security level. Native qualification
and source review are separate from registration, admission and measurement.
"""
from dataclasses import dataclass
import hashlib
import hmac
import json
from math import comb, log2
import os
from pathlib import Path
import selectors
import subprocess
import time
from types import MappingProxyType

from .ntru_reference import encoded_length
from . import platform_pins

SCHEME_ID, SCHEME_VERSION = "sntrup", "4"
ROOT = Path(__file__).resolve().parent.parent
PARAMETERS = ROOT / "crucible/data/ntru_natural_profiles.json"
WORKER = ROOT / ".native/ntru-natural/crucible-ntru-natural-worker"
PARAMETERS_SHA256 = "ed3a6f2179591ea6049a6bd1b33bceeec0f179c61ebe0e53c2e55649e27baf97"
WORKER_SHA256 = "fee9401d72aa80e9911d9eeeab44978ee97120758d9651dd4ee7f759417273d5"
LINUX_METADATA_SHA256 = "d4659a4c1f440d570970e7f5670ace5b69aef72136763670ab405c6fb7915118"
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
GENERATION_TIMEOUT_SECONDS = 15.0
FILE_PINS = {
    "crucible/data/ntru_natural_profiles.json": "ed3a6f2179591ea6049a6bd1b33bceeec0f179c61ebe0e53c2e55649e27baf97",
    "scripts/native/ntru_frontier_worker.c": "694142f2b2c227fee7563976337a49a6c8f13e39905964b733994e66e75f7d0b",
    "scripts/build_ntru_natural.py": "e0cf9d0b49f16c7a992357eca4234dc788f1ad225ca172fffc4784510580f216",
    "scripts/ntru_natural_parameters.py": "fdd9213669f7987c4539f0681155d8035e9290b5fafacaaaf9fc8c229ef48826",
    "crucible/ntru_reference.py": "a18478c044a538221d6255f6211487e39ed872a8eeb713df44ca6d612b41d0ed",
    "scripts/export_ntru_natural_profiles.py": "b072d1b8724d1091034c357ef19527c1bfaceb0a3628577a5b52635cd90d067f"
}

SIZE_PARAMETER = {
    "name": "Configuration", "symbol": "", "unit": "configuration",
    "meaning": "A certified Streamlined NTRU Prime research parameter tuple",
    "mapping": "Prime degrees p=5..653 with p=1 mod4; w=max(1,floor(288p/653)); first prime q=1 mod6 in [16w+1,16p] making x^p-x-1 irreducible. Skip a degree if no such q exists. Eighteen exact tuples end at published sntrup653 parameters; no attack estimate selects them.",
    "comparison_scope": "scheme-version",
}


class GenerationResourceLimit(ValueError):
    """The process allowance expired; no instance is returned."""


class NativeImplementationError(RuntimeError):
    """An artifact/worker failed; messages never contain secret pipe data."""


GenerationLimit, GenerationUnavailable = GenerationResourceLimit, NativeImplementationError


def _read_parameters():
    raw = PARAMETERS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PARAMETERS_SHA256:
        raise NativeImplementationError("NTRU tier parameters differ from their certificate pin")
    return json.loads(raw)["profiles"]


PROFILES = tuple(MappingProxyType(row) for row in _read_parameters())


def profile_for_size(size):
    if type(size) is not int or not 1 <= size <= len(PROFILES):
        raise ValueError(f"Configuration must be an integer from 1 to {len(PROFILES)}")
    return f"sntrup-v4-configuration-{size}"


def _profile(profile_id):
    if type(profile_id) is not str:
        raise ValueError("Unknown NTRU research tier")
    for row in PROFILES:
        if profile_for_size(row["tier"]) == profile_id:
            return row
    raise ValueError("Unknown NTRU research tier")


def _sizes(row):
    p, q = row["p"], row["q"]
    pk = encoded_length(p, q)
    return pk, 3 * ((p + 3) // 4) + pk + 32, encoded_length(p, (q + 2) // 3) + 32


def _platform_binding():
    # Version-local trust anchor: adding this construction must not change the
    # frozen loader/source identities of older NTRU or elliptic-curve releases.
    pins = platform_pins
    system, machine = pins.platform.system(), pins.platform.machine()
    if (system, machine) == pins.BASELINE_PLATFORM:
        return pins.select(SCHEME_ID, SCHEME_VERSION,
            files={"worker": (WORKER, 16 * 1024**2)}, legacy={"worker": WORKER_SHA256})
    if (system, machine) != ("Linux", "x86_64"):
        raise pins.Unavailable("No reviewed natural NTRU worker for this platform")
    if hashlib.sha256(pins._read(Path(pins.__file__), 65536)).hexdigest() != pins._SOURCE_SHA256:
        raise pins.Unavailable("Platform binding code changed after import")
    raw = pins._read(pins.METADATA_ROOT / (LINUX_METADATA_SHA256 + ".json"), pins.MAX_METADATA_BYTES)
    if hashlib.sha256(raw).hexdigest() != LINUX_METADATA_SHA256:
        raise pins.Unavailable("Natural NTRU platform metadata differs from its reviewed digest")
    try:
        value = json.loads(raw, object_pairs_hook=pins._object, parse_constant=pins._nonfinite)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise pins.Unavailable("Invalid natural NTRU platform metadata") from None
    pins._fields(value, {"format", "scheme_id", "scheme_version", "platform", "files", "build"})
    if (value["format"] != pins.FORMAT or value["scheme_id"] != SCHEME_ID
            or value["scheme_version"] != SCHEME_VERSION
            or value["platform"] != {"system": system, "machine": machine}):
        raise pins.Unavailable("Natural NTRU platform metadata identifies another construction")
    pins._fields(value["files"], {"worker"})
    expected = pins._digest(value["files"]["worker"])
    if hashlib.sha256(pins._read(WORKER, 16 * 1024**2)).hexdigest() != expected:
        raise pins.Unavailable("Natural NTRU worker differs from its reviewed pin")
    build = value["build"]
    pins._fields(build, {"recipe_sha256", "toolchain", "dependencies", "evidence"})
    pins._digest(build["recipe_sha256"])
    pins._text(build["toolchain"], 4096)
    for field in ("dependencies", "evidence"):
        if type(build[field]) is not dict or not 0 < len(build[field]) <= 32:
            raise pins.Unavailable("Invalid natural NTRU build evidence")
        for name, digest in build[field].items():
            pins._text(name, 200)
            pins._digest(digest)
    return pins.Binding(MappingProxyType(dict(value["files"])), system, machine,
                        LINUX_METADATA_SHA256, json.dumps(build, sort_keys=True, separators=(",", ":")))


def _verify_artifact_files():
    try:
        if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != IMPLEMENTATION_SHA256:
            raise NativeImplementationError("NTRU natural adapter changed after import")
        for name, expected in FILE_PINS.items():
            path = ROOT / name
            if path.stat().st_size > 2 * 1024 * 1024 or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise NativeImplementationError("NTRU research source differs from its reviewed pin")
        return _platform_binding()
    except platform_pins.Unavailable:
        raise NativeImplementationError("NTRU research worker differs from its reviewed pin or is unavailable") from None
    except OSError:
        raise NativeImplementationError("NTRU research artifact unavailable; run the explicit pinned builder") from None


def artifact_manifest():
    binding = _verify_artifact_files()
    result = {"format": "crucible-implementation-artifact-v1", "scheme_id": SCHEME_ID,
        "scheme_version": SCHEME_VERSION, "adapter_source_sha256": IMPLEMENTATION_SHA256,
        "worker_sha256": binding.pins["worker"], "files": dict(FILE_PINS),
        "upstream": {"name": "NTRU Prime reference", "date": "2020-10-07",
            "archive_sha256": "280e5dad090144446a49cc0e283163b8167a7961f5ccb183817501fcc3b695ce"},
        "native_dependencies": [
            {"name": "librandombytes-kernel", "version": "20240318", "static_sha256": "ce788c274450011db177c035404f3a268e3c2357c2859fe5bc331be1c3b75f88"},
            {"name": "OpenSSL libcrypto", "static_sha256": "4b3f32521ed371b110cdea53670aa2561163163e20cc71ddbaf6530916bf868f"}],
        "build": "Apple clang 14.0.3; C99 -O2; statically linked crypto and randomness; macOS arm64",
        "changes_from_reference": "Runtime public parameters selected only from a certified table; exact uniform samplers replace near-uniform 32-bit mappings; bounded binary pipe wrapper.",
        "security_scope": "No constant-time audit; no confidentiality estimate or independent admission implied."}
    result.setdefault("files", {}).update(binding.source_files())
    result["platform_build"] = binding.identity()
    if binding.additional:
        result["build"] = binding.build()
        result["native_dependencies"] = [
            {"name": name, "static_sha256": digest}
            for name, digest in sorted(binding.build()["dependencies"].items())]
    result["artifact_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return result


def verify_artifact(profile_id=None):
    if profile_id is not None:
        _profile(profile_id)
    return artifact_manifest()


def _bytes(value, size, label):
    if type(value) is not bytes or len(value) != size:
        raise ValueError(f"{label} must be exactly {size} bytes")


def _run(row, operation, payload=b""):
    pk, sk, ct = _sizes(row)
    sizes = {"generate": (0, pk + ct + 64), "keygen": (0, pk + sk),
             "encapsulate": (pk, ct + 32), "decapsulate": (sk + ct, 32),
             "sample-short": (0, (row["p"] + 3) // 4)}
    if operation not in sizes:
        raise ValueError("Unknown NTRU operation")
    size_in, size_out = sizes[operation]
    _bytes(payload, size_in, "Native input")
    verify_artifact()
    try:
        proc = subprocess.Popen([str(WORKER), str(row["tier"]), operation], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"}, close_fds=True)
    except OSError:
        raise NativeImplementationError("NTRU research worker could not start") from None
    deadline, chunks = time.monotonic() + GENERATION_TIMEOUT_SECONDS, bytearray()
    try:
        os.set_blocking(proc.stdin.fileno(), False)
        os.set_blocking(proc.stdout.fileno(), False)
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ, "out")
            if payload:
                selector.register(proc.stdin, selectors.EVENT_WRITE, "in")
            else:
                proc.stdin.close()
            sent = 0
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise GenerationResourceLimit("NTRU research generation allowance was exhausted")
                for key, _ in selector.select(remaining):
                    if key.data == "in":
                        sent += os.write(proc.stdin.fileno(), payload[sent:])
                        if sent == len(payload):
                            selector.unregister(proc.stdin)
                            proc.stdin.close()
                    else:
                        data = os.read(proc.stdout.fileno(), size_out + 1 - len(chunks))
                        if not data:
                            selector.unregister(proc.stdout)
                        else:
                            chunks.extend(data)
                            if len(chunks) > size_out:
                                raise NativeImplementationError("NTRU research worker returned an invalid response")
        try:
            code = proc.wait(timeout=max(0.001, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise GenerationResourceLimit("NTRU research generation allowance was exhausted") from None
        if code != 0 or len(chunks) != size_out:
            raise NativeImplementationError("NTRU research worker returned an invalid response")
        verify_artifact()
        return bytes(chunks)
    except (BrokenPipeError, OSError):
        raise NativeImplementationError("NTRU research worker communication failed") from None
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if not proc.stdin.closed:
            proc.stdin.close()
        proc.stdout.close()


@dataclass(frozen=True, repr=False)
class PrivateKey:
    value: bytes

    def __repr__(self):
        return "PrivateKey(<redacted>)"


def keygen(profile_id):
    row = _profile(profile_id)
    pk, _, _ = _sizes(row)
    result = _run(row, "keygen")
    return result[:pk], PrivateKey(result[pk:])


def encapsulate(profile_id, public_key):
    row = _profile(profile_id)
    pk, _, ct = _sizes(row)
    _bytes(public_key, pk, "Public key")
    result = _run(row, "encapsulate", public_key)
    return result[:ct], result[ct:]


def decapsulate(profile_id, private_key, ciphertext):
    row = _profile(profile_id)
    _, sk, ct = _sizes(row)
    if not isinstance(private_key, PrivateKey):
        raise ValueError("Invalid private key")
    _bytes(private_key.value, sk, "Private key")
    _bytes(ciphertext, ct, "Ciphertext")
    return _run(row, "decapsulate", private_key.value + ciphertext)


def _encoding(row):
    pk, _, ct = _sizes(row)
    return {"public_key": "2020 Streamlined NTRU Prime mixed-radix R/q encoding", "public_key_bytes": pk,
        "ciphertext": "2020 rounded-polynomial encoding || 32-byte HashConfirm", "ciphertext_bytes": ct,
        "shared_secret": "32-byte HashSession output, hexadecimal", "shared_secret_bytes": 32}


def _kdf_spec():
    return {"name": "Streamlined NTRU Prime 2020 HashSession", "hash": "SHA-512 truncated to 32 bytes",
        "framing": "Hash_b(x)=SHA512(one-byte b || x)[0:32]; key=Hash_b(Hash_3(y_bytes)||complete_ciphertext)",
        "valid_ciphertext": "b=1; y_bytes=Small_encode(recovered r)",
        "implicit_rejection": "b=0; y_bytes=stored random fallback rho",
        "confirmation": "Hash_2(Hash_3(Small_encode(r))||Hash_4(public_key))"}


def serialize(profile_id, public_key, ciphertext):
    row = _profile(profile_id)
    pk, _, ct = _sizes(row)
    _bytes(public_key, pk, "Public key")
    _bytes(ciphertext, ct, "Ciphertext")
    return {"scheme_id": SCHEME_ID, "version": SCHEME_VERSION, "profile_id": profile_id,
        "instance_size": row["tier"], "parameter_bits": row["p"],
        "profile_kind": "research-tier", "profile_label": f"Configuration {row['tier']}",
        "record_inheritance": False, "scoring_eligible": False,
        "parameters": {k: row[k] for k in ("p", "q", "w")} | {"polynomial": f"x^{row['p']}-x-1"},
        "public_key": public_key.hex(), "ciphertext": ciphertext.hex(), "encoding": _encoding(row),
        "kdf": _kdf_spec(), "implementation_sha256": IMPLEMENTATION_SHA256}


@dataclass(frozen=True, repr=False)
class GeneratedChallenge:
    public: dict
    target: bytes
    diagnostics: dict

    def __repr__(self):
        return "GeneratedChallenge(public=<public inputs>, target=<redacted>, diagnostics=<private>)"


def generate(profile_id):
    row = _profile(profile_id)
    pk, _, ct = _sizes(row)
    data = _run(row, "generate")
    target, recovered = data[pk + ct:pk + ct + 32], data[pk + ct + 32:]
    return GeneratedChallenge(serialize(profile_id, data[:pk], data[pk:pk + ct]), target,
        {"correctness_checked": True, "shared_secret_matches": hmac.compare_digest(target, recovered),
         "honest_trials": 1, "implementation_sha256": IMPLEMENTATION_SHA256})


def get_manifest(profile_id):
    row = _profile(profile_id)
    p, q, w = (row[k] for k in ("p", "q", "w"))
    return {"id": profile_id, "profile_id": profile_id, "scheme_id": SCHEME_ID, "version": SCHEME_VERSION,
        "name": f"Streamlined NTRU Prime — Configuration {row['tier']}", "instance_size": row["tier"],
        "profile_kind": "research-tier", "profile_label": f"Configuration {row['tier']}", "parameter_bits": p,
        "parameter_label": "polynomial degree", "size_parameter": dict(SIZE_PARAMETER),
        "parameters": {"p": p, "q": q, "w": w, "polynomial": f"x^{p}-x-1"},
        "shared_secret_bytes": 32, "encoding": _encoding(row), "kdf": _kdf_spec(), "educational": False,
        "record_inheritance": False, "scoring_eligible": False,
        "security_claim": "Research family selected by an arithmetic progression and published endpoint weight density. No optimized security level or communication minimum is claimed. The endpoint has published sntrup653 algebra and byte formats with ideal exact uniform sampling. Recovery is a passive single-encapsulation result, not full IND-CCA security.",
        "assumption_context": "Quotient-NTRU problem for the exact non-cyclotomic ring and uniform small/fixed-weight distributions, plus the published KEM hash assumptions.",
        "initial_security_estimate": None,
        "attack_reference": {"model": "Classical exhaustive encapsulation-input enumeration",
            "candidate_count": str(comb(p, w) * 2**w), "log2_candidate_count": round(log2(comb(p, w)) + w, 4),
            "meaning": "An explicit public attack upper bound, not the best known attack or a security-bit estimate; lattice and hybrid attacks may be much faster."},
        "distribution": "Uniform ternary g conditioned only on required invertibility mod3; uniform weight-w f and r with independent signs and supports. OS-backed randomness with rejection sampling. Fresh secrets per challenge, no seed truncation, no key reuse and no correctness-conditioned retries. Worker resource exhaustion produces no instance.",
        "algorithms": {"keygen": "Sample g invertible mod3, uniform weight-w f; h=g/(3f) mod (q,x^p-x-1); append public key, uniform rho and Hash4(pk) to secret key.",
            "encapsulate": "Sample uniform weight-w r; round h*r, encode and confirm; apply the published HashSession domain 1.",
            "decapsulate": "Recover r by mod-q/mod3 arithmetic, reencrypt and compare; valid ciphertext uses domain1, mismatch uses rho and domain0."},
        "correctness": {"kind": "perfect", "failure_bound": "0",
            "argument": "NTRU Prime 2020 Theorem4: |3fm+gr| coefficientwise <=8w<q/2, so centered lifting loses no information; reducing mod3 and multiplying g^-1 recovers r exactly. Irreducibility guarantees nonzero f is invertible modq. The matching encoding/confirmation layer preserves agreement.",
            "scope": "All pinned tuples, the exact specified samplers and successful generation; process aborts and invalid-ciphertext rejection are separate events.",
            "assumptions": "Correct arithmetic, entropy, encodings and faithful implementation. Each tuple checks prime p,q, irreducibility, 2p>=3w and q>=16w+1 plus implementation-domain restrictions.",
            "evidence_status": "Parameter certificates and local conformance tests; not independent manual scientific admission or a constant-time audit.",
            "implementation_checks": "tests/test_ntru_natural.py; one independent honest decapsulation per issued instance."},
        "admission": {"status": "local-beta", "official_ranked": False,
            "reason": "Research availability and native qualification are separate from independent scientific admission. Participation remains locked; resource measurements await the common reference environment."},
        "implementation": {**_verify_artifact_files().implementation_fields(), "source": "crucible/ntru_natural.py", "source_sha256": IMPLEMENTATION_SHA256,
            "artifact_sha256": verify_artifact()["artifact_sha256"], "version": SCHEME_VERSION,
            "runtime": "Pinned static native process with 15-second wall deadline; reference samplers are not constant-time audited",
            "evidence": "docs/ntru-natural-implementation-20261204.txt"},
        "references": [{"title": "NTRU Prime specification 2020-10-07", "url": "https://ntruprime.cr.yp.to/nist/ntruprime-20201007.pdf"}]}


def manifests():
    return [get_manifest(profile_for_size(i)) for i in range(1, len(PROFILES)+1)]
