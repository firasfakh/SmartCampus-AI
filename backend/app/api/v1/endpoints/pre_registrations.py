
from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import (
    get_current_user_payload,
    RoleChecker,
    UserRole,
)
from app.database.connection import get_db_session

from app.models.pre_registrations import PreRegistration
from app.models.catalog import AcademicProgram
from app.models.accounts import UserAccount
from app.models.responsible_assignments import ResponsibleAssignment
from app.models.required_document_types import (
    DocumentRequirementSet,
    RequiredDocumentType,
)
from app.models.candidate_documents import CandidateDocument


router = APIRouter()


# ============================================================
# SCHEMAS
# ============================================================

class PreRegistrationCreate(BaseModel):
    program_id: int = Field(gt=0)
    document_requirement_set_id: UUID


class PreRegistrationUpdate(BaseModel):
    program_id: int | None = Field(default=None, gt=0)
    document_requirement_set_id: UUID | None = None


class StatusUpdate(BaseModel):
    status: str
    reason: str | None = Field(default=None, max_length=2000)


# ============================================================
# SERIALIZATION
# ============================================================

def _serialize(row: PreRegistration) -> dict:
    return {
        "id": str(row.id),
        "candidate_id": str(row.candidate_id),
        "program_id": row.program_id,
        "document_requirement_set_id": str(
            row.document_requirement_set_id
        ),
        "status": row.status,
        "submitted_at": row.submitted_at,
        "treatment_started_at": row.treatment_started_at,
        "decision_at": row.decision_at,
        "decision_by_user_id": (
            str(row.decision_by_user_id)
            if row.decision_by_user_id else None
        ),
        "decision_reason": row.decision_reason,
    }


# ============================================================
# RESPONSIBLE ASSIGNMENT
# ============================================================

async def _get_responsible_institution_id(
    db: AsyncSession,
    payload: dict,
) -> int:
    """
    Récupérer l'établissement associé à l'affectation
    active du responsable académique.
    """

    assignment = await db.scalar(
        select(ResponsibleAssignment).where(
            ResponsibleAssignment.user_id == payload["user"].id,
            ResponsibleAssignment.role == payload["role"],
            ResponsibleAssignment.ended_at.is_(None),
        )
    )

    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Aucune affectation active à un établissement.",
        )

    return assignment.institution_id


async def _check_registration_institution_access(
    db: AsyncSession,
    row: PreRegistration,
    payload: dict,
) -> None:
    """
    Vérifier que le responsable académique consulte
    uniquement les dossiers de son établissement.
    """

    if payload["role"] != "responsable_academique":
        return

    institution_id = await _get_responsible_institution_id(
        db,
        payload,
    )

    program = await db.get(
        AcademicProgram,
        row.program_id,
    )

    if (
        program is None
        or program.institution_id != institution_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dossier introuvable.",
        )


# ============================================================
# OWNERSHIP
# ============================================================

async def _get_owned_registration(
    db: AsyncSession,
    registration_id: str,
    payload: dict,
):
    try:
        reg_uuid = UUID(registration_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dossier introuvable.",
        )

    row = await db.get(
        PreRegistration,
        reg_uuid,
    )

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dossier introuvable.",
        )

    role = payload["role"]

    # Un candidat ne peut consulter que son propre dossier.
    if (
        role == "candidate"
        and row.candidate_id != payload["user"].id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dossier introuvable.",
        )

    if role not in (
        "candidate",
        "responsable_academique",
        "admin",
        "direction",
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès refusé.",
        )

    # Contrôle supplémentaire pour les responsables académiques.
    await _check_registration_institution_access(
        db,
        row,
        payload,
    )

    return row


# ============================================================
# DOCUMENTS D'UN DOSSIER
# ============================================================

async def _get_registration_documents(
    db: AsyncSession,
    dossier: PreRegistration,
) -> list:
    """
    Récupérer les types de documents obligatoires
    et les fichiers déposés pour un dossier.
    """

    documents_query = (
        select(
            RequiredDocumentType,
            CandidateDocument,
        )
        .outerjoin(
            CandidateDocument,
            and_(
                CandidateDocument.required_document_type_id
                == RequiredDocumentType.id,
                CandidateDocument.pre_registration_id
                == dossier.id,
            ),
        )
        .where(
            RequiredDocumentType.requirement_set_id
            == dossier.document_requirement_set_id,
            RequiredDocumentType.is_active.is_(True),
        )
        .order_by(
            RequiredDocumentType.display_order
        )
    )

    document_rows = (
        await db.execute(documents_query)
    ).all()

    documents = []

    for requirement, document in document_rows:
        documents.append({
            "required_document_type_id": str(requirement.id),
            "code": requirement.code,
            "label": requirement.label,
            "description": requirement.description,
            "is_mandatory": requirement.is_mandatory,
            "allowed_mime_types": requirement.allowed_mime_types,
            "max_file_size_mb": requirement.max_file_size_mb,
            "document": (
                {
                    "id": str(document.id),
                    "original_filename": document.original_filename,
                    "mime_type": document.mime_type,
                    "file_size_bytes": document.file_size_bytes,
                    "status": document.status,
                    "uploaded_at": document.uploaded_at,
                    "review_comment": document.review_comment,
                }
                if document else None
            ),
        })

    return documents


