"""
SmartCampus AI — Règles transverses du catalogue (SA-20 / SA-21).

- Visibilité publique d'un tarif : statut `published` ET période de validité en
  cours (bornes incluses, borne absente = non bornée). Utilisée par les routes
  publiques ET par l'assistant IA, pour qu'aucun ne serve une information
  non officielle ou expirée.
- Établissement propriétaire d'une ressource pédagogique : on remonte toute la
  chaîne matière → module → semestre → programme pédagogique → spécialité →
  formation → établissement.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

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

PUBLISHED = "published"


def visible_fee_clause():
    """Clause SQL : tarif publié et valide aujourd'hui (date du serveur PostgreSQL)."""
    today = func.current_date()
    return and_(
        ProgramFee.fee_status == PUBLISHED,
        or_(ProgramFee.valid_from.is_(None), ProgramFee.valid_from <= today),
        or_(ProgramFee.valid_until.is_(None), ProgramFee.valid_until >= today),
    )


def is_fee_visible(fee: ProgramFee, today: date | None = None) -> bool:
    """Équivalent Python de `visible_fee_clause` (pour un objet déjà chargé)."""
    today = today or date.today()
    return (
        (fee.fee_status or "").lower() == PUBLISHED
        and (fee.valid_from is None or fee.valid_from <= today)
        and (fee.valid_until is None or fee.valid_until >= today)
    )


# Chemin de jointure de chaque entité jusqu'à la formation (AcademicProgram).
_PATH_TO_PROGRAM: dict[type, list[tuple[type, object]]] = {
    AcademicProgram: [],
    Specialization: [(AcademicProgram, Specialization.program_id == AcademicProgram.id)],
    Curriculum: [
        (Specialization, Curriculum.specialization_id == Specialization.id),
        (AcademicProgram, Specialization.program_id == AcademicProgram.id),
    ],
    Semester: [
        (Curriculum, Semester.curriculum_id == Curriculum.id),
        (Specialization, Curriculum.specialization_id == Specialization.id),
        (AcademicProgram, Specialization.program_id == AcademicProgram.id),
    ],
    Module: [
        (Semester, Module.semester_id == Semester.id),
        (Curriculum, Semester.curriculum_id == Curriculum.id),
        (Specialization, Curriculum.specialization_id == Specialization.id),
        (AcademicProgram, Specialization.program_id == AcademicProgram.id),
    ],
    Subject: [
        (Module, Subject.module_id == Module.id),
        (Semester, Module.semester_id == Semester.id),
        (Curriculum, Semester.curriculum_id == Curriculum.id),
        (Specialization, Curriculum.specialization_id == Specialization.id),
        (AcademicProgram, Specialization.program_id == AcademicProgram.id),
    ],
    AdmissionRequirement: [(AcademicProgram, AdmissionRequirement.program_id == AcademicProgram.id)],
    ProgramFee: [(AcademicProgram, ProgramFee.program_id == AcademicProgram.id)],
}


def join_to_program(stmt, model: type):
    """Ajouter à `stmt` (qui sélectionne `model`) les jointures jusqu'à AcademicProgram."""
    for target, on in _PATH_TO_PROGRAM[model]:
        stmt = stmt.join(target, on)
    return stmt


def join_to_institution(stmt, model: type):
    stmt = join_to_program(stmt, model)
    return stmt.join(AcademicInstitution, AcademicProgram.institution_id == AcademicInstitution.id)


async def load_with_institution(db: AsyncSession, model: type, object_id: int):
    """Retourner (objet, institution_id) ou (None, None) si l'objet n'existe pas."""
    stmt = join_to_program(select(model, AcademicProgram.institution_id), model).where(model.id == object_id)
    row = (await db.execute(stmt)).first()
    return (row[0], row[1]) if row else (None, None)
