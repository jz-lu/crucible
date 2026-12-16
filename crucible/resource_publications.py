"""Immutable measured-resource releases, linked to existing scheme profiles.

Only the pinned main-branch GitHub workflow can publish. Uploaded files are data:
we validate their inventory and identities and never import or run their code.
The clean producer job performs the numeric receipt audit. Authentication of that
job is provenance, not independent scientific reproduction or scheme approval.
"""
import asyncio
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import PurePosixPath
import re
import stat
import zipfile

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import BigInteger, Float, Integer, JSON, LargeBinary, String, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, defer, mapped_column
from starlette.concurrency import run_in_threadpool

from . import registry, resource_identity, resource_state, reference_resources, timing_quality
from .db import Base
from .public_json import catalogue_response

MAX_UPLOAD = 128 * 1024 * 1024
MAX_EXPANDED = 192 * 1024 * 1024
PROFILE_FIELDS = ("parameters", "parameter_bits", "distribution", "algorithms", "encoding", "kdf")
SHA = re.compile(r"[0-9a-f]{64}\Z")


class ResourcePublication(Base):
    __tablename__ = "resource_publications"
    __table_args__ = (UniqueConstraint("repository_id", "run_id", "run_attempt", "scheme_id", "version",
                                      name="uq_resource_publication_run"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scheme_id: Mapped[str] = mapped_column(String(100), index=True)
    version: Mapped[str] = mapped_column(String(80))
    repository_id: Mapped[str] = mapped_column(String(32))
    run_id: Mapped[int] = mapped_column(BigInteger)
    run_attempt: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    publication: Mapped[dict] = mapped_column(JSON)
    resources: Mapped[dict] = mapped_column(JSON)
    bundle: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _chart_resources(resources):
    """Project already validated evidence without repeating its measurement context.

    The full report and archive remain the exact reproduction interface. This
    view carries only chart values and their identity/method context; it neither
    recomputes measurements nor changes which publications are current.
    """
    def fields(value, names):
        return {name: deepcopy(value[name]) for name in names if name in value}

    configurations, measurement_profiles, profile_signatures = [], {}, {}
    for row in resources.get("configurations", []):
        output = fields(row, ("configuration",))
        output["sizes_bytes"] = fields(row.get("sizes_bytes", {}),
                                      ("public_key", "private_key", "ciphertext"))
        output["communication"] = fields(row.get("communication", {}),
                                         ("fresh_exchange_bytes", "cached_exchange_bytes"))
        output["native_evidence"] = []
        for record in row.get("native_evidence", []):
            profile_id = record.get("comparison_profile")
            if not isinstance(profile_id, str) or not SHA.fullmatch(profile_id):
                raise HTTPException(409, "Resource measurement context is inconsistent.")
            context = {key: record[key] for key in ("profile", "environment", "compiler") if key in record}
            try:
                signature = canonical(context)
            except (TypeError, ValueError):
                raise HTTPException(409, "Resource measurement context is inconsistent.") from None
            if profile_id in profile_signatures and profile_signatures[profile_id] != signature:
                raise HTTPException(409, "Resource measurement context is inconsistent.")
            if profile_id not in profile_signatures:
                profile_signatures[profile_id] = signature
                measurement_profiles[profile_id] = deepcopy(context)
            evidence = fields(record, ("implementation", "comparison_profile", "platform_identified"))
            for kind in ("computation", "first_call"):
                if kind in record:
                    evidence[kind] = {operation: fields(record[kind][operation], ("complete", "duration_ns"))
                                      for operation in ("keygen", "encapsulate", "decapsulate")
                                      if operation in record[kind]}
            if "memory_components" in record:
                evidence["memory_components"] = {
                    operation + ":rss": fields(record["memory_components"][operation + ":rss"], ("complete", "values"))
                    for operation in ("keygen", "encapsulate", "decapsulate")
                    if operation + ":rss" in record["memory_components"]}
            output["native_evidence"].append(evidence)
        configurations.append(output)
    return {"configurations": configurations, "measurement_profiles": measurement_profiles}


def _portable_integers(value):
    """The producer's exact browser projection, applied only to declared data.

    Compare canonical encodings rather than decode uploaded tags or use Python
    equality: integer, float and boolean representations are not interchangeable.
    Configuration identity still hashes the original canonical parameter tuple.
    """
    if type(value) is int and abs(value) > 2**53 - 1:
        return {"type": "integer", "decimal": str(value)}
    if isinstance(value, list):
        return [_portable_integers(item) for item in value]
    if isinstance(value, dict):
        return {key: _portable_integers(item) for key, item in value.items()}
    return value


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _name(value):
    require(isinstance(value, str) and len(value) <= 300 and "\\" not in value, "Invalid archive path")
    p = PurePosixPath(value)
    require(not p.is_absolute() and str(p) == value and not any(x in {".", ".."} for x in p.parts), "Invalid archive path")
    return value


def validate_binding(binding):
    require(type(binding) is dict and set(binding) == {"scheme_id", "version", "scheme", "release", "definition_sha256", "specification_sha256", "implementation", "profiles"}, "Invalid scheme binding")
    require(binding["scheme_id"] == binding["scheme"] and binding["version"] == binding["release"], "Construction identity differs from the website release")
    require(all(type(binding[k]) is str and SHA.fullmatch(binding[k]) for k in
                ("definition_sha256", "specification_sha256")), "Invalid construction digest")
    implementation = binding["implementation"]
    require(type(implementation) is dict and set(implementation) == {"id", "sha256"}
            and type(implementation["id"]) is str and 0 < len(implementation["id"]) <= 200
            and type(implementation["sha256"]) is str and SHA.fullmatch(implementation["sha256"]), "Invalid implementation identity")
    adapter = registry.adapter_for(binding["scheme_id"], binding["version"])
    profiles = {x["profile_id"]: x for x in registry.presentation_manifests(adapter)}
    mappings = binding["profiles"]
    require(isinstance(mappings, list) and 0 < len(mappings) <= 500, "Invalid publication profile count")
    require(len({x["profile_id"] for x in mappings}) == len(mappings) == len({x["configuration"] for x in mappings}), "Duplicate profile mapping")
    require({x["profile_id"] for x in mappings} == set(profiles), "Main publication must cover every registered website profile")
    for row in mappings:
        require(set(row) == {"profile_id", "configuration", "protocol_sha256"} and row["profile_id"] in profiles, "Unknown website profile")
        require(SHA.fullmatch(row["configuration"]) is not None and row["protocol_sha256"] == digest({k: profiles[row["profile_id"]].get(k) for k in PROFILE_FIELDS}), "Website algorithms, parameters or encoding differ")
    expected = getattr(adapter, 'RESOURCE_BINDING_SHA256', None)
    if expected is not None:
        require(digest(binding) == expected, "Publication differs from the reviewed release binding")
    return binding


def validate_bundle(raw, identity):
    require(0 < len(raw) <= MAX_UPLOAD, "Publication exceeds the upload limit")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        items = archive.infolist()
        require(0 < len(items) <= 15000 and sum(x.file_size for x in items) <= MAX_EXPANDED, "Expanded publication is too large")
        names = [_name(x.filename) for x in items]
        require(len(set(names)) == len(names), "Duplicate archive member")
        for item in items:
            mode = item.external_attr >> 16
            require(not item.is_dir() and not stat.S_ISLNK(mode) and (not stat.S_IFMT(mode) or stat.S_ISREG(mode))
                    and not item.flag_bits & 1 and item.compress_type in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}, "Unsupported archive member")
        files = {item.filename: archive.read(item) for item in items}
    def document(name):
        require(name in files and len(files[name]) <= 16 * 1024 * 1024, "Missing or oversized publication document")
        value = resource_identity.strict_json(files[name])
        require(type(value) is dict, "Publication document must be an object")
        return value
    publication = document("publication.json")
    outcome = publication.get("outcome")
    require(publication.get("format") == "crucible-website-publication-v2" and outcome in
            {"complete", "incomplete", "failed", "cancelled", "timed_out"}, "Unsupported publication format")
    common = {"format", "binding", "source", "expected", "outcome"}
    require(set(publication) == common | ({"evaluation_manifest_sha256", "resources_sha256"} if outcome == "complete" else {"failure_sha256"}), "Invalid publication fields")
    resource_state.validate_expected(publication["expected"])
    binding = validate_binding(publication["binding"])
    require(publication["expected"]["fingerprint"] == digest({"binding": binding, "producer": publication["expected"]["producer_sha256"]}), "Resource fingerprint differs")
    require(publication["source"] == identity, "Publication source differs from the authenticated workflow")
    if outcome != "complete":
        failure = document("failure.json")
        require(hashlib.sha256(files["failure.json"]).hexdigest() == publication["failure_sha256"], "Failure inventory hash differs")
        require(set(failure) == {"format", "reason", "measurement_job", "partial_status", "files"}
                and failure["format"] == "crucible-resource-failure-v1", "Invalid failure report")
        require(failure["reason"] in resource_state.REASONS and failure["reason"] != "scheduled", "Invalid failure reason")
        job = failure["measurement_job"]
        require(type(job) is dict and set(job) == {"id", "name", "run_id", "run_attempt", "status", "conclusion"}, "Invalid measurement job evidence")
        require(type(job["id"]) is str and re.fullmatch(r"[1-9][0-9]{0,18}", job["id"])
                and job["name"] == "Measure " + binding["scheme_id"] + "@" + binding["version"]
                and job["run_id"] == identity["run_id"] and job["run_attempt"] == identity["run_attempt"]
                and job["status"] == "completed" and job["conclusion"] in
                    {"success", "failure", "cancelled", "timed_out", "skipped", "neutral", "action_required", "stale"}, "Measurement job differs")
        if failure["reason"] == "timing_unstable":
            require(outcome == "failed" and job["conclusion"] == "success", "Unstable timing needs a completed collection")
        if outcome in {"cancelled", "timed_out"}:
            require(outcome == job["conclusion"], "Unsupported terminal outcome")
        elif outcome == "incomplete":
            require(job["conclusion"] == "failure", "Incomplete report needs a failed measurement job")
        else:
            require(job["conclusion"] in {"failure", "skipped", "neutral", "action_required", "stale"}
                    or (job["conclusion"] == "success" and failure["reason"] in
                        {"artifact_unavailable", "archive_audit_failed", "archive_capacity", "timing_unstable"}), "Unsupported failed outcome")
        require(failure["partial_status"] in {"retained", "unavailable", "omitted_capacity"}
                and type(failure["files"]) is list, "Invalid partial evidence status")
        expected_files = {"publication.json", "failure.json"}
        for row in failure["files"]:
            require(type(row) is dict and set(row) == {"path", "sha256", "bytes"}, "Invalid partial inventory")
            path = "partial/" + _name(row["path"])
            require(path not in expected_files and path in files and type(row["bytes"]) is int and row["bytes"] >= 0
                    and len(files[path]) == row["bytes"] and hashlib.sha256(files[path]).hexdigest() == row["sha256"], "Partial inventory differs")
            expected_files.add(path)
        require(set(files) == expected_files and (failure["partial_status"] == "retained" or not failure["files"]), "Unlisted partial evidence")
        if outcome == "incomplete" and failure["partial_status"] == "retained":
            require(document("partial/workflow.json").get("status") == "incomplete", "Missing incomplete measurement outcome")
        return publication, {"configurations": [], "failure": failure}
    manifest = document("bundle/manifest.json")
    require(manifest["format"] == "crucible-evaluation-bundle-v1", "Unsupported evaluation bundle")
    require(hashlib.sha256(files["bundle/manifest.json"]).hexdigest() == publication["evaluation_manifest_sha256"], "Evaluation inventory hash differs")
    expected = {"publication.json", "bundle/manifest.json"}
    for row in manifest["files"]:
        require(set(row) == {"path", "sha256", "bytes"}, "Invalid inventory entry")
        path = "bundle/" + _name(row["path"])
        require(path not in expected and path in files and type(row["bytes"]) is int and len(files[path]) == row["bytes"]
                and hashlib.sha256(files[path]).hexdigest() == row["sha256"], "Publication inventory differs")
        expected.add(path)
    require(set(files) == expected, "Unlisted publication files")
    require(hashlib.sha256(files["bundle/resources.json"]).hexdigest() == publication["resources_sha256"], "Resource projection hash differs")
    plan, outcomes = document("bundle/plan.json"), document("bundle/workflow.json")
    definition, resources = document("bundle/declaration/definition.json"), document("bundle/resources.json")
    require(definition["scheme"] == binding["scheme"] and definition["release"] == binding["release"]
            and digest(definition) == binding["definition_sha256"] == plan["definition_sha256"]
            and definition["specification_sha256"] == binding["specification_sha256"], "Construction identity differs")
    require(plan["scheme"] == binding["scheme"] and plan["release"] == binding["release"]
            and plan["implementation"]["id"] == binding["implementation"]["id"]
            and digest(plan["implementation"]) == binding["implementation"]["sha256"], "Main implementation differs")
    require(plan["sha256"] == digest({k: v for k, v in plan.items() if k != "sha256"})
            == manifest["plan_sha256"] == outcomes["plan_sha256"], "Measurement plan differs")
    expected_ids = [x["configuration"] for x in binding["profiles"]]
    require([x["id"] for x in plan["configurations"]] == expected_ids
            == [x["configuration"] for x in outcomes["outcomes"]]
            == [x["configuration"] for x in resources["configurations"]], "Measured route differs from the approved website mapping")
    require(outcomes["status"] == "complete" and all(x[k]["status"] == "measured" for x in outcomes["outcomes"] for k in ("native", "rss", "stack", "massif")), "Incomplete resource evaluation cannot replace the current report")
    for row, declared in zip(resources["configurations"], plan["configurations"]):
        require(row["scheme"] == binding["scheme"] and row["release"] == binding["release"]
                and canonical(row["parameters"]) == canonical(_portable_integers(declared["parameters"]))
                and canonical(row["sizes_bytes"]) == canonical(_portable_integers(declared["sizes"])), "Configuration resource identity differs")
        require(row["configuration"] == digest({"format": "crucible-configuration-v1", "scheme": binding["scheme"],
                "release": binding["release"], "specification": binding["specification_sha256"], "parameters": declared["parameters"]}), "Parameter hash differs")
        for field in ("native_evidence", "stack_evidence", "memory_evidence"):
            require(len(row[field]) == 1, "Publication must identify one run per instrument and configuration")
            evidence = row[field][0]
            require(evidence["implementation"] == binding["implementation"] and SHA.fullmatch(evidence["comparison_profile"]), "Measured implementation or comparison profile differs")
            if field == "native_evidence":
                # Recheck the process medians on ingest. A supplied dashboard
                # summary has no authority to mark a noisy run as acceptable.
                require(timing_quality.standard_workers(evidence), "Expected a measured five-worker timing profile")
                require(not timing_quality.timing_issues(evidence["computation"]), "Unstable worker timing")
                for op in ("keygen", "encapsulate", "decapsulate"):
                    rss = evidence["memory_components"][op + ":rss"]
                    require(rss["complete"] is True and rss["values"]["n"] == 5, "Incomplete process memory schedule")
            else:
                n = 5 if field == "stack_evidence" else 2
                require(all(evidence["operations"][op]["measured"] == evidence["operations"][op]["planned"] == n for op in ("keygen", "encapsulate", "decapsulate")), "Incomplete memory schedule")
    return publication, resources


def latest(session, scheme, version):
    return session.scalar(select(ResourcePublication).where(ResourcePublication.scheme_id == scheme, ResourcePublication.version == version)
                          .order_by(ResourcePublication.run_id.desc(), ResourcePublication.run_attempt.desc()).limit(1))


def current_publication(session, scheme, version, activation=None, *, defer_resources=False):
    activation = activation or resource_state.desired(session, scheme, version)
    if activation is None:
        return None
    query = (select(ResourcePublication).where(ResourcePublication.scheme_id == scheme,
        ResourcePublication.version == version,
        ResourcePublication.publication["expected"]["activation_id"].as_string() == activation.id,
        ResourcePublication.publication["outcome"].as_string() == "complete")
        .order_by(ResourcePublication.run_id.desc(), ResourcePublication.run_attempt.desc()).limit(1))
    if defer_resources:
        query = query.options(defer(ResourcePublication.resources))
    return session.scalar(query)


def ingest(db, raw, identity, now):
    try:
        publication, resources = validate_bundle(raw, identity)
    except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile, OverflowError):
        raise HTTPException(422, "Publication failed its inventory, scheme mapping or completeness checks.") from None
    binding = publication["binding"]
    identifier = hashlib.sha256(raw).hexdigest()
    def existing(session):
        return session.scalar(select(ResourcePublication).where(ResourcePublication.repository_id == identity["repository_id"],
            ResourcePublication.run_id == int(identity["run_id"]), ResourcePublication.run_attempt == int(identity["run_attempt"]),
            ResourcePublication.scheme_id == binding["scheme_id"], ResourcePublication.version == binding["version"]))
    def receipt(session, row):
        if row.id != identifier:
            raise HTTPException(409, "This workflow run already published different evidence for this release.")
        selected = current_publication(session, row.scheme_id, row.version)
        return {"publication_id": row.id, "current": selected is not None and selected.id == row.id,
                "scheme_id": row.scheme_id, "version": row.version}
    try:
        with db.transaction(write=True) as session:
            resource_state.lock(session)
            try:
                resource_state.check_activation(session, publication["expected"], binding["scheme_id"], binding["version"], identity, binding)
            except (ValueError, KeyError, TypeError):
                raise HTTPException(422, "Publication differs from a recorded resource activation.") from None
            row = existing(session)
            if row is None:
                row = ResourcePublication(id=identifier, scheme_id=binding["scheme_id"], version=binding["version"],
                    repository_id=identity["repository_id"], run_id=int(identity["run_id"]), run_attempt=int(identity["run_attempt"]),
                    created_at=now, publication=publication, resources=resources, bundle=raw)
                session.add(row); session.flush()
            return receipt(session, row)
    except IntegrityError:
        with db.transaction() as session:
            row = existing(session)
            if row is None:
                raise
            return receipt(session, row)


