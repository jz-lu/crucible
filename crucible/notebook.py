"""Account-owned research notes, immutable revisions and scoped publication.

Authored text and imported metadata are evidence supplied by their author. They
cannot grant review authority, publish a revision, or change a live challenge.
"""
from .account_identity import display_handle
from . import beta_access, notebook_visibility, notebook_author_withdrawal
import base64
import binascii
import hashlib
import json
import math
import tempfile
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, JSON, LargeBinary, String, Text, UniqueConstraint, and_, case, cast, event, func, literal, or_, select, text, tuple_, union_all
from sqlalchemy.orm import Mapped, aliased, load_only, mapped_column

from .db import Base, User
from . import notebook_limits, notebook_review_drafts
from . import notebook_locs
from . import notebook_section_refs
from . import protocol_proposals, proposal_notes, proposal_retractions, notebook_sharing, notebook_moderation, notebook_graph, note_ratings, machine_auth, notebook_trash, notebook_numbers, publication_screening, note_sections, statement_workflow


FORMAT = "crucible-theory-local-v1"
MAX_WORKSPACE_BYTES = notebook_limits.WORKSPACE_BYTES
# Release-owned history is not a participant upload. Keep a separate finite
# budget so appending guidance never requires deleting exact cited revisions.
MAX_CURATED_BYTES = notebook_limits.CURATED_BYTES
MAX_ACCOUNT_BYTES = notebook_limits.ACCOUNT_BYTES
MAX_IMPORT_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_CONTENT_BYTES = 384 * 1024
MAX_NOTES = 1000  # A single portable import, not an account quota.
MAX_REVISIONS = notebook_limits.REVISION_MAX
SUMMARY_INDEX_MAX_NOTES = 500
SUMMARY_INDEX_MAX_BYTES = 512 * 1024
CONTENT_FIELDS = {"title", "claim", "conditions", "body", "sections", "statements", "arguments", "tags", "kind", "references", "artifacts", "extensions"}
FORBIDDEN_KEYS = {"__proto__", "prototype", "constructor"}
CURATED_NOTES_PATH = Path(__file__).resolve().parents[1] / "web/map/notes.json"
EDITORIAL_SELECTION_PATH = Path(__file__).resolve().parents[1] / "web/notebook/editorial-selection.json"


