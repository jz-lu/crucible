"""Persist logical revision sizes without changing research history."""
import json

from alembic import op
import sqlalchemy as sa

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("notebook_revisions", sa.Column("storage_bytes", sa.Integer(), nullable=False, server_default="0"))
    connection = op.get_bind()
    revisions = sa.table("notebook_revisions", sa.column("id", sa.String),
        sa.column("content", sa.JSON), sa.column("source_revision", sa.JSON), sa.column("storage_bytes", sa.Integer))
    cursor = ""
    while True:
        rows = connection.execute(sa.select(revisions).where(revisions.c.id > cursor)
            .order_by(revisions.c.id).limit(100)).mappings().all()
        if not rows:
            break
        for row in rows:
            value = row["source_revision"] if row["source_revision"] is not None else row["content"]
            size = 256 + len(json.dumps(value, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False).encode("utf-8"))
            connection.execute(revisions.update().where(revisions.c.id == row["id"]).values(storage_bytes=size))
        cursor = rows[-1]["id"]


def downgrade():
    op.drop_column("notebook_revisions", "storage_bytes")