class ResourceIngestBoundary:
    """Authenticate before buffering a bounded binary upload, outside browser CSRF.

    Only this exact POST bypasses the browser/agent credential boundary. Read
    routes remain subject to the normal membership policy. Nothing runs here.
    """
    def __init__(self, app, db, settings, clock):
        self.app, self.db, self.settings, self.clock = app, db, settings, clock
        flag = os.getenv("CRUCIBLE_RESOURCE_PUBLISHING", "false")
        if flag not in {"true", "false"}:
            raise RuntimeError("CRUCIBLE_RESOURCE_PUBLISHING must be true or false")
        # Hosted results are diagnostic only. An old workflow or a stale
        # environment setting must not even replace our expected bindings.
        # Local simulation still exercises the full legacy archive contract.
        self.enabled = flag == "true" and not settings.production
        self.upload_slot = asyncio.Semaphore(1)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != resource_identity.UPLOAD_PATH:
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope["headers"]}
        acquired = False
        try:
            if not self.enabled:
                raise HTTPException(404, "Resource publication is not enabled.")
            if self.upload_slot.locked():
                raise HTTPException(429, "Another resource publication is being processed. Retry shortly.")
            await self.upload_slot.acquire()
            acquired = True
            auth = [v.decode("latin1") for k, v in scope["headers"] if k.lower() == b"authorization"]
            if len(auth) != 1 or b"origin" in headers or b"cookie" in headers:
                raise HTTPException(401, "A resource publisher credential is required.")
            identity = await run_in_threadpool(resource_identity.verify, auth[0], self.settings.origins[0] + resource_identity.UPLOAD_PATH, self.clock())
            content_type = headers.get(b"content-type", b"")
            if content_type not in {b"application/zip", b"application/json"}:
                raise HTTPException(415, "Send a resource ZIP or state JSON document.")
            limit = resource_state.MAX_CONTROL if content_type == b"application/json" else MAX_UPLOAD
            if b"content-encoding" in headers or int(headers.get(b"content-length", b"0")) > limit:
                raise HTTPException(413, "Resource publication is too large.")
            body = bytearray()
            async with asyncio.timeout(60):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > limit:
                        raise HTTPException(413, "Resource publication is too large.")
                    if not message.get("more_body", False):
                        break
            if content_type == b"application/json":
                result = await run_in_threadpool(resource_state.ingest_control, self.db,
                    resource_identity.strict_json(bytes(body)), identity, self.clock(), validate_binding)
            else:
                result = await run_in_threadpool(ingest, self.db, bytes(body), identity, self.clock())
            response = JSONResponse(result, 200)
        except HTTPException as exc:
            response = JSONResponse({"detail": exc.detail}, exc.status_code)
        except (ValueError, TimeoutError):
            response = JSONResponse({"detail": "Invalid or incomplete publication upload."}, 400)
        finally:
            if acquired:
                self.upload_slot.release()
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
        if response.status_code in {429, 503}:
            response.headers["Retry-After"] = "10"
        if self.settings.production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        await response(scope, receive, send)


