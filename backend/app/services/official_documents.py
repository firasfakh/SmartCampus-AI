
"""Business logic for official institutional documents."""

import hashlib
from pathlib import Path
from uuid import UUID, uuid4
from datetime import datetime, timezone

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.catalog import AcademicInstitution, AcademicProgram
from app.models.official_documents import (
    OfficialDocument,
    OfficialDocumentVersion,
)
from app.models.responsible_assignments import ResponsibleAssignment


# =========================================================
# CONSTANTS
# =========================================================

ALLOWED_OFFICIAL_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "image/jpeg",
    "image/png",
}


# =========================================================
# PERMISSIONS
# =========================================================

async def get_manager_institution_id(
    db: AsyncSession,
    payload: dict,
) -> int | None:
    """Return the institution assigned to a responsible academic.

    Admin can manage all institutions and therefore returns None.
    """

    role = payload["role"]

    if role == "admin":
        return None

    if role != "responsable_academique":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Vous n'êtes pas autorisé à gérer les documents officiels.",
        )

    assignment = await db.scalar(
        select(ResponsibleAssignment).where(
            ResponsibleAssignment.user_id == payload["user"].id,
            ResponsibleAssignment.role == "responsable_academique",
            ResponsibleAssignment.ended_at.is_(None),
        )
    )

    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Aucun établissement ne vous est attribué.",
        )

    return assignment.institution_id


async def ensure_institution_access(
    db: AsyncSession,
    payload: dict,
    institution_id: int,
) -> None:
    """Ensure that the current manager can access an institution."""

    assigned_institution_id = await get_manager_institution_id(
        db,
        payload,
    )

    if (
        assigned_institution_id is not None
        and assigned_institution_id != institution_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Vous ne pouvez pas gérer les documents de cet établissement.",
        )


# =========================================================
# CATALOG VALIDATION
# =========================================================

async def validate_institution(
    db: AsyncSession,
    institution_id: int,
) -> AcademicInstitution:
    """Check that an institution exists."""

    institution = await db.get(
        AcademicInstitution,
        institution_id,
    )

    if institution is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Établissement introuvable.",
        )

    return institution


async def validate_program(
    db: AsyncSession,
    program_id: int | None,
    institution_id: int,
) -> AcademicProgram | None:
    """Check that a program belongs to the specified institution."""

    if program_id is None:
        return None

    program = await db.scalar(
        select(AcademicProgram).where(
            AcademicProgram.id == program_id,
            AcademicProgram.institution_id == institution_id,
        )
    )

    if program is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Le programme sélectionné n'existe pas "
                "ou n'appartient pas à cet établissement."
            ),
        )

    return program


# =========================================================
# DOCUMENT RETRIEVAL
# =========================================================

async def get_document(
    db: AsyncSession,
    document_id: UUID,
) -> OfficialDocument:
    """Retrieve a document with its versions."""

    document = await db.scalar(
        select(OfficialDocument)
        .options(selectinload(OfficialDocument.versions))
        .where(OfficialDocument.id == document_id)
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document officiel introuvable.",
        )

    return document


async def get_managed_document(
    db: AsyncSession,
    document_id: UUID,
    payload: dict,
) -> OfficialDocument:
    """Retrieve a document after checking management permissions."""

    document = await get_document(db, document_id)

    await ensure_institution_access(
        db,
        payload,
        document.institution_id,
    )

    return document


# =========================================================
# DOCUMENT CREATION
# =========================================================

async def create_document(
    db: AsyncSession,
    data,
    payload: dict,
) -> OfficialDocument:
    """Create a new official document in draft status."""

    await ensure_institution_access(
        db,
        payload,
        data.institution_id,
    )

    await validate_institution(
        db,
        data.institution_id,
    )

    await validate_program(
        db,
        data.program_id,
        data.institution_id,
    )

    document = OfficialDocument(
        title=data.title,
        description=data.description,
        category=data.category.value,
        status="draft",
        institution_id=data.institution_id,
        program_id=data.program_id,
        created_by_user_id=payload["user"].id,
    )

    db.add(document)
    await db.flush()

    return document


# =========================================================
# DOCUMENT UPDATE
# =========================================================

async def update_document(
    db: AsyncSession,
    document: OfficialDocument,
    updates: dict,
    payload: dict,
) -> OfficialDocument:
    """Update metadata of a document that is not archived."""

    if document.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Un document archivé ne peut pas être modifié.",
        )

    if "title" in updates:
        if updates["title"] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Le titre ne peut pas être vide.",
            )

        document.title = updates["title"]

    if "description" in updates:
        document.description = updates["description"]

    if "category" in updates:
        if updates["category"] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="La catégorie ne peut pas être vide.",
            )

        document.category = updates["category"].value

    if "program_id" in updates:
        await validate_program(
            db,
            updates["program_id"],
            document.institution_id,
        )

        document.program_id = updates["program_id"]

    document.updated_by_user_id = payload["user"].id

    await db.flush()

    return document


# =========================================================
# FILE UPLOAD AND VERSION MANAGEMENT
# =========================================================

