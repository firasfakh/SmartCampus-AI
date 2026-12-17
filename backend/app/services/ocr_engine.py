"""Independent Tesseract OCR service for SmartCampus AI (SA-44 Lot 1).

This module is intentionally decoupled from FastAPI, SQLAlchemy, endpoints,
and the existing document_extraction pipeline.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps, UnidentifiedImageError
from pytesseract import Output

from app.core.config import settings

logger = logging.getLogger(__name__)

DEFAULT_REQUIRED_LANGUAGES: tuple[str, ...] = ("fra", "eng", "ara")

_TESSERACT_CMD_LOCK = threading.Lock()
_SEMAPHORE_LOCK = threading.Lock()
_OCR_SEMAPHORE_CAPACITY: int | None = None
_OCR_SEMAPHORE: threading.BoundedSemaphore | None = None


# =========================================================
# EXCEPTIONS
# =========================================================

class OcrEngineError(Exception):
    """Base exception for controlled OCR engine failures."""


class OcrUnavailableError(OcrEngineError):
    """Raised when the Tesseract binary cannot be found or executed."""


class OcrLanguageNotAvailableError(OcrEngineError):
    """Raised when one or more requested Tesseract languages are not installed."""

    def __init__(
        self,
        missing_languages: Sequence[str],
        available_languages: Sequence[str] | None = None,
    ) -> None:
        self.missing_languages = list(missing_languages)
        self.available_languages = list(available_languages or [])
        missing_str = ", ".join(self.missing_languages)
        super().__init__(
            f"Langue(s) OCR indisponible(s) dans Tesseract : {missing_str}."
        )


class OcrInvalidImageError(OcrEngineError):
    """Raised when image bytes are empty, corrupted, or not a valid image."""


class OcrImageTooLargeError(OcrEngineError):
    """Raised when image byte size or pixel resolution exceeds configured limits."""


class OcrPreprocessingError(OcrEngineError):
    """Raised when image preprocessing fails."""


class OcrTimeoutError(OcrEngineError):
    """Raised when Tesseract execution exceeds the configured timeout."""


class OcrProcessingError(OcrEngineError):
    """Raised when Tesseract fails unexpectedly during recognition."""


# =========================================================
# RESULT DATA STRUCTURES
# =========================================================

@dataclass(frozen=True)
class OcrAvailabilityStatus:
    """Structured availability status for Tesseract and requested languages."""

    engine_available: bool
    fully_operational: bool
    executable_path: str | None
    version: str | None
    required_languages: list[str]
    installed_languages: list[str]
    available_languages: list[str]
    missing_languages: list[str]
    error: str | None = None


@dataclass(frozen=True)
class OcrWordConfidence:
    """Word-level OCR recognition entry with Tesseract confidence (0..100)."""

    text: str
    confidence: float
    block_num: int
    line_num: int
    word_num: int


@dataclass(frozen=True)
class OcrResult:
    """Result of an OCR recognition run on an image."""

    text: str
    has_text: bool
    languages: list[str]
    word_count: int
    mean_confidence: float | None
    words: list[OcrWordConfidence] = field(default_factory=list)
    image_width: int = 0
    image_height: int = 0
    duration_ms: int = 0


# =========================================================
# CONFIGURATION & CONCURRENCY HELPERS
# =========================================================

def _get_ocr_semaphore() -> threading.BoundedSemaphore:
    """Return a bounded semaphore matching OCR_MAX_CONCURRENT_JOBS."""

    global _OCR_SEMAPHORE, _OCR_SEMAPHORE_CAPACITY
    capacity = max(1, int(settings.OCR_MAX_CONCURRENT_JOBS))
    with _SEMAPHORE_LOCK:
        if _OCR_SEMAPHORE is None or _OCR_SEMAPHORE_CAPACITY != capacity:
            _OCR_SEMAPHORE = threading.BoundedSemaphore(capacity)
            _OCR_SEMAPHORE_CAPACITY = capacity
        return _OCR_SEMAPHORE


def _resolve_tesseract_cmd() -> str | None:
    """Resolve the Tesseract executable without hardcoding OS-specific paths."""

    configured = (settings.OCR_TESSERACT_CMD or "").strip()
    if configured:
        resolved = shutil.which(configured)
        if resolved:
            return resolved
        candidate = Path(configured)
        if candidate.is_file():
            return str(candidate)
        return None

    from_path = shutil.which("tesseract")
    if from_path:
        return from_path

    env_cmd = (os.environ.get("TESSERACT_CMD") or "").strip()
    if env_cmd:
        resolved = shutil.which(env_cmd)
        if resolved:
            return resolved
        if Path(env_cmd).is_file():
            return env_cmd

    if os.name == "nt":
        for env_var in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
            base_dir = os.environ.get(env_var)
            if not base_dir:
                continue
            candidate = Path(base_dir) / "Tesseract-OCR" / "tesseract.exe"
            if candidate.is_file():
                return str(candidate)

    return None


def _build_tesseract_config(extra_config: str = "") -> str:
    """Build Tesseract CLI options string, including tessdata-dir if configured."""

    parts: list[str] = []
    tessdata_dir = (settings.OCR_TESSDATA_DIR or "").strip()
    if tessdata_dir:
        parts.append(f'--tessdata-dir "{tessdata_dir}"')
    if extra_config.strip():
        parts.append(extra_config.strip())
    return " ".join(parts)


def _normalize_languages(languages: Sequence[str] | str | None) -> list[str]:
    """Normalize requested OCR languages into a deduplicated ordered list."""

    if languages is None:
        raw_items: Sequence[str] = settings.OCR_DEFAULT_LANGUAGES
    elif isinstance(languages, str):
        raw_items = [part for chunk in languages.split("+") for part in chunk.split(",")]
    else:
        raw_items = languages

    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        code = str(item).strip().lower()
        if code and code not in seen:
            seen.add(code)
            normalized.append(code)

    if not normalized:
        raise OcrLanguageNotAvailableError(
            missing_languages=["(aucune langue spécifiée)"],
            available_languages=[],
        )
    return normalized


def _apply_tesseract_cmd(executable_path: str) -> None:
    """Configure pytesseract executable path safely."""

    with _TESSERACT_CMD_LOCK:
        pytesseract.pytesseract.tesseract_cmd = executable_path


# =========================================================
# AVAILABILITY & LANGUAGE CHECKS
# =========================================================

def is_ocr_available(
    required_languages: Sequence[str] | None = None,
) -> OcrAvailabilityStatus:
    """Check whether Tesseract OCR is reachable and verify language packs individually."""

    req_langs = _normalize_languages(
        required_languages
        if required_languages is not None
        else settings.OCR_REQUIRED_LANGUAGES
    )

    executable_path = _resolve_tesseract_cmd()
    if not executable_path:
        return OcrAvailabilityStatus(
            engine_available=False,
            fully_operational=False,
            executable_path=None,
            version=None,
            required_languages=req_langs,
            installed_languages=[],
            available_languages=[],
            missing_languages=req_langs,
            error="Exécutable Tesseract OCR introuvable.",
        )

    _apply_tesseract_cmd(executable_path)
    config = _build_tesseract_config()

    try:
        version_obj = pytesseract.get_tesseract_version()
        version_str = str(version_obj)
    except Exception as exc:
        logger.warning("Tesseract détecté mais impossible de lire sa version: %s", exc)
        return OcrAvailabilityStatus(
            engine_available=False,
            fully_operational=False,
            executable_path=executable_path,
            version=None,
            required_languages=req_langs,
            installed_languages=[],
            available_languages=[],
            missing_languages=req_langs,
            error="Impossible d'exécuter Tesseract OCR.",
        )

    try:
        raw_langs = pytesseract.get_languages(config=config)
        installed_langs = sorted({str(lang).strip().lower() for lang in raw_langs if str(lang).strip()})
    except Exception as exc:
        logger.warning("Impossible de lister les langues Tesseract: %s", exc)
        return OcrAvailabilityStatus(
            engine_available=False,
            fully_operational=False,
            executable_path=executable_path,
            version=version_str,
            required_languages=req_langs,
            installed_languages=[],
            available_languages=[],
            missing_languages=req_langs,
            error="Impossible d'interroger les langues installées de Tesseract.",
        )

    installed_set = set(installed_langs)
    available_langs = [lang for lang in req_langs if lang in installed_set]
    missing_langs = [lang for lang in req_langs if lang not in installed_set]

    return OcrAvailabilityStatus(
        engine_available=True,
        fully_operational=len(missing_langs) == 0,
        executable_path=executable_path,
        version=version_str,
        required_languages=req_langs,
        installed_languages=installed_langs,
        available_languages=available_langs,
        missing_languages=missing_langs,
        error=(
            None
            if not missing_langs
            else f"Langue(s) manquante(s) : {', '.join(missing_langs)}"
        ),
    )


# =========================================================
# IMAGE LOADING & PREPROCESSING
# =========================================================

def _validate_image_dimensions(width: int, height: int) -> None:
    """Ensure image dimensions and pixel count stay within configured bounds."""

    if width <= 0 or height <= 0:
        raise OcrInvalidImageError("Les dimensions de l'image sont invalides.")

    max_dim = max(1, int(settings.OCR_MAX_IMAGE_DIMENSION))
    max_pixels = max(1, int(settings.OCR_MAX_IMAGE_PIXELS))

    if width > max_dim or height > max_dim or (width * height) > max_pixels:
        raise OcrImageTooLargeError(
            f"Résolution d'image excessive ({width}x{height}). "
            f"Limites autorisées : {max_dim}px max par côté et {max_pixels} pixels."
        )


def _pil_to_grayscale_array(image: Image.Image) -> tuple[np.ndarray, int, int]:
    """Apply EXIF transposition, normalize color mode onto white if alpha, and convert to uint8 grayscale."""

    transposed: Image.Image | None = None
    flattened: Image.Image | None = None
    gray_img: Image.Image | None = None

    try:
        transposed = ImageOps.exif_transpose(image)
        working = transposed if transposed is not None else image
        width, height = working.size
        _validate_image_dimensions(width, height)

        has_alpha = working.mode in ("RGBA", "LA", "PA") or (
            working.mode == "P" and "transparency" in working.info
        )

        if has_alpha:
            rgba = working.convert("RGBA")
            flattened = Image.new("RGB", rgba.size, (255, 255, 255))
            flattened.paste(rgba, mask=rgba.getchannel("A"))
            rgba.close()
            gray_img = flattened.convert("L")
        elif working.mode == "L":
            gray_img = working
        else:
            gray_img = working.convert("L")

        arr = np.asarray(gray_img, dtype=np.uint8)
        if arr.ndim != 2 or arr.size == 0:
            raise OcrInvalidImageError("L'image ne contient aucune donnée exploitable.")

        # Return an independent contiguous uint8 array so Pillow objects can be closed safely.
        return np.ascontiguousarray(arr, dtype=np.uint8), width, height

    except (OcrInvalidImageError, OcrImageTooLargeError):
        raise
    except Image.DecompressionBombError as exc:
        raise OcrImageTooLargeError(
            "Résolution d'image excessive (protection decompression bomb)."
        ) from exc
    except Exception as exc:
        logger.warning("Échec conversion image Pillow -> niveaux de gris: %s", exc)
        raise OcrPreprocessingError(
            "Impossible de préparer l'image pour la reconnaissance OCR."
        ) from exc
    finally:
        if gray_img is not None and gray_img is not image and gray_img is not transposed:
            gray_img.close()
        if flattened is not None:
            flattened.close()
        if transposed is not None and transposed is not image:
            transposed.close()


def _enhance_grayscale_for_ocr(gray: np.ndarray) -> np.ndarray:
    """Apply gentle, non-destructive upscaling, contrast enhancement, and light denoising."""

    try:
        height, width = gray.shape[:2]
        result = gray

        # Upscale low-resolution images slightly so small text remains legible for Tesseract.
        max_dim = max(1, int(settings.OCR_MAX_IMAGE_DIMENSION))
        max_pixels = max(1, int(settings.OCR_MAX_IMAGE_PIXELS))
        if (
            min(height, width) < 600
            and max(height, width) < 1200
            and width * 2 <= max_dim
            and height * 2 <= max_dim
            and (width * height * 4) <= max_pixels
        ):
            result = cv2.resize(
                result,
                (width * 2, height * 2),
                interpolation=cv2.INTER_CUBIC,
            )

        # Apply gentle CLAHE only when image contrast is noticeably low.
        std_dev = float(np.std(result))
        p2, p98 = np.percentile(result, (2, 98))
        dynamic_range = float(p98 - p2)
        if std_dev < 42.0 and dynamic_range < 160.0:
            clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
            result = clahe.apply(result)

        # Light edge-preserving denoise only if local high-frequency variance looks noisy.
        blurred = cv2.GaussianBlur(result, (3, 3), 0)
        residual_std = float(np.std(cv2.absdiff(result, blurred)))
        if residual_std > 12.0:
            result = cv2.bilateralFilter(result, d=5, sigmaColor=25, sigmaSpace=25)

        return np.ascontiguousarray(result, dtype=np.uint8)
    except Exception as exc:
        logger.warning("Erreur lors du prétraitement OpenCV: %s", exc)
        raise OcrPreprocessingError(
            "Erreur lors du prétraitement de l'image."
        ) from exc


def _load_and_preprocess_bytes(image_bytes: bytes) -> tuple[np.ndarray, int, int]:
    """Validate raw image bytes, open safely with Pillow, and preprocess for OCR."""

    if not image_bytes:
        raise OcrInvalidImageError("Les données de l'image sont vides.")

    max_bytes = max(1, int(settings.OCR_MAX_IMAGE_BYTES))
    if len(image_bytes) > max_bytes:
        raise OcrImageTooLargeError(
            f"L'image dépasse la taille maximale autorisée ({max_bytes} octets)."
        )

    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max(1, int(settings.OCR_MAX_IMAGE_PIXELS))

    pil_image: Image.Image | None = None
    try:
        buffer = BytesIO(image_bytes)
        pil_image = Image.open(buffer)
        width, height = pil_image.size
        _validate_image_dimensions(width, height)
        pil_image.load()
        gray, norm_width, norm_height = _pil_to_grayscale_array(pil_image)
        processed = _enhance_grayscale_for_ocr(gray)
        del gray
        return processed, norm_width, norm_height
    except (OcrInvalidImageError, OcrImageTooLargeError, OcrPreprocessingError):
        raise
    except Image.DecompressionBombError as exc:
        raise OcrImageTooLargeError(
            "Résolution d'image excessive (protection decompression bomb)."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.warning("Image invalide ou illisible: %s", type(exc).__name__)
        raise OcrInvalidImageError(
            "Le fichier fourni n'est pas une image valide ou est corrompu."
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit
        if pil_image is not None:
            pil_image.close()


def preprocess_image(source: Image.Image | bytes) -> np.ndarray:
    """Prepare an image (Pillow Image or raw bytes) for Tesseract OCR.

    Handles EXIF orientation, color-mode normalization, optional gentle upscaling,
    contrast enhancement, and light denoising without destroying fine text.
    """

    if isinstance(source, (bytes, bytearray)):
        processed, _, _ = _load_and_preprocess_bytes(bytes(source))
        return processed

    if isinstance(source, Image.Image):
        gray, _, _ = _pil_to_grayscale_array(source)
        processed = _enhance_grayscale_for_ocr(gray)
        del gray
        return processed

    raise OcrInvalidImageError("Format d'entrée image non pris en charge.")


# =========================================================
# OCR EXECUTION & CONFIDENCE PARSING
# =========================================================

def _reconstruct_text_and_words(
    data: dict[str, list[Any]],
) -> tuple[str, list[OcrWordConfidence]]:
    """Reconstruct ordered paragraphs/lines and collect valid word confidences."""

    texts = data.get("text") or []
    confs = data.get("conf") or []
    block_nums = data.get("block_num") or []
    par_nums = data.get("par_num") or []
    line_nums = data.get("line_num") or []
    word_nums = data.get("word_num") or []

    paragraphs: OrderedDict[tuple[int, int], OrderedDict[int, list[str]]] = OrderedDict()
    words: list[OcrWordConfidence] = []

    count = len(texts)
    for idx in range(count):
        raw_text = str(texts[idx] or "").strip()
        if not raw_text:
            continue

        block_id = int(block_nums[idx]) if idx < len(block_nums) else 0
        par_id = int(par_nums[idx]) if idx < len(par_nums) else 0
        line_id = int(line_nums[idx]) if idx < len(line_nums) else 0
        word_id = int(word_nums[idx]) if idx < len(word_nums) else 0

        raw_conf = confs[idx] if idx < len(confs) else -1
        try:
            conf_value = float(raw_conf)
        except (TypeError, ValueError):
            conf_value = -1.0

        # Ignore negative confidence values returned by Tesseract for structural/unrecognized tokens.
        if conf_value >= 0.0:
            words.append(
                OcrWordConfidence(
                    text=raw_text,
                    confidence=round(conf_value, 2),
                    block_num=block_id,
                    line_num=line_id,
                    word_num=word_id,
                )
            )

        par_key = (block_id, par_id)
        if par_key not in paragraphs:
            paragraphs[par_key] = OrderedDict()
        if line_id not in paragraphs[par_key]:
            paragraphs[par_key][line_id] = []
        paragraphs[par_key][line_id].append(raw_text)

    paragraph_blocks: list[str] = []
    for lines_map in paragraphs.values():
        line_strings = [" ".join(line_words) for line_words in lines_map.values() if line_words]
        if line_strings:
            paragraph_blocks.append("\n".join(line_strings))

    full_text = "\n\n".join(paragraph_blocks).strip()
    return full_text, words


def run_ocr_on_image_bytes(
    image_bytes: bytes,
    languages: Sequence[str] | str | None = None,
    *,
    timeout_seconds: int | None = None,
) -> OcrResult:
    """Run Tesseract OCR on raw image bytes with preprocessing, timeout, and confidences.

    Distinguishes valid empty-text images from engine, language, timeout, or image errors.
    Note: mean_confidence is an indicative heuristic average over recognized words only,
    not a guarantee of OCR accuracy.
    """

    requested_langs = _normalize_languages(languages)

    if not image_bytes:
        raise OcrInvalidImageError("Les données de l'image sont vides.")

    max_bytes = max(1, int(settings.OCR_MAX_IMAGE_BYTES))
    if len(image_bytes) > max_bytes:
        raise OcrImageTooLargeError(
            f"L'image dépasse la taille maximale autorisée ({max_bytes} octets)."
        )

    availability = is_ocr_available(required_languages=requested_langs)
    if not availability.engine_available or not availability.executable_path:
        raise OcrUnavailableError(
            availability.error or "Tesseract OCR n'est pas disponible sur ce système."
        )

    if availability.missing_languages:
        raise OcrLanguageNotAvailableError(
            missing_languages=availability.missing_languages,
            available_languages=availability.available_languages,
        )

    effective_timeout = (
        timeout_seconds
        if timeout_seconds is not None
        else int(settings.OCR_TIMEOUT_SECONDS)
    )
    if effective_timeout <= 0:
        raise OcrProcessingError("Le timeout OCR doit être strictement positif.")

    lang_spec = "+".join(requested_langs)
    config = _build_tesseract_config()
    semaphore = _get_ocr_semaphore()

    started = time.monotonic()
    processed_image: np.ndarray | None = None

    with semaphore:
        try:
            processed_image, width, height = _load_and_preprocess_bytes(image_bytes)
            _apply_tesseract_cmd(availability.executable_path)

            data = pytesseract.image_to_data(
                processed_image,
                lang=lang_spec,
                config=config,
                output_type=Output.DICT,
                timeout=effective_timeout,
            )

            text, words = _reconstruct_text_and_words(data)
            mean_conf = (
                round(sum(word.confidence for word in words) / len(words), 2)
                if words
                else None
            )
            elapsed_ms = int((time.monotonic() - started) * 1000)

            return OcrResult(
                text=text,
                has_text=bool(text),
                languages=requested_langs,
                word_count=len(words),
                mean_confidence=mean_conf,
                words=words,
                image_width=width,
                image_height=height,
                duration_ms=elapsed_ms,
            )

        except (
            OcrUnavailableError,
            OcrLanguageNotAvailableError,
            OcrInvalidImageError,
            OcrImageTooLargeError,
            OcrPreprocessingError,
            OcrTimeoutError,
            OcrProcessingError,
        ):
            raise
        except pytesseract.TesseractNotFoundError as exc:
            logger.warning("Exécutable Tesseract introuvable lors de l'OCR: %s", exc)
            raise OcrUnavailableError(
                "Tesseract OCR est introuvable."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            logger.warning("Timeout OCR atteint après %ss.", effective_timeout)
            raise OcrTimeoutError(
                f"Le traitement OCR a dépassé le délai maximal ({effective_timeout}s)."
            ) from exc
        except RuntimeError as exc:
            if "timeout" in str(exc).lower():
                logger.warning("Timeout Tesseract atteint après %ss.", effective_timeout)
                raise OcrTimeoutError(
                    f"Le traitement OCR a dépassé le délai maximal ({effective_timeout}s)."
                ) from exc
            logger.warning("Erreur runtime Tesseract: %s", exc)
            raise OcrProcessingError(
                "Échec technique lors de la reconnaissance OCR."
            ) from exc
        except Exception as exc:
            logger.warning("Erreur inattendue lors de la reconnaissance OCR: %s", exc)
            raise OcrProcessingError(
                "Échec technique lors de la reconnaissance OCR."
            ) from exc
        finally:
            if processed_image is not None:
                del processed_image