def register_routes(app, db):
    @app.get("/api/protocol/resource-methodology/evidence/{checksum}")
    def methodology_evidence(checksum: str):
        retained = reference_resources.methodology_evidence(checksum)
        if retained is None:
            raise HTTPException(404, "Measurement evidence not found.")
        path, name = retained
        return FileResponse(path, media_type='application/json' if name.endswith('.json') else 'text/plain',
                            filename=name, headers={'X-Content-SHA256':checksum})

    @app.get("/api/protocol/resources")
    def resources(request: Request, scheme_id: str, version: str, publication_id: str | None = None,
                  projection: str | None = None):
        if projection not in (None, "charts"):
            raise HTTPException(400, "Unknown resource projection.")
        try:
            registry.adapter_for(scheme_id, version)
        except (ValueError, KeyError):
            raise HTTPException(404, "Unknown scheme release.") from None
        with db.transaction() as session:
            activation = resource_state.desired(session, scheme_id, version)
            current = current_publication(session, scheme_id, version, activation,
                                          defer_resources=publication_id is not None)
            # History labels need metadata, not every previous graph projection.
            # An explicitly selected report or active failure loads its data once.
            history = session.scalars(select(ResourcePublication).options(defer(ResourcePublication.resources))
                .where(ResourcePublication.scheme_id == scheme_id,
                ResourcePublication.version == version).order_by(ResourcePublication.run_id.desc(),
                ResourcePublication.run_attempt.desc()).limit(20)).all()
            lifecycle = resource_state.latest_lifecycle(session, activation)
            incomplete = next((row for row in history if activation and
                row.publication.get("expected", {}).get("activation_id") == activation.id and
                row.publication.get("outcome", "complete") != "complete"), None)
            if incomplete and (not lifecycle or (incomplete.run_id, incomplete.run_attempt) >= resource_state.order(lifecycle["source"])):
                lifecycle = {"phase": "failed" if incomplete.publication["outcome"] == "incomplete" else incomplete.publication["outcome"],
                    "reason": incomplete.resources["failure"]["reason"], "source": incomplete.publication["source"],
                    "received_at": incomplete.created_at}
            retired = activation is None and session.scalar(select(resource_state.ResourceActivation.id).where(
                resource_state.ResourceActivation.scheme_id == scheme_id, resource_state.ResourceActivation.version == version).limit(1)) is not None
            state = "current" if current else "retired" if retired else "outdated" if activation and history else "not_calculated"
            if not current and lifecycle:
                state = lifecycle["phase"]
            # A late event from the same or an earlier successful execution cannot
            # turn a complete report into a failed/pending result.
            if current and lifecycle and resource_state.order(lifecycle["source"]) <= (current.run_id, current.run_attempt):
                lifecycle = None
            def metadata(row, full=False):
                outcome = row.publication.get("outcome", "complete")
                data = deepcopy(row.publication) if full else {"source": row.publication["source"], "binding": {
                    key: row.publication["binding"][key] for key in ("scheme_id", "version", "implementation")}}
                return {**data, "id": row.id, "received_at": row.created_at, "outcome": outcome,
                        "completeness": "complete" if outcome == "complete" else "incomplete",
                        "evidence_url": "/api/resource-publications/" + row.id + "/download"}
            expected = ({**resource_state.expected_document(activation), "binding": activation.binding,
                         "source": activation.source} if activation else None)
            prefer_reference = reference_resources.prefer_default(scheme_id, version,
                activation=resource_state.expected_document(activation) if activation else None,
                current_id=current.id if current else None, has_history=bool(history), retired=retired)
            # A rollout may land after an older publisher has already queued
            # new runner data. Retain the data under its own ID, never as an
            # implicit substitute for a reviewed machine or workflow snapshot.
            if app.state.settings.production and current and not prefer_reference:
                frozen = reference_resources.frozen_workflow(
                    scheme_id, version, resource_state.expected_document(activation) if activation else None, current.id)
                if not frozen or digest(current.publication["binding"]) != frozen["binding_sha256"]:
                    current, state = None, "outdated"
            packaged_history = reference_resources.metadata(scheme_id, version)
            # A package may replace only the exact source-reviewed workflow
            # identities. New activations/publications and retirement take the
            # normal workflow path. Explicit historical IDs always stay exact.
            reference = (reference_resources.document(scheme_id, version, publication_id, projection=projection)
                         if publication_id is not None or prefer_reference else None)
            if reference is not None:
                identity = reference['publication']['id']
                historical = not (prefer_reference and identity == reference_resources.default_id(scheme_id, version))
                reference.update(state='outdated' if historical else 'current', selected_historical=historical,
                    expected=expected, lifecycle=lifecycle,
                    historical=[metadata(row) for row in history if row.id != identity] +
                               [row for row in packaged_history if row['id'] != identity])
                return catalogue_response(reference, request.headers.get('accept-encoding'))
            selected = current
            if publication_id is not None:
                if not SHA.fullmatch(publication_id):
                    raise HTTPException(404, "Resource publication not found.")
                selected = session.get(ResourcePublication, publication_id)
                if selected is None or selected.scheme_id != scheme_id or selected.version != version:
                    raise HTTPException(404, "Resource publication not found.")
            resource_document = (_chart_resources(selected.resources) if projection == "charts" else
                                 deepcopy(selected.resources)) if selected else None
            if resource_document and projection is None:
                for config in resource_document.get("configurations", []):
                    config.pop("security", None); config.pop("correctness", None)
            publication = metadata(selected, True) if selected else None
            if publication and projection == "charts":
                publication = {key: publication[key] for key in
                               ("id", "completeness", "outcome", "received_at", "binding", "source")}
            if publication:
                # These data came from the legacy receiver. This classification
                # is independent of CPU strings or platform claims in the data.
                publication["measurement_status"] = "diagnostic"
            document = {"schema_revision": 2, "state": "outdated" if prefer_reference and selected else state, "publication": publication,
                "resources": resource_document, "scheme_id": scheme_id, "version": version,
                "expected": expected,
                "lifecycle": lifecycle, "historical": [metadata(row) for row in history if not selected or row.id != selected.id] + packaged_history,
                "selected_historical": selected is not None and (prefer_reference or not current or selected.id != current.id)}
            if projection == "charts":
                document["projection"] = "charts"
            return catalogue_response(document, request.headers.get("accept-encoding"))

    @app.get("/api/resource-publications/{publication_id}/download")
    def download(publication_id: str):
        if not SHA.fullmatch(publication_id):
            raise HTTPException(404, "Resource publication not found.")
        reference = reference_resources.archive(publication_id)
        if reference:
            return FileResponse(reference, media_type='application/zip',
                filename=f'resources-{publication_id[:16]}.zip', headers={'X-Content-SHA256': publication_id})
        with db.transaction() as session:
            row = session.get(ResourcePublication, publication_id)
            if row is None:
                raise HTTPException(404, "Resource publication not found.")
            raw = row.bundle
        return Response(raw, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="resources-{publication_id[:16]}.zip"',
                         "X-Content-SHA256": publication_id})