async def upload_document_version(
    db: AsyncSession,
    document: OfficialDocument,
    file: UploadFile,
    payload: dict,
) -> OfficialDocumentVersion:
    """Upload a new immutable version of an official document."""

    if document.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Impossible d'ajouter une version à un document archivé.",
        )

    mime_type = (file.content_type or "").split(";")[0].strip().lower()

    if mime_type not in ALLOWED_OFFICIAL_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Seuls les fichiers PDF, DOCX, JPEG et PNG sont autorisés.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    content = await file.read(max_bytes + 1)

    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le fichier est vide.",
        )

    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"La taille maximale autorisée est de "
                f"{settings.MAX_UPLOAD_SIZE_MB} Mo."
            ),
        )

    # Lock the document row to reduce concurrent version-number conflicts.
    locked_document = await db.scalar(
        select(OfficialDocument)
        .where(OfficialDocument.id == document.id)
        .with_for_update()
    )

    if locked_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document officiel introuvable.",
        )

    if locked_document.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Impossible d'ajouter une version à un document archivé.",
        )

    existing_version_number = await db.scalar(
        select(OfficialDocumentVersion.version_number)
        .where(
            OfficialDocumentVersion.document_id == locked_document.id
        )
        .order_by(
            OfficialDocumentVersion.version_number.desc()
        )
        .limit(1)
    )

    next_version_number = (existing_version_number or 0) + 1

    storage_dir = Path(settings.UPLOAD_DIR).resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)

    storage_key = uuid4().hex
    target_path = storage_dir / storage_key

    checksum = hashlib.sha256(content).hexdigest()

    original_filename = Path(
        file.filename or "document"
    ).name[:255]

    try:
        target_path.write_bytes(content)

        version = OfficialDocumentVersion(
            document_id=locked_document.id,
            version_number=next_version_number,
            storage_key=storage_key,
            original_filename=original_filename,
            mime_type=mime_type,
            file_size_bytes=len(content),
            checksum_sha256=checksum,
            uploaded_by_user_id=payload["user"].id,
        )

        db.add(version)
        await db.flush()

    except Exception:
        target_path.unlink(missing_ok=True)
        raise

    return version


# =========================================================
# FILE PATH VALIDATION
# =========================================================

def get_version_file_path(
    version: OfficialDocumentVersion,
) -> Path:
    """Return a safe physical path for a stored document version."""

    storage_dir = Path(settings.UPLOAD_DIR).resolve()
    file_path = (storage_dir / version.storage_key).resolve()

    if file_path.parent != storage_dir or not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fichier physique introuvable.",
        )

    return file_path


# =========================================================
# DOCUMENT PUBLICATION
# =========================================================

async def publish_document(
    db: AsyncSession,
    document: OfficialDocument,
    payload: dict,
) -> OfficialDocument:
    """Publish a document after checking that it has at least one version."""

    if document.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Un document archivé ne peut pas être publié.",
        )

    versions_count = await db.scalar(
        select(OfficialDocumentVersion.id)
        .where(
            OfficialDocumentVersion.document_id == document.id
        )
        .limit(1)
    )

    if versions_count is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ajoutez au moins un fichier avant de publier le document.",
        )

    document.status = "published"
    document.published_at = datetime.now(timezone.utc)
    document.updated_by_user_id = payload["user"].id

    await db.flush()

    return document


# =========================================================
# DOCUMENT ARCHIVING
# =========================================================

async def archive_document(
    db: AsyncSession,
    document: OfficialDocument,
    payload: dict,
) -> OfficialDocument:
    """Archive a document without deleting its versions."""

    if document.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ce document est déjà archivé.",
        )

    document.status = "archived"
    document.updated_by_user_id = payload["user"].id

    await db.flush()

    return document


# =========================================================
# PUBLIC DOCUMENT LISTING
# =========================================================

async def list_published_documents(
    db: AsyncSession,
    institution_id: int | None = None,
    program_id: int | None = None,
    category: str | None = None,
) -> list[OfficialDocument]:
    """List published documents available to everyone."""

    query = (
        select(OfficialDocument)
        .options(selectinload(OfficialDocument.versions))
        .where(OfficialDocument.status == "published")
    )

    if institution_id is not None:
        query = query.where(
            OfficialDocument.institution_id == institution_id
        )

    if program_id is not None:
        query = query.where(
            or_(
                OfficialDocument.program_id == program_id,
                OfficialDocument.program_id.is_(None),
            )
        )

    if category is not None:
        query = query.where(
            OfficialDocument.category == category
        )

    query = query.order_by(
        OfficialDocument.published_at.desc()
    )

    result = await db.scalars(query)

    return list(result.all())


# =========================================================
# PERMANENT DOCUMENT DELETION
# =========================================================

async def delete_document(
    db: AsyncSession,
    document_id: UUID,
    payload: dict,
) -> list[Path]:
    """
    Permanently delete an official document.
    Only administrators are allowed.
    Returns physical file paths to delete after DB commit.
    """

    if payload["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seul un administrateur peut supprimer définitivement un document.",
        )

    document = await get_document(db, document_id)

    if document.status == "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Veuillez archiver le document avant de le supprimer définitivement.",
        )

    file_paths = []

    for version in document.versions:
        try:
            file_paths.append(get_version_file_path(version))
        except HTTPException:
            # A physical file may already be missing.
            pass

    # Delete version records and the document record.
    for version in document.versions:
        await db.delete(version)

    await db.delete(document)
    await db.flush()

    return file_paths


def delete_stored_file(file_path: str) -> None:
    """Delete a physical file after the database transaction succeeds."""

    Path(file_path).unlink(missing_ok=True)
