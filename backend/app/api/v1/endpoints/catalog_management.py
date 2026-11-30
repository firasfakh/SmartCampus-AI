"""
SmartCampus AI — Gestion du catalogue (SA-20 / SA-21).

Complète `catalog.py` (formations, lecture publique) sans le dupliquer :

SA-20 — structure pédagogique et admission
    /catalog/specializations          spécialités d'une formation
    /catalog/curricula                programmes pédagogiques d'une spécialité
    /catalog/semesters                semestres d'un programme pédagogique
    /catalog/modules                  modules d'un semestre
    /catalog/subjects                 matières d'un module
    /catalog/admission-requirements   conditions d'admission d'une formation

SA-21 — tarifs
    /catalog/fees/manage              liste de gestion (tous statuts)
    /catalog/fees/{id}                détail (public si publié et valide)
    POST/PATCH/DELETE /catalog/fees…  et PATCH /catalog/fees/{id}/status

Lecture : publique (la structure pédagogique et les conditions d'admission n'ont
pas de statut de publication). Les tarifs non publiés ou hors validité ne sont
jamais exposés publiquement.

Écriture : administrateur (tous établissements) ou responsable académique,
limité à SON établissement. L'établissement est déterminé en remontant toute la
chaîne des relations (matière → … → formation → établissement), et un Update ne
peut pas changer le parent d'une ressource.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.catalog import _assert_can_edit, _editor_institution_id, _fee_dict
from app.core.security import RoleChecker, UserRole, get_optional_current_user
from app.database.connection import get_db_session
from app.models.catalog import (
    AcademicInstitution,
    AcademicProgram,
    AdmissionRequirement,
    Curriculum,
    Module,
    ProgramFee,
    Semester,
    Specialization,
    Subject,
)
from app.schemas.catalog import (
    AdmissionRequirementCreate,
    AdmissionRequirementResponse,
    AdmissionRequirementUpdate,
    CurriculumCreate,
    CurriculumResponse,
    CurriculumUpdate,
    FeeStatus,
    FeeStatusUpdate,
    ModuleCreate,
    ModuleResponse,
    ModuleUpdate,
    ProgramFeeCreate,
    ProgramFeeResponse,
    ProgramFeeUpdate,
    SemesterCreate,
    SemesterResponse,
    SemesterUpdate,
    SpecializationCreate,
    SpecializationResponse,
    SpecializationUpdate,
    SubjectCreate,
    SubjectResponse,
    SubjectUpdate,
    check_admission_content,
    check_fee_consistency,
    check_publishable,
    schedule_to_json,
)
from app.services.catalog_rules import (
    is_fee_visible,
    join_to_institution,
    load_with_institution,
    visible_fee_clause,
)

router = APIRouter()
catalog_editor = Depends(RoleChecker([UserRole.RESPONSABLE, UserRole.ADMIN]))

LIMIT = Query(default=200, ge=1, le=500)
OFFSET = Query(default=0, ge=0)
INSTITUTION = Query(default=None, max_length=30, description="Code établissement : IIT ou ISB")


# ================================================================== utilitaires


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, message)


def _validation_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())
    return str(exc)


async def _load(db: AsyncSession, model: type, object_id: int, label: str):
    obj, institution_id = await load_with_institution(db, model, object_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} introuvable.")
    return obj, institution_id


async def _load_for_edit(db: AsyncSession, payload: dict, model: type, object_id: int, label: str):
    """Charger une ressource (ou un parent) et vérifier que l'utilisateur peut la modifier."""
    obj, institution_id = await _load(db, model, object_id, label)
    await _assert_can_edit(db, payload, institution_id)
    return obj


async def _save(db: AsyncSession, obj, conflict: str) -> None:
    """Flush dans un point de sauvegarde (violation d'unicité/clé -> 409), puis relecture
    de l'objet pour renvoyer les valeurs telles que stockées (décimales normalisées)."""
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, conflict)
    await db.refresh(obj)


async def _delete(db: AsyncSession, obj, conflict: str) -> None:
    try:
        async with db.begin_nested():
            await db.delete(obj)
            await db.flush()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, conflict)


