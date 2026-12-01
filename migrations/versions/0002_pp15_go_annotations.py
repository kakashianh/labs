"""Add authoritative accession resolution and GO annotation storage (PP-15)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_pp15_go_annotations"
down_revision = "0001_initial_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "protein_id_mappings",
        sa.Column("canonical_accession", sa.String(64), nullable=True),
    )
    op.create_index(
        "ix_protein_mappings_canonical_accession",
        "protein_id_mappings",
        ["canonical_accession"],
    )
    op.create_table(
        "go_annotations",
        sa.Column("annotation_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "protein_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("proteins.protein_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("term_id", sa.String(16), nullable=False),
        sa.Column("aspect", sa.String(1), nullable=False),
        sa.Column("evidence_code", sa.String(8), nullable=False),
        sa.Column("qualifier", sa.String(80)),
        sa.Column("reference", sa.String(255)),
        sa.Column("annotation_source", sa.String(80), nullable=False),
        sa.Column("source_version", sa.String(100), nullable=False),
        sa.Column(
            "annotation_metadata",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("aspect IN ('F','P','C')", name="ck_go_annotation_aspect"),
        sa.UniqueConstraint(
            "protein_id",
            "term_id",
            "evidence_code",
            "reference",
            "qualifier",
            "source_version",
            name="uq_go_annotation_observation",
        ),
    )
    op.create_index("ix_go_annotations_protein_id", "go_annotations", ["protein_id"])
    op.create_index("ix_go_annotations_term_id", "go_annotations", ["term_id"])


def downgrade() -> None:
    op.drop_table("go_annotations")
    op.drop_index("ix_protein_mappings_canonical_accession", table_name="protein_id_mappings")
    op.drop_column("protein_id_mappings", "canonical_accession")
