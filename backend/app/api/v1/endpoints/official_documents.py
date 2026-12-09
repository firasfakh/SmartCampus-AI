
"""API endpoints for official institutional documents."""

from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_user_payload
from app.database.connection import get_db_session

from app.models.official_documents import (
    OfficialDocument,
    OfficialDocumentVersion,
)

from app.schemas.official_documents import (
    OfficialDocumentCreate,
    OfficialDocumentUpdate,
    OfficialDocumentResponse,
    OfficialDocumentPublicResponse,
    OfficialDocumentVersionResponse,
    OfficialDocumentCategory,
)

from app.services import official_documents as service


router = APIRouter()


# =========================================================
# PUBLIC ENDPOINTS
# =========================================================

@router.get(
    "/",
    response_model=list[OfficialDocumentPublicResponse],
    summary="Consulter les documents officiels publiés",
)
async def list_public_documents(
    institution_id: int | None = Query(default=None, gt=0),
    program_id: int | None = Query(default=None, gt=0),
    category: OfficialDocumentCategory | None = None,
    db: AsyncSession = Depends(get_db_session),
):
    """Public access. Only published documents are returned."""

    return await service.list_published_documents(
        db=db,
        institution_id=institution_id,
        program_id=program_id,
        category=category.value if category else None,
    )


@router.get(
    "/public/{document_id}",
    response_model=OfficialDocumentPublicResponse,
    summary="Consulter un document officiel publié",
)
async def get_public_document(
    document_id: UUID,
    db: AsyncSession = Depends(get_db_session),
):
    """Retrieve a published document without authentication."""

    document = await service.get_document(
        db,
        document_id,
    )

    if document.status != "published":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document officiel introuvable.",
        )

    return document


@router.get(
    "/public/{document_id}/versions/{version_id}/download",
    summary="Télécharger une version publique",
)
async def download_public_version(
    document_id: UUID,
    version_id: UUID,
    db: AsyncSession = Depends(get_db_session),
):
    """Download a version belonging to a published document."""

    document = await service.get_document(
        db,
        document_id,
    )

    if document.status != "published":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document officiel introuvable.",
        )

    version = await db.scalar(
        select(OfficialDocumentVersion).where(
            OfficialDocumentVersion.id == version_id,
            OfficialDocumentVersion.document_id == document_id,
        )
    )

    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version introuvable.",
        )

    file_path = service.get_version_file_path(version)

    return FileResponse(
        path=file_path,
        media_type=version.mime_type,
        filename=version.original_filename,
    )


# =========================================================
# MANAGEMENT ENDPOINTS
# =========================================================

@router.get(
    "/manage",
    response_model=list[OfficialDocumentResponse],
    summary="Consulter les documents à gérer",
)
async def list_managed_documents(
    institution_id: int | None = Query(default=None, gt=0),
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """List documents accessible to the current manager."""

    assigned_institution_id = (
        await service.get_manager_institution_id(
            db,
            payload,
        )
    )

    if (
        assigned_institution_id is not None
        and institution_id is not None
        and institution_id != assigned_institution_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Vous ne pouvez pas consulter cet établissement.",
        )

    selected_institution_id = (
        assigned_institution_id
        if assigned_institution_id is not None
        else institution_id
    )

    query = (
        select(OfficialDocument)
        .options(selectinload(OfficialDocument.versions))
    )

    if selected_institution_id is not None:
        query = query.where(
            OfficialDocument.institution_id == selected_institution_id
        )

    query = query.order_by(
        OfficialDocument.updated_at.desc()
    )

    result = await db.scalars(query)

    return list(result.all())


@router.post(
    "/",
    response_model=OfficialDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Créer un document officiel",
)
async def create_official_document(
    body: OfficialDocumentCreate,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Create a document in draft status."""

    document = await service.create_document(
        db=db,
        data=body,
        payload=payload,
    )

    return await service.get_document(
        db,
        document.id,
    )


@router.get(
    "/{document_id}",
    response_model=OfficialDocumentResponse,
    summary="Consulter un document géré",
)
async def get_managed_document(
    document_id: UUID,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Retrieve a document after checking management permissions."""

    return await service.get_managed_document(
        db,
        document_id,
        payload,
    )


@router.patch(
    "/{document_id}",
    response_model=OfficialDocumentResponse,
    summary="Modifier les informations d'un document",
)
async def update_official_document(
    document_id: UUID,
    body: OfficialDocumentUpdate,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Update document metadata."""

    document = await service.get_managed_document(
        db,
        document_id,
        payload,
    )

    updates = body.model_dump(exclude_unset=True)

    await service.update_document(
        db=db,
        document=document,
        updates=updates,
        payload=payload,
    )

    return await service.get_document(
        db,
        document_id,
    )


# =========================================================
# VERSION MANAGEMENT
# =========================================================

@router.post(
    "/{document_id}/versions",
    response_model=OfficialDocumentVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ajouter une nouvelle version",
)
async def upload_official_document_version(
    document_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Upload a new version of an official document."""

    document = await service.get_managed_document(
        db,
        document_id,
        payload,
    )

    return await service.upload_document_version(
        db=db,
        document=document,
        file=file,
        payload=payload,
    )


@router.get(
    "/{document_id}/versions/{version_id}/download",
    summary="Télécharger une version d'un document géré",
)
async def download_managed_version(
    document_id: UUID,
    version_id: UUID,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Download a version after checking document management permissions."""

    await service.get_managed_document(
        db,
        document_id,
        payload,
    )

    version = await db.scalar(
        select(OfficialDocumentVersion).where(
            OfficialDocumentVersion.id == version_id,
            OfficialDocumentVersion.document_id == document_id,
        )
    )

    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version introuvable.",
        )

    file_path = service.get_version_file_path(version)

    return FileResponse(
        path=file_path,
        media_type=version.mime_type,
        filename=version.original_filename,
    )


# =========================================================
# PUBLICATION
# =========================================================

@router.post(
    "/{document_id}/publish",
    response_model=OfficialDocumentResponse,
    summary="Publier un document officiel",
)
async def publish_official_document(
    document_id: UUID,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Publish a document."""

    document = await service.get_managed_document(
        db,
        document_id,
        payload,
    )

    await service.publish_document(
        db=db,
        document=document,
        payload=payload,
    )

    return await service.get_document(
        db,
        document_id,
    )


# =========================================================
# ARCHIVING
# =========================================================

@router.post(
    "/{document_id}/archive",
    response_model=OfficialDocumentResponse,
    summary="Archiver un document officiel",
)
async def archive_official_document(
    document_id: UUID,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Archive a document without deleting its versions."""

    document = await service.get_managed_document(
        db,
        document_id,
        payload,
    )

    await service.archive_document(
        db=db,
        document=document,
        payload=payload,
    )

    return await service.get_document(
        db,
        document_id,
    )


# =========================================================
# PERMANENT DELETION
# =========================================================

@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer définitivement un document officiel",
)
async def delete_official_document(
    document_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
    payload: dict = Depends(get_current_user_payload),
):
    """Permanently delete an archived or draft document. Admin only."""

    file_paths = await service.delete_document(
        db=db,
        document_id=document_id,
        payload=payload,
    )

    # Delete physical files after the response.
    for file_path in file_paths:
        background_tasks.add_task(
            service.delete_stored_file,
            str(file_path),
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)