async def _ensure_no_children(db: AsyncSession, child_fk, parent_id: int, message: str) -> None:
    count = await db.scalar(select(func.count()).where(child_fk == parent_id))
    if count:
        raise HTTPException(status.HTTP_409_CONFLICT, message.format(n=count))


def _apply(obj, values: dict, required: tuple[str, ...] = ()) -> None:
    for key in required:
        if key in values and values[key] is None:
            raise _unprocessable(f"Le champ « {key} » ne peut pas être vide.")
    for key, value in values.items():
        setattr(obj, key, value)


def _institution_filter(stmt, model: type, institution: Optional[str]):
    if institution and institution.strip():
        stmt = join_to_institution(stmt, model).where(
            AcademicInstitution.institution_code == institution.strip().upper()
        )
    return stmt


def _like(value: Optional[str]) -> Optional[str]:
    return f"%{value.strip()}%" if value and value.strip() else None


# ================================================================== SA-20 · spécialités

_spec_curricula = (
    select(func.count()).select_from(Curriculum)
    .where(Curriculum.specialization_id == Specialization.id).scalar_subquery()
)


def _spec_out(spec: Specialization, curricula: int = 0) -> SpecializationResponse:
    return SpecializationResponse.model_validate(
        {**_columns(spec), "curriculum_count": curricula}
    )


def _columns(obj) -> dict:
    return {c.key: getattr(obj, c.key) for c in obj.__table__.columns}


