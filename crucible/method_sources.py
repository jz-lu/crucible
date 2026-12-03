"""Bounded, inert source snapshots attached to immutable attack methods.

The service stores text and serves a download. It never imports, extracts, or
executes participant code. A snapshot must be attached before any final answer.
Visibility follows the existing method policy: owned drafts, then published
evidence when a consistent, verified recovery uses the method.
"""
import hashlib
import io
import json
import re
from typing import Literal
from uuid import UUID
import zipfile

from fastapi import HTTPException, Request, Response
from pydantic import Field, StrictStr, field_validator, model_validator
from sqlalchemy import Float, ForeignKey, Integer, JSON, String, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Challenge, Method, Submission, User
from .schemas import Input
from .submission_records import integrity_conditions
from .attack_recipes import RECIPE_PATH, parse_recipe

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 25 * 1024 * 1024
MAX_WIRE_BYTES = 32 * 1024 * 1024
MAX_ACCOUNT_BYTES = 256 * 1024 * 1024


class SourceArtifact(Base):
    __tablename__ = "source_artifacts"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    bundle: Mapped[dict] = mapped_column(JSON)
    total_bytes: Mapped[int] = mapped_column(Integer)
    file_count: Mapped[int] = mapped_column(Integer)


class MethodSource(Base):
    __tablename__ = "method_sources"
    method_id: Mapped[str] = mapped_column(ForeignKey("methods.id"), primary_key=True)
    sha256: Mapped[str] = mapped_column(ForeignKey("source_artifacts.sha256"), index=True)
    created_at: Mapped[float] = mapped_column(Float)


class SourceFile(Input):
    path: StrictStr = Field(min_length=1, max_length=240)
    content: StrictStr = Field(max_length=MAX_FILE_BYTES)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value):
        # Portable POSIX paths. Reject hidden files, Windows alternate streams,
        # device names, traversal, and ambiguous names before creating a ZIP.
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./ -]*", value):
            raise ValueError("Use a portable relative source path.")
        parts = value.split("/")
        if len(parts) > 12 or any(
            not part or part.startswith(".") or part.endswith((".", " "))
            or len(part) > 100
            or part.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}
            for part in parts
        ):
            raise ValueError("Use unambiguous nonhidden source paths.")
        return value

    @field_validator("content")
    @classmethod
    def bounded_text(cls, value):
        try:
            size = len(value.encode("utf-8"))
        except UnicodeError:
            raise ValueError("Source must be valid UTF-8 text.") from None
        if "\x00" in value or size > MAX_FILE_BYTES:
            raise ValueError("Each text file must be at most 5 MiB, without NUL bytes.")
        return value


class RepositoryFile(Input):
    path: StrictStr
    git_blob_sha1: StrictStr = Field(pattern=r"^[0-9a-f]{40}$")


class RepositoryOrigin(Input):
    # Submitted provenance, not a server attestation of GitHub ownership or fetch.
    url: StrictStr = Field(pattern=r"^https://github\.com/[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}$")
    commit: StrictStr = Field(pattern=r"^[0-9a-f]{40}$")
    files: list[RepositoryFile] = Field(min_length=1, max_length=100)

    @field_validator("url")
    @classmethod
    def repository_name(cls, value):
        if value.rsplit("/", 1)[1] in {".", ".."} or value.endswith(".git"):
            raise ValueError("Use the canonical public GitHub repository URL without .git.")
        return value


