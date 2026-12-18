"""Optimized independent Tesseract OCR service for SmartCampus AI (SA-44).

Provides modular OpenCV/Pillow image preprocessing (normalization, resolution
upscaling, noise reduction, deskewing, uneven-illumination correction, and
binarization variants), Tesseract engine configuration (OEM/PSM/DPI/languages),
controlled multi-candidate OCR selection on weak/empty initial passes, and
conservative post-processing while maintaining backward compatibility.
"""

from __future__ import annotations

import logging
import math
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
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

VALID_PREPROCESSING_STRATEGIES = {
    "auto",
    "grayscale",
    "clahe",
    "illumination",
    "otsu",
    "adaptive_gaussian",
    "adaptive_mean",
}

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
    raw_text: str = ""
    selected_strategy: str = "grayscale"
    selected_psm: int | None = None
    deskew_angle_deg: float = 0.0
    attempts_count: int = 1
    candidate_summaries: list[dict[str, Any]] = field(default_factory=list)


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


def _build_tesseract_config(
    extra_config: str = "",
    *,
    psm: int | None = None,
    oem: int | None = None,
    dpi: int | None = None,
    preserve_interword_spaces: bool = False,
) -> str:
    """Build Tesseract CLI options string with tessdata-dir, OEM, PSM, and DPI flags."""

    parts: list[str] = []
    tessdata_dir = (settings.OCR_TESSDATA_DIR or "").strip()
    if tessdata_dir:
        parts.append(f'--tessdata-dir "{tessdata_dir}"')
    if oem is not None:
        parts.append(f"--oem {int(oem)}")
    if psm is not None:
        parts.append(f"--psm {int(psm)}")
    if dpi is not None and dpi > 0:
        parts.append(f"-c user_defined_dpi={int(dpi)}")
    if preserve_interword_spaces:
        parts.append("-c preserve_interword_spaces=1")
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
# MODULAR IMAGE NORMALIZATION & PREPROCESSING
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


def normalize_image_mode(image: Image.Image) -> tuple[np.ndarray, int, int]:
    """Public wrapper normalizing EXIF orientation and color mode into uint8 grayscale."""

    return _pil_to_grayscale_array(image)


def _has_meaningful_ink(gray: np.ndarray) -> bool:
    """Detect whether an image contains local text/stroke contrast above uniform paper noise.

    Uses extreme quantiles (0.5th / 99.5th) plus local dark-difference ratio so dense
    small-font pages (where ink covers <2% of pixels) are never misclassified as blank.
    """

    if gray.size == 0:
        return False
    p_low, p_high = np.percentile(gray, (0.5, 99.5))
    if float(p_high - p_low) < 16.0:
        return False
    blurred = cv2.GaussianBlur(gray, (25, 25), 0)
    dark_diff = (blurred.astype(np.int16) - gray.astype(np.int16)) > 16
    ink_pixels = int(np.count_nonzero(dark_diff))
    ink_ratio = float(ink_pixels / gray.size)
    return ink_ratio >= 0.0003 and ink_pixels >= 25


