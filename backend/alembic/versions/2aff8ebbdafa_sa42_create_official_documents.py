
"""sa42_create_official_documents

Revision ID: 2aff8ebbdafa
Revises: 26951df5d68c
Create Date: 2026-12-01 00:25:27.074309
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2aff8ebbdafa"
down_revision: Union[str, None] = "26951df5d68c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add a composite unique constraint to academic_programs.
    # Required by the composite foreign key below.
    op.create_unique_constraint(
        "uq_academic_programs_id_institution_id",
        "academic_programs",
        ["id", "institution_id"],
    )

    # 2. Create official documents metadata table.
    op.create_table(
        "official_documents",
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column("institution_id", sa.BigInteger(), nullable=False),
        sa.Column("program_id", sa.BigInteger(), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=False),
        sa.Column("updated_by_user_id", sa.UUID(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),

        sa.CheckConstraint(
            "category IN "
            "('programs', 'admission_conditions', 'faq', "
            "'procedures', 'brochures', 'institutional')",
            name="ck_official_documents_category",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_official_documents_status",
        ),

        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["user_accounts.id"],
            name="fk_official_documents_created_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["academic_institutions.id"],
            name="fk_official_documents_institution",
            ondelete="RESTRICT",
        ),

        # A program must belong to the same institution as the document.
        sa.ForeignKeyConstraint(
            ["program_id", "institution_id"],
            [
                "academic_programs.id",
                "academic_programs.institution_id",
            ],
            name="fk_official_documents_program_institution",
            ondelete="RESTRICT",
        ),

        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["user_accounts.id"],
            name="fk_official_documents_updated_by",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # 3. Create official documents indexes.
    op.create_index(
        "ix_official_documents_category",
        "official_documents",
        ["category"],
        unique=False,
    )

    op.create_index(
        "ix_official_documents_institution_status",
        "official_documents",
        ["institution_id", "status"],
        unique=False,
    )

    op.create_index(
        "ix_official_documents_program_id",
        "official_documents",
        ["program_id"],
        unique=False,
    )

    # 4. Create official document versions table.
    op.create_table(
        "official_document_versions",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=150), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),

        sa.CheckConstraint(
            "checksum_sha256 IS NULL OR "
            "checksum_sha256 ~ '^[0-9a-fA-F]{64}$'",
            name="ck_official_document_versions_checksum",
        ),
        sa.CheckConstraint(
            "file_size_bytes > 0",
            name="ck_official_document_versions_positive_size",
        ),
        sa.CheckConstraint(
            "version_number > 0",
            name="ck_official_document_versions_positive_number",
        ),

        sa.ForeignKeyConstraint(
            ["document_id"],
            ["official_documents.id"],
            name="fk_official_document_versions_document",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user_id"],
            ["user_accounts.id"],
            name="fk_official_document_versions_uploaded_by",
            ondelete="RESTRICT",
        ),

        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "version_number",
            name="uq_official_document_versions_number",
        ),
    )

    # 5. Create official document versions indexes.
    op.create_index(
        "ix_official_document_versions_document_id",
        "official_document_versions",
        ["document_id"],
        unique=False,
    )

    op.create_index(
        "uq_official_document_versions_storage_key",
        "official_document_versions",
        ["storage_key"],
        unique=True,
    )


def downgrade() -> None:
    # 1. Drop official document versions indexes and table.
    op.drop_index(
        "uq_official_document_versions_storage_key",
        table_name="official_document_versions",
    )

    op.drop_index(
        "ix_official_document_versions_document_id",
        table_name="official_document_versions",
    )

    op.drop_table("official_document_versions")

    # 2. Drop official documents indexes and table.
    op.drop_index(
        "ix_official_documents_program_id",
        table_name="official_documents",
    )

    op.drop_index(
        "ix_official_documents_institution_status",
        table_name="official_documents",
    )

    op.drop_index(
        "ix_official_documents_category",
        table_name="official_documents",
    )

    op.drop_table("official_documents")

    # 3. Remove the composite unique constraint.
    op.drop_constraint(
        "uq_academic_programs_id_institution_id",
        "academic_programs",
        type_="unique",
    )
