
"""SQLAlchemy models for official institutional documents."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID as PyUUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDMixin


OFFICIAL_DOCUMENT_CATEGORIES = (
    "programs",
    "admission_conditions",
    "faq",
    "procedures",
    "brochures",
    "institutional",
)

OFFICIAL_DOCUMENT_STATUSES = (
    "draft",
    "published",
    "archived",
)


class OfficialDocument(UUIDMixin, TimestampMixin, Base):
    """Official document metadata belonging to an institution."""

    __tablename__ = "official_documents"

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="draft",
        server_default=text("'draft'"),
    )

    institution_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "academic_institutions.id",
            name="fk_official_documents_institution",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    # Nullable: a document can concern an entire institution,
    # without being linked to a specific academic program.
    program_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    created_by_user_id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_accounts.id",
            name="fk_official_documents_created_by",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    updated_by_user_id: Mapped[PyUUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_accounts.id",
            name="fk_official_documents_updated_by",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "category IN "
            "('programs', 'admission_conditions', 'faq', "
            "'procedures', 'brochures', 'institutional')",
            name="ck_official_documents_category",
        ),
        CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_official_documents_status",
        ),
        ForeignKeyConstraint(
            ["program_id", "institution_id"],
            [
                "academic_programs.id",
                "academic_programs.institution_id",
            ],
            name="fk_official_documents_program_institution",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_official_documents_institution_status",
            "institution_id",
            "status",
        ),
        Index(
            "ix_official_documents_category",
            "category",
        ),
        Index(
            "ix_official_documents_program_id",
            "program_id",
        ),
    )

    institution: Mapped["AcademicInstitution"] = relationship(
        "AcademicInstitution",
        foreign_keys=[institution_id],
    )

    program: Mapped["AcademicProgram | None"] = relationship(
    "AcademicProgram",
    primaryjoin=(
        "and_("
        "OfficialDocument.program_id == AcademicProgram.id, "
        "OfficialDocument.institution_id == AcademicProgram.institution_id"
        ")"
    ),
    foreign_keys="[OfficialDocument.program_id]",
    viewonly=True,
    )

    created_by: Mapped["UserAccount"] = relationship(
        "UserAccount",
        foreign_keys=[created_by_user_id],
    )

    updated_by: Mapped["UserAccount | None"] = relationship(
        "UserAccount",
        foreign_keys=[updated_by_user_id],
    )

    versions: Mapped[list["OfficialDocumentVersion"]] = relationship(
        "OfficialDocumentVersion",
        back_populates="document",
        order_by="OfficialDocumentVersion.version_number",
    )


class OfficialDocumentVersion(UUIDMixin, Base):
    """Immutable physical version of an official document."""

    __tablename__ = "official_document_versions"

    document_id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "official_documents.id",
            name="fk_official_document_versions_document",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    storage_key: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    mime_type: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    file_size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    checksum_sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    uploaded_by_user_id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_accounts.id",
            name="fk_official_document_versions_uploaded_by",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "version_number",
            name="uq_official_document_versions_number",
        ),
        CheckConstraint(
            "version_number > 0",
            name="ck_official_document_versions_positive_number",
        ),
        CheckConstraint(
            "file_size_bytes > 0",
            name="ck_official_document_versions_positive_size",
        ),
        CheckConstraint(
            "checksum_sha256 IS NULL OR "
            "checksum_sha256 ~ '^[0-9a-fA-F]{64}$'",
            name="ck_official_document_versions_checksum",
        ),
        Index(
            "uq_official_document_versions_storage_key",
            "storage_key",
            unique=True,
        ),
        Index(
            "ix_official_document_versions_document_id",
            "document_id",
        ),
    )

    document: Mapped["OfficialDocument"] = relationship(
        "OfficialDocument",
        back_populates="versions",
    )

    uploaded_by: Mapped["UserAccount"] = relationship(
        "UserAccount",
        foreign_keys=[uploaded_by_user_id],
    )


# Import mapped classes for SQLAlchemy relationship resolution.
from app.models.accounts import UserAccount  # noqa: E402,F401
from app.models.catalog import (  # noqa: E402,F401
    AcademicInstitution,
    AcademicProgram,
)