def _measure_illumination_nonuniformity(gray: np.ndarray) -> float:
    """Estimate background brightness variation across grid cells and horizontal bands."""

    h, w = gray.shape[:2]
    if h < 32 or w < 32:
        return 0.0

    # Grid 4x4 checks corner/diagonal shadows.
    bg_samples: list[float] = []
    step_y = max(1, h // 4)
    step_x = max(1, w // 4)
    for r in range(4):
        for c in range(4):
            patch = gray[r * step_y:(r + 1) * step_y, c * step_x:(c + 1) * step_x]
            if patch.size > 0:
                bg_samples.append(float(np.percentile(patch, 88)))

    # Horizontal strips (16 bands, median intensity) catch shaded header/banner boxes.
    strip_h = max(1, h // 16)
    for r in range(16):
        strip = gray[r * strip_h:(r + 1) * strip_h, :]
        if strip.size > 0:
            bg_samples.append(float(np.percentile(strip, 65)))

    if not bg_samples:
        return 0.0
    return max(bg_samples) - min(bg_samples)


def estimate_median_char_height(gray: np.ndarray) -> float:
    """Estimate representative character cap-height (75th percentile of text components) in pixels."""

    if gray.shape[0] < 24 or gray.shape[1] < 24 or float(np.std(gray)) < 2.0:
        return 0.0

    fg = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        25,
        10,
    )
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(fg)
    heights: list[int] = []
    for idx in range(1, num_labels):
        bw = int(stats[idx, cv2.CC_STAT_WIDTH])
        bh = int(stats[idx, cv2.CC_STAT_HEIGHT])
        area = int(stats[idx, cv2.CC_STAT_AREA])
        # Filter out ruling lines, punctuation dots, and large graphic borders.
        if 6 <= bh <= 90 and bw >= 2 and area >= 10 and (bw / max(1, bh)) < 4.5:
            heights.append(bh)

    if len(heights) < 8:
        return 0.0
    return float(np.percentile(heights, 75))


def _measure_paper_background_noise(gray: np.ndarray) -> tuple[float, float]:
    """Measure residual grain strictly on non-ink paper pixels (never on text edges)."""

    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    residual = cv2.absdiff(gray, blurred)

    # Mask out dilated text/border ink pixels so anti-aliased glyph edges never inflate noise stats.
    local_bg = cv2.GaussianBlur(gray, (15, 15), 0)
    ink_seed = ((local_bg.astype(np.int16) - gray.astype(np.int16)) > 16).astype(np.uint8)
    edge_dilated = cv2.dilate(ink_seed, np.ones((5, 5), dtype=np.uint8))
    paper_mask = edge_dilated == 0

    if int(np.count_nonzero(paper_mask)) >= 128:
        paper_vals = residual[paper_mask]
    else:
        paper_vals = residual

    return float(np.median(paper_vals)), float(np.percentile(paper_vals, 75))


def upscale_if_low_resolution(
    gray: np.ndarray,
    *,
    char_height: float | None = None,
) -> np.ndarray:
    """Upscale low-resolution or small-font images cleanly within pixel bounds."""

    if not settings.OCR_UPSCALE_ENABLED:
        return gray

    height, width = gray.shape[:2]
    max_dim = max(1, int(settings.OCR_MAX_IMAGE_DIMENSION))
    max_pixels = max(1, int(settings.OCR_MAX_IMAGE_PIXELS))

    # Skip upscaling blank uniform canvases cleanly.
    if float(np.std(gray)) < 2.0:
        return gray

    min_thresh = max(100, int(settings.OCR_UPSCALE_MIN_DIMENSION))
    detected_ch = char_height if char_height is not None else estimate_median_char_height(gray)
    min_char_h = max(8.0, float(settings.OCR_TARGET_MIN_CHAR_HEIGHT))
    target_char_h = max(min_char_h + 2.0, float(settings.OCR_TARGET_CHAR_HEIGHT))

    scale = 1.0
    if min(height, width) < min_thresh and max(height, width) < 1200:
        scale = 2.0
    elif 0.0 < detected_ch < min_char_h:
        # Scale small-glyph documents cleanly up to ~22-24px char height while keeping megapixels reasonable.
        scale = min(2.0, max(1.35, target_char_h / max(10.0, detected_ch)))
        if (width * height * scale * scale) > 6_500_000:
            scale = max(1.25, (6_500_000 / max(1, width * height)) ** 0.5)

    if scale <= 1.05:
        return gray

    new_w = int(round(width * scale))
    new_h = int(round(height * scale))

    if new_w <= max_dim and new_h <= max_dim and (new_w * new_h) <= max_pixels:
        return cv2.resize(gray, (new_w, new_h), interpolation=cv2.INTER_CUBIC)
    return gray


def _remove_strict_isolated_impulses(gray: np.ndarray, *, force_median: bool = False) -> np.ndarray:
    """Remove strictly 8-neighbor isolated impulse noise pixels without altering borders or strokes."""

    if min(gray.shape[:2]) < 300:
        return gray
    if force_median:
        return cv2.medianBlur(gray, 3)

    ring_kernel = np.ones((3, 3), dtype=np.uint8)
    ring_kernel[1, 1] = 0
    nbr_max = cv2.dilate(gray, ring_kernel)
    nbr_min = cv2.erode(gray, ring_kernel)
    strict_impulses = (
        (gray.astype(np.int16) - nbr_max.astype(np.int16) > 35)
        | (nbr_min.astype(np.int16) - gray.astype(np.int16) > 35)
    )
    if float(np.mean(strict_impulses)) > 0.0015:
        out = gray.copy()
        med3 = cv2.medianBlur(out, 3)
        out[strict_impulses] = med3[strict_impulses]
        return out
    return gray


def reduce_noise(
    gray: np.ndarray,
    *,
    strength: str | None = None,
    skip_small_grain_smoothing: bool = False,
) -> np.ndarray:
    """Apply controlled denoising without blurring dense crisp text edges or table borders."""

    if not settings.OCR_DENOISE_ENABLED:
        return gray

    mode = (strength or settings.OCR_DENOISE_STRENGTH or "auto").strip().lower()
    if mode == "off" or gray.shape[0] < 16 or gray.shape[1] < 16:
        return gray

    result = _remove_strict_isolated_impulses(gray.copy(), force_median=(mode == "strong"))

    # Measure grain strictly on paper background pixels so dense crisp fonts are never softened.
    paper_med, paper_p75 = _measure_paper_background_noise(result)

    if mode == "light":
        if paper_p75 >= 2.5:
            result = cv2.bilateralFilter(result, d=5, sigmaColor=35, sigmaSpace=35)
    elif mode == "strong":
        result = cv2.fastNlMeansDenoising(result, None, h=7, templateWindowSize=7, searchWindowSize=21)
    else:
        if paper_med >= 6.0:
            result = cv2.fastNlMeansDenoising(result, None, h=6, templateWindowSize=7, searchWindowSize=17)
        elif paper_p75 >= 2.0 and not skip_small_grain_smoothing:
            # Smooth mild Gaussian grain on background while preserving sharp text & table borders.
            result = cv2.bilateralFilter(result, d=5, sigmaColor=40, sigmaSpace=40)

    return np.ascontiguousarray(result, dtype=np.uint8)


def normalize_illumination_and_contrast(
    gray: np.ndarray,
    *,
    force_clahe: bool = False,
    force_background_division: bool = False,
) -> np.ndarray:
    """Correct uneven shadows, shaded header banners, and low-contrast ink cleanly."""

    result = gray
    nonuniformity = _measure_illumination_nonuniformity(result)
    if force_background_division or nonuniformity >= 22.0:
        h, w = result.shape[:2]
        scale = min(1.0, 400.0 / max(h, w))
        sw, sh = max(16, int(round(w * scale))), max(16, int(round(h * scale)))
        small = cv2.resize(result, (sw, sh), interpolation=cv2.INTER_AREA)
        ksize = max(15, (min(sw, sh) // 12) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
        bg_small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
        bg_small = cv2.GaussianBlur(bg_small, (ksize, ksize), 0)
        bg_full = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
        divided = (result.astype(np.float32) / np.maximum(bg_full.astype(np.float32), 8.0)) * 246.0
        result = np.clip(divided, 0, 255).astype(np.uint8)

    std_dev = float(np.std(result))
    p05, p96 = np.percentile(result, (0.5, 96))
    ink_paper_span = float(p96 - p05)
    if force_clahe or (std_dev < 36.0 and ink_paper_span < 140.0):
        _, noise_p75 = _measure_paper_background_noise(result)
        if noise_p75 < 2.0 and force_clahe:
            clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
            result = clahe.apply(result)
        elif noise_p75 < 1.5:
            clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
            result = clahe.apply(result)
        elif ink_paper_span > 16.0:
            # Global smooth contrast stretch boosts faint ink without magnifying paper grain via CLAHE tiles.
            stretched = (result.astype(np.float32) - float(p05)) * (250.0 / ink_paper_span)
            result = np.clip(stretched, 0, 255).astype(np.uint8)

    return np.ascontiguousarray(result, dtype=np.uint8)


def estimate_skew_angle(gray: np.ndarray) -> float:
    """Estimate document skew angle in degrees via horizontal projection-profile variance."""

    if not settings.OCR_DESKEW_ENABLED or not _has_meaningful_ink(gray):
        return 0.0

    h, w = gray.shape[:2]
    if h < 48 or w < 48:
        return 0.0

    # Downscale to ~640px max side so coarse+fine angle search runs in a few milliseconds.
    scale = min(1.0, 640.0 / max(h, w))
    sw, sh = max(32, int(round(w * scale))), max(32, int(round(h * scale)))
    small = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)

    # Adaptive foreground mask resists uneven shadows & lighting gradients.
    fg = cv2.adaptiveThreshold(
        cv2.GaussianBlur(small, (3, 3), 0),
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        12,
    )
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    # Bridge characters along text lines without bridging vertical line spacing.
    fg = cv2.dilate(fg, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 1)))

    if int(np.count_nonzero(fg)) < 80:
        return 0.0

    center = (sw / 2.0, sh / 2.0)

    def _profile_score(angle: float) -> float:
        if abs(angle) < 1e-4:
            rotated = fg
        else:
            mat = cv2.getRotationMatrix2D(center, angle, 1.0)
            rotated = cv2.warpAffine(
                fg,
                mat,
                (sw, sh),
                flags=cv2.INTER_NEAREST,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=0,
            )
        row_sums = rotated.sum(axis=1, dtype=np.float32)
        return float(np.var(row_sums))

    max_angle = max(1.0, min(25.0, float(settings.OCR_DESKEW_MAX_ANGLE_DEG)))
    min_angle = max(0.2, float(settings.OCR_DESKEW_MIN_ANGLE_DEG))

    zero_score = _profile_score(0.0)
    if zero_score <= 0.0:
        return 0.0

    coarse_angles = np.arange(-max_angle, max_angle + 0.001, 0.5)
    best_angle = 0.0
    best_score = zero_score
    for a in coarse_angles:
        val = _profile_score(float(a))
        if val > best_score:
            best_score = val
            best_angle = float(a)

    # Fine refinement around coarse peak.
    fine_angles = np.arange(best_angle - 0.75, best_angle + 0.751, 0.15)
    for a in fine_angles:
        if abs(a) > max_angle:
            continue
        val = _profile_score(float(a))
        if val > best_score:
            best_score = val
            best_angle = float(a)

    # Guard against rotating already-straight documents.
    if abs(best_angle) < min_angle or best_score <= zero_score * 1.06:
        return 0.0

    return round(best_angle, 2)


def deskew_image(gray: np.ndarray) -> tuple[np.ndarray, float]:
    """Deskew a tilted grayscale scan using safe paper-toned expanded borders."""

    angle = estimate_skew_angle(gray)
    if angle == 0.0:
        return gray, 0.0

    h, w = gray.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    cos = abs(mat[0, 0])
    sin = abs(mat[0, 1])

    new_w = int(math.ceil(h * sin + w * cos))
    new_h = int(math.ceil(h * cos + w * sin))

    max_dim = max(1, int(settings.OCR_MAX_IMAGE_DIMENSION))
    max_pixels = max(1, int(settings.OCR_MAX_IMAGE_PIXELS))
    if new_w > max_dim or new_h > max_dim or (new_w * new_h) > max_pixels:
        # Keep original bounding dimensions if expansion would violate safety limits.
        new_w, new_h = w, h
    else:
        mat[0, 2] += (new_w - w) / 2.0
        mat[1, 2] += (new_h - h) / 2.0

    bg_fill = int(np.percentile(gray, 90))
    rotated = cv2.warpAffine(
        gray,
        mat,
        (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=bg_fill,
    )
    return np.ascontiguousarray(rotated, dtype=np.uint8), angle


def binarize_otsu(gray: np.ndarray) -> np.ndarray:
    """Apply Gaussian-smoothed Otsu binarization."""

    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return np.ascontiguousarray(thresh, dtype=np.uint8)


def binarize_adaptive_gaussian(gray: np.ndarray) -> np.ndarray:
    """Apply adaptive Gaussian thresholding resistant to shadows, faint ink, and background speckling."""

    blur_k = (5, 5) if min(gray.shape[:2]) >= 900 else (3, 3)
    blurred = cv2.GaussianBlur(gray, blur_k, 0)
    block_size = max(15, (min(gray.shape[:2]) // 24) | 1)
    block_size = min(block_size, 51)
    thresh = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        block_size,
        14,
    )
    # If mild background grain pushed >35% of pixels black, retry with slightly higher offset.
    if float(np.mean(thresh == 0)) > 0.35:
        thresh = cv2.adaptiveThreshold(
            blurred,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block_size,
            20,
        )
    return np.ascontiguousarray(thresh, dtype=np.uint8)


def binarize_adaptive_mean(gray: np.ndarray) -> np.ndarray:
    """Apply adaptive Mean thresholding."""

    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    block_size = max(15, (min(gray.shape[:2]) // 24) | 1)
    block_size = min(block_size, 51)
    thresh = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY,
        block_size,
        10,
    )
    return np.ascontiguousarray(thresh, dtype=np.uint8)


def apply_preprocessing_strategy(
    gray: np.ndarray,
    *,
    strategy: str = "grayscale",
    deskew: bool = True,
) -> tuple[np.ndarray, float]:
    """Run modular preprocessing pipeline and return `(processed_uint8, deskew_angle_deg)`."""

    chosen = (strategy or "grayscale").strip().lower()
    if chosen not in VALID_PREPROCESSING_STRATEGIES:
        raise OcrPreprocessingError(f"Stratégie de prétraitement inconnue : {chosen}.")

    # Clean strictly isolated 1px noise dots first (leaves borders & letters untouched) so noise
    # specks never distort character height or background-noise estimation.
    cleaned_native = _remove_strict_isolated_impulses(gray) if settings.OCR_DENOISE_ENABLED else gray
    char_h = estimate_median_char_height(cleaned_native)
    _, paper_p75 = _measure_paper_background_noise(cleaned_native)
    is_small_glyph = 0.0 < char_h < float(settings.OCR_TARGET_MIN_CHAR_HEIGHT)

    if min(gray.shape[:2]) < 300:
        working = upscale_if_low_resolution(cleaned_native, char_height=char_h)
        working = reduce_noise(working, skip_small_grain_smoothing=is_small_glyph)
    elif is_small_glyph and paper_p75 < 2.0:
        # Clean/soft small-font screenshots: upscale and lightly sharpen without bilateral smearing.
        working = upscale_if_low_resolution(cleaned_native, char_height=char_h)
        if working.shape != cleaned_native.shape:
            blurred = cv2.GaussianBlur(working, (0, 0), 1.1)
            working = cv2.addWeighted(working, 1.25, blurred, -0.25, 0)
    else:
        working = reduce_noise(cleaned_native, skip_small_grain_smoothing=is_small_glyph)
        working = upscale_if_low_resolution(working, char_height=char_h)

    angle_deg = 0.0
    if deskew:
        working, angle_deg = deskew_image(working)

    if chosen in ("auto", "grayscale"):
        working = normalize_illumination_and_contrast(working, force_clahe=False)
    elif chosen == "clahe":
        working = normalize_illumination_and_contrast(working, force_clahe=True)
    elif chosen == "illumination":
        working = normalize_illumination_and_contrast(
            working, force_clahe=False, force_background_division=True
        )
    elif chosen == "otsu":
        working = normalize_illumination_and_contrast(working, force_clahe=False)
        working = binarize_otsu(working)
    elif chosen == "adaptive_gaussian":
        working = normalize_illumination_and_contrast(working, force_clahe=False)
        working = binarize_adaptive_gaussian(working)
    elif chosen == "adaptive_mean":
        working = normalize_illumination_and_contrast(working, force_clahe=False)
        working = binarize_adaptive_mean(working)

    return np.ascontiguousarray(working, dtype=np.uint8), angle_deg


def _enhance_grayscale_for_ocr(gray: np.ndarray) -> np.ndarray:
    """Default enhanced grayscale pipeline preserving compatibility with existing hooks/tests."""

    try:
        processed, _ = apply_preprocessing_strategy(
            gray,
            strategy=settings.OCR_PREPROCESSING_STRATEGY,
            deskew=True,
        )
        return processed
    except OcrPreprocessingError:
        raise
    except Exception as exc:
        logger.warning("Erreur lors du prétraitement OpenCV: %s", exc)
        raise OcrPreprocessingError(
            "Erreur lors du prétraitement de l'image."
        ) from exc


def _load_grayscale_from_bytes(image_bytes: bytes) -> tuple[np.ndarray, int, int]:
    """Validate raw image bytes and decode into a clean uint8 grayscale ndarray."""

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
        return _pil_to_grayscale_array(pil_image)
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


def preprocess_image(
    source: Image.Image | bytes,
    *,
    strategy: str = "grayscale",
) -> np.ndarray:
    """Prepare an image (Pillow Image or raw bytes) for Tesseract OCR.

    Handles EXIF orientation, color-mode normalization, resolution upscaling,
    controlled denoising, deskewing, uneven illumination normalization, and
    optional binarization.
    """

    if isinstance(source, (bytes, bytearray)):
        gray, _, _ = _load_grayscale_from_bytes(bytes(source))
        try:
            if strategy == "grayscale":
                return _enhance_grayscale_for_ocr(gray)
            processed, _ = apply_preprocessing_strategy(gray, strategy=strategy, deskew=True)
            return processed
        finally:
            del gray

    if isinstance(source, Image.Image):
        gray, _, _ = _pil_to_grayscale_array(source)
        try:
            if strategy == "grayscale":
                return _enhance_grayscale_for_ocr(gray)
            processed, _ = apply_preprocessing_strategy(gray, strategy=strategy, deskew=True)
            return processed
        finally:
            del gray

    raise OcrInvalidImageError("Format d'entrée image non pris en charge.")


# =========================================================
# POST-PROCESSING (CONSERVATIVE & NON-DESTRUCTIVE)
# =========================================================

_HYPHEN_LINEBREAK_RE = re.compile(r"([a-zA-ZÀ-ÖØ-öø-ÿ]{2,})-\n([a-zà-öø-ÿ]{2,})")
_INVISIBLE_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b\ufeff]")
_LIGATURE_TRANS = str.maketrans({
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
})


def postprocess_ocr_text(text: str) -> str:
    """Apply conservative typography & whitespace normalization without mutating IDs or words."""

    if not text:
        return ""

    cleaned = unicodedata.normalize("NFC", text).translate(_LIGATURE_TRANS)
    cleaned = _INVISIBLE_CONTROL_RE.sub("", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")

    # Rejoin clean lowercase-continued hyphenated line breaks while preserving codes like ADM-\n2026.
    cleaned = _HYPHEN_LINEBREAK_RE.sub(r"\1\2", cleaned)

    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    return normalized


# =========================================================
# OCR EXECUTION, MULTI-SIGNAL SCORING & SELECTION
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


def _is_standard_ocr_char(ch: str) -> bool:
    if ch.isalnum() or ch.isspace():
        return True
    return ch in ".,;:!?()'\"/-+%€$@#&°[]*_"


def score_ocr_candidate(
    text: str,
    words: Sequence[OcrWordConfidence],
    *,
    foreground_ink_ratio: float = 0.0,
    foreground_ink_pixels: int = 0,
) -> dict[str, Any]:
    """Compute a transparent multi-signal quality score for one OCR candidate pass.

    Combines Tesseract word confidence, valid alphanumeric token ratio, character
    script consistency, and recognized word completeness rather than trusting
    confidence alone.
    """

    stripped = (text or "").strip()
    tokens = stripped.split()
    if not tokens:
        return {
            "score": 0.0,
            "valid_token_ratio": 0.0,
            "char_consistency": 0.0,
            "mean_confidence": None,
            "word_count": len(words),
            "alnum_chars": 0,
            "suspicious": bool(foreground_ink_ratio > 0.005),
        }

    alnum_tokens = [tok for tok in tokens if any(c.isalnum() for c in tok)]
    valid_token_ratio = len(alnum_tokens) / len(tokens)

    non_ws = [c for c in stripped if not c.isspace()]
    standard_chars = sum(1 for c in non_ws if _is_standard_ocr_char(c))
    char_consistency = standard_chars / max(1, len(non_ws))
    alnum_chars = sum(1 for c in non_ws if c.isalnum())
    if alnum_chars == 0:
        return {
            "score": 0.0,
            "valid_token_ratio": 0.0,
            "char_consistency": 0.0,
            "mean_confidence": None,
            "word_count": 0,
            "alnum_chars": 0,
            "suspicious": True,
        }

    confs = [w.confidence for w in words]
    mean_conf = (sum(confs) / len(confs)) if confs else 0.0
    conf_norm = mean_conf / 100.0

    # Completeness scales with sqrt over expected page tokens (saturating cleanly near ~75 tokens)
    # so missing half a page is penalized while over-fragmented noisy passes do not beat cleaner ones.
    completeness = min(1.0, (len(alnum_tokens) / 75.0) ** 0.5)

    # Penalize isolated single-punctuation garbage pretending to have high confidence.
    if alnum_chars <= 2 and len(tokens) <= 2 and valid_token_ratio < 0.7:
        completeness *= 0.1

    # Penalize merged unhyphenated word blobs (e.g. missing spaces between consecutive words)
    # and excessive single-character noise fragments without touching valid French elisions/digits.
    merged_tokens = sum(
        1 for tok in alnum_tokens
        if "-" not in tok and "/" not in tok and sum(c.isalpha() for c in tok) >= 20
    )
    single_junk = sum(
        1 for tok in tokens
        if len(tok) == 1 and not tok.isdigit() and tok.lower() not in {"a", "à", "y", "i", "l", "d", "n", "c", "s", "m", "t", "u"}
    )
    merge_penalty = min(0.20, 0.06 * merged_tokens)
    frag_penalty = min(0.15, 0.40 * (single_junk / max(1, len(tokens)))) if single_junk >= 3 else 0.0

    raw_score = max(
        0.0,
        0.40 * conf_norm
        + 0.32 * completeness
        + 0.16 * valid_token_ratio
        + 0.12 * char_consistency
        - merge_penalty
        - frag_penalty,
    )

    # Detect incomplete extraction on heavily inked / shaded scans despite high per-word conf.
    ink_per_char = (foreground_ink_pixels / max(1, alnum_chars)) if foreground_ink_pixels > 25_000 else 0.0
    dense_ink_underextracted = foreground_ink_pixels > 25_000 and (alnum_chars < 45 or ink_per_char > 550.0)
    suspicious = (
        valid_token_ratio < 0.65
        or char_consistency < 0.80
        or (foreground_ink_ratio > 0.012 and alnum_chars < 30)
        or dense_ink_underextracted
    )
    return {
        "score": round(raw_score, 4),
        "valid_token_ratio": round(valid_token_ratio, 4),
        "char_consistency": round(char_consistency, 4),
        "mean_confidence": round(mean_conf, 2) if confs else None,
        "word_count": len(words),
        "alnum_chars": alnum_chars,
        "suspicious": suspicious,
    }


def _should_accept_fast_path(
    metrics: dict[str, Any],
    *,
    has_ink: bool,
    uneven_lighting: bool = False,
) -> bool:
    """Decide whether Candidate 1 is strong enough to skip additional OCR passes."""

    if not has_ink and metrics["alnum_chars"] == 0:
        return True

    mean_conf = metrics["mean_confidence"]
    if mean_conf is None or metrics["alnum_chars"] == 0:
        return False

    if metrics["suspicious"]:
        return False

    fast_conf = float(settings.OCR_FAST_PATH_CONFIDENCE)
    fast_words = max(1, int(settings.OCR_FAST_PATH_MIN_WORDS))
    if uneven_lighting and metrics["word_count"] < fast_words:
        return False

    if mean_conf >= fast_conf and metrics["word_count"] >= fast_words:
        return True

    # Small clean notices/titles (1-5 words) with very high confidence stay fast-path.
    if (
        not uneven_lighting
        and metrics["word_count"] >= 1
        and mean_conf >= max(fast_conf, 88.0)
        and metrics["valid_token_ratio"] >= 0.75
    ):
        return True

    return False


def _run_tesseract_pass(
    image_array: np.ndarray,
    *,
    executable_path: str,
    lang_spec: str,
    psm: int,
    timeout_seconds: int,
) -> tuple[str, list[OcrWordConfidence], float | None]:
    """Execute one pytesseract.image_to_data pass and return (raw_text, words, mean_conf)."""

    config = _build_tesseract_config(
        oem=settings.OCR_OEM,
        psm=psm,
        dpi=settings.OCR_USER_DEFINED_DPI,
        preserve_interword_spaces=False,
    )
    _apply_tesseract_cmd(executable_path)
    data = pytesseract.image_to_data(
        image_array,
        lang=lang_spec,
        config=config,
        output_type=Output.DICT,
        timeout=max(1, int(timeout_seconds)),
    )
    raw_text, words = _reconstruct_text_and_words(data)
    mean_conf = (
        round(sum(word.confidence for word in words) / len(words), 2)
        if words
        else None
    )
    return raw_text, words, mean_conf


def run_ocr_on_image_bytes(
    image_bytes: bytes,
    languages: Sequence[str] | str | None = None,
    *,
    timeout_seconds: int | None = None,
    psm: int | None = None,
    strategy: str | None = None,
    postprocess: bool | None = None,
) -> OcrResult:
    """Run Tesseract OCR on raw image bytes with adaptive preprocessing, timeout, and scoring.

    Uses a single fast pass when initial recognition quality is strong, and triggers
    controlled fallback candidates (adaptive thresholding, Otsu, PSM 6/4) only when
    initial output is empty, low-confidence, or suspicious.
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
    primary_psm = int(psm if psm is not None else settings.OCR_DEFAULT_PSM)
    primary_strategy = (strategy or settings.OCR_PREPROCESSING_STRATEGY or "auto").strip().lower()
    if primary_strategy not in VALID_PREPROCESSING_STRATEGIES:
        raise OcrPreprocessingError(f"Stratégie de prétraitement inconnue : {primary_strategy}.")

    do_postprocess = (
        bool(postprocess)
        if postprocess is not None
        else bool(settings.OCR_POSTPROCESS_ENABLED)
    )
    max_attempts = max(1, int(settings.OCR_MAX_ATTEMPTS))
    semaphore = _get_ocr_semaphore()

    started = time.monotonic()
    deadline = started + effective_timeout
    base_gray: np.ndarray | None = None
    primary_img: np.ndarray | None = None
    fallback_img: np.ndarray | None = None

    with semaphore:
        try:
            base_gray, width, height = _load_grayscale_from_bytes(image_bytes)
            uneven_lighting = _measure_illumination_nonuniformity(base_gray) >= 22.0

            if primary_strategy in ("auto", "grayscale"):
                primary_img = _enhance_grayscale_for_ocr(base_gray)
                skew_angle = 0.0
                if settings.OCR_DESKEW_ENABLED and primary_img.shape[:2] != base_gray.shape[:2]:
                    skew_angle = estimate_skew_angle(primary_img)
            else:
                primary_img, skew_angle = apply_preprocessing_strategy(
                    base_gray,
                    strategy=primary_strategy,
                    deskew=True,
                )

            has_ink = _has_meaningful_ink(primary_img)
            if primary_img.size > 0:
                fg_mask = (
                    cv2.GaussianBlur(primary_img, (25, 25), 0).astype(np.int16)
                    - primary_img.astype(np.int16)
                ) > 16
                fg_pixels = int(np.count_nonzero(fg_mask))
                fg_ratio = float(fg_pixels / primary_img.size)
            else:
                fg_pixels = 0
                fg_ratio = 0.0

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OcrTimeoutError(
                    f"Le traitement OCR a dépassé le délai maximal ({effective_timeout}s)."
                )

            raw_1, words_1, conf_1 = _run_tesseract_pass(
                primary_img,
                executable_path=availability.executable_path,
                lang_spec=lang_spec,
                psm=primary_psm,
                timeout_seconds=max(1, int(math.ceil(remaining))),
            )
            score_1 = score_ocr_candidate(
                raw_1,
                words_1,
                foreground_ink_ratio=fg_ratio,
                foreground_ink_pixels=fg_pixels,
            )

            candidates: list[dict[str, Any]] = [
                {
                    "strategy": primary_strategy,
                    "psm": primary_psm,
                    "raw_text": raw_1,
                    "words": words_1,
                    "mean_confidence": conf_1,
                    **score_1,
                }
            ]

            best = candidates[0]

            # Execute bounded fallback candidates only when fast-path quality criteria fail.
            run_fallbacks = (
                strategy is None
                and max_attempts > 1
                and has_ink
                and not _should_accept_fast_path(
                    score_1, has_ink=has_ink, uneven_lighting=uneven_lighting
                )
            )

            if run_fallbacks:
                fallback_specs = [
                    ("adaptive_gaussian", 3),
                    ("illumination", 3 if primary_psm != 3 else 3),
                    ("otsu", 6 if primary_psm != 6 else 4),
                ]
                for cand_strategy, cand_psm in fallback_specs:
                    if len(candidates) >= max_attempts:
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 1.0:
                        break
                    cand_timeout = min(
                        max(1, int(math.ceil(remaining))),
                        max(4, effective_timeout // 2),
                    )

                    if cand_strategy == "adaptive_gaussian":
                        fallback_img = binarize_adaptive_gaussian(primary_img)
                    elif cand_strategy == "otsu":
                        fallback_img = binarize_otsu(primary_img)
                    elif cand_strategy == "illumination":
                        fallback_img = normalize_illumination_and_contrast(
                            primary_img, force_clahe=False, force_background_division=True
                        )
                    elif cand_strategy == "clahe":
                        fallback_img = normalize_illumination_and_contrast(primary_img, force_clahe=True)
                    else:
                        fallback_img, _ = apply_preprocessing_strategy(
                            base_gray, strategy=cand_strategy, deskew=True
                        )

                    try:
                        raw_k, words_k, conf_k = _run_tesseract_pass(
                            fallback_img,
                            executable_path=availability.executable_path,
                            lang_spec=lang_spec,
                            psm=cand_psm,
                            timeout_seconds=cand_timeout,
                        )
                    except (subprocess.TimeoutExpired, OcrTimeoutError):
                        if best["alnum_chars"] > 0:
                            logger.warning(
                                "Repli OCR (%s/PSM %s) expiré ; conservation du meilleur résultat déjà obtenu.",
                                cand_strategy,
                                cand_psm,
                            )
                            break
                        raise
                    except RuntimeError as exc:
                        if "timeout" in str(exc).lower() and best["alnum_chars"] > 0:
                            logger.warning(
                                "Repli OCR (%s/PSM %s) expiré ; conservation du meilleur résultat déjà obtenu.",
                                cand_strategy,
                                cand_psm,
                            )
                            break
                        raise
                    finally:
                        if fallback_img is not None:
                            del fallback_img
                            fallback_img = None

                    score_k = score_ocr_candidate(
                        raw_k,
                        words_k,
                        foreground_ink_ratio=fg_ratio,
                        foreground_ink_pixels=fg_pixels,
                    )
                    cand_entry = {
                        "strategy": cand_strategy,
                        "psm": cand_psm,
                        "raw_text": raw_k,
                        "words": words_k,
                        "mean_confidence": conf_k,
                        **score_k,
                    }
                    candidates.append(cand_entry)

                    # Prefer candidates that meaningfully expand valid recognized text when quality is solid,
                    # preventing high-confidence partial passes from beating complete extractions.
                    expands_coverage = (
                        cand_entry["alnum_chars"] >= max(best["alnum_chars"] * 1.4, best["alnum_chars"] + 60)
                        and cand_entry["valid_token_ratio"] >= 0.78
                        and (cand_entry["mean_confidence"] or 0.0) >= 70.0
                    )
                    if cand_entry["alnum_chars"] > 0 and (
                        cand_entry["score"] > best["score"] + 0.01 or expands_coverage
                    ):
                        best = cand_entry
                        if _should_accept_fast_path(
                            score_k, has_ink=has_ink, uneven_lighting=False
                        ):
                            break

            if best["alnum_chars"] == 0:
                raw_text = ""
                final_text = ""
                best_words = []
                best_confidence = None
            else:
                raw_text = best["raw_text"]
                final_text = postprocess_ocr_text(raw_text) if do_postprocess else raw_text
                best_words = best["words"]
                best_confidence = best["mean_confidence"]
            elapsed_ms = int((time.monotonic() - started) * 1000)

            summaries = [
                {
                    "strategy": c["strategy"],
                    "psm": c["psm"],
                    "score": c["score"],
                    "mean_confidence": c["mean_confidence"],
                    "word_count": c["word_count"],
                }
                for c in candidates
            ]

            return OcrResult(
                text=final_text,
                raw_text=raw_text,
                has_text=bool(final_text.strip()),
                languages=requested_langs,
                word_count=len(best_words),
                mean_confidence=best_confidence,
                words=best_words,
                image_width=width,
                image_height=height,
                duration_ms=elapsed_ms,
                selected_strategy=best["strategy"],
                selected_psm=best["psm"],
                deskew_angle_deg=skew_angle,
                attempts_count=len(candidates),
                candidate_summaries=summaries,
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
            if fallback_img is not None:
                del fallback_img
            if primary_img is not None:
                del primary_img
            if base_gray is not None:
                del base_gray