# ============================================================
# CURRENT CANDIDATE REGISTRATION
# ============================================================

@router.get(
    "/current",
    summary="Récupérer le dossier du candidat connecté",
)
async def get_current_pre_registration(
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    if payload["role"] != "candidate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cette route est réservée aux candidats.",
        )

    candidate_id = payload["user"].id

    stmt = (
        select(PreRegistration)
        .where(
            PreRegistration.candidate_id == candidate_id,
            PreRegistration.status.in_(
                [
                    "draft",
                    "submitted",
                    "needs_info",
                    "under_review",
                ]
            ),
        )
        .options(
            selectinload(
                PreRegistration.program
            ).selectinload(
                AcademicProgram.institution
            ),
            selectinload(
                PreRegistration.candidate
            ),
        )
        .order_by(
            PreRegistration.created_at.desc()
        )
        .limit(1)
    )

    dossier = await db.scalar(stmt)

    if dossier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Aucun dossier actif trouvé pour ce candidat.",
        )

    documents = await _get_registration_documents(
        db,
        dossier,
    )

    candidate = dossier.candidate
    program = dossier.program

    uploaded_count = sum(
        1 for item in documents
        if item["document"] is not None
    )

    required_count = sum(
        1 for item in documents
        if item["is_mandatory"]
    )

    return {
        **_serialize(dossier),
        "candidate_name": (
            f"{candidate.first_name or ''} "
            f"{candidate.last_name or ''}"
        ).strip(),
        "candidate_email": payload["user"].email,
        "institution": (
            program.institution.institution_code
            if program.institution else None
        ),
        "program_name": program.program_name,
        "documents": documents,
        "documents_uploaded_count": uploaded_count,
        "documents_required_count": required_count,
    }


# ============================================================
# MANAGEMENT - LISTE DES DOSSIERS
# ============================================================

@router.get(
    "/management",
    summary="Lister les dossiers de préinscription de son établissement",
    dependencies=[
        Depends(
            RoleChecker([
                UserRole.RESPONSABLE,
                UserRole.ADMIN,
            ])
        )
    ],
)
async def list_pre_registrations_for_management(
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    role = payload["role"]

    # Le responsable académique est limité à son établissement.
    # L'administrateur conserve l'accès global.
    institution_id = None

    if role == "responsable_academique":
        institution_id = await _get_responsible_institution_id(
            db,
            payload,
        )

    stmt = (
        select(PreRegistration)
        .join(
            AcademicProgram,
            AcademicProgram.id == PreRegistration.program_id,
        )
        .where(
            PreRegistration.status.in_(
                [
                    "submitted",
                    "under_review",
                    "needs_info",
                ]
            )
        )
        .options(
            selectinload(
                PreRegistration.program
            ).selectinload(
                AcademicProgram.institution
            ),
            selectinload(
                PreRegistration.candidate
            ),
        )
        .order_by(
            PreRegistration.submitted_at.desc()
        )
    )

    if institution_id is not None:
        stmt = stmt.where(
            AcademicProgram.institution_id == institution_id
        )

    result = await db.execute(stmt)

    registrations = result.scalars().all()

    dossiers = []

    for dossier in registrations:
        candidate = dossier.candidate
        program = dossier.program

        candidate_account = await db.get(
            UserAccount,
            dossier.candidate_id,
        )

        documents = await _get_registration_documents(
            db,
            dossier,
        )

        dossiers.append({
            **_serialize(dossier),
            "candidate_name": (
                f"{candidate.first_name or ''} "
                f"{candidate.last_name or ''}"
            ).strip(),
            "candidate_email": (
                candidate_account.email
                if candidate_account else None
            ),
            "institution": (
                program.institution.institution_code
                if program.institution else None
            ),
            "program_name": program.program_name,
            "documents": documents,
            "documents_uploaded_count": sum(
                1 for item in documents
                if item["document"] is not None
            ),
            "documents_required_count": sum(
                1 for item in documents
                if item["is_mandatory"]
            ),
        })

    return {
        "total": len(dossiers),
        "items": dossiers,
    }


# ============================================================
# CREATE REGISTRATION
# ============================================================

@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    summary="Créer une préinscription",
)
async def create_pre_registration(
    body: PreRegistrationCreate,
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    if payload["role"] != "candidate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seul un candidat peut créer un dossier.",
        )

    program = await db.get(
        AcademicProgram,
        body.program_id,
    )

    if program is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Formation introuvable.",
        )

    requirement_set = await db.get(
        DocumentRequirementSet,
        body.document_requirement_set_id,
    )

    if requirement_set is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Référentiel de pièces introuvable.",
        )

    row = PreRegistration(
        candidate_id=payload["user"].id,
        program_id=body.program_id,
        document_requirement_set_id=body.document_requirement_set_id,
        status="draft",
    )

    db.add(row)

    await db.flush()

    return _serialize(row)


