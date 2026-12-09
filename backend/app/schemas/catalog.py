"""
SmartCampus AI — Schémas du catalogue académique (SA-20 / SA-21).

Create / Update / Response pour la structure pédagogique (spécialités,
programmes pédagogiques, semestres, modules, matières), les conditions
d'admission et les tarifs.

Conventions :
- Les identifiants du parent sont fixés à la création ; un Update ne permet pas
  de déplacer une ressource vers un autre parent (et donc un autre établissement).
- Les bornes numériques reprennent les contraintes SQL (Numeric, CHECK).
- Les montants et heures sont renvoyés en chaîne (Decimal), comme `_fee_dict`.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ------------------------------------------------------------------ types communs

Name = Annotated[str, Field(min_length=1, max_length=255)]
ParentId = Annotated[int, Field(gt=0)]
_ACADEMIC_YEAR = re.compile(r"^(\d{4})-(\d{4})$")


def check_academic_year(value: Optional[str]) -> Optional[str]:
    """Format AAAA-AAAA avec deux années consécutives (ex. 2026-2027)."""
    if value is None:
        return None
    value = value.strip()
    match = _ACADEMIC_YEAR.match(value)
    if not match or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError("Année universitaire attendue au format AAAA-AAAA (ex. 2026-2027).")
    return value


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value


class _Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class _Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ spécialités


class SpecializationCreate(_Input):
    program_id: ParentId
    specialization_name: Name
    specialization_description: Optional[str] = None


class SpecializationUpdate(_Input):
    specialization_name: Optional[Name] = None
    specialization_description: Optional[str] = None


class SpecializationResponse(_Output):
    id: int
    program_id: int
    specialization_name: str
    specialization_description: Optional[str] = None
    curriculum_count: int = 0


# ------------------------------------------------------------------ programmes pédagogiques


class CurriculumCreate(_Input):
    specialization_id: ParentId
    curriculum_academic_year: Optional[str] = Field(default=None, max_length=20)

    @field_validator("curriculum_academic_year")
    @classmethod
    def _year(cls, v):
        return check_academic_year(_blank_to_none(v))


class CurriculumUpdate(_Input):
    curriculum_academic_year: Optional[str] = Field(default=None, max_length=20)

    @field_validator("curriculum_academic_year")
    @classmethod
    def _year(cls, v):
        return check_academic_year(_blank_to_none(v))


class CurriculumResponse(_Output):
    id: int
    specialization_id: int
    curriculum_academic_year: Optional[str] = None
    program_id: Optional[int] = None
    specialization_name: Optional[str] = None
    semester_count: int = 0


# ------------------------------------------------------------------ semestres


class SemesterCreate(_Input):
    curriculum_id: ParentId
    semester_number: int = Field(ge=1, le=20)
    semester_label: Optional[str] = Field(default=None, max_length=100)


class SemesterUpdate(_Input):
    semester_number: Optional[int] = Field(default=None, ge=1, le=20)
    semester_label: Optional[str] = Field(default=None, max_length=100)


class SemesterResponse(_Output):
    id: int
    curriculum_id: int
    semester_number: int
    semester_label: Optional[str] = None
    module_count: int = 0


# ------------------------------------------------------------------ modules


class ModuleCreate(_Input):
    semester_id: ParentId
    module_name: Name
    module_description: Optional[str] = None


class ModuleUpdate(_Input):
    module_name: Optional[Name] = None
    module_description: Optional[str] = None


class ModuleResponse(_Output):
    id: int
    semester_id: int
    module_name: str
    module_description: Optional[str] = None
    subject_count: int = 0


# ------------------------------------------------------------------ matières

Credits = Annotated[Decimal, Field(ge=0, max_digits=5, decimal_places=2)]
Coefficient = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=3)]
Hours = Annotated[Decimal, Field(ge=0, max_digits=7, decimal_places=2)]


class SubjectCreate(_Input):
    module_id: ParentId
    subject_name: Name
    subject_credits: Optional[Credits] = None
    subject_coefficient: Optional[Coefficient] = None
    lecture_hours: Optional[Hours] = None
    practical_hours: Optional[Hours] = None
    lab_hours: Optional[Hours] = None


class SubjectUpdate(_Input):
    subject_name: Optional[Name] = None
    subject_credits: Optional[Credits] = None
    subject_coefficient: Optional[Coefficient] = None
    lecture_hours: Optional[Hours] = None
    practical_hours: Optional[Hours] = None
    lab_hours: Optional[Hours] = None


class SubjectResponse(_Output):
    id: int
    module_id: int
    subject_name: str
    subject_credits: Optional[Decimal] = None
    subject_coefficient: Optional[Decimal] = None
    lecture_hours: Optional[Decimal] = None
    practical_hours: Optional[Decimal] = None
    lab_hours: Optional[Decimal] = None


# ------------------------------------------------------------------ conditions d'admission

ADMISSION_FIELDS = ("required_diploma", "admission_process", "required_documents", "additional_conditions")


def check_admission_content(values: dict) -> None:
    """Miroir de ck_admission_requirements_has_content."""
    if not any((values.get(k) or "").strip() for k in ADMISSION_FIELDS):
        raise ValueError(
            "Renseignez au moins un champ : diplôme requis, procédure, pièces ou conditions."
        )


class AdmissionRequirementCreate(_Input):
    program_id: ParentId
    required_diploma: Optional[str] = None
    admission_process: Optional[str] = None
    required_documents: Optional[str] = None
    additional_conditions: Optional[str] = None

    @field_validator(*ADMISSION_FIELDS)
    @classmethod
    def _blank(cls, v):
        return _blank_to_none(v)

    @model_validator(mode="after")
    def _content(self):
        check_admission_content(self.model_dump())
        return self


class AdmissionRequirementUpdate(_Input):
    required_diploma: Optional[str] = None
    admission_process: Optional[str] = None
    required_documents: Optional[str] = None
    additional_conditions: Optional[str] = None

    @field_validator(*ADMISSION_FIELDS)
    @classmethod
    def _blank(cls, v):
        return _blank_to_none(v)


class AdmissionRequirementResponse(_Output):
    id: int
    program_id: int
    required_diploma: Optional[str] = None
    admission_process: Optional[str] = None
    required_documents: Optional[str] = None
    additional_conditions: Optional[str] = None


# ------------------------------------------------------------------ tarifs (SA-21)


class FeeStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


Amount = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)]


class Installment(_Input):
    """Une échéance : montant OU pourcentage du tarif, date facultative."""

    label: str = Field(min_length=1, max_length=100)
    due_date: Optional[date] = None
    amount: Optional[Amount] = None
    percentage: Optional[Decimal] = Field(default=None, gt=0, le=100, max_digits=5, decimal_places=2)

    @model_validator(mode="after")
    def _one_value(self):
        if (self.amount is None) == (self.percentage is None):
            raise ValueError("Chaque échéance doit indiquer soit un montant, soit un pourcentage.")
        return self


def check_fee_consistency(values: dict) -> None:
    """
    Règles transverses d'un tarif (après fusion avec l'existant lors d'un PATCH).

    - valid_until >= valid_from ;
    - montant => devise ISO à 3 lettres ;
    - échéancier : autant d'échéances que installments_count, dates croissantes,
      somme des montants = montant du tarif, somme des pourcentages = 100.
    """
    start, end = values.get("valid_from"), values.get("valid_until")
    if start and end and end < start:
        raise ValueError("La date de fin de validité doit être postérieure ou égale à la date de début.")

    if values.get("fee_amount") is not None and not values.get("fee_currency"):
        raise ValueError("La devise est obligatoire lorsqu'un montant est renseigné.")

    schedule = values.get("payment_schedule") or []
    count = values.get("installments_count")
    if not schedule:
        return
    items = [i if isinstance(i, Installment) else Installment.model_validate(i) for i in schedule]
    if count is not None and count != len(items):
        raise ValueError(
            f"L'échéancier contient {len(items)} échéance(s) alors que le nombre de versements est {count}."
        )
    dates = [i.due_date for i in items if i.due_date]
    if dates != sorted(dates):
        raise ValueError("Les dates d'échéance doivent être dans l'ordre chronologique.")
    if start and dates and dates[0] < start:
        raise ValueError("Une échéance ne peut pas précéder le début de validité du tarif.")
    if end and dates and dates[-1] > end:
        raise ValueError("Une échéance ne peut pas dépasser la fin de validité du tarif.")

    kinds = {"amount" if i.amount is not None else "percentage" for i in items}
    if len(kinds) > 1:
        raise ValueError("L'échéancier doit utiliser uniquement des montants ou uniquement des pourcentages.")
    if kinds == {"percentage"}:
        if sum(i.percentage for i in items) != Decimal(100):
            raise ValueError("La somme des pourcentages de l'échéancier doit être égale à 100.")
    else:
        total = values.get("fee_amount")
        if total is None:
            raise ValueError("Un échéancier en montants nécessite le montant total du tarif.")
        if sum(i.amount for i in items) != Decimal(total):
            raise ValueError("La somme des échéances doit être égale au montant du tarif.")


def check_publishable(values: dict, today: date) -> None:
    """Un tarif publié est une information officielle : montant connu et période non expirée."""
    if values.get("fee_amount") is None:
        raise ValueError("Un tarif sans montant ne peut pas être publié.")
    end = values.get("valid_until")
    if end and end < today:
        raise ValueError("Ce tarif est expiré : modifiez sa période de validité avant de le publier.")


class _FeeFields(_Input):
    fee_category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    fee_amount: Optional[Amount] = None
    fee_currency: Optional[str] = Field(default=None, max_length=10)
    fee_period: Optional[str] = Field(default=None, max_length=50)
    fee_academic_year: Optional[str] = Field(default=None, max_length=20)
    fee_notes: Optional[str] = None
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    payment_terms: Optional[str] = None
    installments_count: Optional[int] = Field(default=None, ge=1, le=24)
    payment_schedule: Optional[list[Installment]] = Field(default=None, max_length=24)

    @field_validator("fee_currency")
    @classmethod
    def _currency(cls, v):
        v = _blank_to_none(v)
        if v is None:
            return None
        v = v.upper()
        if not re.fullmatch(r"[A-Z]{3}", v):
            raise ValueError("Devise attendue au format ISO 4217 (ex. TND, EUR).")
        return v

    @field_validator("fee_academic_year")
    @classmethod
    def _year(cls, v):
        return check_academic_year(_blank_to_none(v))

    @field_validator("fee_period", "fee_notes", "payment_terms")
    @classmethod
    def _blank(cls, v):
        return _blank_to_none(v)


class ProgramFeeCreate(_FeeFields):
    program_id: ParentId
    fee_category: str = Field(min_length=1, max_length=100)
    fee_status: FeeStatus = FeeStatus.DRAFT

    @model_validator(mode="after")
    def _consistency(self):
        check_fee_consistency(self.model_dump())
        return self


class ProgramFeeUpdate(_FeeFields):
    """Le statut se modifie uniquement par PATCH /fees/{id}/status."""


class FeeStatusUpdate(_Input):
    status: FeeStatus


class InstallmentResponse(BaseModel):
    label: str
    due_date: Optional[date] = None
    amount: Optional[str] = None
    percentage: Optional[str] = None


class ProgramFeeResponse(BaseModel):
    """Même forme que l'historique `_fee_dict` (category, amount…) + champs SA-21."""

    id: int
    program_id: int
    category: str
    amount: Optional[str] = None
    currency: Optional[str] = None
    period: Optional[str] = None
    academic_year: Optional[str] = None
    status: FeeStatus
    notes: Optional[str] = None
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    payment_terms: Optional[str] = None
    installments_count: Optional[int] = None
    payment_schedule: Optional[list[InstallmentResponse]] = None
    is_currently_valid: bool = False


def schedule_to_json(items: Optional[list]) -> Optional[list[dict]]:
    """Échéancier validé -> JSON stockable (dates ISO, décimaux en chaîne)."""
    if not items:
        return None
    result = []
    for raw in items:
        item = raw if isinstance(raw, Installment) else Installment.model_validate(raw)
        result.append({
            "label": item.label,
            "due_date": item.due_date.isoformat() if item.due_date else None,
            # Même précision que les colonnes Numeric (montant 3 décimales, pourcentage 2).
            "amount": str(item.amount.quantize(Decimal("0.001"))) if item.amount is not None else None,
            "percentage": str(item.percentage.quantize(Decimal("0.01"))) if item.percentage is not None else None,
        })
    return result
