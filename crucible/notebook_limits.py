"""Account storage and bounded notebook transfers are separate contracts."""

ACCOUNT_BYTES = 256 * 1024 * 1024
WORKSPACE_BYTES = 2 * 1024 * 1024
# Trusted release-owned history, never participant JSON imports or uploads.
CURATED_BYTES = 16 * 1024 * 1024
# PostgreSQL's revision representation, not a practical history quota.
REVISION_MAX = 2_147_483_647
DETAIL_REVISIONS = 4
HISTORY_PAGE_SIZE = 50
REVISION_OVERHEAD = 256
NOTE_OVERHEAD = 512


def revision_storage_bytes(content, source_revision=None):
    """Logical UTF-8 research payload plus a fixed revision metadata allowance.

    Imported provenance already contains the content: count that retained
    logical record once. Database duplication/indexes belong to operating costs.
    """
    import json
    value = source_revision if source_revision is not None else content
    return REVISION_OVERHEAD + len(json.dumps(value, sort_keys=True,
        separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8"))


def storage_default(context):
    values = context.get_current_parameters()
    return revision_storage_bytes(values["content"], values.get("source_revision"))