class SourceBundle(Input):
    format: Literal["crucible-source-v1", "crucible-source-v2"]
    files: list[SourceFile] = Field(min_length=1, max_length=100)
    repository: RepositoryOrigin | None = None

    @model_validator(mode="after")
    def bounded_unique_files(self):
        paths = [item.path.casefold() for item in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("Source paths must be unique, ignoring letter case.")
        # Also reject a file that is another file's parent directory.
        names = set(paths)
        if any("/".join(path.split("/")[:i]) in names
               for path in paths for i in range(1, len(path.split("/")))):
            raise ValueError("A source file cannot also be a directory.")
        if sum(len(item.content.encode("utf-8")) for item in self.files) > MAX_TOTAL_BYTES:
            raise ValueError("The complete source snapshot must be at most 25 MiB.")
        if (self.format == "crucible-source-v2") != (self.repository is not None):
            raise ValueError("Repository provenance requires crucible-source-v2; v1 contains files only.")
        if self.repository is not None:
            declared = self.repository.files
            if len({item.path for item in declared}) != len(declared) or {item.path for item in declared} != {item.path for item in self.files}:
                raise ValueError("Repository provenance must identify every selected file exactly once.")
            hashes = {item.path: item.git_blob_sha1 for item in declared}
            for item in self.files:
                raw = item.content.encode("utf-8")
                digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
                if digest != hashes[item.path]:
                    raise ValueError("A selected file differs from its declared Git blob.")
        recipe = next((item for item in self.files if item.path == RECIPE_PATH), None)
        if recipe is not None:
            parse_recipe(recipe.content, {item.path for item in self.files})
        return self


def canonical_bundle(body):
    bundle = {"format": body.format,
              "files": [item.model_dump() for item in sorted(body.files, key=lambda item: item.path)]}
    if body.repository is not None:
        bundle["repository"] = body.repository.model_dump()
        bundle["repository"]["files"].sort(key=lambda item: item["path"])
    encoded = json.dumps(bundle, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return bundle, hashlib.sha256(encoded).hexdigest()


def account_source_bytes(session, user_id):
    # Charge each distinct immutable snapshot once per account, even when several
    # methods reuse it. The caller holds the same User lock used for attachments.
    owned = select(MethodSource.sha256).join(Method, Method.id == MethodSource.method_id).where(
        Method.user_id == user_id).distinct()
    return session.scalar(select(func.coalesce(func.sum(SourceArtifact.total_bytes), 0)).where(
        SourceArtifact.sha256.in_(owned)))


def source_descriptor(session, method_id):
    row = session.execute(select(MethodSource.sha256, SourceArtifact.file_count, SourceArtifact.total_bytes,
                          SourceArtifact.bundle["repository"]["url"].as_string().label("repository_url"),
                          SourceArtifact.bundle["repository"]["commit"].as_string().label("repository_commit"))
                          .join(SourceArtifact, SourceArtifact.sha256 == MethodSource.sha256)
                          .where(MethodSource.method_id == method_id)).first()
    if row is None:
        return None
    url = f"/api/methods/{method_id}/source"
    result = {"sha256": row.sha256, "files": row.file_count,
            "total_bytes": row.total_bytes, "url": url, "download_url": url + "/download"}
    # Project just two metadata strings, never the full source body, into result
    # pages. Full per-file provenance travels with the source snapshot.
    if row.repository_url is not None:
        result["repository"] = {"url": row.repository_url, "commit": row.repository_commit,
                                "provenance": "participant-supplied", "retained": True}
    return result


def _is_published(session, method):
    return session.scalar(select(Submission.id).join(Challenge, Challenge.id == Submission.challenge_id)
        .join(Method, Method.id == Submission.method_id).where(
        Submission.method_id == method.id, *integrity_conditions(),
        Submission.correct.is_(True)).limit(1)) is not None


def register_routes(app, db, user_for, clock, throttle):
    @app.get("/api/me/source-usage")
    def usage(request: Request):
        with db.transaction() as session:
            user = user_for(request, session)
            used = account_source_bytes(session, user.id)
        return {"format": "crucible-source-usage-v1", "used_bytes": used,
                "limit_bytes": MAX_ACCOUNT_BYTES, "remaining_bytes": max(0, MAX_ACCOUNT_BYTES - used),
                "snapshot_limit_bytes": MAX_TOTAL_BYTES, "file_limit_bytes": MAX_FILE_BYTES,
                "wire_limit_bytes": MAX_WIRE_BYTES, "file_count_limit": 100}

    def readable(session, method_id, request):
        method = session.get(Method, str(method_id))
        if method is None:
            raise HTTPException(404, "Source snapshot not found.")
        if not _is_published(session, method):
            try:
                user = user_for(request, session)
            except HTTPException as error:
                if error.status_code != 401:
                    raise
                raise HTTPException(404, "Source snapshot not found.") from None
            if user.id != method.user_id:
                raise HTTPException(404, "Source snapshot not found.")
        link = session.get(MethodSource, method.id)
        if link is None:
            raise HTTPException(404, "Source snapshot not found.")
        return session.get(SourceArtifact, link.sha256)

    @app.post("/api/methods/{method_id}/source")
    def attach(method_id: UUID, body: SourceBundle, request: Request):
        throttle(request, "method-source-ip", 1000, 3600)
        with db.transaction() as session:
            account_id = user_for(request, session, mutation=True).id
        throttle(request, "method-source-account", 100, 3600, account_id=account_id)
        bundle, digest = canonical_bundle(body)
        total_bytes = sum(len(item.content.encode("utf-8")) for item in body.files)
        if len(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_WIRE_BYTES:
            raise HTTPException(413, "The encoded source snapshot exceeds 32 MiB.")
        with db.transaction(write=True) as session:
            user = user_for(request, session, mutation=True)
            if user.id != account_id:
                raise HTTPException(403, "Your session changed. Refresh and try again.")
            # Same first row lock as final answers: adding evidence cannot race a
            # submission and retroactively change what accompanied that answer.
            session.execute(select(User.id).where(User.id == user.id).with_for_update())
            method = session.scalar(select(Method).where(Method.id == str(method_id)).with_for_update())
            if method is None or method.user_id != user.id:
                raise HTTPException(404, "Method not found.")
            previous = session.get(MethodSource, method.id)
            if previous is not None:
                if previous.sha256 != digest:
                    raise HTTPException(409, "This method already has a different immutable source snapshot. Create a new method.")
                return {"source": source_descriptor(session, method.id)}
            if session.scalar(select(Submission.id).where(Submission.method_id == method.id).limit(1)):
                raise HTTPException(409, "Attach source before submitting a final answer. Create a new method for later work.")
            already_owned = session.scalar(select(MethodSource.method_id).join(Method, Method.id == MethodSource.method_id).where(
                Method.user_id == user.id, MethodSource.sha256 == digest).limit(1))
            if not already_owned and account_source_bytes(session, user.id) + total_bytes > MAX_ACCOUNT_BYTES:
                raise HTTPException(413, "Your source allowance is 256 MiB of distinct snapshots, separate from notes. Reuse an existing snapshot or select fewer files.")
            if session.scalar(select(SourceArtifact.sha256).where(SourceArtifact.sha256 == digest)) is None:
                try:
                    with session.begin_nested():
                        session.add(SourceArtifact(sha256=digest, bundle=bundle, file_count=len(body.files),
                                                   total_bytes=total_bytes))
                        session.flush()
                except IntegrityError:
                    # Another account can attach identical content concurrently.
                    if session.scalar(select(SourceArtifact.sha256).where(SourceArtifact.sha256 == digest)) is None:
                        raise
            session.add(MethodSource(method_id=method.id, sha256=digest, created_at=clock()))
            session.flush()
            return {"source": source_descriptor(session, method.id)}

    @app.get("/api/methods/{method_id}/source")
    def source(method_id: UUID, request: Request):
        with db.transaction() as session:
            return readable(session, method_id, request).bundle

    @app.get("/api/methods/{method_id}/source/download")
    def download(method_id: UUID, request: Request):
        with db.transaction() as session:
            artifact = readable(session, method_id, request)
            bundle, digest = artifact.bundle, artifact.sha256
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item in bundle["files"]:
                info = zipfile.ZipInfo(item["path"])
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, item["content"].encode("utf-8"))
        return Response(output.getvalue(), media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="crucible-source-{digest[:16]}.zip"',
            "Cache-Control": "no-store", "X-Source-SHA256": digest,
        })