@router.get("/specializations", response_model=list[SpecializationResponse], summary="Lister les spécialités")
async def list_specializations(
    program_id: Optional[int] = Query(default=None, gt=0),
    institution: Optional[str] = INSTITUTION,
    search: Optional[str] = Query(default=None, max_length=120),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = select(Specialization, _spec_curricula)
    if program_id is not None:
        stmt = stmt.where(Specialization.program_id == program_id)
    if pattern := _like(search):
        stmt = stmt.where(or_(
            Specialization.specialization_name.ilike(pattern),
            Specialization.specialization_description.ilike(pattern),
        ))
    stmt = _institution_filter(stmt, Specialization, institution)
    rows = (await db.execute(
        stmt.order_by(Specialization.program_id, Specialization.specialization_name, Specialization.id)
        .limit(limit).offset(offset)
    )).all()
    return [_spec_out(s, n) for s, n in rows]


@router.get("/specializations/{specialization_id}", response_model=SpecializationResponse,
            summary="Détail d'une spécialité")
async def get_specialization(specialization_id: int, db: AsyncSession = Depends(get_db_session)):
    spec, _ = await _load(db, Specialization, specialization_id, "Spécialité")
    count = await db.scalar(select(func.count()).where(Curriculum.specialization_id == spec.id))
    return _spec_out(spec, count or 0)


@router.post("/specializations", response_model=SpecializationResponse, status_code=status.HTTP_201_CREATED,
             summary="Ajouter une spécialité à une formation")
async def create_specialization(
    body: SpecializationCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    await _load_for_edit(db, payload, AcademicProgram, body.program_id, "Formation")
    spec = Specialization(**body.model_dump())
    db.add(spec)
    await _save(db, spec, "Impossible d'enregistrer cette spécialité.")
    return _spec_out(spec)


@router.patch("/specializations/{specialization_id}", response_model=SpecializationResponse,
              summary="Modifier une spécialité")
async def update_specialization(
    specialization_id: int, body: SpecializationUpdate,
    payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    spec = await _load_for_edit(db, payload, Specialization, specialization_id, "Spécialité")
    _apply(spec, body.model_dump(exclude_unset=True), required=("specialization_name",))
    await _save(db, spec, "Impossible d'enregistrer cette spécialité.")
    count = await db.scalar(select(func.count()).where(Curriculum.specialization_id == spec.id))
    return _spec_out(spec, count or 0)


@router.delete("/specializations/{specialization_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Supprimer une spécialité")
async def delete_specialization(
    specialization_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    spec = await _load_for_edit(db, payload, Specialization, specialization_id, "Spécialité")
    await _ensure_no_children(
        db, Curriculum.specialization_id, spec.id,
        "Cette spécialité possède {n} programme(s) pédagogique(s) : supprimez-les d'abord.",
    )
    await _delete(db, spec, "Spécialité référencée par d'autres données : suppression impossible.")


# ================================================================== SA-20 · programmes pédagogiques

_curr_semesters = (
    select(func.count()).select_from(Semester)
    .where(Semester.curriculum_id == Curriculum.id).scalar_subquery()
)
_CURRICULUM_CONFLICT = "Un programme pédagogique existe déjà pour cette spécialité et cette année universitaire."


async def _curriculum_out(db: AsyncSession, curriculum: Curriculum) -> CurriculumResponse:
    row = (await db.execute(
        select(Specialization.program_id, Specialization.specialization_name, _curr_semesters)
        .select_from(Curriculum)
        .join(Specialization, Curriculum.specialization_id == Specialization.id)
        .where(Curriculum.id == curriculum.id)
    )).one()
    return CurriculumResponse.model_validate({
        **_columns(curriculum), "program_id": row[0], "specialization_name": row[1], "semester_count": row[2],
    })


@router.get("/curricula", response_model=list[CurriculumResponse], summary="Lister les programmes pédagogiques")
async def list_curricula(
    specialization_id: Optional[int] = Query(default=None, gt=0),
    program_id: Optional[int] = Query(default=None, gt=0),
    academic_year: Optional[str] = Query(default=None, max_length=20),
    institution: Optional[str] = INSTITUTION,
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(Curriculum, Specialization.program_id, Specialization.specialization_name, _curr_semesters)
        .join(Specialization, Curriculum.specialization_id == Specialization.id)
    )
    if specialization_id is not None:
        stmt = stmt.where(Curriculum.specialization_id == specialization_id)
    if program_id is not None:
        stmt = stmt.where(Specialization.program_id == program_id)
    if academic_year and academic_year.strip():
        stmt = stmt.where(Curriculum.curriculum_academic_year == academic_year.strip())
    if institution and institution.strip():
        stmt = (
            stmt.join(AcademicProgram, Specialization.program_id == AcademicProgram.id)
            .join(AcademicInstitution, AcademicProgram.institution_id == AcademicInstitution.id)
            .where(AcademicInstitution.institution_code == institution.strip().upper())
        )
    rows = (await db.execute(
        stmt.order_by(Curriculum.specialization_id, Curriculum.curriculum_academic_year.desc(), Curriculum.id)
        .limit(limit).offset(offset)
    )).all()
    return [
        CurriculumResponse.model_validate({
            **_columns(c), "program_id": pid, "specialization_name": name, "semester_count": n,
        })
        for c, pid, name, n in rows
    ]


@router.get("/curricula/{curriculum_id}", response_model=CurriculumResponse,
            summary="Détail d'un programme pédagogique")
async def get_curriculum(curriculum_id: int, db: AsyncSession = Depends(get_db_session)):
    curriculum, _ = await _load(db, Curriculum, curriculum_id, "Programme pédagogique")
    return await _curriculum_out(db, curriculum)


@router.post("/curricula", response_model=CurriculumResponse, status_code=status.HTTP_201_CREATED,
             summary="Créer un programme pédagogique pour une spécialité")
async def create_curriculum(
    body: CurriculumCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    await _load_for_edit(db, payload, Specialization, body.specialization_id, "Spécialité")
    curriculum = Curriculum(**body.model_dump())
    db.add(curriculum)
    await _save(db, curriculum, _CURRICULUM_CONFLICT)
    return await _curriculum_out(db, curriculum)


@router.patch("/curricula/{curriculum_id}", response_model=CurriculumResponse,
              summary="Modifier un programme pédagogique")
async def update_curriculum(
    curriculum_id: int, body: CurriculumUpdate,
    payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    curriculum = await _load_for_edit(db, payload, Curriculum, curriculum_id, "Programme pédagogique")
    _apply(curriculum, body.model_dump(exclude_unset=True))
    await _save(db, curriculum, _CURRICULUM_CONFLICT)
    return await _curriculum_out(db, curriculum)


@router.delete("/curricula/{curriculum_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Supprimer un programme pédagogique")
async def delete_curriculum(
    curriculum_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    curriculum = await _load_for_edit(db, payload, Curriculum, curriculum_id, "Programme pédagogique")
    await _ensure_no_children(
        db, Semester.curriculum_id, curriculum.id,
        "Ce programme pédagogique contient {n} semestre(s) : supprimez-les d'abord.",
    )
    await _delete(db, curriculum, "Programme pédagogique référencé : suppression impossible.")


# ================================================================== SA-20 · semestres

_sem_modules = (
    select(func.count()).select_from(Module).where(Module.semester_id == Semester.id).scalar_subquery()
)
_SEMESTER_CONFLICT = "Ce numéro de semestre existe déjà dans ce programme pédagogique."


async def _semester_out(db: AsyncSession, semester: Semester) -> SemesterResponse:
    count = await db.scalar(select(func.count()).where(Module.semester_id == semester.id))
    return SemesterResponse.model_validate({**_columns(semester), "module_count": count or 0})


@router.get("/semesters", response_model=list[SemesterResponse], summary="Lister les semestres")
async def list_semesters(
    curriculum_id: Optional[int] = Query(default=None, gt=0),
    institution: Optional[str] = INSTITUTION,
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = select(Semester, _sem_modules)
    if curriculum_id is not None:
        stmt = stmt.where(Semester.curriculum_id == curriculum_id)
    stmt = _institution_filter(stmt, Semester, institution)
    rows = (await db.execute(
        stmt.order_by(Semester.curriculum_id, Semester.semester_number).limit(limit).offset(offset)
    )).all()
    return [SemesterResponse.model_validate({**_columns(s), "module_count": n}) for s, n in rows]


@router.get("/semesters/{semester_id}", response_model=SemesterResponse, summary="Détail d'un semestre")
async def get_semester(semester_id: int, db: AsyncSession = Depends(get_db_session)):
    semester, _ = await _load(db, Semester, semester_id, "Semestre")
    return await _semester_out(db, semester)


@router.post("/semesters", response_model=SemesterResponse, status_code=status.HTTP_201_CREATED,
             summary="Ajouter un semestre à un programme pédagogique")
async def create_semester(
    body: SemesterCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    await _load_for_edit(db, payload, Curriculum, body.curriculum_id, "Programme pédagogique")
    semester = Semester(**body.model_dump())
    db.add(semester)
    await _save(db, semester, _SEMESTER_CONFLICT)
    return await _semester_out(db, semester)


@router.patch("/semesters/{semester_id}", response_model=SemesterResponse, summary="Modifier un semestre")
async def update_semester(
    semester_id: int, body: SemesterUpdate,
    payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    semester = await _load_for_edit(db, payload, Semester, semester_id, "Semestre")
    _apply(semester, body.model_dump(exclude_unset=True), required=("semester_number",))
    await _save(db, semester, _SEMESTER_CONFLICT)
    return await _semester_out(db, semester)


@router.delete("/semesters/{semester_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer un semestre")
async def delete_semester(
    semester_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    semester = await _load_for_edit(db, payload, Semester, semester_id, "Semestre")
    await _ensure_no_children(
        db, Module.semester_id, semester.id, "Ce semestre contient {n} module(s) : supprimez-les d'abord.",
    )
    await _delete(db, semester, "Semestre référencé : suppression impossible.")


# ================================================================== SA-20 · modules

_mod_subjects = (
    select(func.count()).select_from(Subject).where(Subject.module_id == Module.id).scalar_subquery()
)


async def _module_out(db: AsyncSession, module: Module) -> ModuleResponse:
    count = await db.scalar(select(func.count()).where(Subject.module_id == module.id))
    return ModuleResponse.model_validate({**_columns(module), "subject_count": count or 0})


@router.get("/modules", response_model=list[ModuleResponse], summary="Lister / rechercher les modules")
async def list_modules(
    semester_id: Optional[int] = Query(default=None, gt=0),
    curriculum_id: Optional[int] = Query(default=None, gt=0),
    search: Optional[str] = Query(default=None, max_length=120),
    institution: Optional[str] = INSTITUTION,
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = select(Module, _mod_subjects)
    if semester_id is not None:
        stmt = stmt.where(Module.semester_id == semester_id)
    if curriculum_id is not None:
        stmt = stmt.where(Module.semester_id.in_(select(Semester.id).where(Semester.curriculum_id == curriculum_id)))
    if pattern := _like(search):
        stmt = stmt.where(or_(Module.module_name.ilike(pattern), Module.module_description.ilike(pattern)))
    stmt = _institution_filter(stmt, Module, institution)
    rows = (await db.execute(
        stmt.order_by(Module.semester_id, Module.module_name, Module.id).limit(limit).offset(offset)
    )).all()
    return [ModuleResponse.model_validate({**_columns(m), "subject_count": n}) for m, n in rows]


@router.get("/modules/{module_id}", response_model=ModuleResponse, summary="Détail d'un module")
async def get_module(module_id: int, db: AsyncSession = Depends(get_db_session)):
    module, _ = await _load(db, Module, module_id, "Module")
    return await _module_out(db, module)


@router.post("/modules", response_model=ModuleResponse, status_code=status.HTTP_201_CREATED,
             summary="Ajouter un module à un semestre")
async def create_module(body: ModuleCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session)):
    await _load_for_edit(db, payload, Semester, body.semester_id, "Semestre")
    module = Module(**body.model_dump())
    db.add(module)
    await _save(db, module, "Impossible d'enregistrer ce module.")
    return await _module_out(db, module)


@router.patch("/modules/{module_id}", response_model=ModuleResponse, summary="Modifier un module")
async def update_module(
    module_id: int, body: ModuleUpdate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    module = await _load_for_edit(db, payload, Module, module_id, "Module")
    _apply(module, body.model_dump(exclude_unset=True), required=("module_name",))
    await _save(db, module, "Impossible d'enregistrer ce module.")
    return await _module_out(db, module)


@router.delete("/modules/{module_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer un module")
async def delete_module(module_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session)):
    module = await _load_for_edit(db, payload, Module, module_id, "Module")
    await _ensure_no_children(
        db, Subject.module_id, module.id, "Ce module contient {n} matière(s) : supprimez-les d'abord.",
    )
    await _delete(db, module, "Module référencé : suppression impossible.")


# ================================================================== SA-20 · matières


@router.get("/subjects", response_model=list[SubjectResponse], summary="Lister / rechercher les matières")
async def list_subjects(
    module_id: Optional[int] = Query(default=None, gt=0),
    semester_id: Optional[int] = Query(default=None, gt=0),
    search: Optional[str] = Query(default=None, max_length=120, description="Recherche sur le nom"),
    institution: Optional[str] = INSTITUTION,
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = select(Subject)
    if module_id is not None:
        stmt = stmt.where(Subject.module_id == module_id)
    if semester_id is not None:
        stmt = stmt.where(Subject.module_id.in_(select(Module.id).where(Module.semester_id == semester_id)))
    if pattern := _like(search):
        stmt = stmt.where(Subject.subject_name.ilike(pattern))
    stmt = _institution_filter(stmt, Subject, institution)
    rows = (await db.scalars(
        stmt.order_by(Subject.module_id, Subject.subject_name, Subject.id).limit(limit).offset(offset)
    )).all()
    return [SubjectResponse.model_validate(s) for s in rows]


@router.get("/subjects/{subject_id}", response_model=SubjectResponse, summary="Détail d'une matière")
async def get_subject(subject_id: int, db: AsyncSession = Depends(get_db_session)):
    subject, _ = await _load(db, Subject, subject_id, "Matière")
    return subject


@router.post("/subjects", response_model=SubjectResponse, status_code=status.HTTP_201_CREATED,
             summary="Ajouter une matière à un module")
async def create_subject(body: SubjectCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session)):
    await _load_for_edit(db, payload, Module, body.module_id, "Module")
    subject = Subject(**body.model_dump())
    db.add(subject)
    await _save(db, subject, "Impossible d'enregistrer cette matière.")
    return subject


@router.patch("/subjects/{subject_id}", response_model=SubjectResponse, summary="Modifier une matière")
async def update_subject(
    subject_id: int, body: SubjectUpdate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    subject = await _load_for_edit(db, payload, Subject, subject_id, "Matière")
    _apply(subject, body.model_dump(exclude_unset=True), required=("subject_name",))
    await _save(db, subject, "Impossible d'enregistrer cette matière.")
    return subject


@router.delete("/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une matière")
async def delete_subject(subject_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session)):
    subject = await _load_for_edit(db, payload, Subject, subject_id, "Matière")
    await _delete(db, subject, "Matière référencée : suppression impossible.")


# ================================================================== SA-20 / SA-21 · conditions d'admission


@router.get("/admission-requirements", response_model=list[AdmissionRequirementResponse],
            summary="Lister les conditions d'admission")
async def list_admission_requirements(
    program_id: Optional[int] = Query(default=None, gt=0),
    institution: Optional[str] = INSTITUTION,
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = select(AdmissionRequirement)
    if program_id is not None:
        stmt = stmt.where(AdmissionRequirement.program_id == program_id)
    stmt = _institution_filter(stmt, AdmissionRequirement, institution)
    rows = (await db.scalars(
        stmt.order_by(AdmissionRequirement.program_id, AdmissionRequirement.id).limit(limit).offset(offset)
    )).all()
    return [AdmissionRequirementResponse.model_validate(r) for r in rows]


@router.get("/admission-requirements/{requirement_id}", response_model=AdmissionRequirementResponse,
            summary="Détail d'une condition d'admission")
async def get_admission_requirement(requirement_id: int, db: AsyncSession = Depends(get_db_session)):
    requirement, _ = await _load(db, AdmissionRequirement, requirement_id, "Condition d'admission")
    return requirement


@router.post("/admission-requirements", response_model=AdmissionRequirementResponse,
             status_code=status.HTTP_201_CREATED, summary="Ajouter les conditions d'admission d'une formation")
async def create_admission_requirement(
    body: AdmissionRequirementCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    await _load_for_edit(db, payload, AcademicProgram, body.program_id, "Formation")
    requirement = AdmissionRequirement(**body.model_dump())
    db.add(requirement)
    await _save(db, requirement, "Impossible d'enregistrer ces conditions d'admission.")
    return requirement


@router.patch("/admission-requirements/{requirement_id}", response_model=AdmissionRequirementResponse,
              summary="Modifier des conditions d'admission")
async def update_admission_requirement(
    requirement_id: int, body: AdmissionRequirementUpdate,
    payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    requirement = await _load_for_edit(db, payload, AdmissionRequirement, requirement_id, "Condition d'admission")
    values = body.model_dump(exclude_unset=True)
    try:
        check_admission_content({**_columns(requirement), **values})
    except ValueError as exc:
        raise _unprocessable(str(exc))
    _apply(requirement, values)
    await _save(db, requirement, "Impossible d'enregistrer ces conditions d'admission.")
    return requirement


@router.delete("/admission-requirements/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Supprimer des conditions d'admission")
async def delete_admission_requirement(
    requirement_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    requirement = await _load_for_edit(db, payload, AdmissionRequirement, requirement_id, "Condition d'admission")
    await _delete(db, requirement, "Condition d'admission référencée : suppression impossible.")


# ================================================================== SA-21 · tarifs

_FEE_FIELDS = (
    "fee_category", "fee_amount", "fee_currency", "fee_period", "fee_academic_year", "fee_notes",
    "valid_from", "valid_until", "payment_terms", "installments_count", "payment_schedule",
)


def _fee_values(fee: ProgramFee) -> dict:
    return {k: getattr(fee, k) for k in _FEE_FIELDS}


@router.get("/fees/manage", response_model=list[ProgramFeeResponse],
            summary="Tarifs à gérer (tous statuts, périmètre de l'utilisateur)")
async def list_fees_for_management(
    program_id: Optional[int] = Query(default=None, gt=0),
    fee_status: Optional[FeeStatus] = Query(default=None, alias="status"),
    academic_year: Optional[str] = Query(default=None, max_length=20),
    institution: Optional[str] = INSTITUTION,
    payload: dict = catalog_editor,
    db: AsyncSession = Depends(get_db_session),
):
    stmt = select(ProgramFee).join(AcademicProgram, ProgramFee.program_id == AcademicProgram.id)
    scope = await _editor_institution_id(db, payload)
    if scope is not None:  # responsable : uniquement son établissement
        stmt = stmt.where(AcademicProgram.institution_id == scope)
    if institution and institution.strip():
        stmt = stmt.join(AcademicInstitution, AcademicProgram.institution_id == AcademicInstitution.id).where(
            AcademicInstitution.institution_code == institution.strip().upper()
        )
    if program_id is not None:
        stmt = stmt.where(ProgramFee.program_id == program_id)
    if fee_status is not None:
        stmt = stmt.where(ProgramFee.fee_status == fee_status.value)
    if academic_year and academic_year.strip():
        stmt = stmt.where(ProgramFee.fee_academic_year == academic_year.strip())
    rows = (await db.scalars(stmt.order_by(ProgramFee.program_id, ProgramFee.fee_category, ProgramFee.id))).all()
    return [_fee_dict(f) for f in rows]


@router.get("/fees/{fee_id}", response_model=ProgramFeeResponse, summary="Détail d'un tarif")
async def get_fee(
    fee_id: int,
    payload: Optional[dict] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    fee, institution_id = await load_with_institution(db, ProgramFee, fee_id)
    if fee is not None and not is_fee_visible(fee):
        # Non publié ou hors validité : visible uniquement par un gestionnaire habilité.
        allowed = False
        if payload and payload["role"] in (UserRole.ADMIN.value, UserRole.RESPONSABLE.value):
            try:
                await _assert_can_edit(db, payload, institution_id)
                allowed = True
            except HTTPException:
                allowed = False
        if not allowed:
            fee = None
    if fee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tarif introuvable.")
    return _fee_dict(fee)


@router.post("/fees", response_model=ProgramFeeResponse, status_code=status.HTTP_201_CREATED,
             summary="Créer un tarif pour une formation")
async def create_fee(body: ProgramFeeCreate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session)):
    await _load_for_edit(db, payload, AcademicProgram, body.program_id, "Formation")
    values = body.model_dump()
    if body.fee_status == FeeStatus.PUBLISHED:
        try:
            check_publishable(values, date.today())
        except ValueError as exc:
            raise _unprocessable(str(exc))
    values["fee_status"] = body.fee_status.value
    values["payment_schedule"] = schedule_to_json(body.payment_schedule)
    fee = ProgramFee(**values)
    db.add(fee)
    await _save(db, fee, "Impossible d'enregistrer ce tarif.")
    return _fee_dict(fee)


@router.patch("/fees/{fee_id}", response_model=ProgramFeeResponse, summary="Modifier un tarif")
async def update_fee(
    fee_id: int, body: ProgramFeeUpdate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    fee = await _load_for_edit(db, payload, ProgramFee, fee_id, "Tarif")
    changes = body.model_dump(exclude_unset=True)
    if "fee_category" in changes and changes["fee_category"] is None:
        raise _unprocessable("La catégorie du tarif ne peut pas être vide.")
    if "payment_schedule" in changes:
        changes["payment_schedule"] = schedule_to_json(body.payment_schedule)
    merged = {**_fee_values(fee), **changes}
    try:
        check_fee_consistency(merged)
        if fee.fee_status == FeeStatus.PUBLISHED.value and merged.get("fee_amount") is None:
            raise ValueError("Un tarif publié doit conserver un montant.")
    except (ValueError, ValidationError) as exc:
        raise _unprocessable(_validation_message(exc))
    _apply(fee, changes)
    await _save(db, fee, "Impossible d'enregistrer ce tarif.")
    return _fee_dict(fee)


@router.patch("/fees/{fee_id}/status", response_model=ProgramFeeResponse,
              summary="Modifier le statut de publication d'un tarif")
async def update_fee_status(
    fee_id: int, body: FeeStatusUpdate, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session),
):
    fee = await _load_for_edit(db, payload, ProgramFee, fee_id, "Tarif")
    if body.status == FeeStatus.PUBLISHED:
        try:
            check_fee_consistency(_fee_values(fee))
            check_publishable(_fee_values(fee), date.today())
        except (ValueError, ValidationError) as exc:
            raise _unprocessable(_validation_message(exc))
    fee.fee_status = body.status.value
    await _save(db, fee, "Impossible de modifier le statut de ce tarif.")
    return _fee_dict(fee)


@router.delete("/fees/{fee_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer un tarif")
async def delete_fee(fee_id: int, payload: dict = catalog_editor, db: AsyncSession = Depends(get_db_session)):
    fee = await _load_for_edit(db, payload, ProgramFee, fee_id, "Tarif")
    if fee.fee_status == FeeStatus.PUBLISHED.value:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Un tarif publié ne peut pas être supprimé : archivez-le d'abord pour conserver la trace officielle.",
        )
    await _delete(db, fee, "Tarif référencé : suppression impossible.")
