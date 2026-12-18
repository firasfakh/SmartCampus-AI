
"""Pydantic schemas for official institutional documents."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# ============================================================
# COMMON TYPES
# ============================================================

PositiveId = Annotated[int, Field(gt=0)]
DocumentTitle = Annotated[str, Field(min_length=1, max_length=255)]


class _Input(BaseModel):
    """Base class for input schemas."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )


class _Output(BaseModel):
    """Base class for response schemas."""

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# ENUMS
# ============================================================

class OfficialDocumentCategory(str, Enum):
    PROGRAMS = "programs"
    ADMISSION_CONDITIONS = "admission_conditions"
    FAQ = "faq"
    PROCEDURES = "procedures"
    BROCHURES = "brochures"
    INSTITUTIONAL = "institutional"


class OfficialDocumentStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


# ============================================================
# CREATE
# ============================================================

class OfficialDocumentCreate(_Input):
    """Metadata required to create an official document."""

    title: DocumentTitle

    description: str | None = None

    category: OfficialDocumentCategory

    institution_id: PositiveId

    program_id: PositiveId | None = None


# ============================================================
# UPDATE
# ============================================================

class OfficialDocumentUpdate(_Input):
    """Metadata that can be modified without changing document ownership."""

    title: DocumentTitle | None = None

    description: str | None = None

    category: OfficialDocumentCategory | None = None

    program_id: PositiveId | None = None


# ============================================================
# VERSION RESPONSE
# ============================================================

class OfficialDocumentVersionResponse(_Output):
    """Metadata of one immutable physical document version."""

    id: UUID

    document_id: UUID

    version_number: int

    original_filename: str

    mime_type: str

    file_size_bytes: int

    checksum_sha256: str | None = None

    uploaded_by_user_id: UUID

    uploaded_at: datetime


# ============================================================
# DOCUMENT RESPONSE
# ============================================================

class OfficialDocumentResponse(_Output):
    """Complete metadata of an official institutional document."""

    id: UUID

    title: str

    description: str | None = None

    category: OfficialDocumentCategory

    status: OfficialDocumentStatus

    institution_id: int

    program_id: int | None = None

    created_by_user_id: UUID

    updated_by_user_id: UUID | None = None

    published_at: datetime | None = None

    created_at: datetime

    updated_at: datetime

    versions: list[OfficialDocumentVersionResponse] = Field(
        default_factory=list
    )


# ============================================================
# PUBLIC DOCUMENT RESPONSE
# ============================================================

class OfficialDocumentPublicResponse(_Output):
    """Information exposed to users consulting published documents."""

    id: UUID

    title: str

    description: str | None = None

    category: OfficialDocumentCategory

    institution_id: int

    program_id: int | None = None

    published_at: datetime | None = None

    versions: list[OfficialDocumentVersionResponse] = Field(
        default_factory=list
    )


# ============================================================
# TEXT EXTRACTION RESPONSE (SA-44)
# ============================================================

class OfficialDocumentExtractedPage(_Output):
    """Per-page extraction detail preserving page order and provenance."""

    page: int

    source: Literal["native", "ocr", "empty"]

    ocr_attempted: bool = False

    text: str

    ocr_confidence: float | None = None

    word_count: int | None = None

    warnings: list[str] = Field(default_factory=list)


class OfficialDocumentTextExtractionResponse(_Output):
    """Extracted text and diagnostic metadata for one document version."""

    document_id: UUID

    version_id: UUID

    filename: str

    status: Literal["success", "empty", "partial"]

    text: str

    page_count: int | None = None

    warnings: list[str] = Field(default_factory=list)

    extraction_method: Literal["native", "ocr", "hybrid"] = "native"

    ocr_used: bool = False

    ocr_pages: list[int] = Field(default_factory=list)

    ocr_attempted_pages: list[int] = Field(default_factory=list)

    ocr_confidence: float | None = None

    pages: list[OfficialDocumentExtractedPage] = Field(default_factory=list)
