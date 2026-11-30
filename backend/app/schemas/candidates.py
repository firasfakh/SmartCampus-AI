
from decimal import Decimal

from pydantic import BaseModel, Field


class CandidateProfileUpdate(BaseModel):
    # Informations personnelles
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=32)

    # Informations académiques
    current_level: str | None = Field(default=None, max_length=80)
    current_institution_name: str | None = Field(default=None, max_length=255)

    bac_section: str | None = Field(default=None, max_length=100)
    bac_year: int | None = Field(default=None, ge=1900, le=2200)

    grade_average: Decimal | None = Field(default=None, ge=0)
    grade_scale: Decimal | None = Field(default=None, gt=0)

    # Préférences et objectifs
    interests: list[str] | None = None
    preferred_subjects: list[str] | None = None
    career_goals: str | None = Field(default=None, max_length=2000)