class NotebookNote(Base):
    __tablename__ = "notebook_notes"
    __table_args__ = (
        UniqueConstraint("author_id", "idempotency_key", name="uq_notebook_create_key"),
        UniqueConstraint("author_id", "source_id", name="uq_notebook_import_identity"),
        Index("ix_notebook_author_created", "author_id", "created_at", "id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[float] = mapped_column(Float)
    latest_revision: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str] = mapped_column(String(36))
    request_sha256: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class NotebookRevision(Base):
    __tablename__ = "notebook_revisions"
    __table_args__ = (
        UniqueConstraint("note_id", "revision", name="uq_notebook_revision"),
        UniqueConstraint("note_id", "idempotency_key", name="uq_notebook_revision_key"),
        Index("ix_notebook_revision_created", "created_at", "id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    note_id: Mapped[str] = mapped_column(ForeignKey("notebook_notes.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    content: Mapped[dict] = mapped_column(JSON)
    storage_bytes: Mapped[int] = mapped_column(Integer, default=notebook_limits.storage_default, server_default="0")
    content_sha256: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(36))
    request_sha256: Mapped[str] = mapped_column(String(64))
    # Imported timestamps/extra labels are retained verbatim as provenance only.
    source_revision: Mapped[dict | None] = mapped_column(JSON, nullable=True)


@event.listens_for(NotebookNote, "after_insert")
def _assign_number(mapper, connection, note):
    notebook_numbers.ensure(connection, [note.id])


@event.listens_for(NotebookRevision, "after_insert")
def _index_references(mapper, connection, revision):
    notebook_graph.index_revision(connection, revision)


class NotebookPublication(Base):
    __tablename__ = "notebook_publications"
    __table_args__ = (
        UniqueConstraint("revision_id", name="uq_notebook_publication_revision"),
        UniqueConstraint("author_id", "idempotency_key", name="uq_notebook_publication_key"),
        UniqueConstraint("reviewer_id", "review_key", name="uq_notebook_publication_review_key"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("notebook_revisions.id"), index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[float] = mapped_column(Float)
    idempotency_key: Mapped[str] = mapped_column(String(36))
    request_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decision_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(10000), nullable=True)
    review_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    test_only_self_review: Mapped[bool] = mapped_column(Boolean, default=False)


class NotebookImport(Base):
    __tablename__ = "notebook_imports"
    __table_args__ = (UniqueConstraint("author_id", "idempotency_key", name="uq_notebook_import_key"),
                     UniqueConstraint("author_id", "sequence", name="uq_notebook_import_sequence"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[float] = mapped_column(Float)
    sequence: Mapped[int] = mapped_column(Integer)
    byte_size: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str] = mapped_column(String(36))
    request_sha256: Mapped[str] = mapped_column(String(64))
    workspace: Mapped[dict] = mapped_column(JSON)
    id_map: Mapped[dict] = mapped_column(JSON)
    added_notes: Mapped[int] = mapped_column(Integer)
    added_revisions: Mapped[int] = mapped_column(Integer)


def _inspect(value, depth=0):
    if depth > 16:
        raise ValueError("The document is nested too deeply.")
    if value is None or type(value) is bool:
        return
    if type(value) in (int, float):
        if abs(value) > 9007199254740991 or (type(value) is float and not math.isfinite(value)):
            raise ValueError("Use finite JSON numbers within the exact integer range.")
        return
    if type(value) is str:
        if len(value) > 120000 or any(ord(char) < 32 and char not in "\t\n\r" for char in value):
            raise ValueError("Text is too long or contains unsupported controls.")
        value.encode("utf-8")
        return
    if type(value) is list:
        if len(value) > 1000:
            raise ValueError("Too many array items.")
        for item in value:
            _inspect(item, depth + 1)
        return
    if type(value) is dict and len(value) <= 100:
        for key, item in value.items():
            if type(key) is not str or key in FORBIDDEN_KEYS or len(key) > 100:
                raise ValueError("Unsupported object field.")
            _inspect(key, depth + 1)
            _inspect(item, depth + 1)
        return
    raise ValueError("Use bounded plain JSON objects.")


def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _hash(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _export_bytes(value):
    # The browser downloads pretty-printed JSON. Bound that actual portable
    # artifact too, rather than accepting a compact snapshot it cannot reopen.
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


class NoteContent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    title: str = Field(min_length=1, max_length=240)
    # Empty optional prose is not a claim that the note has no assumptions.
    # Formal dependency/admission records have their own validation contracts.
    claim: str = Field(max_length=20000)
    conditions: str = Field(max_length=20000)
    body: str = Field(min_length=1, max_length=120000)
    sections: list[note_sections.ReadableSection] = Field(default_factory=list, max_length=32)
    statements: list[statement_workflow.Statement] = Field(default_factory=list, max_length=32)
    arguments: list[statement_workflow.Argument] = Field(default_factory=list, max_length=32)
    tags: list[str] = Field(default_factory=list, max_length=40)
    kind: str = Field(default="", max_length=100)
    references: Any = None
    artifacts: Any = None
    extensions: Any = None

    @model_validator(mode="after")
    def statement_links(self):
        return statement_workflow.validate_content(self)

    @field_validator("sections")
    @classmethod
    def distinct_sections(cls, values):
        if len({item.id for item in values}) != len(values):
            raise ValueError("Each readable section needs a distinct stable identifier.")
        return values

    @field_validator("title", "body")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Use nonempty text.")
        _inspect(value)
        return value

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, values):
        if any(not value.strip() or len(value) > 100 for value in values):
            raise ValueError("Use nonempty tags of at most 100 characters.")
        _inspect(values)
        return values

    @field_validator("claim", "conditions", "kind", "references", "artifacts", "extensions")
    @classmethod
    def inert_metadata(cls, value):
        _inspect(value)
        return value


class CreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    content: NoteContent
    idempotency_key: UUID

    @model_validator(mode="after")
    def one_authorship_label(self):
        if len(set(self.content.tags) & {"human-written", "human-ai-hybrid", "ai-written"}) > 1:
            raise ValueError("Choose one authorship label: Human-written, Human–AI hybrid or AI-written.")
        return self


class RevisionInput(CreateInput):
    expected_revision: int = Field(ge=1, le=MAX_REVISIONS, strict=True)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class PublicationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, le=MAX_REVISIONS, strict=True)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: UUID


class PublicationRequestInput(PublicationInput):
    screening_consent: bool = Field(default=False, strict=True)
    screening_policy_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ReviewInput(PublicationInput):
    decision: Literal["approved", "changes_requested", "declined"]
    reason: str = Field(min_length=1, max_length=10000)
    flag_author: bool = Field(default=False, strict=True)
    flag_reason: str = Field(default="", max_length=4000)
    expected_draft_version: int | None = Field(default=None, ge=0, strict=True)
    requested_at: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, value):
        if not value.strip():
            raise ValueError("Explain the publication decision.")
        _inspect(value)
        return value


class ImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    workspace: dict[str, Any]
    idempotency_key: UUID


def _content(value):
    content = value.model_dump(exclude_unset=True) if isinstance(value, NoteContent) else NoteContent.model_validate(value).model_dump(exclude_unset=True)
    content.setdefault("tags", [])
    try:
        _inspect(content)
        if len(_bytes(content)) > MAX_CONTENT_BYTES:
            raise ValueError("Note content is too large.")
    except (ValueError, UnicodeError, TypeError, OverflowError, RecursionError):
        raise HTTPException(422, "Use bounded, valid JSON note content.") from None
    return content


def _workspace(value):
    """Validate legacy notes without treating any authored labels as authority."""
    return _validate_workspace(value, max_bytes=MAX_WORKSPACE_BYTES)


def validate_curated_workspace(value):
    """Validate release-owned history; never use this for participant imports.

    Only the aggregate byte budget differs. Per-note limits, immutable revision
    structure and content validation are identical to the participant format.
    """
    return _validate_workspace(value, max_bytes=MAX_CURATED_BYTES)


def _validate_workspace(value, *, max_bytes):
    try:
        _inspect(value)
        if len(_bytes(value)) > max_bytes:
            raise ValueError("The workspace is too large.")
        if value.get("format") != FORMAT:
            raise ValueError("Unknown workspace format.")
        notes = value.get("notes")
        if not isinstance(notes, list) or len(notes) > MAX_NOTES:
            raise ValueError("Use at most 1000 notes per import file.")
        views = value.get("views")
        if not isinstance(views, list) or len(views) > 50:
            raise ValueError("Use at most 50 inert legacy views.")
        identifiers = set()
        revision_counts = {}
        for note in notes:
            if not isinstance(note, dict):
                raise ValueError("Invalid note.")
            identifier = note.get("id")
            if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 100 or identifier in identifiers:
                raise ValueError("Each note needs a distinct bounded identifier.")
            identifiers.add(identifier)
            revisions = note.get("revisions")
            if not isinstance(revisions, list) or not 1 <= len(revisions) <= MAX_REVISIONS:
                raise ValueError("Include at least one consecutive revision per note.")
            revision_counts[identifier] = len(revisions)
            for number, revision in enumerate(revisions, 1):
                if not isinstance(revision, dict) or type(revision.get("revision")) is not int or revision["revision"] != number:
                    raise ValueError("Revisions must be consecutive from one.")
                timestamp = revision.get("createdAt")
                if type(timestamp) is not int or not 0 <= timestamp <= 9007199254740991:
                    raise ValueError("Imported dates must be integer milliseconds.")
                if not isinstance(revision.get("tags"), list):
                    raise ValueError("Each legacy revision needs a tag array.")
                _content({key: item for key, item in revision.items() if key in CONTENT_FIELDS})
        def bounded(value, maximum, allow_empty=False):
            if not isinstance(value, str) or len(value) > maximum or (not allow_empty and not value.strip()):
                raise ValueError("Invalid legacy view text.")
        view_ids = set()
        for view in views:
            if not isinstance(view, dict):
                raise ValueError("Invalid legacy view.")
            bounded(view.get("id"), 100)
            if view["id"] in view_ids:
                raise ValueError("Duplicate legacy view.")
            view_ids.add(view["id"])
            for name, maximum in (("title", 240), ("question", 4000), ("scope", 10000)):
                bounded(view.get(name), maximum)
            if view.get("kind") not in {"argument", "tradeoff"}:
                raise ValueError("Unknown legacy view kind.")
            bindings = view.get("bindings")
            if not isinstance(bindings, list) or len(bindings) > 200:
                raise ValueError("Invalid legacy bindings.")
            binding_ids = set()
            for binding in bindings:
                if not isinstance(binding, dict):
                    raise ValueError("Invalid legacy binding.")
                bounded(binding.get("id"), 100)
                if binding["id"] in binding_ids:
                    raise ValueError("Duplicate binding.")
                binding_ids.add(binding["id"])
                pinned = binding.get("noteRevision")
                if (binding.get("noteId") not in revision_counts or type(pinned) is not int
                        or not 1 <= pinned <= revision_counts[binding["noteId"]]):
                    raise ValueError("A legacy binding must pin an included note revision.")
                bounded(binding.get("excerpt"), 10000)
                bounded(binding.get("scope"), 10000)
                if binding.get("assessment") not in {"unreviewed", "reviewed", "disputed"}:
                    raise ValueError("Unknown legacy illustrative assessment.")
                bounded(binding.get("assessmentReason"), 10000, binding["assessment"] == "unreviewed")
                if view["kind"] == "argument":
                    for name, maximum in (("from", 240), ("to", 240), ("relation", 100)):
                        bounded(binding.get(name), maximum)
                else:
                    bounded(binding.get("label"), 240)
                    if any(type(binding.get(name)) not in (int, float) or not -1024 <= binding[name] <= 1024
                           for name in ("timeLog2", "memoryLog2")) or binding.get("evidence") != "illustrative":
                        raise ValueError("Legacy plotted values must remain bounded illustrative data.")
    except (ValueError, UnicodeError, TypeError, OverflowError, RecursionError):
        raise HTTPException(422, "Use a valid notebook workspace with consecutive, bounded note revisions.") from None
    return value


def _legacy_revision(revision):
    if revision.source_revision is not None:
        return revision.source_revision
    return {**revision.content, "revision": revision.revision, "createdAt": int(revision.created_at * 1000)}


def storage_for(session, user):
    """Sum persisted byte counts; ordinary saves never deserialize old bodies."""
    def byte_length(value):
        value = cast(value, Text)
        return (func.length(cast(value, LargeBinary)) if session.bind.dialect.name == "sqlite"
                else func.octet_length(value))
    owned = select(NotebookNote.id).where(NotebookNote.author_id == user.id,
        NotebookNote.latest_revision > 0)
    # Zero supports an old application process during a rolling migration.
    # SQL measures that legacy row rather than trusting an absent byte count.
    content_size = byte_length(NotebookRevision.content)
    source_size = func.coalesce(byte_length(NotebookRevision.source_revision), 0)
    legacy_size = case((source_size > content_size, source_size), else_=content_size) + notebook_limits.REVISION_OVERHEAD
    sizes = case((NotebookRevision.storage_bytes > 0, NotebookRevision.storage_bytes), else_=legacy_size)
    revisions = session.scalar(select(func.coalesce(func.sum(sizes), 0))
        .where(NotebookRevision.note_id.in_(owned)))
    metadata = session.scalar(select(func.coalesce(func.sum(notebook_limits.NOTE_OVERHEAD +
        func.coalesce(byte_length(NotebookNote.source_metadata), 0)), 0)).where(NotebookNote.id.in_(owned)))
    return {"used_bytes": revisions + metadata, "limit_bytes": MAX_ACCOUNT_BYTES}


def check_capacity(session, user, added=0):
    usage = storage_for(session, user)
    if usage["used_bytes"] + added * notebook_limits.NOTE_OVERHEAD > MAX_ACCOUNT_BYTES:
        raise HTTPException(409, f"This change would exceed your {MAX_ACCOUNT_BYTES // (1024 * 1024)} MiB notebook allowance, including revision history. Existing notes are unchanged; your draft has not been saved.")
    return usage

def workspace_for(session, user, note_id=None, *, include_deleted=True):
    query = select(NotebookNote).where(NotebookNote.author_id == user.id, NotebookNote.latest_revision > 0)
    if not include_deleted:
        query = query.where(NotebookNote.id.not_in(notebook_trash.deleted_ids()))
    if note_id:
        query = query.where(NotebookNote.id == str(note_id))
    notes = session.scalars(query.order_by(NotebookNote.id)).all()
    if note_id and not notes:
        raise HTTPException(404, "Note not found.")
    note_ids = [note.id for note in notes]
    # This legacy JSON response has a transfer limit, independent of storage.
    # The streaming download below preserves larger complete histories.
    estimated = session.scalar(select(func.sum(func.length(cast(NotebookRevision.content, Text)) +
        func.coalesce(func.length(cast(NotebookRevision.source_revision, Text)), 0))).where(
            NotebookRevision.note_id.in_(note_ids))) or 0
    if estimated > 4 * MAX_WORKSPACE_BYTES:
        raise HTTPException(409, "Use the notebook download for a complete archive; this JSON transfer is limited to 2 MiB.")
    imported = session.scalar(select(NotebookImport).where(NotebookImport.author_id == user.id)
        .order_by(NotebookImport.sequence.desc()).limit(1)) if not note_id else None
    workspace = {**(imported.workspace if imported else {}), "format": FORMAT, "notes": [], "views": []}
    revisions = session.scalars(select(NotebookRevision).where(NotebookRevision.note_id.in_(note_ids))
        .order_by(NotebookRevision.note_id, NotebookRevision.revision)).all()
    history = {identifier: [] for identifier in note_ids}
    for revision in revisions:
        history[revision.note_id].append(_legacy_revision(revision))
    for note in notes:
        workspace["notes"].append({**(note.source_metadata or {}), "id": note.id, "revisions": history[note.id]})
    if imported:
        workspace["views"] = json.loads(json.dumps(imported.workspace.get("views", [])))
        for view in workspace["views"]:
            if not isinstance(view, dict):
                continue
            for binding in view.get("bindings", []) if isinstance(view.get("bindings", []), list) else []:
                if isinstance(binding, dict) and binding.get("noteId") in imported.id_map:
                    binding["noteId"] = imported.id_map[binding["noteId"]]
            if not include_deleted:
                view["bindings"] = [binding for binding in view.get("bindings", [])
                                    if binding.get("noteId") in note_ids]
    if len(_export_bytes(workspace)) > MAX_WORKSPACE_BYTES:
        raise HTTPException(409, "Use the notebook download for a complete archive; this JSON transfer is limited to 2 MiB.")
    return workspace


class NotebookDownload(FileResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # A disconnected client must not leave a potentially large private
            # archive behind. Background callbacks alone miss failed sends.
            Path(self.path).unlink(missing_ok=True)


def workspace_download(session, user, note_id=None):
    """Build a complete portable archive with bounded body reads and memory.

    Finish the database read before handing the file to a slow downloader. The
    temporary file is private and removed on completion or preparation failure.
    Ordinary JSON/API transfers retain their smaller independent size bound.
    """
    query = select(NotebookNote).where(NotebookNote.author_id == user.id,
        NotebookNote.latest_revision > 0, NotebookNote.id.not_in(notebook_trash.deleted_ids()))
    if note_id:
        query = query.where(NotebookNote.id == str(note_id))
        if session.scalar(query.with_only_columns(NotebookNote.id).limit(1)) is None:
            raise HTTPException(404, "Note not found.")
    imported = session.scalar(select(NotebookImport).where(NotebookImport.author_id == user.id)
        .order_by(NotebookImport.sequence.desc()).limit(1)) if not note_id else None
    root = {key: value for key, value in (imported.workspace if imported else {}).items()
            if key not in {"format", "notes", "views"}}
    root["format"] = FORMAT
    views = json.loads(json.dumps(imported.workspace.get("views", []))) if imported else []
    for view in views:
        for binding in view.get("bindings", []):
            binding["noteId"] = imported.id_map.get(binding["noteId"], binding["noteId"])
    refs = {binding["noteId"] for view in views for binding in view.get("bindings", [])}
    active_ids = set(session.scalars(query.with_only_columns(NotebookNote.id)
        .where(NotebookNote.id.in_(refs))).all()) if refs else set()
    for view in views:
        view["bindings"] = [binding for binding in view.get("bindings", []) if binding["noteId"] in active_ids]
    temporary = tempfile.NamedTemporaryFile(prefix="crucible-notebook-", suffix=".json", delete=False)
    path = Path(temporary.name)
    try:
        with temporary as output:
            def write(value):
                if output.tell() + len(value) > 2 * MAX_ACCOUNT_BYTES + MAX_WORKSPACE_BYTES:
                    raise HTTPException(409, "The archive exceeds its transfer bound. Export individual notes; existing history remains saved.")
                output.write(value)
            write(_bytes(root)[:-1] + b',"notes":[')
            cursor, comma, count = "", b"", 0
            while True:
                notes = session.scalars(query.where(NotebookNote.id > cursor)
                    .order_by(NotebookNote.id).limit(25)).all()
                if not notes:
                    break
                for note in notes:
                    count += 1
                    write(comma + _bytes({**(note.source_metadata or {}), "id": note.id})[:-1] + b',"revisions":[')
                    after, revision_comma = 0, b""
                    while True:
                        revisions = session.scalars(select(NotebookRevision).where(NotebookRevision.note_id == note.id,
                            NotebookRevision.revision > after).order_by(NotebookRevision.revision).limit(8)).all()
                        if not revisions:
                            break
                        for revision in revisions:
                            write(revision_comma + _bytes(_legacy_revision(revision)))
                            revision_comma = b",\n"
                        after = revisions[-1].revision
                    write(b"]}")
                    comma = b",\n"
                cursor = notes[-1].id
            write(b'],"views":' + _bytes(views) + b"}\n")
        return NotebookDownload(path, media_type="application/json", filename="crucible-notebook.json",
            headers={"X-Crucible-Notebook-Format": FORMAT, "X-Crucible-Note-Count": str(count)})
    except BaseException:
        path.unlink(missing_ok=True)
        raise




def proposal_request_clause(settings, user, *, own_only=False):
    """Whether this exact revision has a proposal the reader may discover."""
    from . import research_reviews

    link, revision = proposal_notes.ProposalNoteLink, protocol_proposals.ProtocolProposalRevision
    scheme_query = select(link.note_id, link.note_revision_id).join(revision,
        and_(revision.id == link.proposal_revision_id, revision.proposal_id == link.proposal_id))
    if own_only:
        scheme_query = scheme_query.where(link.author_id == user.id)
    elif not protocol_proposals.is_reviewer(settings, user):
        scheme_query = scheme_query.where(or_(link.author_id == user.id,
            link.note_revision_id.in_(select(NotebookPublication.revision_id).where(publication_screening.approved_clause()))))
    scheme = tuple_(NotebookRevision.note_id, NotebookRevision.id).in_(scheme_query)
    request = research_reviews.ResearchRequest
    research = select(request.sources[0]["note_id"].as_string(), request.sources[0]["revision"].as_integer(),
        request.sources[0]["content_sha256"].as_string()).where(request.purpose.in_(research_reviews.PROPOSAL_PURPOSES))
    if own_only:
        research = research.where(request.author_id == user.id)
    elif not protocol_proposals.is_reviewer(settings, user):
        research = research.where(or_(request.author_id == user.id, research_reviews.published_source_clause(
            request.sources[0]["note_id"].as_string(), request.sources[0]["revision"].as_integer(),
            request.sources[0]["content_sha256"].as_string())))
    # Uncorrelated membership sets avoid scanning/decoding every request packet
    # again for each historical note revision. Both identities remain exact.
    return or_(scheme, tuple_(NotebookRevision.note_id, NotebookRevision.revision,
        NotebookRevision.content_sha256).in_(research))


def proposal_records(records):
    from .research_reviews import PROPOSAL_PURPOSES
    return [record for record in records if record["kind"] == "scheme_admission" or record["kind"] in PROPOSAL_PURPOSES]


def _file_identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=2)
def _curated_workspace(path, identity):
    """Cache only release-owned content and selection policy, never account status."""
    source = Path(path)
    if _file_identity(source.stat()) != identity:
        raise ValueError("The curated collection changed while opening it.")
    with source.open("rb") as stream:
        raw = stream.read(MAX_CURATED_BYTES + 1)
    if len(raw) > MAX_CURATED_BYTES or _file_identity(source.stat()) != identity:
        raise ValueError("The curated collection changed or exceeds its limit.")
    workspace = validate_curated_workspace(json.loads(raw))
    extensions = workspace.get("extensions") or {}
    selection = extensions.get("editorial_selection", {}) if isinstance(extensions, dict) else None
    if not isinstance(selection, dict):
        raise ValueError("Invalid curated selection metadata.")
    archived = selection.get("archived", {})
    if (not isinstance(archived, dict) or not set(archived) <= {note["id"] for note in workspace["notes"]}
            or any(not isinstance(reason, str) or not reason.strip() for reason in archived.values())):
        raise ValueError("Invalid curated archive metadata.")
    return workspace


@lru_cache(maxsize=2)
def _publication_selection(path, identity):
    source = Path(path)
    if _file_identity(source.stat()) != identity:
        raise ValueError("The editorial selection changed while opening it.")
    with source.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536 or _file_identity(source.stat()) != identity:
        raise ValueError("The editorial selection changed or exceeds its limit.")
    selection = json.loads(raw)
    if not isinstance(selection, dict) or selection.get("format") != "crucible-editorial-selection-v1":
        raise ValueError("Invalid editorial selection format.")
    published = selection.get("archived_publications", [])
    if not isinstance(published, list) or len(published) > MAX_NOTES:
        raise ValueError("Invalid published archive metadata.")
    pins = set()
    for item in published:
        if (not isinstance(item, dict) or set(item) != {"note_id", "revision", "content_sha256", "reason"}
                or not isinstance(item["note_id"], str) or str(UUID(item["note_id"])) != item["note_id"]
                or type(item["revision"]) is not int or not 1 <= item["revision"] <= MAX_REVISIONS
                or not isinstance(item["content_sha256"], str) or len(item["content_sha256"]) != 64
                or any(char not in "0123456789abcdef" for char in item["content_sha256"])
                or not isinstance(item["reason"], str) or not item["reason"].strip()):
            raise ValueError("Invalid published archive pin.")
        pin = (item["note_id"], item["revision"], item["content_sha256"])
        if pin in pins:
            raise ValueError("Duplicate published archive pin.")
        pins.add(pin)
    return tuple(published)


@lru_cache(maxsize=2)
def _curated_collection(path, identity):
    """Selection metadata never changes a note's immutable content hash."""
    workspace = _curated_workspace(path, identity)
    archived = (workspace.get("extensions") or {}).get("editorial_selection", {}).get("archived", {})
    records = []
    for note in workspace["notes"]:
        revisions = []
        for item in note["revisions"]:
            content = {key: value for key, value in item.items() if key in CONTENT_FIELDS}
            revisions.append({"revision": item["revision"], "content_sha256": _hash(content),
                "created_at": item["createdAt"] / 1000, "content": content, "publication_status": "curated"})
        records.append({"id": "curated:" + note["id"], "source_id": note["id"],
            "source_kind": "curated-research", "archive_reason": archived.get(note["id"]),
            "owner": None, "can_edit": False,
            "can_review": False, "can_self_review": False, "created_at": revisions[0]["created_at"],
            "revision_count": len(revisions), "revisions": revisions})
    return tuple(records)


def curated_collection(session=None, *, include_archived=True):
    if session is not None and session.info.get("local_note_corpus_only"):
        return ()
    try:
        path = CURATED_NOTES_PATH.resolve()
        records = _curated_collection(str(path), _file_identity(path.stat()))
        return records if include_archived else tuple(note for note in records if note["archive_reason"] is None)
    except (OSError, ValueError, TypeError, KeyError, HTTPException):
        raise HTTPException(503, "The curated notebook is temporarily unavailable. Retry the complete list.") from None


def archived_publications():
    """Only the checked-in policy can select archives; authored metadata cannot."""
    try:
        path = EDITORIAL_SELECTION_PATH.resolve()
        return _publication_selection(str(path), _file_identity(path.stat()))
    except (OSError, ValueError, TypeError, KeyError, HTTPException):
        raise HTTPException(503, "The notebook selection is temporarily unavailable. Retry the complete list.") from None


def featured_revision_clause():
    # Apply AFTER choosing the latest visible revision, BEFORE pagination.
    # Filtering earlier would silently promote an older archived note revision.
    return tuple_(NotebookRevision.note_id, NotebookRevision.revision, NotebookRevision.content_sha256).not_in(
        [(item["note_id"], item["revision"], item["content_sha256"]) for item in archived_publications()])


def publication_archive_reason(note_id, revision, digest):
    return next((item["reason"] for item in archived_publications()
                 if (item["note_id"], item["revision"], item["content_sha256"]) == (note_id, revision, digest)), None)


def has_bulk_publication_candidates(session, user):
    """An account-wide action hint, independent of list filters or page limits.

    Read indexed identities/status only. Archived/deleted history is never a
    bulk invitation. The write path still checks ownership and exact pins.
    """
    from .note_mutation_policy import editable_clause
    candidate = (select(NotebookNote.id)
        .join(NotebookRevision, and_(NotebookRevision.note_id == NotebookNote.id,
                                    NotebookRevision.revision == NotebookNote.latest_revision))
        .outerjoin(NotebookPublication, NotebookPublication.revision_id == NotebookRevision.id)
        .where(NotebookNote.author_id == user.id,
            editable_clause(NotebookNote.id),
            NotebookNote.id.not_in(notebook_trash.deleted_ids()),
            NotebookRevision.id.not_in(notebook_moderation.withdrawn_ids()),
            featured_revision_clause(),
            or_(NotebookPublication.id.is_(None), NotebookPublication.decision == 'cancelled',
                and_(NotebookRevision.id.in_(notebook_visibility.hidden_ids()),
                     or_(NotebookPublication.decision.is_(None), NotebookPublication.decision == 'approved')))))
    return bool(session.scalar(select(candidate.exists())))


def curated_request_summaries(session, settings, user, records):
    """One scalar query, then validate each primary pin against bundled history."""
    from .research_reviews import ResearchRequest, ResearchAssessment
    expected = {(note["id"], revision["revision"]): revision["content_sha256"]
                for note in records for revision in note["revisions"]}
    if not expected:
        return {}
    primary = (ResearchRequest.sources[0]["note_id"].as_string(),
        ResearchRequest.sources[0]["revision"].as_integer(),
        ResearchRequest.sources[0]["content_sha256"].as_string())
    withdrawal = proposal_retractions.ProposalRetraction
    query = (select(*primary, ResearchRequest.id, ResearchRequest.purpose,
        ResearchAssessment.outcome, ResearchAssessment.test_only_self_review, withdrawal.created_at, ResearchRequest.author_id)
        .select_from(ResearchRequest).outerjoin(ResearchAssessment,
            ResearchAssessment.request_id == ResearchRequest.id)
        .outerjoin(withdrawal, and_(withdrawal.target_kind == proposal_retractions.RESEARCH,
            withdrawal.target_id == ResearchRequest.id))
        .where(primary[0].in_([note["id"] for note in records])).order_by(ResearchRequest.id))
    if not protocol_proposals.is_reviewer(settings, user):
        from .research_reviews import PROPOSAL_PURPOSES
        query = query.where(or_(ResearchRequest.author_id == user.id, ResearchRequest.purpose.in_(PROPOSAL_PURPOSES)))
    result = {}
    for note_id, number, digest, identifier, purpose, outcome, test_only, withdrawn_at, author_id in session.execute(query):
        if expected.get((note_id, number)) != digest:
            continue
        item = {"id": identifier, "kind": purpose, "status": outcome or "submitted",
                "is_third_party": True,
                "_status_only": author_id != user.id and not protocol_proposals.is_reviewer(settings, user),
                "url": f"/#notebook?research_request={identifier}", **proposal_retractions.compact(withdrawn_at)}
        if outcome:
            item.update(test_only_self_review=bool(test_only), effective=not test_only or
                        (not settings.production and settings.allow_self_review))
        result.setdefault((note_id, number, digest), []).append(item)
    from .proposal_implementation import decorate_requests
    decorate_requests(session, [record for records in result.values() for record in records])
    redact_public_request_statuses(result)
    return result


def redact_public_request_statuses(result):
    """Keep progress and deliberately shared feedback separate from the private review record."""
    for records in result.values():
        for record in records:
            if not record.pop("_status_only", False):
                continue
            status = {key: record[key] for key in ("id", "kind", "status", "retracted", "test_only_self_review", "effective", "published_review") if key in record}
            status["can_read_review"] = False
            if record.get("is_third_party"):
                status["is_third_party"] = True
            if record.get("review_available") is False:
                status["review_available"] = False
            if record.get("implementation"):
                status["implementation"] = {"status": record["implementation"]["status"]}
            record.clear()
            record.update(status)


def latest_proposal_reference(note_id, revisions, requests):
    return next(({"revision": revision["revision"], "content_sha256": revision["content_sha256"], "requests": found}
        for revision in reversed(revisions)
        if (found := proposal_records(requests.get((note_id, revision["revision"], revision["content_sha256"]), [])))), None)


def _tag_clause(value):
    # The portable note schema bounds tags to forty strings. Scalar JSON paths
    # work on SQLite and PostgreSQL without matching JSON syntax or substrings.
    return or_(*(NotebookRevision.content["tags"][index].as_string() == value for index in range(40)))


def _search_clause(value):
    pattern = "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    fields = [NotebookRevision.content[name].as_string() for name in ("title", "claim")]
    fields.extend(NotebookRevision.content["tags"][index].as_string() for index in range(40))
    return or_(*(field.ilike(pattern, escape="\\") for field in fields))


def _browse_rank(score, created_at, snapshot):
    # One-day age decay: equal support favors newer work, and old support
    # cannot permanently crowd out new notes. Keep SQL and curated math equal.
    return (score + 1.0) / (1.0 + max(0.0, (snapshot - created_at) / 86400.0))


def _browse_cursor(snapshot, rank, created_at, identifier, order="newest"):
    payload = _bytes([2, order, snapshot, rank, created_at, identifier])
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _read_browse_cursor(value, order="newest"):
    """Freeze age at the first page so time passing cannot skip/repeat rows."""
    try:
        payload = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        version, ordering, snapshot, rank, created_at, identifier = json.loads(payload)
        if (type(version) is not int or version != 2 or ordering != order
                or any(type(number) not in (int, float) or not math.isfinite(number)
                       or not 0 <= number <= 9007199254740991 for number in (snapshot, rank, created_at))
                or (order == "recent" and rank != 0)
                or (order == "newest" and rank not in (0, 1))
                or type(identifier) is not str or not identifier or len(identifier) > 108):
            raise ValueError
        _inspect(identifier)
        if identifier.startswith("curated:"):
            if not identifier[len("curated:"):].strip():
                raise ValueError
        elif str(UUID(identifier)) != identifier:
            raise ValueError
        if _browse_cursor(snapshot, rank, created_at, identifier, order) != value:
            raise ValueError
        return snapshot, rank, created_at, identifier
    except (ValueError, TypeError, OverflowError, UnicodeError, binascii.Error):
        raise HTTPException(422, "Invalid notebook page cursor. Restart the notebook list.") from None


def request_summaries(session, settings, user, revision_refs, *, own_only=False, include_feedback=False):
    """Batch trusted request metadata for exact visible note revisions.

    No authored tags/extensions, proposal bodies, or frozen research packets
    are loaded. A research packet labels only its first (primary) source and is
    visible only to its requester or configured reviewers. Other readers of a
    published proposal receive its status. Detail reads can also include the
    explicitly shared rationale of an independent review on that exact revision.
    Private evidence, reviewer identities and legacy feedback stay restricted.
    """
    from . import research_reviews, research_proposal_cases

    refs = list(dict.fromkeys(revision_refs))
    if not refs:
        return {}
    result = {ref: [] for ref in refs}
    review = protocol_proposals.ProtocolProposalReview
    proposal_revision = protocol_proposals.ProtocolProposalRevision
    link = proposal_notes.ProposalNoteLink
    identity = (NotebookRevision.note_id, NotebookRevision.revision, NotebookRevision.content_sha256)
    withdrawal = proposal_retractions.ProposalRetraction
    # Older submissions had a promise of privacy. Use a positive marker written
    # only by the review endpoint, never a date cutoff or an authored extension.
    def shared_text(model, column, author, *conditions):
        if not include_feedback:
            return literal(None)
        return case((and_(model.checks["public_feedback"].as_boolean().is_(True),
                          model.reviewer_id != author, *conditions), column))

    def attach_feedback(item, feedback, created_at):
        if (feedback and item.get("review_available") and not item.get("retracted")
                and not item.get("test_only_self_review") and item["status"] != "submitted"):
            item["published_review"] = {"text": feedback, "created_at": created_at}

    schemes = (select(*identity, link.proposal_id, proposal_revision.revision,
        review.decision, review.checks["test_only_self_review"].as_boolean(), withdrawal.created_at, review.id,
        proposal_notes.reviewable_source_clause(link.proposal_id, proposal_revision.revision), link.author_id,
        shared_text(review, review.notes, link.author_id), review.created_at)
        .select_from(link)
        .join(NotebookRevision, NotebookRevision.id == link.note_revision_id)
        .join(proposal_revision, and_(proposal_revision.id == link.proposal_revision_id,
            proposal_revision.proposal_id == link.proposal_id))
        .outerjoin(review, and_(review.proposal_id == link.proposal_id,
            review.revision == proposal_revision.revision,
            review.content_sha256 == proposal_revision.content_sha256))
        .outerjoin(withdrawal, and_(withdrawal.target_kind == proposal_retractions.SCHEME,
            withdrawal.target_id == link.proposal_id))
        .where(tuple_(*identity).in_(refs), link.note_id == NotebookRevision.note_id)
        .order_by(link.created_at, link.proposal_id))
    if own_only:
        schemes = schemes.where(link.author_id == user.id)
    elif not protocol_proposals.is_reviewer(settings, user):
        schemes = schemes.where(or_(link.author_id == user.id,
            research_reviews.published_source_clause(*identity)))
    for (note_id, number, digest, proposal_id, proposal_number, decision, test_only, withdrawn_at,
         decision_id, available, author_id, feedback, reviewed_at) in session.execute(schemes):
        item = {"id": proposal_id, "kind": "scheme_admission", "status": decision or "submitted",
                "review_available": available,
                "url": f"/#propose?proposal={proposal_id}", "proposal_revision": proposal_number,
                "_implementation_decision_id": decision_id,
                "_status_only": author_id != user.id and not protocol_proposals.is_reviewer(settings, user),
                **proposal_retractions.compact(withdrawn_at)}
        if decision:
            item.update(test_only_self_review=bool(test_only), effective=not test_only or
                        (not settings.production and settings.allow_self_review))
            attach_feedback(item, feedback, reviewed_at)
        result[(note_id, number, digest)].append(item)

    request, assessment = research_reviews.ResearchRequest, research_reviews.ResearchAssessment
    primary = (request.sources[0]["note_id"].as_string(), request.sources[0]["revision"].as_integer(),
               request.sources[0]["content_sha256"].as_string())
    # Project only scalar facts. A reviewer may have authored a supporting
    # source without owning the primary note. Keep the packet and its author
    # identities out of the note response, even when a decision is blocked.
    check_conflict = (protocol_proposals.is_reviewer(settings, user)
                      and not protocol_proposals.can_test_review(settings, user))
    conflict = (or_(request.author_id == user.id, *(
        request.sources[i]["author_id"].as_string() == user.id for i in range(8)))
        if check_conflict else literal(False))
    if beta_access.is_admin(settings, user):
        # The exception is for the requester's own proposal. Supporting a
        # different person's submission is still a conflict of interest.
        conflict = and_(request.author_id != user.id, conflict)
    query = (select(*primary, request.id, request.purpose, assessment.outcome, assessment.test_only_self_review,
        withdrawal.created_at, request.author_id, request.sources[0]["author_id"].as_string(), conflict,
        or_(request.purpose.not_in(research_reviews.PROPOSAL_PURPOSES), research_reviews.published_packet_clause(request.sources)),
        research_proposal_cases.current_clause(request),
        shared_text(assessment, assessment.findings, request.author_id,
                    research_proposal_cases.managed_clause(request)), assessment.created_at)
        .select_from(request).outerjoin(assessment, assessment.request_id == request.id)
        .outerjoin(withdrawal, and_(withdrawal.target_kind == proposal_retractions.RESEARCH,
            withdrawal.target_id == request.id))
        .where(tuple_(*primary).in_(refs)).order_by(request.created_at, request.id))
    if own_only:
        query = query.where(request.author_id == user.id)
    elif not protocol_proposals.is_reviewer(settings, user):
        query = query.where(or_(request.author_id == user.id, and_(request.purpose.in_(research_reviews.PROPOSAL_PURPOSES),
            research_reviews.published_source_clause(*primary))))
    for (note_id, number, digest, identifier, purpose, outcome, test_only, withdrawn_at,
         author_id, source_author, self_review, available, current_case, feedback, reviewed_at) in session.execute(query):
        item = {"id": identifier, "kind": purpose, "status": outcome or "submitted",
                "review_available": bool(available),
                **({'superseded': True} if outcome is None and not current_case else {}),
                "_status_only": author_id != user.id and not protocol_proposals.is_reviewer(settings, user),
                "url": f"/#notebook?research_request={identifier}", **proposal_retractions.compact(withdrawn_at)}
        if purpose in research_reviews.PROPOSAL_PURPOSES:
            if source_author != author_id:
                item["is_third_party"] = True
            if self_review and not outcome and available and current_case and withdrawn_at is None:
                item["needs_independent_reviewer"] = True
        if outcome:
            item.update(test_only_self_review=bool(test_only), effective=not test_only or
                        (not settings.production and settings.allow_self_review))
            if purpose in research_reviews.PROPOSAL_PURPOSES:
                attach_feedback(item, feedback, reviewed_at)
        result[(note_id, number, digest)].append(item)
    from .proposal_implementation import decorate_requests
    decorate_requests(session, [record for records in result.values() for record in records])
    redact_public_request_statuses(result)
    return result


def register_routes(app, db, settings, clock, user_for, throttle):
    def account(request, session, mutation=False):
        if ("authorization" in request.headers
                and machine_auth.required_scope(request.method, request.url.path) not in machine_auth.NOTEBOOK_SCOPES
                and not (request.method == "POST" and machine_auth.note_proposal_path(request.url.path))):
            raise HTTPException(403, "This notebook action requires a browser account.")
        user = user_for(request, session, mutation=mutation)
        if mutation:
            session.execute(select(User.id).where(User.id == user.id).with_for_update())
        return user

    def publication_map(session, revisions):
        if not revisions:
            return {}, {}
        rows = session.execute(select(NotebookPublication, User.handle)
            .outerjoin(User, User.id == NotebookPublication.reviewer_id).where(
                NotebookPublication.revision_id.in_([item.id for item in revisions]))).all()
        return ({row.revision_id: row for row, _ in rows},
                {row.revision_id: handle for row, handle in rows})

    def revision_data(revision, publication=None, withdrawal=None, reviewer_handle=None, *, with_feedback=False):
        data = {"revision": revision.revision, "created_at": revision.created_at,
                "content_sha256": revision.content_sha256, "content": revision.content,
                "publication_status": (publication.decision or "submitted") if publication else "private",
                "imported": revision.source_revision is not None}
        reason = (publication_archive_reason(revision.note_id, revision.revision, revision.content_sha256)
                  if publication and publication.decision == "approved" else None)
        if reason:
            data["archive_reason"] = reason
        if revision.source_revision is not None:
            data["imported_created_at"] = revision.source_revision["createdAt"]
        if publication:
            data["publication"] = {"id": publication.id, "decision": publication.decision, "requested_at": publication.requested_at, "reviewed_at": publication.reviewed_at,
                "test_only_self_review": publication.test_only_self_review,
                "scope": "Publication makes this exact revision readable to eligible Crucible participants. It does not certify mathematics or activate a scheme."}
            if with_feedback:
                data["publication"].update(reason=publication.reason,
                    decision_source=publication.decision_source or ("human" if publication.reviewer_id else None),
                    reviewer={"handle": display_handle(reviewer_handle)} if reviewer_handle is not None else None)
        if withdrawal:
            data["publication_status"] = "withdrawn"
            data["moderation"] = notebook_moderation.audit_data(withdrawal)
        return data

    def approved_clause():
        return publication_screening.approved_clause(
            allow_development=not settings.production and settings.allow_self_review)

    def visible(session, user, note_id=None, *, review=False, include_deleted=False):
        query = select(NotebookRevision).join(NotebookNote, NotebookNote.id == NotebookRevision.note_id).outerjoin(
            NotebookPublication, NotebookPublication.revision_id == NotebookRevision.id)
        permitted = [NotebookNote.author_id == user.id, approved_clause()]
        if review and protocol_proposals.is_reviewer(settings, user):
            from .account_deletion import deleted_ids
            from .bounty_solutions import reviewable_clause
            # Deleted accounts retain only published bodies. Private review
            # shells are audit receipts, never readable notebook revisions.
            permitted.append(and_(or_(NotebookPublication.id.is_not(None),
                reviewable_clause(NotebookNote.id, NotebookRevision.revision, NotebookRevision.content_sha256,
                                  NotebookNote.author_id)), NotebookNote.author_id.not_in(deleted_ids())))
        # Permanent deletion can retain content-free revision shells for audit
        # FKs. They are not readable notes, including through legacy trash URLs.
        query = query.where(or_(*permitted), NotebookNote.latest_revision > 0)
        if not include_deleted:
            query = query.where(NotebookNote.id.not_in(notebook_trash.deleted_ids()))
        if note_id is not None:
            query = query.where(NotebookNote.id == note_id)
        return query

    def shared_summaries(session, note_ids):
        if not note_ids:
            return {}
        latest_shared = select(NotebookRevision.note_id, func.max(NotebookRevision.revision).label("latest")).join(
            NotebookPublication, NotebookPublication.revision_id == NotebookRevision.id).where(
                NotebookRevision.note_id.in_(note_ids), approved_clause()).group_by(NotebookRevision.note_id).subquery()
        rows = session.execute(select(NotebookRevision.note_id, NotebookRevision.revision,
            NotebookRevision.content_sha256, NotebookRevision.created_at,
            NotebookRevision.content["title"].as_string(), NotebookRevision.content["claim"].as_string(),
            NotebookRevision.content["tags"], NotebookRevision.content["kind"].as_string(),
            NotebookPublication.test_only_self_review).join(latest_shared,
                and_(NotebookRevision.note_id == latest_shared.c.note_id, NotebookRevision.revision == latest_shared.c.latest))
            .join(NotebookPublication, NotebookPublication.revision_id == NotebookRevision.id)).all()
        return {identifier: {"revision": number, "content_sha256": digest, "created_at": created,
                "content": {"title": title, "claim": claim, "tags": tags or [], **({"kind": kind} if kind is not None else {})},
                "publication_status": "approved", "publication": {"test_only_self_review": test_only}, "summary": True}
                for identifier, number, digest, created, title, claim, tags, kind, test_only in rows}

    def revision_window(session, query, selected=None):
        rows = session.scalars(query.order_by(NotebookRevision.revision.desc())
            .limit(notebook_limits.DETAIL_REVISIONS)).all()
        if selected is not None and all(row.revision != selected for row in rows):
            pinned = session.scalar(query.where(NotebookRevision.revision == selected))
            if pinned is not None:
                rows.append(pinned)
        return sorted(rows, key=lambda row: row.revision)

    def history_page(session, user, note_id, *, before=None, limit=notebook_limits.HISTORY_PAGE_SIZE,
                     include_deleted=False):
        query = visible(session, user, note_id, review=True, include_deleted=include_deleted)
        if before is not None:
            query = query.where(NotebookRevision.revision < before)
        rows = session.execute(query.with_only_columns(NotebookRevision.id, NotebookRevision.revision,
            NotebookRevision.content_sha256, NotebookRevision.created_at,
            NotebookPublication.id, NotebookPublication.decision)
            .order_by(NotebookRevision.revision.desc()).limit(limit + 1)).all()
        page = rows[:limit]
        private = notebook_visibility.hidden_set(session, [row[0] for row in page])
        withdrawn = notebook_moderation.records(session, [row[0] for row in page])
        return {"revisions": [{"revision": number, "content_sha256": digest, "created_at": created,
            "publication_status": ("withdrawn" if identifier in withdrawn else "private" if identifier in private
                else (decision or "submitted") if publication else "private")}
            for identifier, number, digest, created, publication, decision in page],
            "next_before": page[-1][1] if len(rows) > limit else None}

    def note_data(session, note, user, revisions, *, selected=None, summary=False, agent=False, screening_detail=False, with_history=True):
        publications, reviewer_handles = publication_map(session, revisions)
        withdrawals = notebook_moderation.records(session, [item.id for item in revisions])
        chosen = next((item for item in revisions if item.revision == selected), None) if selected is not None else revisions[-1]
        if chosen is None:
            raise HTTPException(404, "Note revision not found.")
        owner = session.get(User, note.author_id)
        can_read_reviews = user.id == note.author_id or (not agent and protocol_proposals.is_reviewer(settings, user))
        author_private = notebook_visibility.hidden_set(session, [item.id for item in revisions])
        serial = [revision_data(item, publications.get(item.id), withdrawals.get(item.id), reviewer_handles.get(item.id), with_feedback=can_read_reviews)
                  for item in ([chosen] if summary else revisions)]
        submissions = (proposal_notes.review_records(session, revisions, settings=settings)
            if user.id == note.author_id or protocol_proposals.is_reviewer(settings, user) else {})
        for data, item in zip(serial, ([chosen] if summary else revisions)):
            data["scheme_review"] = submissions.get(item.id)
            if item.id in author_private and item.id not in withdrawals:
                data['publication_status'] = 'private'
                data['author_private'] = True
        current = next(data for data in serial if data["revision"] == chosen.revision)
        screening_reviewer = not agent and protocol_proposals.is_reviewer(settings, user)
        if screening_reviewer and not summary and current.get("publication"):
            flag = session.scalar(select(notebook_review_drafts.AuthorFlagReason).where(
                notebook_review_drafts.AuthorFlagReason.publication_id == publications[chosen.id].id))
            if flag is not None:
                current["publication"]["internal_author_flag"] = {"reason":flag.reason,"created_at":flag.created_at}
        if screening_detail and not summary and (user.id == note.author_id or screening_reviewer):
            screening = publication_screening.detail(session, publications.get(chosen.id), chosen,
                                                       reviewer=screening_reviewer)
            if screening is not None:
                current["publication"]["screening"] = screening
        shared = shared_summaries(session, [note.id]).get(note.id)
        refs = [(note.id, item.revision, item.content_sha256) for item in revisions]
        if shared:
            refs.append((note.id, shared["revision"], shared["content_sha256"]))
        requests = request_summaries(session, settings, user, refs, own_only=agent,
            include_feedback=not summary and not agent)
        for data in serial:
            data["requests"] = requests.get((note.id, data["revision"], data["content_sha256"]), [])
        if shared:
            shared["requests"] = requests.get((note.id, shared["revision"], shared["content_sha256"]), [])
        proposal_revision = next(({"revision": item.revision, "content_sha256": item.content_sha256,
            "requests": proposals} for item in reversed(revisions)
            if (proposals := proposal_records(requests.get((note.id, item.revision, item.content_sha256), [])))), None)
        deletion = notebook_trash.active(session, note.id)
        history = None
        count = len(revisions)
        if not summary and with_history:
            readable = visible(session, user, note.id, review=True, include_deleted=deletion is not None)
            count = session.scalar(select(func.count()).select_from(readable.with_only_columns(NotebookRevision.id).subquery()))
            history = history_page(session, user, note.id, include_deleted=deletion is not None)
            # A third party can nominate a newer revision while the author
            # is revising an earlier proposal. Keep the author's case as the
            # source for feedback and resubmission, even across history pages.
            proposed = session.execute(readable.where(proposal_request_clause(
                settings, user, own_only=agent or user.id == owner.id))
                .with_only_columns(NotebookRevision.revision, NotebookRevision.content_sha256)
                .order_by(NotebookRevision.revision.desc()).limit(1)).first()
            if proposed:
                pin = (note.id, proposed[0], proposed[1])
                records = requests.get(pin)
                if records is None:
                    records = request_summaries(session, settings, user, [pin], own_only=agent).get(pin, [])
                proposal_revision = {"revision": proposed[0], "content_sha256": proposed[1],
                    "requests": proposal_records(records)}
        from . import note_mutation_policy
        edit_lock = note_mutation_policy.closed_reason(session, note.id) if user.id == owner.id else None
        author_withdrawal = notebook_author_withdrawal.get(session, note.id)
        return {"id": note.id, "number": session.scalar(select(notebook_numbers.NotebookNumber.number)
                    .where(notebook_numbers.NotebookNumber.note_id == note.id)),
                **(notebook_review_drafts.draft_data(session, publications.get(chosen.id), user.id, chosen.content_sha256) if screening_reviewer and not summary else {}),
                "owner": {"id": owner.id, "handle": display_handle(owner.handle)}, "can_edit": user.id == owner.id and deletion is None and edit_lock is None and author_withdrawal is None,
                "author_withdrawal": {'created_at': author_withdrawal.created_at} if author_withdrawal else None,
                **({"edit_lock": edit_lock, "document_type_locked": note_mutation_policy.fixed_identity(session, note.id) is not None} if user.id == owner.id else {}),
                **({"author_flagged":owner.id in publication_screening.flagged_authors(session, [owner.id])} if screening_reviewer else {}),
                "can_delete": user.id == owner.id and author_withdrawal is None and not notebook_trash.has_shared_revision(session, note.id),
                "can_restore": user.id == owner.id and deletion is not None,
                "deletion": notebook_trash.data(deletion) if deletion else None,
                "can_review": not agent and protocol_proposals.is_reviewer(settings, user) and (user.id != owner.id or protocol_proposals.can_self_review(settings, user)),
                "can_self_review": not agent and protocol_proposals.can_self_review(settings, user),
                "admin_self_review": not agent and beta_access.admin_reviewing_own(settings, user, owner.id),
                "can_moderate": not agent and protocol_proposals.is_reviewer(settings, user),
                "can_read_reviews": can_read_reviews,
                **({"latest_publication_revision": session.scalar(select(func.max(NotebookRevision.revision))
                    .join(NotebookPublication, NotebookPublication.revision_id == NotebookRevision.id)
                    .where(NotebookRevision.note_id == note.id,
                        or_(NotebookPublication.decision.is_(None), NotebookPublication.decision != "cancelled")))}
                    if can_read_reviews else {}),
                "created_at": note.created_at, "revision": chosen.revision, "content_sha256": chosen.content_sha256,
                "publication_status": current["publication_status"], "revision_count": count, "revisions": serial,
                **({"history": history} if history is not None else {}),
                "shared_revision": shared, "proposal_revision": proposal_revision, "imported": note.source_id is not None,
                **({"publication_policy": publication_screening.public_policy(settings)}
                   if settings.publication_screening_mode != "disabled" and user.id == note.author_id else {})}

    def owned(session, user, note_id, *, metadata_only=False):
        query = select(NotebookNote).where(NotebookNote.id == note_id,
            NotebookNote.author_id == user.id).with_for_update()
        if metadata_only:
            query = query.options(load_only(NotebookNote.id, NotebookNote.author_id,
                                           NotebookNote.latest_revision, raiseload=True))
        note = session.scalar(query)
        if note is None:
            raise HTTPException(404, "Note not found.")
        notebook_trash.require_active(session, note.id)
        return note

    def recent_revisions(session, note, selected=None):
        return revision_window(session, select(NotebookRevision).where(NotebookRevision.note_id == note.id), selected)

    @app.get("/api/notebook/timeline")
    def timeline(request: Request):
        now = clock()
        as_of = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
        # This is the current readable corpus grouped by recorded creation
        # date, not an audit of what the reader could access on past dates.
        with db.transaction() as session:
            user = account(request, session)
            latest = visible(session, user).with_only_columns(NotebookRevision.note_id,
                func.max(NotebookRevision.revision).label("revision")).group_by(NotebookRevision.note_id).subquery()
            readable = select(NotebookRevision.note_id).join(latest, and_(latest.c.note_id == NotebookRevision.note_id,
                latest.c.revision == NotebookRevision.revision)).where(featured_revision_clause())
            # IN is a semijoin: multiple visible revisions/publications cannot
            # multiply a note. No account note IDs or bodies leave SQL.
            day = case((and_(NotebookNote.created_at > 0, NotebookNote.created_at <= now),
                cast(func.floor(NotebookNote.created_at / 86400), Integer)), else_=None)
            rows = session.execute(select(day.label("day"), func.count())
                .where(NotebookNote.id.in_(readable)).group_by(day)).all()
            counts = {number: count for number, count in rows if number is not None}
            undated = sum(count for number, count in rows if number is None)
            # First bundled revision dates describe catalogue authoring, not
            # the publication dates of papers discussed in those notes.
            for note in curated_collection(session, include_archived=False):
                timestamp = note["created_at"]
                if math.isfinite(timestamp) and 0 < timestamp <= now:
                    number = int(timestamp // 86400)
                    counts[number] = counts.get(number, 0) + 1
                else:
                    undated += 1
            points, total = [], 0
            for number, count in sorted(counts.items()):
                total += count
                points.append({"date": (date(1970, 1, 1) + timedelta(days=number)).isoformat(),
                    "created": count, "total": total})
            return {"format": "crucible-notebook-timeline-v1", "date_basis": "recorded_creation_utc",
                "audience": "currently_visible_notes", "as_of": as_of, "total": total + undated,
                "undated_count": undated, "points": points, "server_time": now}

    @app.get("/api/notebook/curated-note-numbers")
    def curated_note_numbers(request: Request):
        with db.transaction(write=True) as session:
            user = account(request, session)
            if "authorization" in request.headers:
                raise HTTPException(403, "Use the community research interface for curated notes.")
            collection = curated_collection(session)
            totals = note_ratings.curated_scores(session, collection)
            own_votes = note_ratings.viewer_votes(session, user.id, [note["id"] for note in collection])
            locs = notebook_locs.collection_metadata(session, collection)
            numbers = notebook_numbers.ensure(session.connection(), [note['id'] for note in collection])
            visible_ids = visible(session, user).with_only_columns(NotebookRevision.id).where(
                NotebookRevision.id.not_in(notebook_moderation.withdrawn_ids()))
            section_refs = notebook_section_refs.metadata(session, collection, visible_ids)
            return {"capabilities": {"curated_notes": not settings.local_note_corpus_only},
                "numbers": numbers,
                "metadata": {note["id"]: {"rating": totals.get(note["id"], note_ratings.empty_score()),
                    "published_at": note["created_at"], "archive_reason": note["archive_reason"],
                    "my_vote": own_votes.get(note["id"]), "locs_by_revision": locs.get(note["id"], {}),
                    "section_refs_by_revision": section_refs.get(note['id'], {})} for note in collection}}

    @app.get("/api/notebook/tags")
    def list_tags(request: Request, q: str = Query(default="", max_length=100)):
        try:
            _inspect(q)
        except (ValueError, UnicodeError):
            raise HTTPException(422, "Use valid text for tag search.") from None
        term = q.strip()
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with db.transaction() as session:
            user = account(request, session)
            newest = visible(session, user).with_only_columns(NotebookRevision.note_id,
                func.max(NotebookRevision.revision).label("revision")).group_by(NotebookRevision.note_id).cte("tag_latest")
            sources = select(NotebookRevision.content["tags"].label("tags")).join(newest,
                and_(newest.c.note_id == NotebookRevision.note_id,
                     newest.c.revision == NotebookRevision.revision)).where(featured_revision_clause()).cte("tag_sources")
            # Forty scalar JSON paths preserve SQLite/PostgreSQL parity and
            # never hydrate bodies or truncate the search to a notebook page.
            candidates = union_all(*(select(sources.c.tags[index].as_string().label("tag"))
                for index in range(40))).subquery()
            tag = candidates.c.tag
            canonical = func.min(tag)
            query = select(canonical).where(tag.is_not(None), tag != "")
            if term:
                query = query.where(tag.ilike("%" + escaped + "%", escape="\\"))
            query = query.group_by(func.lower(tag)).order_by(
                case((func.lower(canonical) == term.lower(), 0),
                     (canonical.ilike(escaped + "%", escape="\\"), 1), else_=2),
                func.lower(canonical), canonical).limit(50)
            found = list(session.scalars(query))
            for note in curated_collection(session, include_archived=False):
                found.extend(tag for tag in note["revisions"][-1]["content"].get("tags", [])
                             if term.lower() in tag.lower())
            unique = {}
            for tag in sorted(found):
                unique.setdefault(tag.lower(), tag)
            ordered = sorted(unique.values(), key=lambda tag:
                (0 if tag.lower() == term.lower() else 1 if tag.lower().startswith(term.lower()) else 2,
                 tag.lower(), tag))
            return {"tags": ordered[:50]}

    @app.get("/api/notebook/notes")
    def list_notes(request: Request, after: str | None = Query(default=None, max_length=768),
                   limit: int = Query(default=50, ge=1, le=100), proposals_only: bool = False,
                   include_curated: bool = False, q: str = Query(default="", max_length=200),
                   scope: Literal["all", "mine", "shared", "literature", "human", "trash"] = "all",
                   activity: Literal["notes", "scheme_proposals"] | None = None,
                   tag: str | None = Query(default=None, min_length=1, max_length=100),
                   projection: Literal["index"] | None = None,
                   order: Literal["hot", "recent", "newest", "upvotes"] = "newest"):
        indexed = projection == "index"
        if activity is not None and (scope != "mine" or include_curated or indexed):
            raise HTTPException(422, "Activity filters require a paginated owned-note list.")
        if indexed:
            # An index is complete for one ordinary visibility domain, never a
            # partial search/page presented as the full notebook. Text search
            # remains server-side so SQL case/escaping semantics do not change.
            if (scope not in {"all", "mine"} or any(name in request.query_params
                    for name in ("after", "limit", "q", "tag", "proposals_only"))):
                raise HTTPException(422, "A notebook summary index does not accept search, filters, or pagination.")
            limit = SUMMARY_INDEX_MAX_NOTES
        try:
            for value in (q, tag):
                _inspect(value)
        except (ValueError, UnicodeError):
            raise HTTPException(422, "Use valid text for notebook search and filters.") from None
        term = q.strip()
        reference_number = notebook_numbers.search_number(term)
        scope_tag = {"literature": "literature", "human": "human-written"}.get(scope)
        # Only bundled catalogue discovery can allocate aliases on a read.
        # SQLite needs its write lock before reading to avoid upgrade races.
        with db.transaction(write=include_curated and scope not in {"mine", "trash"}) as session:
            user = account(request, session)
            agent = "authorization" in request.headers
            if agent:
                # A notebook credential covers only the author's own records,
                # even when the account is also a configured reviewer.
                if scope not in {"all", "mine", "trash"} or include_curated:
                    raise HTTPException(422, "Agent notebook listing supports owned notes only. Use the published-note API for community notes.")
                if scope != "trash":
                    scope = "mine"
            if scope == "shared":
                raise HTTPException(410, notebook_sharing.RETIRED)
            if agent or scope == "trash":
                order = "recent"
            cursor = _read_browse_cursor(after, order) if after is not None else None
            snapshot = cursor[0] if cursor else clock()
            capabilities = {"curated_notes": not agent and not settings.local_note_corpus_only,
                            "review_publication": not agent and protocol_proposals.is_reviewer(settings, user),
                            "self_review_publication": not agent and protocol_proposals.can_self_review(settings, user),
                            "has_publishable_notes": not agent and has_bulk_publication_candidates(session, user)}
            if settings.publication_screening_mode != "disabled":
                capabilities["publication_policy"] = publication_screening.public_policy(settings)

            def index_result(records, *, overflow_reason=None):
                return {"format": "crucible-notebook-summary-index-v1", "projection": "index",
                    "complete": overflow_reason is None, "viewer_id": user.id,
                    "scope": scope, "include_curated": include_curated,
                    "notes": records, "next_after": None, "overflow_reason": overflow_reason,
                    "capabilities": capabilities, "server_time": clock()}

            # First identify the latest VISIBLE revision; search never selects
            # an old matching draft or discloses an unpublished later revision.
            newest_proposal = func.max(case((proposal_request_clause(settings, user, own_only=agent), NotebookRevision.revision), else_=None))
            grouped = visible(session, user, include_deleted=indexed or scope in {"mine", "trash"}).with_only_columns(NotebookRevision.note_id,
                func.max(NotebookRevision.revision).label("latest"), func.count().label("revision_count"),
                newest_proposal.label("proposal_revision"))
            if indexed:
                grouped = grouped.where(or_(NotebookNote.author_id == user.id,
                    NotebookNote.id.not_in(notebook_trash.deleted_ids())))
            if scope in {"mine", "trash"}:
                grouped = grouped.where(NotebookNote.author_id == user.id)
            if scope == "trash":
                grouped = grouped.where(NotebookNote.id.in_(notebook_trash.deleted_ids()))
            if proposals_only:
                grouped = grouped.having(newest_proposal.is_not(None))
            latest_visible = grouped.group_by(NotebookRevision.note_id).subquery()
            # Search selectivity can be much lower in PostgreSQL's estimate
            # than in the actual page. Keep metadata lookups constrained to
            # this note even if the planner chooses nested loops. Correlate
            # only the grouped identity: the inner publication/rating joins
            # must still inspect their own exact published revisions.
            published_at = (note_ratings.publication_times()
                .with_only_columns(func.min(NotebookPublication.reviewed_at)).group_by(None)
                .where(NotebookRevision.note_id == latest_visible.c.note_id)
                .correlate(latest_visible).scalar_subquery())
            totals = {key: func.coalesce(note_ratings.public_ratings()
                .with_only_columns(value).where(note_ratings.NoteRating.note_id == latest_visible.c.note_id)
                .correlate(latest_visible).scalar_subquery(), 0)
                for key, value in zip(note_ratings.empty_score(), note_ratings.aggregates())}
            publication = {key: select(getattr(NotebookPublication, key))
                .where(NotebookPublication.revision_id == NotebookRevision.id)
                .correlate(NotebookRevision).scalar_subquery()
                for key in ("id", "decision", "requested_at")}
            note_number = (select(notebook_numbers.NotebookNumber.number)
                .where(notebook_numbers.NotebookNumber.note_id == latest_visible.c.note_id)
                .correlate(latest_visible).scalar_subquery())
            sort_time = (func.coalesce(published_at, NotebookRevision.created_at)
                         if order == "hot" else NotebookRevision.created_at)
            if order == 'newest':
                pending = and_(NotebookNote.author_id == user.id, publication["id"].is_not(None),
                    publication["decision"].is_(None),
                    NotebookRevision.id.not_in(notebook_visibility.hidden_ids()),
                    NotebookRevision.id.not_in(notebook_moderation.withdrawn_ids()),
                    NotebookNote.id.not_in(notebook_trash.deleted_ids()))
                rank = case((pending, 1), else_=0)
                sort_time = case((pending, publication["requested_at"]),
                    else_=func.coalesce(published_at, NotebookNote.created_at))
            elif order == 'upvotes':
                rank = totals["raters"]
                sort_time = func.coalesce(published_at, NotebookNote.created_at)
            else:
                rank = ((totals["score"] + 1.0) / (1.0 + case(
                    (sort_time < snapshot, (snapshot - sort_time) / 86400.0), else_=0.0))) if order == "hot" else 0.0
            # Select the computed key once and reuse it in SQL and the merged
            # curated page, without loading bodies or sorting a partial page.
            rank = literal(rank) if order == "recent" else rank
            proposed = aliased(NotebookRevision)
            chosen = aliased(NotebookRevision)
            # Resolve the exact visible (note, revision) through its unique
            # index, then join by primary key. Joining both grouped fields
            # directly makes PostgreSQL underestimate this relation and scan
            # the publication joins repeatedly for an otherwise small page.
            chosen_id = (select(chosen.id).where(chosen.note_id == latest_visible.c.note_id,
                chosen.revision == latest_visible.c.latest).correlate(latest_visible).scalar_subquery())
            withdrawal = notebook_moderation.PublicationWithdrawal
            deletion = notebook_trash.NotebookDeletion
            query = (select(NotebookNote, User.handle, NotebookRevision.id,
                NotebookRevision.revision, NotebookRevision.created_at, NotebookRevision.content_sha256,
                NotebookRevision.content["title"].as_string(), NotebookRevision.content["claim"].as_string(),
                NotebookRevision.content["tags"], NotebookRevision.content["kind"].as_string(),
                latest_visible.c.revision_count, latest_visible.c.proposal_revision,
                proposed.content_sha256, publication["id"], publication["decision"],
                withdrawal.revision_id, deletion, note_number,
                published_at.label("published_at"), sort_time.label("sort_time"), rank.label("browse_rank"),
                *(value.label("rating_" + key) for key, value in totals.items()))
                .join(latest_visible, latest_visible.c.note_id == NotebookNote.id)
                .join(NotebookRevision, NotebookRevision.id == chosen_id)
                .join(User, User.id == NotebookNote.author_id)
                .outerjoin(proposed, and_(proposed.note_id == NotebookNote.id,
                    proposed.revision == latest_visible.c.proposal_revision))
                # Each join has at most one row: withdrawal is unique per
                # revision, and only one active deletion is allowed.
                # Keep the current summary and its status in the same read.
                .outerjoin(withdrawal, withdrawal.revision_id == NotebookRevision.id)
                .outerjoin(deletion, and_(deletion.note_id == NotebookNote.id, deletion.restored_at.is_(None)))
                .options(load_only(NotebookNote.id, NotebookNote.author_id, NotebookNote.created_at,
                                  NotebookNote.source_id, raiseload=True),
                         load_only(deletion.id, deletion.note_id, deletion.revision, deletion.content_sha256,
                                   deletion.deleted_at, deletion.restored_at, raiseload=True)))
            if scope not in {"mine", "trash"}:
                # The warm index also serves My notes. Retain the owner's
                # archives there, labelled for the client to filter per view.
                query = query.where(or_(NotebookNote.author_id == user.id, featured_revision_clause())
                                    if indexed else featured_revision_clause())
            if cursor:
                _, boundary_rank, created_at, identifier = cursor
                rest = or_(sort_time < created_at, and_(sort_time == created_at, NotebookNote.id > identifier))
                query = query.where(or_(rank < boundary_rank, and_(rank == boundary_rank, rest)))
            if reference_number is not None:
                query = query.where(note_number == reference_number)
            elif term:
                query = query.where(_search_clause(term))
            if tag is not None:
                query = query.where(_tag_clause(tag))
            if scope_tag:
                query = query.where(_tag_clause(scope_tag))
            if activity is not None:
                # Classify before pagination. Exact submitted scheme sources
                # remain scheme activity even if a later revision changes tags.
                scheme_source = select(proposal_notes.ProposalNoteLink.note_id).where(
                    proposal_notes.ProposalNoteLink.author_id == user.id)
                scheme_proposal = func.coalesce(or_(
                    NotebookRevision.content["extensions"]["note_type"].as_string() == "scheme-proposal",
                    NotebookRevision.content["extensions"]["proposal_kind"].as_string() == "scheme_admission",
                    and_(_tag_clause("proposal"), _tag_clause("scheme-description")),
                    NotebookNote.id.in_(scheme_source)), False)
                query = query.where(scheme_proposal if activity == "scheme_proposals" else ~scheme_proposal)
            rows = session.execute(query.order_by(rank.desc(), sort_time.desc(), NotebookNote.id).limit(limit + 1)).all()

            curated, curated_requests = [], {}
            curated_totals = {}
            if include_curated and scope not in {"mine", "trash"}:
                collection = curated_collection(session, include_archived=False)
                curated_totals = note_ratings.curated_scores(session, collection)
                numbers = notebook_numbers.ensure(session.connection(), [note["id"] for note in collection])
                for source in collection:
                    note = {**source, "number": numbers[source["id"]]}
                    latest = note["revisions"][-1]
                    content = latest["content"]
                    tags = content.get("tags", [])
                    created = latest["created_at"] if order == "recent" else note["created_at"]
                    rating = curated_totals.get(note["id"], note_ratings.empty_score())
                    note = {**note, "rating": rating, "published_at": note["created_at"],
                        "browse_key": (-rating["raters"] if order == "upvotes" else -_browse_rank(rating["score"], created, snapshot) if order == "hot" else 0.0,
                                       -created, note["id"])}
                    if cursor and note["browse_key"] <= (-cursor[1], -cursor[2], cursor[3]):
                        continue
                    if ((scope_tag is not None and scope_tag not in tags)
                            or (tag is not None and tag not in tags)):
                        continue
                    if reference_number is not None and note["number"] != reference_number:
                        continue
                    if reference_number is None and term and not any(term.lower() in value.lower() for value in
                        (content["title"], content["claim"], *tags)):
                        continue
                    curated.append(note)
                curated_requests = curated_request_summaries(session, settings, user, curated)
            curated_proposals = {note["id"]: latest_proposal_reference(note["id"], note["revisions"], curated_requests)
                                 for note in curated}
            if proposals_only:
                curated = [note for note in curated if curated_proposals[note["id"]] is not None]
            curated = sorted(curated, key=lambda note: note["browse_key"])[:limit + 1]
            # Each collection contributes at most its first limit+1 matches.
            # Merge identities before hydration so summaries are fetched only
            # for the returned account notes, with no per-note requests.
            candidates = sorted([((-row.browse_rank, -row.sort_time, row[0].id), "account", row) for row in rows] +
                                [(note["browse_key"], "curated", note) for note in curated],
                                key=lambda item: item[0])
            if indexed and len(candidates) > limit:
                return index_result([], overflow_reason="count_limit")
            page = candidates[:limit]
            selected_rows = [value for _, kind, value in page if kind == "account"]
            shared = shared_summaries(session, [row[0].id for row in selected_rows])
            refs = [(row[0].id, row[3], row[5]) for row in selected_rows]
            refs.extend((identifier, item["revision"], item["content_sha256"]) for identifier, item in shared.items())
            refs.extend((row[0].id, row[11], row[12]) for row in selected_rows if row[11] is not None)
            requests = request_summaries(session, settings, user, refs, own_only=agent)
            for identifier, item in shared.items():
                item["requests"] = requests.get((identifier, item["revision"], item["content_sha256"]), [])
            author_private = notebook_visibility.hidden_set(session, [row[2] for row in selected_rows])
            author_withdrawals = notebook_author_withdrawal.records(session, [row[0].id for row in selected_rows])
            from .note_mutation_policy import editable_clause
            closed_notes = set(session.scalars(select(NotebookNote.id).where(
                NotebookNote.id.in_([row[0].id for row in selected_rows if row[0].author_id == user.id]),
                ~editable_clause(NotebookNote.id)))) if any(row[0].author_id == user.id for row in selected_rows) else set()
            records = []
            for _, source_kind, row in page:
                if source_kind == "curated":
                    latest = row["revisions"][-1]
                    content = {key: value for key, value in latest["content"].items() if key in {"title", "claim", "tags", "kind"}}
                    records.append({key: value for key, value in row.items() if key not in {"revisions", "browse_key"}} | {
                        "revision": latest["revision"], "content_sha256": latest["content_sha256"],
                        "publication_status": "curated", "shared_revision": None,
                        "proposal_revision": curated_proposals[row["id"]],
                        "revisions": [{key: value for key, value in latest.items() if key != "content"} | {
                            "content": content, "summary": True,
                            "requests": curated_requests.get((row["id"], latest["revision"], latest["content_sha256"]), [])}]})
                    continue
                (note, handle, revision_id, number, created, digest, title, claim, tags, kind, count,
                 proposed_number, proposed_digest, publication_id, decision, withdrawn_id, deleted, note_number) = row[:18]
                status = "withdrawn" if withdrawn_id is not None else (decision or "submitted") if publication_id else "private"
                if row[2] in author_private and withdrawn_id is None:
                    status = 'private'
                content = {"title": title, "claim": claim, "tags": tags or []}
                if kind is not None:
                    content["kind"] = kind
                records.append({"id": note.id, "number": note_number, "owner": {"id": note.author_id, "handle": display_handle(handle)},
                    "archive_reason": publication_archive_reason(note.id, number, digest),
                    "can_edit": user.id == note.author_id and deleted is None and note.id not in closed_notes,
                    "author_withdrawal": author_withdrawals.get(note.id),
                    "can_delete": user.id == note.author_id and deleted is not None,
                    "can_restore": user.id == note.author_id and deleted is not None,
                    "deletion": notebook_trash.data(deleted) if deleted is not None else None,
                    "can_review": not agent and protocol_proposals.is_reviewer(settings, user) and (user.id != note.author_id or protocol_proposals.can_self_review(settings, user)),
                    "can_self_review": not agent and protocol_proposals.can_self_review(settings, user),
                    "admin_self_review": not agent and beta_access.admin_reviewing_own(settings, user, note.author_id),
                    "created_at": note.created_at, "revision": number, "content_sha256": digest,
                    "published_at": row.published_at,
                    "rating": {key: getattr(row, "rating_" + key) for key in note_ratings.empty_score()},
                    "publication_status": status, "revision_count": count, "imported": note.source_id is not None,
                    "shared_revision": shared.get(note.id),
                    "proposal_revision": {"revision": proposed_number, "content_sha256": proposed_digest,
                        "requests": proposal_records(requests.get((note.id, proposed_number, proposed_digest), []))}
                        if proposed_number is not None else None,
                    "revisions": [{"revision": number, "content_sha256": digest, "created_at": created,
                                   "content": content, "publication_status": status, "summary": True,
                                   **({"publication": {"id": publication_id}}
                                      if publication_id and user.id == note.author_id else {}),
                                   "requests": requests.get((note.id, number, digest), [])}]})
            own_votes = note_ratings.viewer_votes(session, user.id, [record["id"] for record in records]) if not agent else {}
            if not agent:
                for record in records:
                    record["my_vote"] = own_votes.get(record["id"])
            if indexed:
                result = index_result(records)
                if len(_bytes(result)) > SUMMARY_INDEX_MAX_BYTES:
                    return index_result([], overflow_reason="byte_limit")
                return result
            return {"notes": records, "next_after": _browse_cursor(snapshot, -page[-1][0][0], -page[-1][0][1], page[-1][0][2], order)
                    if len(candidates) > limit else None,
                    "capabilities": capabilities, "server_time": clock()}

    notebook_sharing.register_routes(app, db, settings, clock, account, throttle)
    notebook_moderation.register_routes(app, db, settings, clock, account, throttle)
    notebook_graph.register_routes(app, db, settings, account, visible)
    # Scheme bindings are shared-note reads, with their own explicit agent
    # scope. They do not grant private-notebook or workflow mutation access.
    notebook_locs.register_routes(app, db, settings, clock, user_for, visible, throttle)
    note_sections.register_routes(app, db, settings, user_for, visible)
    statement_workflow.register_routes(app, db, settings, clock, account, visible, throttle)
    notebook_trash.register_routes(app, db, clock, account, throttle)
    notebook_review_drafts.register_routes(app, db, settings, clock, account, visible, throttle)
    from . import notebook_publication_lifecycle
    notebook_publication_lifecycle.register_routes(app, db, clock, account, throttle)
    note_ratings.register_routes(app, db, clock, user_for, throttle)

    @app.get("/api/notebook/notes/{note_id}")
    def get_note(note_id: UUID, request: Request, revision: int | None = Query(default=None, ge=1, le=MAX_REVISIONS),
                 include_deleted: bool = False, include_passages: bool = False,
                 sha256: str | None = Query(default=None, pattern=r"^[0-9a-f]{64}$"),
                 section: str | None = Query(default=None, pattern=note_sections.SECTION_PATTERN),
                 passage: str | None = Query(default=None, pattern=note_sections.PASSAGE_PATTERN),
                 statement: str | None = Query(default=None, pattern=statement_workflow.IDENTIFIER),
                 argument: str | None = Query(default=None, pattern=statement_workflow.IDENTIFIER)):
        if (any(len(request.query_params.getlist(key)) > 1 for key in ("revision", "sha256", "section", "passage", "statement", "argument"))
                or sha256 is not None and revision is None
                or sum(value is not None for value in (section, passage, statement, argument)) > 1
                or any(value is not None for value in (section, passage, statement, argument)) and (revision is None or sha256 is None)):
            raise HTTPException(422, "Choose one note location with an exact revision and content hash.")
        with db.transaction() as session:
            user = account(request, session)
            agent = "authorization" in request.headers
            note = session.get(NotebookNote, str(note_id))
            owner = note is not None and note.author_id == user.id
            if (agent or include_deleted) and not owner:
                raise HTTPException(404, "Note not found.")
            if owner and not include_deleted:
                notebook_trash.require_active(session, str(note_id))
            revisions = revision_window(session, visible(session, user, str(note_id), review=True,
                include_deleted=include_deleted), revision)
            # A pinned link must not fall through to another revision or expose
            # a private moderation reason. Only previously shared targets get
            # a neutral tombstone; unrelated private drafts still return 404.
            if not revisions or (revision is not None and not any(row.revision == revision for row in revisions)):
                withdrawn = select(NotebookRevision.id).where(NotebookRevision.note_id == str(note_id),
                    NotebookRevision.id.in_(notebook_moderation.withdrawn_ids()))
                if revision is not None:
                    withdrawn = withdrawn.where(NotebookRevision.revision == revision)
                if session.scalar(withdrawn.limit(1)):
                    raise HTTPException(410, notebook_moderation.NOTICE)
            if not revisions:
                raise HTTPException(404, "Note not found.")
            result = note_data(session, note, user, revisions, selected=revision, agent=agent, screening_detail=True)
            selected = next(item for item in revisions if item.revision == result["revision"])
            result["passage_locs"] = notebook_locs.metadata(session, note.id, selected.revision, selected.content_sha256)
            visible_ids = visible(session, user).with_only_columns(NotebookRevision.id).where(
                NotebookRevision.id.not_in(notebook_moderation.withdrawn_ids()))
            result['section_refs_by_revision'] = notebook_section_refs.metadata(session, [result], visible_ids).get(note.id, {})
            if include_passages:
                result["passages"] = note_sections.passages(selected.content)
            if sha256 is not None:
                if selected.content_sha256 != sha256 or _hash(selected.content) != sha256:
                    raise HTTPException(409, "The pinned content hash does not match this note revision.")
            if section is not None:
                result["selected_section"] = note_sections.section_record(selected.content, section)
            if passage is not None:
                try:
                    result["selected_passage"] = note_sections.resolve_passage(selected.content, passage)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
            if statement is not None or argument is not None:
                kind, identifier = ("statement", statement) if statement is not None else ("argument", argument)
                result["selected_" + kind] = statement_workflow.selected_record(selected.content, kind, identifier)
            if not agent:
                result.update(note_ratings.notebook_metadata(session, [note.id])[note.id])
                result["my_vote"] = note_ratings.viewer_votes(session, user.id, [note.id]).get(note.id)
            return {"note": result, "capabilities": {"curated_notes": not settings.local_note_corpus_only}}

    @app.get("/api/notebook/notes/{note_id}/history")
    def get_history(note_id: UUID, request: Request,
                    before: int | None = Query(default=None, ge=1, le=MAX_REVISIONS),
                    limit: int = Query(default=notebook_limits.HISTORY_PAGE_SIZE, ge=1, le=100),
                    include_deleted: bool = False):
        with db.transaction() as session:
            user = account(request, session)
            note = session.get(NotebookNote, str(note_id))
            owner = note is not None and note.author_id == user.id
            if ("authorization" in request.headers or include_deleted) and not owner:
                raise HTTPException(404, "Note not found.")
            readable = visible(session, user, str(note_id), review=True, include_deleted=include_deleted)
            if session.scalar(readable.with_only_columns(NotebookRevision.id).limit(1)) is None:
                raise HTTPException(404, "Note not found.")
            return {"note_id": str(note_id), **history_page(session, user, str(note_id), before=before,
                limit=limit, include_deleted=include_deleted)}

    @app.get("/api/notebook/storage")
    def get_storage(request: Request):
        with db.transaction() as session:
            user = account(request, session)
            return storage_for(session, user)

    @app.post("/api/notebook/notes")
    def create_note(body: CreateInput, request: Request):
        throttle(request, "notebook-write", 120, 3600)
        content = _content(body.content)
        commitment = _hash(content)
        with db.transaction(write=True) as session:
            user = account(request, session, True)
            existing = session.scalar(select(NotebookNote).where(NotebookNote.author_id == user.id,
                NotebookNote.idempotency_key == str(body.idempotency_key)))
            if existing:
                notebook_trash.require_active(session, existing.id)
                if existing.request_sha256 != commitment:
                    raise HTTPException(409, "This save identifier was already used for different content.")
                return {"note": note_data(session, existing, user, recent_revisions(session, existing, 1), selected=1, agent="authorization" in request.headers)}
            from .notebook_link_policy import validate
            validate(session, settings, content, author_id=user.id)
            check_capacity(session, user)
            now = clock()
            note = NotebookNote(id=str(uuid4()), author_id=user.id, created_at=now, latest_revision=1,
                idempotency_key=str(body.idempotency_key), request_sha256=commitment)
            session.add(note)
            session.flush()
            revision = NotebookRevision(id=str(uuid4()), note_id=note.id, revision=1, created_at=now,
                content=content, content_sha256=commitment, idempotency_key=str(body.idempotency_key), request_sha256=commitment)
            session.add(revision)
            session.flush()
            check_capacity(session, user)
            return {"note": note_data(session, note, user, [revision], agent="authorization" in request.headers)}

    @app.post("/api/notebook/notes/{note_id}/revisions")
    def revise_note(note_id: UUID, body: RevisionInput, request: Request):
        throttle(request, "notebook-write", 120, 3600)
        content = _content(body.content)
        commitment = _hash({"content": content, "expected_revision": body.expected_revision, "content_sha256": body.content_sha256})
        with db.transaction(write=True) as session:
            user = account(request, session, True)
            note = owned(session, user, str(note_id))
            replay = session.scalar(select(NotebookRevision).where(NotebookRevision.note_id == note.id,
                NotebookRevision.idempotency_key == str(body.idempotency_key)))
            if replay:
                if replay.request_sha256 != commitment:
                    raise HTTPException(409, "This save identifier was already used for a different revision.")
                return {"note": note_data(session, note, user, recent_revisions(session, note, replay.revision), selected=replay.revision, agent="authorization" in request.headers)}
            latest_hash = session.scalar(select(NotebookRevision.content_sha256).where(
                NotebookRevision.note_id == note.id, NotebookRevision.revision == note.latest_revision))
            if note.latest_revision != body.expected_revision or latest_hash != body.content_sha256:
                raise HTTPException(409, "This note changed. Reload the latest revision before saving; your draft has not been overwritten.")
            from .note_mutation_policy import ensure_revision
            ensure_revision(session, note.id, content)
            from .notebook_link_policy import validate
            validate(session, settings, content, author_id=user.id)
            if note.latest_revision >= MAX_REVISIONS:
                raise HTTPException(409, "The revision number cannot be represented. Existing history remains saved; contact the operator.")
            revision = NotebookRevision(id=str(uuid4()), note_id=note.id, revision=note.latest_revision + 1,
                created_at=clock(), content=content, content_sha256=_hash(content),
                idempotency_key=str(body.idempotency_key), request_sha256=commitment)
            note.latest_revision = revision.revision
            session.add(revision)
            session.flush()
            check_capacity(session, user)
            return {"note": note_data(session, note, user, recent_revisions(session, note), agent="authorization" in request.headers)}

    @app.post("/api/notebook/notes/{note_id}/proposal-submissions")
    def submit_proposal_note(note_id: UUID, body: PublicationRequestInput, request: Request):
        throttle(request, "protocol-proposal-write", 10, 3600)
        with db.transaction(write=True) as session:
            user = account(request, session, True)
            note = owned(session, user, str(note_id))
            revision = session.scalar(select(NotebookRevision).where(NotebookRevision.note_id == note.id,
                NotebookRevision.revision == body.revision))
            result = proposal_notes.submit_note(session, user, note, revision, body, clock())
            return result

    @app.post("/api/notebook/notes/{note_id}/publish-and-submit")
    def publish_and_submit_proposal(note_id: UUID, body: PublicationRequestInput, request: Request):
        # This combines the two browser author actions; it does not broaden
        # existing agent scopes or bypass publication/scientific review.
        if 'authorization' in request.headers:
            raise HTTPException(403, 'Combined proposal submission requires your browser account.')
        throttle(request, 'notebook-publication', 60, 3600)
        throttle(request, 'protocol-proposal-write', 10, 3600)
        from .notebook_proposal_submission import submit
        with db.transaction(write=True) as session:
            user = account(request, session, True)
            note = owned(session, user, str(note_id))
            result = submit(session, settings, user, note, body, clock())
            if isinstance(result, JSONResponse):
                return result
            return {'note': note_data(session, note, user, recent_revisions(session, note, body.revision),
                selected=body.revision)}

    @app.get("/api/notebook/export")
    def export_notebook(request: Request, note_id: UUID | None = Query(default=None), download: bool = False):
        if download:
            throttle(request, "notebook-export", 10, 3600)
        with db.transaction() as session:
            if download:
                session.execute(text("BEGIN" if db.sqlite else "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            user = account(request, session)
            if download:
                return workspace_download(session, user, note_id)
            return workspace_for(session, user, note_id, include_deleted=False)

    @app.post("/api/notebook/import")
    def import_notebook(body: ImportInput, request: Request):
        throttle(request, "notebook-import", 20, 3600)
        workspace = _workspace(body.workspace)
        commitment = _hash(workspace)
        with db.transaction(write=True) as session:
            user = account(request, session, True)
            replay = session.scalar(select(NotebookImport).where(NotebookImport.author_id == user.id,
                NotebookImport.idempotency_key == str(body.idempotency_key)))
            if replay:
                if replay.request_sha256 != commitment:
                    raise HTTPException(409, "This import identifier was already used for a different workspace.")
                return {"import_id": replay.id, "id_map": replay.id_map,
                        "added_notes": replay.added_notes, "added_revisions": replay.added_revisions, "replayed": True}
            byte_size = len(_bytes(workspace))
            used, previous = session.execute(select(func.coalesce(func.sum(NotebookImport.byte_size), 0),
                func.coalesce(func.max(NotebookImport.sequence), 0)).where(NotebookImport.author_id == user.id)).one()
            if used + byte_size > MAX_IMPORT_ARCHIVE_BYTES or previous >= 1000:
                raise HTTPException(409, "The private import archive has reached its current capacity. Existing notes and imports remain saved; contact the operator.")
            mapping, added_notes, added_revisions = {}, 0, 0
            imported_revision_ids = []
            for incoming in workspace["notes"]:
                source_id = incoming["id"]
                note = session.get(NotebookNote, source_id)
                if note is not None and note.author_id != user.id:
                    raise HTTPException(409, "An import cannot revise another account's note. Create your own note with a new identifier.")
                if note is None:
                    note = session.scalar(select(NotebookNote).where(NotebookNote.author_id == user.id,
                        NotebookNote.source_id == source_id))
                if note is not None:
                    notebook_trash.require_active(session, note.id)
                if note is None:
                    check_capacity(session, user)
                    note = NotebookNote(id=str(uuid4()), author_id=user.id, created_at=clock(), latest_revision=0,
                        idempotency_key=str(uuid4()), request_sha256=_hash(incoming), source_id=source_id,
                        source_metadata={key: item for key, item in incoming.items() if key not in {"id", "revisions"}})
                    session.add(note)
                    session.flush()
                    added_notes += 1
                existing_count = note.latest_revision
                if len(incoming["revisions"]) < existing_count:
                    raise HTTPException(409, "An import must preserve each existing note's exact revision history. Append new revisions instead of rewriting or removing old ones.")
                for start in range(1, existing_count + 1, 8):
                    history = session.scalars(select(NotebookRevision).where(NotebookRevision.note_id == note.id,
                        NotebookRevision.revision >= start, NotebookRevision.revision < start + 8)
                        .order_by(NotebookRevision.revision)).all()
                    if len(history) != min(8, existing_count - start + 1) or any(
                            _bytes(_legacy_revision(old)) != _bytes(incoming["revisions"][old.revision - 1]) for old in history):
                        raise HTTPException(409, "An import must preserve each existing note's exact revision history. Append new revisions instead of rewriting or removing old ones.")
                for source in incoming["revisions"][existing_count:]:
                    content = _content({key: item for key, item in source.items() if key in CONTENT_FIELDS})
                    from .note_mutation_policy import ensure_revision
                    ensure_revision(session, note.id, content)
                    from .notebook_link_policy import validate
                    validate(session, settings, content, author_id=user.id)
                    revision = NotebookRevision(id=str(uuid4()), note_id=note.id, revision=source["revision"],
                        created_at=clock(), content=content, content_sha256=_hash(content), source_revision=source,
                        idempotency_key=str(uuid4()), request_sha256=_hash(source))
                    session.add(revision)
                    imported_revision_ids.append(revision.id)
                    note.latest_revision = revision.revision
                    added_revisions += 1
                mapping[source_id] = note.id
                session.flush()
            notebook_graph.remap_import(session.connection(), imported_revision_ids, mapping)
            record = NotebookImport(id=str(uuid4()), author_id=user.id, created_at=clock(),
                sequence=previous + 1, byte_size=byte_size,
                idempotency_key=str(body.idempotency_key), request_sha256=commitment, workspace=workspace,
                id_map=mapping, added_notes=added_notes, added_revisions=added_revisions)
            session.add(record)
            session.flush()
            check_capacity(session, user)
            return {"import_id": record.id, "id_map": mapping, "added_notes": added_notes,
                    "added_revisions": added_revisions, "replayed": False}

    @app.get("/api/notebook/imports/{import_id}")
    def original_import(import_id: UUID, request: Request):
        with db.transaction() as session:
            user = account(request, session)
            record = session.scalar(select(NotebookImport).where(NotebookImport.id == str(import_id), NotebookImport.author_id == user.id))
            if record is None:
                raise HTTPException(404, "Import not found.")
            # The archive retains its original request commitment, but an
            # explicitly erased draft no longer has recoverable source bytes.
            # Say so instead of presenting the redacted workspace as original.
            removed = sorted(session.scalars(select(NotebookNote.id).where(
                NotebookNote.author_id == user.id, NotebookNote.id.in_(record.id_map.values()),
                NotebookNote.latest_revision == 0, NotebookNote.id.in_(notebook_trash.deleted_ids()))))
            return {"import_id": record.id, "created_at": record.created_at, "workspace": record.workspace,
                    "id_map": record.id_map, "redacted": bool(removed), "deleted_note_ids": removed,
                    "original_request_sha256": record.request_sha256}

    @app.get("/api/notebook/publication-policy")
    def publication_policy(request: Request):
        with db.transaction() as session:
            account(request, session)
            return publication_screening.public_policy(settings)

    @app.get("/api/notebook/publication-status")
    def publication_status(request: Request, publication_id: list[UUID] = Query(min_length=1, max_length=25)):
        """Bounded owner-only progress projection: no note bodies or model output."""
        identifiers = [str(value) for value in publication_id]
        if len(set(identifiers)) != len(identifiers):
            raise HTTPException(422, "Use distinct publication request IDs.")
        from .publication_screening_models import ScreeningJob
        withdrawal = notebook_moderation.PublicationWithdrawal
        with db.transaction() as session:
            user = account(request, session)
            rows = session.execute(select(NotebookPublication.id, NotebookPublication.decision,
                NotebookRevision.note_id, NotebookRevision.revision, NotebookRevision.content_sha256,
                withdrawal.revision_id.label("withdrawn_id"))
                .join(NotebookRevision, NotebookRevision.id == NotebookPublication.revision_id)
                .outerjoin(withdrawal, withdrawal.revision_id == NotebookRevision.id)
                .where(NotebookPublication.id.in_(identifiers), NotebookPublication.author_id == user.id)).all()
            if len(rows) != len(identifiers):
                raise HTTPException(404, "Publication request not found.")
            jobs = session.execute(select(ScreeningJob.publication_id, ScreeningJob.status)
                .where(ScreeningJob.publication_id.in_(identifiers))
                .order_by(ScreeningJob.created_at.desc(), ScreeningJob.id)).all()
            states = {}
            for identifier, state in jobs:
                states.setdefault(identifier, state)
            private_publications = set(session.scalars(select(NotebookPublication.id).where(NotebookPublication.id.in_(identifiers), NotebookPublication.revision_id.in_(notebook_visibility.hidden_ids()))))
            by_id = {row.id: {"id": row.id, "note_id": row.note_id, "revision": row.revision,
                "content_sha256": row.content_sha256,
                "status": "withdrawn" if row.withdrawn_id else "private" if row.id in private_publications else row.decision or "submitted",
                "screening_status": states.get(row.id)} for row in rows}
            return {"publications": [by_id[identifier] for identifier in identifiers]}

    @app.post("/api/notebook/notes/{note_id}/publication-requests")
    def request_publication(note_id: UUID, body: PublicationRequestInput, request: Request, summary: bool = False):
        throttle(request, "notebook-publication", 60, 3600)
        commitment = _hash({"note_id": str(note_id), "revision": body.revision, "content_sha256": body.content_sha256})
        with db.transaction(write=True) as session:
            user = account(request, session, True)
            note = owned(session, user, str(note_id), metadata_only=summary)
            history = None if summary else recent_revisions(session, note, body.revision)

            def result(publication):
                if not summary:
                    return {"note": note_data(session, note, user, history, selected=body.revision,
                                              agent="authorization" in request.headers)}
                withdrawn = session.scalar(select(notebook_moderation.PublicationWithdrawal.revision_id)
                    .where(notebook_moderation.PublicationWithdrawal.revision_id == publication.revision_id))
                return {"format": "crucible-publication-request-v1", "publication_request": {
                    "id": publication.id, "note_id": note.id, "revision": body.revision,
                    "content_sha256": body.content_sha256, "requested_at": publication.requested_at,
                    "status": "withdrawn" if withdrawn is not None else "private" if notebook_visibility.hidden(session, publication.revision_id) else publication.decision or "submitted"}}

            # Publication and proposal submission are separate author actions.
            # A specification attachment alone never creates a review request.
            from .notebook_publication_requests import request_revision
            publication = request_revision(session, settings, note, user, body, clock(), summary=summary)
            return result(publication)

    def publication_queue_summaries(session, user, rows):
        # The queue is a list of exact submitted revisions, not full readers.
        # Batch status lookups and leave bodies/specifications to the existing
        # authorized note-detail endpoint when the reviewer opens a request.
        withdrawals = notebook_moderation.records(session, [revision.id for _, revision, *_ in rows])
        deleted = notebook_trash.records(session, [note.id for _, _, note, *_ in rows])
        shared = shared_summaries(session, [note.id for _, _, note, *_ in rows])
        refs = [(note.id, revision.revision, revision.content_sha256) for _, revision, note, *_ in rows]
        refs.extend((identifier, item["revision"], item["content_sha256"]) for identifier, item in shared.items())
        requests = request_summaries(session, settings, user, refs)
        for identifier, item in shared.items():
            item["requests"] = requests.get((identifier, item["revision"], item["content_sha256"]), [])
        records = []
        self_review = protocol_proposals.can_self_review(settings, user)
        flagged = publication_screening.flagged_authors(session, {row[2].author_id for row in rows})
        for publication, revision, note, handle, title, claim, tags, kind, imported, note_number in rows:
            withdrawal, deletion = withdrawals.get(revision.id), deleted.get(note.id)
            status = "withdrawn" if withdrawal else publication.decision or "submitted"
            content = {"title": title, "claim": claim, "tags": tags or []}
            if kind is not None:
                content["kind"] = kind
            linked = requests.get((note.id, revision.revision, revision.content_sha256), [])
            current = {"revision": revision.revision, "created_at": revision.created_at,
                "content_sha256": revision.content_sha256, "content": content,
                "publication_status": status, "imported": imported, "summary": True,
                "publication": {"requested_at": publication.requested_at, "reviewed_at": publication.reviewed_at,
                    "decision_source": publication.decision_source,
                    "test_only_self_review": publication.test_only_self_review}, "requests": linked}
            if withdrawal:
                current["moderation"] = notebook_moderation.audit_data(withdrawal)
            proposals = proposal_records(linked)
            records.append({"id": note.id, "number": note_number, "owner": {"id": note.author_id, "handle": display_handle(handle)},
                "author_flagged":note.author_id in flagged,
                "can_edit": user.id == note.author_id and deletion is None,
                "can_delete": False,  # Every row already has publication review history.
                "can_restore": user.id == note.author_id and deletion is not None,
                "deletion": notebook_trash.data(deletion) if deletion else None,
                "can_review": publication.decision is None and (user.id != note.author_id or self_review),
                "can_self_review": self_review, "can_moderate": True,
                "admin_self_review": beta_access.admin_reviewing_own(settings, user, note.author_id),
                "created_at": note.created_at, "revision": revision.revision,
                "content_sha256": revision.content_sha256, "publication_status": status,
                "revision_count": 1, "revisions": [current], "shared_revision": shared.get(note.id),
                "proposal_revision": {"revision": revision.revision, "content_sha256": revision.content_sha256,
                    "requests": proposals} if proposals else None, "imported": note.source_id is not None})
        return records

    @app.get("/api/notebook/review-queue")
    def publication_queue(request: Request, after: str | None = Query(default=None, max_length=36),
                          limit: int = Query(default=50, ge=1, le=100), summary: bool = False,
                          screening: Literal["all", "flagged", "unflagged", "attention", "reviewed", "returned", "published"] = "all",
                          q: str = Query(default="", max_length=200), tag: list[str] | None = Query(default=None)):
        with db.transaction() as session:
            user = account(request, session)
            if not protocol_proposals.is_reviewer(settings, user):
                raise HTTPException(403, "A configured reviewer is required.")
            query = select(NotebookPublication, NotebookRevision, NotebookNote).join(
                NotebookRevision, NotebookRevision.id == NotebookPublication.revision_id).join(
                NotebookNote, NotebookNote.id == NotebookRevision.note_id).where(
                    NotebookPublication.revision_id.not_in(notebook_visibility.hidden_ids()))
            attention = None
            if screening in {"attention", "reviewed", "returned", "published"}:
                attention = publication_screening.attention_context(session, settings, clock())
                completed = {"reviewed": ["approved", "changes_requested", "declined"], "returned": ["changes_requested"], "published": ["approved", "declined"]}
                query = query.where(NotebookPublication.decision.in_(completed[screening]) if screening in completed else
                    and_(NotebookPublication.decision.is_(None), publication_screening.attention_clause(attention)))
            else:
                query = query.where(NotebookPublication.decision.is_(None))
                if screening != "all":
                    flagged = publication_screening.flagged_clause()
                    query = query.where(flagged if screening == "flagged" else ~flagged)
            if screening not in {"reviewed", "published"}:
                query = query.where(NotebookNote.latest_revision > 0,
                    NotebookNote.id.not_in(notebook_trash.deleted_ids()),
                    NotebookNote.id.not_in(notebook_author_withdrawal.ids()),
                    NotebookRevision.id.not_in(notebook_moderation.withdrawn_ids()))
            if screening == "returned":
                # A return is outstanding only until a later saved revision is
                # actually submitted. Private edits alone do not resolve it.
                # Keep this in SQL, before search/pagination, while preserving
                # every old decision through its exact authorized history URL.
                newer_revision, newer_publication = aliased(NotebookRevision), aliased(NotebookPublication)
                superseded = select(newer_publication.id).join(newer_revision,
                    newer_revision.id == newer_publication.revision_id).where(
                    newer_revision.note_id == NotebookRevision.note_id,
                    newer_revision.revision > NotebookRevision.revision,
                    or_(newer_publication.decision.is_(None), newer_publication.decision != "cancelled"))\
                    .correlate(NotebookRevision).exists()
                query = query.where(~superseded)
            # Queue visibility includes the reviewer's own pending requests.
            # note_data and the decision endpoint independently enforce self-review policy.
            reviewed = screening in {"reviewed", "returned", "published"}
            if not reviewed:
                # Later drafts, requests and returns do not settle pending work.
                # The same visibility predicate as the public reader also checks
                # automated receipts, withdrawals and moderation. Keep the old
                # request and its exact, authorized receipt intact. Filter before
                # tag matching, ordering and pagination in every pending view.
                query = query.where(~publication_screening.newer_public_clause(
                    NotebookRevision.note_id, NotebookRevision.revision,
                    allow_development=not settings.production and settings.allow_self_review))
            order_time = func.coalesce(NotebookPublication.reviewed_at, NotebookPublication.requested_at) if reviewed else NotebookPublication.requested_at
            if after:
                anchor = session.get(NotebookPublication, after, options=[
                    load_only(NotebookPublication.id, NotebookPublication.requested_at, NotebookPublication.reviewed_at, raiseload=True)] if summary else None)
                if anchor is None:
                    raise HTTPException(422, "Invalid sharing review cursor.")
                anchor_time = (anchor.reviewed_at if anchor.reviewed_at is not None else anchor.requested_at) if reviewed else anchor.requested_at
                query = query.where(or_(order_time < anchor_time, and_(order_time == anchor_time, NotebookPublication.id < anchor.id)) if reviewed else
                    or_(order_time > anchor_time, and_(order_time == anchor_time, NotebookPublication.id > anchor.id)))
            search = q.strip().lower()
            if search:
                clauses = [func.lower(NotebookRevision.content['title'].as_string()).contains(search, autoescape=True),
                    func.lower(NotebookRevision.content['claim'].as_string()).contains(search, autoescape=True),
                    func.lower(cast(NotebookRevision.content['tags'], Text)).contains(search, autoescape=True),
                    select(User.id).where(User.id == NotebookNote.author_id, func.lower(User.handle).contains(search, autoescape=True)).correlate(NotebookNote).exists()]
                number = search.lstrip('#')
                if number.isdigit() and int(number) < 2**63:
                    clauses.append(select(notebook_numbers.NotebookNumber.note_id).where(
                        notebook_numbers.NotebookNumber.note_id == NotebookNote.id, notebook_numbers.NotebookNumber.number == int(number)).correlate(NotebookNote).exists())
                query = query.where(or_(*clauses))
            if tag:
                ordered = query.order_by(order_time.desc() if reviewed else order_time,
                    NotebookPublication.id.desc() if reviewed else NotebookPublication.id)
                identifiers = notebook_review_drafts.matching_rows(session, ordered, tag,
                    attention=attention or publication_screening.attention_context(session, settings, clock()),
                    completed=reviewed, limit=limit + 1)
                query = query.where(NotebookPublication.id.in_(identifiers))
            if summary:
                query = query.join(User, User.id == NotebookNote.author_id).outerjoin(
                    notebook_numbers.NotebookNumber, notebook_numbers.NotebookNumber.note_id == NotebookNote.id
                ).add_columns(User.handle,
                    NotebookRevision.content["title"].as_string(), NotebookRevision.content["claim"].as_string(),
                    NotebookRevision.content["tags"], NotebookRevision.content["kind"].as_string(),
                    NotebookRevision.source_revision.is_not(None), notebook_numbers.NotebookNumber.number).options(
                        load_only(NotebookPublication.id, NotebookPublication.requested_at, NotebookPublication.reviewed_at,
                                  NotebookPublication.decision, NotebookPublication.decision_source,
                                  NotebookPublication.test_only_self_review, raiseload=True),
                        load_only(NotebookRevision.id, NotebookRevision.note_id, NotebookRevision.revision,
                                  NotebookRevision.created_at, NotebookRevision.content_sha256, raiseload=True),
                        load_only(NotebookNote.id, NotebookNote.author_id, NotebookNote.created_at,
                                  NotebookNote.source_id, raiseload=True))
            rows = session.execute(query.order_by(order_time.desc() if reviewed else order_time,
                NotebookPublication.id.desc() if reviewed else NotebookPublication.id).limit(limit + 1)).all()
            page = rows[:limit]
            notes = (publication_queue_summaries(session, user, page) if summary else
                     [note_data(session, note, user, [revision], with_history=False) for _, revision, note in page])
            if screening != "all":
                findings = publication_screening.queue_summaries(session, [row[0].id for row in page],
                                                                 attention=attention, reviewed=reviewed)
                for data, row in zip(notes, page):
                    if row[0].id in findings:
                        data["revisions"][0]["publication"]["screening"] = findings[row[0].id]
            return {"notes": notes, "next_after": rows[limit - 1][0].id if len(rows) > limit else None,
                    **({"screening": screening} if screening != "all" else {})}

    @app.post("/api/notebook/notes/{note_id}/publication-reviews")
    def review_publication(note_id: UUID, body: ReviewInput, request: Request):
        throttle(request, "notebook-review", 120, 3600)
        values = body.model_dump(mode="json", exclude={"idempotency_key"})
        if not body.flag_author:
            values.pop('flag_author')  # Preserve historical review retry commitments.
            values.pop('flag_reason')
        elif body.decision not in {'changes_requested', 'declined'}:
            raise HTTPException(422, 'Flagging an author requires Request changes or Decline publication.')
        if body.flag_author and 'flag_reason' not in body.model_fields_set:
            values.pop('flag_reason')  # Allow receipts for pre-explanation flags to replay.
        if body.requested_at is None:
            values.pop('requested_at')
        if body.expected_draft_version is None:
            values.pop('expected_draft_version')
        _inspect(body.flag_reason)
        commitment = _hash({"note_id": str(note_id), **values})
        with db.transaction() as session:
            actor = account(request, session)
            if not protocol_proposals.is_reviewer(settings, actor):
                raise HTTPException(403, "A configured reviewer is required.")
            actor_id = actor.id
            author_id = session.scalar(select(NotebookNote.author_id).where(NotebookNote.id == str(note_id)))
            if author_id is None:
                raise HTTPException(404, "Submitted note revision not found.")
        with db.transaction(write=True) as session:
            # Match screening/account operations: users precede note/publication
            # locks. Stable peer order also prevents reciprocal reviewer flags
            # from waiting on each other's author foreign-key checks.
            for identifier in sorted({actor_id, author_id}):
                session.execute(select(User.id).where(User.id == identifier).with_for_update())
            user = account(request, session, True)
            if user.id != actor_id:
                raise HTTPException(403, "Your session changed. Refresh before reviewing.")
            if not protocol_proposals.is_reviewer(settings, user):
                raise HTTPException(403, "A configured reviewer is required.")
            note = session.scalar(select(NotebookNote).where(NotebookNote.id == str(note_id)).with_for_update())
            target = session.scalar(select(NotebookRevision).where(NotebookRevision.note_id == str(note_id),
                NotebookRevision.revision == body.revision))
            publication = session.scalar(select(NotebookPublication).where(
                NotebookPublication.revision_id == target.id).with_for_update()) if target else None
            if note is None or target is None or publication is None:
                raise HTTPException(404, "Submitted note revision not found.")
            self_review = note.author_id == user.id
            if self_review and body.flag_author:
                raise HTTPException(403, "A reviewer cannot flag their own account.")
            if self_review and not protocol_proposals.can_self_review(settings, user):
                raise HTTPException(403, "Ask a different configured reviewer to approve publication.")
            replay = session.scalar(select(NotebookPublication).where(NotebookPublication.reviewer_id == user.id,
                NotebookPublication.review_key == str(body.idempotency_key)))
            if replay:
                if replay.review_sha256 != commitment:
                    raise HTTPException(409, "This review identifier was already used for another decision.")
            else:
                notebook_author_withdrawal.ensure_active(session, note.id)
                if body.requested_at is not None and body.requested_at != publication.requested_at:
                    raise HTTPException(409, "This publication request changed. Refresh before recording a decision.")
                saved_version = session.get(notebook_review_drafts.PublicationReviewDraft, (publication.id, user.id))
                if body.expected_draft_version is not None and body.expected_draft_version != (saved_version.version if saved_version else 0):
                    raise HTTPException(409, "Your saved draft changed. Reload the note before recording a final decision.")
                if target.content_sha256 != body.content_sha256:
                    raise HTTPException(409, "The review must name the submitted revision's exact content hash.")
                if publication.decision is not None:
                    raise HTTPException(409, "This revision already has a publication decision. Review a newly submitted revision instead.")
                if publication_screening.superseded(session, target, settings):
                    raise HTTPException(409, "A newer revision is already published. Refresh the review queue.")
                if body.decision == 'approved':
                    from .notebook_link_policy import validate
                    validate(session, settings, target.content, author_id=note.author_id)
                publication.decision = body.decision
                admin_self = beta_access.admin_reviewing_own(settings, user, note.author_id)
                publication.decision_source = "admin_self" if admin_self else "human"
                publication.reviewer_id = user.id
                publication.reviewed_at = clock()
                publication.reason = body.reason
                publication.review_key = str(body.idempotency_key)
                publication.review_sha256 = commitment
                publication.test_only_self_review = self_review and not admin_self
                if body.flag_author:
                    publication_screening.record_author_flag(session, publication, target, user, publication.reviewed_at, body.flag_reason.strip())
                saved_draft = session.get(notebook_review_drafts.PublicationReviewDraft, (publication.id, user.id))
                if saved_draft is not None:
                    session.delete(saved_draft)
                session.flush()
            revisions = revision_window(session, visible(session, user, note.id, review=True), body.revision)
            return {"note": note_data(session, note, user, revisions, selected=body.revision)}
