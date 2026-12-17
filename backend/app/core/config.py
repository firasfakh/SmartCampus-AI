"""
SmartCampus AI — Configuration de l'application.

Gestion centralisée des paramètres via variables d'environnement.
Utilise pydantic-settings pour la validation et le chargement automatique
depuis le fichier .env (les variables d'environnement du shell sont prioritaires).
"""

import logging
from typing import Annotated, List, Literal, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL

logger = logging.getLogger(__name__)

DEFAULT_SECRET_KEY = "change-me-in-production-use-a-strong-random-key"


class Settings(BaseSettings):
    """Configuration principale de l'application SmartCampus AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # --- Informations du projet ---
    PROJECT_NAME: str = "SmartCampus AI API"
    PROJECT_DESCRIPTION: str = (
        "Plateforme intelligente d'orientation et d'admission IIT / ISB : "
        "catalogue académique, sessions visiteurs, conversations avec l'assistant, "
        "comptes candidats et rôles internes. Équipe FYKEK — Groupe 3."
    )
    VERSION: str = "0.2.0"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    # Pool de connexions désactivé (NullPool) pendant les tests d'intégration.
    TESTING: bool = False

    # --- Base de données PostgreSQL ---
    POSTGRES_HOST: str = "127.0.0.1"
    POSTGRES_PORT: int = 5433
    POSTGRES_USER: str = "smartcampus"
    POSTGRES_PASSWORD: str = "smartcampus_dev_only"
    POSTGRES_DB: str = "smartcampus_db"

    @property
    def DATABASE_URL(self) -> str:
        """URL de connexion PostgreSQL pour SQLAlchemy (driver asyncpg)."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        ).render_as_string(hide_password=False)

    @property
    def DATABASE_URL_SYNC(self) -> str:
        """URL de connexion PostgreSQL synchrone (pour Alembic et les scripts)."""
        return URL.create(
            drivername="postgresql+psycopg2",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        ).render_as_string(hide_password=False)

    # --- Sécurité et JWT (SA-28) ---
    SECRET_KEY: str = DEFAULT_SECRET_KEY
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # --- Sessions visiteurs et mémoire (SA-25 / SA-26) ---
    VISITOR_SESSION_TTL_HOURS: int = 24
    VISITOR_MAX_CONVERSATIONS: int = 5
    VISITOR_MAX_MESSAGES: int = 60
    # Nombre de messages récents fournis à l'assistant comme mémoire de travail.
    MEMORY_WINDOW_MESSAGES: int = 20
    # Intervalle de purge des sessions visiteurs expirées (minutes).
    VISITOR_CLEANUP_INTERVAL_MINUTES: int = 60

    # --- CORS ---
    # Dans .env : CORS_ORIGINS=http://localhost:5173,http://localhost:3000
    CORS_ORIGINS: Annotated[List[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8080",
    ]

    @field_validator(
        "CORS_ORIGINS",
        "OCR_REQUIRED_LANGUAGES",
        "OCR_DEFAULT_LANGUAGES",
        mode="before",
    )
    @classmethod
    def _split_csv_list(cls, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    # --- Stockage des documents ---
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 10

    # --- Moteur OCR (SA-44 Lot 1 & Optimisation Lot 2) ---
    OCR_TESSERACT_CMD: Optional[str] = None
    OCR_TESSDATA_DIR: Optional[str] = None
    OCR_REQUIRED_LANGUAGES: Annotated[List[str], NoDecode] = ["fra", "eng", "ara"]
    OCR_DEFAULT_LANGUAGES: Annotated[List[str], NoDecode] = ["fra", "eng"]
    OCR_TIMEOUT_SECONDS: int = 30
    OCR_MAX_IMAGE_BYTES: int = 10 * 1024 * 1024
    OCR_MAX_IMAGE_PIXELS: int = 25_000_000
    OCR_MAX_IMAGE_DIMENSION: int = 6000
    OCR_MAX_CONCURRENT_JOBS: int = 2

    # --- Optimisation Prétraitement, Tesseract & Sélection (SA-44) ---
    OCR_OEM: int = 3
    OCR_DEFAULT_PSM: int = 3
    OCR_USER_DEFINED_DPI: Optional[int] = None
    OCR_UPSCALE_ENABLED: bool = True
    OCR_UPSCALE_MIN_DIMENSION: int = 650
    OCR_TARGET_MIN_CHAR_HEIGHT: float = 17.0
    OCR_TARGET_CHAR_HEIGHT: float = 25.0
    OCR_DESKEW_ENABLED: bool = True
    OCR_DESKEW_MIN_ANGLE_DEG: float = 0.5
    OCR_DESKEW_MAX_ANGLE_DEG: float = 15.0
    OCR_DENOISE_ENABLED: bool = True
    OCR_DENOISE_STRENGTH: Literal["off", "light", "auto", "strong"] = "auto"
    OCR_PREPROCESSING_STRATEGY: Literal[
        "auto",
        "grayscale",
        "clahe",
        "illumination",
        "otsu",
        "adaptive_gaussian",
        "adaptive_mean",
    ] = "auto"
    OCR_MAX_ATTEMPTS: int = 4
    OCR_FAST_PATH_CONFIDENCE: float = 88.0
    OCR_FAST_PATH_MIN_WORDS: int = 6
    OCR_POSTPROCESS_ENABLED: bool = True

    # --- Extraction PDF hybride (SA-44 Lot 2) ---
    OCR_PDF_RENDER_DPI: int = 300
    OCR_PDF_MAX_PAGES: int = 30
    OCR_PDF_MIN_NATIVE_CHARS: int = 30
    OCR_PDF_MIN_NATIVE_WORDS: int = 5

    @property
    def uses_default_secret(self) -> bool:
        return self.SECRET_KEY == DEFAULT_SECRET_KEY or len(self.SECRET_KEY) < 32


settings = Settings()

if settings.uses_default_secret:
    if settings.ENVIRONMENT == "production":
        raise RuntimeError(
            "SECRET_KEY absente ou trop courte : impossible de démarrer en production."
        )
    logger.warning(
        "SECRET_KEY par défaut ou trop courte : acceptable en développement uniquement. "
        "Générez-en une avec : python -c \"import secrets; print(secrets.token_urlsafe(64))\""
    )