# ============================================================
# GET REGISTRATION BY ID
# ============================================================

@router.get(
    "/{registration_id}",
    summary="Consulter un dossier de préinscription",
)
async def get_pre_registration(
    registration_id: str,
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    row = await _get_owned_registration(
        db,
        registration_id,
        payload,
    )

    return _serialize(row)


# ============================================================
# UPDATE REGISTRATION
# ============================================================

@router.put(
    "/{registration_id}",
    summary="Modifier un dossier de préinscription",
)
async def update_pre_registration(
    registration_id: str,
    body: PreRegistrationUpdate,
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    row = await _get_owned_registration(
        db,
        registration_id,
        payload,
    )

    if payload["role"] != "candidate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Modification réservée au candidat propriétaire.",
        )

    if row.status != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seul un dossier brouillon peut être modifié.",
        )

    values = body.model_dump(exclude_unset=True)

    if any(value is None for value in values.values()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Les champs de rattachement ne peuvent pas être nuls.",
        )

    if "program_id" in values:
        program = await db.get(
            AcademicProgram,
            values["program_id"],
        )

        if program is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Formation introuvable.",
            )

    if "document_requirement_set_id" in values:
        requirement_set = await db.get(
            DocumentRequirementSet,
            values["document_requirement_set_id"],
        )

        if requirement_set is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Référentiel de pièces introuvable.",
            )

    for key, value in values.items():
        setattr(row, key, value)

    await db.flush()

    return _serialize(row)


# ============================================================
# SUBMIT REGISTRATION
# ============================================================

@router.post(
    "/{registration_id}/submit",
    summary="Soumettre un dossier de préinscription",
)
async def submit_pre_registration(
    registration_id: str,
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    row = await _get_owned_registration(
        db,
        registration_id,
        payload,
    )

    if payload["role"] != "candidate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Soumission réservée au candidat propriétaire.",
        )

    if row.status != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ce dossier ne peut plus être soumis.",
        )

    row.status = "submitted"
    row.submitted_at = datetime.now(timezone.utc)

    await db.flush()

    return _serialize(row)


# ============================================================
# UPDATE REGISTRATION STATUS
# ============================================================

@router.patch(
    "/{registration_id}/status",
    summary="Mettre à jour le statut d'un dossier",
    dependencies=[
        Depends(
            RoleChecker([
                UserRole.RESPONSABLE,
                UserRole.ADMIN,
            ])
        )
    ],
)
async def update_pre_registration_status(
    registration_id: str,
    body: StatusUpdate,
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db_session),
):
    allowed = {
        "needs_info",
        "under_review",
        "accepted",
        "rejected",
        "withdrawn",
    }

    if body.status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Statut non autorisé.",
        )

    row = await _get_owned_registration(
        db,
        registration_id,
        payload,
    )

    if row.status in (
        "accepted",
        "rejected",
        "withdrawn",
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Le dossier est dans un état terminal.",
        )

    now = datetime.now(timezone.utc)

    row.status = body.status

    if (
        body.status == "under_review"
        and row.treatment_started_at is None
    ):
        row.treatment_started_at = now

    if body.status in ("accepted", "rejected"):
        if (
            body.status == "rejected"
            and not (body.reason and body.reason.strip())
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Un motif est obligatoire pour un refus.",
            )

        row.decision_at = now
        row.decision_by_user_id = payload["user"].id
        row.decision_reason = (
            body.reason.strip()
            if body.reason
            else None
        )

    await db.flush()

    return _serialize(row)
