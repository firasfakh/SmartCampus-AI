"""Unit and integration tests for the independent OCR engine (SA-44 Lot 1)."""

from __future__ import annotations

import glob
import io
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont, features

from app.core.config import settings
from app.services import ocr_engine
from app.services.ocr_engine import (
    OcrImageTooLargeError,
    OcrInvalidImageError,
    OcrLanguageNotAvailableError,
    OcrPreprocessingError,
    OcrProcessingError,
    OcrTimeoutError,
    OcrUnavailableError,
    OcrWordConfidence,
    _has_meaningful_ink,
    _measure_paper_background_noise,
    apply_preprocessing_strategy,
    binarize_adaptive_gaussian,
    binarize_adaptive_mean,
    binarize_otsu,
    deskew_image,
    estimate_median_char_height,
    estimate_skew_angle,
    is_ocr_available,
    normalize_illumination_and_contrast,
    postprocess_ocr_text,
    preprocess_image,
    reduce_noise,
    run_ocr_on_image_bytes,
    score_ocr_candidate,
    upscale_if_low_resolution,
)


# ---------------------------------------------------------------- helpers


def _make_text_image_bytes(
    lines: list[str],
    fmt: str = "PNG",
    size: tuple[int, int] = (900, 300),
) -> bytes:
    """Render high-contrast black text on white background into PNG or JPEG bytes."""

    img = Image.new("RGB", size, color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    font = None
    for font_size in (42, 36):
        try:
            font = ImageFont.truetype("arial.ttf", font_size)
            break
        except OSError:
            pass
    if font is None:
        try:
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36
            )
        except OSError:
            font = ImageFont.load_default(size=32) if hasattr(ImageFont, "load_default") else ImageFont.load_default()

    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(0, 0, 0), font=font)
        y += 70

    buf = io.BytesIO()
    img.save(buf, format=fmt)
    img.close()
    return buf.getvalue()


def _make_blank_image_bytes(fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", (400, 200), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    img.close()
    return buf.getvalue()


# ================================================================== Availability


class TestOcrAvailability:
    def test_all_languages_available(self):
        with (
            patch.object(ocr_engine, "_resolve_tesseract_cmd", return_value="/usr/bin/tesseract"),
            patch.object(ocr_engine.pytesseract, "get_tesseract_version", return_value="5.4.0"),
            patch.object(
                ocr_engine.pytesseract,
                "get_languages",
                return_value=["ara", "eng", "fra", "osd"],
            ),
        ):
            status = is_ocr_available(["fra", "eng", "ara"])

        assert status.engine_available is True
        assert status.fully_operational is True
        assert status.executable_path == "/usr/bin/tesseract"
        assert status.version == "5.4.0"
        assert status.available_languages == ["fra", "eng", "ara"]
        assert status.missing_languages == []
        assert status.error is None

    def test_partial_languages_missing_reported_individually(self):
        with (
            patch.object(ocr_engine, "_resolve_tesseract_cmd", return_value="/usr/bin/tesseract"),
            patch.object(ocr_engine.pytesseract, "get_tesseract_version", return_value="5.4.0"),
            patch.object(
                ocr_engine.pytesseract,
                "get_languages",
                return_value=["eng", "fra"],
            ),
        ):
            status = is_ocr_available(["fra", "eng", "ara"])

        assert status.engine_available is True
        assert status.fully_operational is False
        assert status.available_languages == ["fra", "eng"]
        assert status.missing_languages == ["ara"]
        assert status.error is not None
        assert "ara" in status.error

    def test_tesseract_unavailable_does_not_crash(self):
        with patch.object(ocr_engine, "_resolve_tesseract_cmd", return_value=None):
            status = is_ocr_available(["fra", "eng", "ara"])

        assert status.engine_available is False
        assert status.fully_operational is False
        assert status.executable_path is None
        assert status.available_languages == []
        assert status.missing_languages == ["fra", "eng", "ara"]
        assert status.error

    def test_windows_manual_configuration_resolution(self, tmp_path: Path, monkeypatch):
        fake_exe = tmp_path / "Tesseract-OCR" / "tesseract.exe"
        fake_exe.parent.mkdir(parents=True, exist_ok=True)
        fake_exe.write_bytes(b"")

        monkeypatch.setattr(settings, "OCR_TESSERACT_CMD", str(fake_exe))
        assert ocr_engine._resolve_tesseract_cmd() == str(fake_exe)

        monkeypatch.setattr(settings, "OCR_TESSERACT_CMD", str(tmp_path / "missing.exe"))
        assert ocr_engine._resolve_tesseract_cmd() is None

        monkeypatch.setattr(settings, "OCR_TESSERACT_CMD", None)
        monkeypatch.setattr(ocr_engine.shutil, "which", lambda _cmd: None)
        monkeypatch.setenv("TESSERACT_CMD", str(fake_exe))
        assert ocr_engine._resolve_tesseract_cmd() == str(fake_exe)

        monkeypatch.delenv("TESSERACT_CMD", raising=False)
        if os.name == "nt":
            monkeypatch.setenv("ProgramFiles", str(tmp_path))
            assert ocr_engine._resolve_tesseract_cmd() == str(fake_exe)


# ================================================================== Preprocessing


class TestOcrPreprocessing:
    def test_preprocess_loads_and_converts_rgba_to_grayscale(self):
        img = Image.new("RGBA", (320, 120), color=(255, 255, 255, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, 100, 80], fill=(0, 0, 0, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        img.close()

        processed = preprocess_image(buf.getvalue())

        assert isinstance(processed, np.ndarray)
        assert processed.ndim == 2
        assert processed.dtype == np.uint8
        assert processed.size > 0
        # Transparent white background stays bright (not black).
        assert int(processed[0, 0]) > 200

    def test_preprocess_corrects_exif_orientation(self):
        # Create a 200x100 landscape image tagged with EXIF Orientation=6 (90 deg CW -> 100x200).
        img = Image.new("RGB", (800, 400), color=(255, 255, 255))
        exif = img.getexif()
        exif[0x0112] = 6  # Orientation: Rotate 90 CW
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif.tobytes())
        img.close()

        processed = preprocess_image(buf.getvalue())

        # After EXIF transpose, height (800) > width (400) (or scaled proportionally).
        assert processed.shape[0] > processed.shape[1]

    def test_preprocess_accepts_pil_image_and_cmyk(self):
        cmyk = Image.new("CMYK", (700, 700), color=(0, 0, 0, 0))
        try:
            processed = preprocess_image(cmyk)
            assert processed.shape == (700, 700)
            assert processed.dtype == np.uint8
        finally:
            cmyk.close()


# ================================================================== Mocked Recognition & Errors


class TestOcrRecognitionAndErrors:
    def _mock_available(self, installed=None):
        langs = installed if installed is not None else ["ara", "eng", "fra"]
        return (
            patch.object(ocr_engine, "_resolve_tesseract_cmd", return_value="tesseract"),
            patch.object(ocr_engine.pytesseract, "get_tesseract_version", return_value="5.4.0"),
            patch.object(ocr_engine.pytesseract, "get_languages", return_value=langs),
        )

    def test_mocked_recognition_png_jpeg_multilang_and_confidence(self):
        fake_data = {
            "block_num": [1, 1, 1, 1, 1],
            "par_num": [1, 1, 1, 1, 1],
            "line_num": [0, 1, 1, 2, 2],
            "word_num": [0, 1, 2, 1, 2],
            "conf": [-1, 95, 85, -1, 90],
            "text": ["", "Admission", "IIT", "", "2026"],
        }

        p1, p2, p3 = self._mock_available()
        with (
            p1,
            p2,
            p3,
            patch.object(
                ocr_engine.pytesseract, "image_to_data", return_value=fake_data
            ) as mock_itd,
        ):
            png_res = run_ocr_on_image_bytes(
                _make_text_image_bytes(["Admission IIT", "2026"], fmt="PNG"),
                languages=["fra", "eng"],
            )
            jpeg_res = run_ocr_on_image_bytes(
                _make_text_image_bytes(["Admission IIT", "2026"], fmt="JPEG"),
                languages="fra+eng",
            )

        assert mock_itd.call_count == 2
        assert png_res.has_text is True
        assert png_res.text == "Admission IIT\n2026"
        assert png_res.languages == ["fra", "eng"]
        assert png_res.word_count == 3
        assert png_res.mean_confidence == 90.0
        assert all(w.confidence >= 0 for w in png_res.words)
        assert jpeg_res.text == "Admission IIT\n2026"

    def test_valid_image_with_no_text_detected_is_not_error(self):
        empty_data = {
            "block_num": [1],
            "par_num": [0],
            "line_num": [0],
            "word_num": [0],
            "conf": [-1],
            "text": ["   "],
        }
        p1, p2, p3 = self._mock_available()
        with (
            p1,
            p2,
            p3,
            patch.object(ocr_engine.pytesseract, "image_to_data", return_value=empty_data),
        ):
            res = run_ocr_on_image_bytes(_make_blank_image_bytes(), languages=["fra"])

        assert res.has_text is False
        assert res.text == ""
        assert res.word_count == 0
        assert res.mean_confidence is None

    def test_invalid_or_empty_image_raises_controlled_error(self):
        p1, p2, p3 = self._mock_available()
        with p1, p2, p3:
            with pytest.raises(OcrInvalidImageError):
                run_ocr_on_image_bytes(b"", languages=["fra"])

            with pytest.raises(OcrInvalidImageError):
                run_ocr_on_image_bytes(b"not-an-image-payload", languages=["fra"])

    def test_missing_language_raises_explicit_error(self):
        p1, p2, p3 = self._mock_available(installed=["eng", "fra"])
        with p1, p2, p3:
            with pytest.raises(OcrLanguageNotAvailableError) as exc_info:
                run_ocr_on_image_bytes(
                    _make_blank_image_bytes(),
                    languages=["fra", "ara"],
                )

        assert exc_info.value.missing_languages == ["ara"]
        assert "ara" in str(exc_info.value)

    def test_engine_unavailable_raises_controlled_error(self):
        with patch.object(ocr_engine, "_resolve_tesseract_cmd", return_value=None):
            with pytest.raises(OcrUnavailableError):
                run_ocr_on_image_bytes(_make_blank_image_bytes(), languages=["fra"])

    def test_timeout_raises_controlled_error(self):
        p1, p2, p3 = self._mock_available()
        with (
            p1,
            p2,
            p3,
            patch.object(
                ocr_engine.pytesseract,
                "image_to_data",
                side_effect=RuntimeError("Tesseract process timeout"),
            ),
        ):
            with pytest.raises(OcrTimeoutError):
                run_ocr_on_image_bytes(
                    _make_blank_image_bytes(),
                    languages=["fra"],
                    timeout_seconds=1,
                )

        # Also cover direct subprocess.TimeoutExpired propagation.
        p1, p2, p3 = self._mock_available()
        with (
            p1,
            p2,
            p3,
            patch.object(
                ocr_engine.pytesseract,
                "image_to_data",
                side_effect=subprocess.TimeoutExpired(cmd="tesseract", timeout=1),
            ),
        ):
            with pytest.raises(OcrTimeoutError):
                run_ocr_on_image_bytes(
                    _make_blank_image_bytes(),
                    languages=["fra"],
                    timeout_seconds=1,
                )

    def test_preprocessing_error_raises_controlled_error(self):
        p1, p2, p3 = self._mock_available()
        with (
            p1,
            p2,
            p3,
            patch.object(
                ocr_engine,
                "_enhance_grayscale_for_ocr",
                side_effect=OcrPreprocessingError("Erreur prétraitement simulée"),
            ),
        ):
            with pytest.raises(OcrPreprocessingError):
                run_ocr_on_image_bytes(_make_blank_image_bytes(), languages=["fra"])

    def test_tesseract_failure_raises_processing_error(self):
        p1, p2, p3 = self._mock_available()
        with (
            p1,
            p2,
            p3,
            patch.object(
                ocr_engine.pytesseract,
                "image_to_data",
                side_effect=RuntimeError("Internal tesseract failure"),
            ),
        ):
            with pytest.raises(OcrProcessingError):
                run_ocr_on_image_bytes(_make_blank_image_bytes(), languages=["fra"])

    def test_image_too_large_bytes_and_resolution(self, monkeypatch):
        p1, p2, p3 = self._mock_available()
        monkeypatch.setattr(settings, "OCR_MAX_IMAGE_BYTES", 50)
        with p1, p2, p3:
            with pytest.raises(OcrImageTooLargeError):
                run_ocr_on_image_bytes(_make_blank_image_bytes(), languages=["fra"])

        monkeypatch.setattr(settings, "OCR_MAX_IMAGE_BYTES", 10 * 1024 * 1024)
        monkeypatch.setattr(settings, "OCR_MAX_IMAGE_DIMENSION", 100)
        p1, p2, p3 = self._mock_available()
        with p1, p2, p3:
            with pytest.raises(OcrImageTooLargeError):
                run_ocr_on_image_bytes(_make_blank_image_bytes(), languages=["fra"])


# ================================================================== Real Tesseract Integration


def test_real_tesseract_ocr_integration_png_jpeg_and_multilang():
    """Run real Tesseract OCR if installed locally; otherwise explicitly skip."""

    status = is_ocr_available(["fra", "eng"])
    if not status.engine_available:
        pytest.skip(f"Tesseract OCR indisponible localement : {status.error}")
    if not status.available_languages:
        pytest.skip("Aucune langue Tesseract utilisable pour le test d'intégration.")

    lang_to_use = "eng" if "eng" in status.available_languages else status.available_languages[0]
    png_bytes = _make_text_image_bytes(
        ["SMARTCAMPUS ADMISSION 2026", "GENIE INFORMATIQUE"],
        fmt="PNG",
    )
    jpeg_bytes = _make_text_image_bytes(
        ["SMARTCAMPUS ADMISSION 2026", "DOCUMENT OFFICIEL"],
        fmt="JPEG",
    )

    png_result = run_ocr_on_image_bytes(png_bytes, languages=[lang_to_use])
    jpeg_result = run_ocr_on_image_bytes(jpeg_bytes, languages=[lang_to_use])

    assert png_result.has_text is True
    assert "SMARTCAMPUS" in png_result.text.upper()
    assert png_result.word_count >= 2
    assert png_result.mean_confidence is not None
    assert 0.0 <= png_result.mean_confidence <= 100.0

    assert jpeg_result.has_text is True
    assert "SMARTCAMPUS" in jpeg_result.text.upper()

    # Test French + English combined when both are installed.
    if "fra" in status.available_languages and "eng" in status.available_languages:
        fr_bytes = _make_text_image_bytes(
            ["Conditions d'admission 2026", "Frais de scolarite"],
            fmt="PNG",
        )
        fr_res = run_ocr_on_image_bytes(fr_bytes, languages=["fra", "eng"])
        assert fr_res.has_text is True
        assert "ADMISSION" in fr_res.text.upper()


def _find_arabic_ttf_font() -> str | None:
    """Locate a TTF font supporting Arabic RTL shaping for test rendering."""

    candidates = [
        "/winfonts/arial.ttf",
        "/winfonts/tahoma.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/amiri/Amiri-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return None


def test_real_tesseract_ocr_arabic_integration():
    """Run real Tesseract OCR with Arabic (`ara`) on a rendered Arabic TTF image."""

    status = is_ocr_available(["ara"])
    if not status.engine_available:
        pytest.skip(f"Tesseract OCR indisponible localement : {status.error}")
    if "ara" in status.missing_languages:
        pytest.skip("Langue arabe ('ara') absente dans Tesseract.")
    if not features.check("raqm"):
        pytest.skip("Pillow libraqm indisponible pour le rendu RTL arabe.")

    font_path = _find_arabic_ttf_font()
    if font_path is None:
        pytest.skip("Aucune police TTF arabe adaptée (Arial/Tahoma/Noto/Amiri) disponible.")

    lines = [
        "شروط القبول في الجامعة",
        "التسجيل في كلية الهندسة 2026",
        "تقديم ملف الطالب والشهادة",
    ]
    img = Image.new("RGB", (1400, 420), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(font_path, 48)
    y = 90
    for line in lines:
        draw.text(
            (700, y),
            line,
            fill=(0, 0, 0),
            font=font,
            direction="rtl",
            language="ar",
            anchor="mm",
        )
        y += 105

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    img.close()

    res = run_ocr_on_image_bytes(buf.getvalue(), languages=["ara"])

    assert res.has_text is True
    assert res.languages == ["ara"]
    assert res.word_count >= 10
    assert res.mean_confidence is not None and res.mean_confidence > 70.0
    for expected_token in ("شروط", "القبول", "الجامعة", "الهندسة", "2026", "الطالب", "الشهادة"):
        assert expected_token in res.text


def test_real_tesseract_timeout_kills_process_and_releases_resources():
    """Trigger a real Tesseract subprocess timeout and verify process/resource cleanup."""

    status = is_ocr_available(["eng"])
    if not status.engine_available:
        pytest.skip(f"Tesseract OCR indisponible localement : {status.error}")
    if "eng" in status.missing_languages:
        pytest.skip("Langue anglaise ('eng') absente dans Tesseract.")

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    if not Path(font_path).is_file():
        font_path = "arial.ttf"

    img = Image.new("L", (3800, 3800), 255)
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(font_path, 20)
    except OSError:
        font = ImageFont.load_default()

    line = "SmartCampus AI Admission Engineering Program 2026 Tuition Fees Schedule " * 3
    for y in range(20, 3760, 26):
        draw.text((20, y), line, fill=0, font=font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    img.close()
    payload = buf.getvalue()

    fds_before = len(glob.glob("/proc/self/fd/*")) if Path("/proc/self/fd").is_dir() else None
    tmp_dir = Path(tempfile.gettempdir())
    tess_tmp_before = set(tmp_dir.glob("tess_*"))

    with pytest.raises(OcrTimeoutError):
        run_ocr_on_image_bytes(payload, languages=["eng"], timeout_seconds=1)

    if Path("/proc").is_dir():
        running_comms = []
        for proc_comm in glob.glob("/proc/[0-9]*/comm"):
            try:
                running_comms.append(Path(proc_comm).read_text(encoding="utf-8").strip())
            except OSError:
                pass
        assert "tesseract" not in running_comms

    if fds_before is not None:
        fds_after = len(glob.glob("/proc/self/fd/*"))
        assert fds_after <= fds_before

    tess_tmp_after = set(tmp_dir.glob("tess_*"))
    assert tess_tmp_after <= tess_tmp_before


# ================================================================== Optimization Unit Tests


class TestOcrOptimizationPipeline:
    def test_estimate_skew_angle_and_deskew_corrects_tilt_and_skips_straight(self):
        import cv2

        straight_bytes = _make_text_image_bytes(
            [
                "INSTITUT INTERNATIONAL DE TECHNOLOGIE",
                "Modalites d inscription administrative 2026",
                "Service scolarite et examens",
            ],
            fmt="PNG",
            size=(1100, 360),
        )
        with Image.open(io.BytesIO(straight_bytes)) as pil_straight:
            straight_gray = np.asarray(pil_straight.convert("L"), dtype=np.uint8)

        assert estimate_skew_angle(straight_gray) == 0.0

        # Tilt by -6 degrees counter-clockwise; deskew should detect & straighten near +6 deg.
        h, w = straight_gray.shape
        mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), -6.0, 1.0)
        tilted = cv2.warpAffine(
            straight_gray, mat, (w + 40, h + 40), borderMode=cv2.BORDER_CONSTANT, borderValue=255
        )
        detected = estimate_skew_angle(tilted)
        assert 4.0 <= abs(detected) <= 8.0

        deskewed, applied = deskew_image(tilted)
        assert applied == detected
        assert abs(estimate_skew_angle(deskewed)) <= 1.2

    def test_illumination_normalization_and_binarization_modes(self):
        raw_bytes = _make_text_image_bytes(
            ["Attestation officielle 2026", "Dossier universitaire"],
            fmt="PNG",
            size=(950, 260),
        )
        with Image.open(io.BytesIO(raw_bytes)) as pil_img:
            gray = np.asarray(pil_img.convert("L"), dtype=np.uint8)

        h, w = gray.shape
        xx = np.linspace(1.0, 0.35, w, dtype=np.float32)[None, :]
        shadowed = np.clip(gray.astype(np.float32) * xx, 0, 255).astype(np.uint8)

        normalized = normalize_illumination_and_contrast(shadowed)
        assert int(normalized[:, -40:].mean()) > int(shadowed[:, -40:].mean()) + 60

        for fn in (binarize_otsu, binarize_adaptive_gaussian, binarize_adaptive_mean):
            binary = fn(normalized)
            assert binary.shape == normalized.shape
            assert set(np.unique(binary)).issubset({0, 255})

        with pytest.raises(OcrPreprocessingError):
            apply_preprocessing_strategy(gray, strategy="unknown_mode")

    def test_upscaling_and_denoise_guards(self):
        blank = np.full((300, 300), 255, dtype=np.uint8)
        assert upscale_if_low_resolution(blank).shape == (300, 300)

        wide_text = np.full((400, 1400), 250, dtype=np.uint8)
        wide_text[100:120, 100:500] = 20
        assert upscale_if_low_resolution(wide_text).shape == (400, 1400)

        small_text = np.full((220, 500), 250, dtype=np.uint8)
        small_text[60:80, 60:260] = 20
        assert upscale_if_low_resolution(small_text).shape == (440, 1000)

        rng = np.random.default_rng(7)
        noisy = np.full((360, 500), 245, dtype=np.uint8)
        mask = rng.random(noisy.shape)
        noisy[mask < 0.02] = 10
        denoised = reduce_noise(noisy)
        assert int((denoised < 50).sum()) < int((noisy < 50).sum())

    def test_postprocess_ocr_text_preserves_codes_and_rejoins_hyphens(self):
        raw = (
            "Modalités  d'inscrip-\ntion   2026\n\n\n"
            "Référence : ADM-\n2026-IIT-04819\tMatricule : 26GL0942B\x00\u200b\n"
            "شروط القبول 15/09/2026"
        )
        cleaned = postprocess_ocr_text(raw)
        assert "Modalités d'inscription 2026" in cleaned
        assert "ADM-\n2026-IIT-04819" in cleaned
        assert "26GL0942B" in cleaned
        assert "15/09/2026" in cleaned
        assert "شروط القبول" in cleaned
        assert "\x00" not in cleaned and "\u200b" not in cleaned

    def test_multi_signal_scoring_and_fallback_selection_mocked(self):
        junk_words = [OcrWordConfidence("|", 92.0, 1, 1, 1), OcrWordConfidence("~", 91.0, 1, 1, 2)]
        good_words = [
            OcrWordConfidence(w, 89.0, 1, 1, i + 1)
            for i, w in enumerate(
                ["Attestation", "universitaire", "officielle", "IIT", "2026", "inscription", "validée"]
            )
        ]
        junk_score = score_ocr_candidate("| ~", junk_words)
        good_score = score_ocr_candidate(
            "Attestation universitaire officielle IIT 2026 inscription validée", good_words
        )
        assert good_score["score"] > junk_score["score"]
        assert junk_score["suspicious"] is True
        assert good_score["suspicious"] is False

        pass_1_weak = {
            "block_num": [1, 1],
            "par_num": [1, 1],
            "line_num": [1, 1],
            "word_num": [1, 2],
            "conf": [92, 91],
            "text": ["|", "~"],
        }
        pass_2_strong = {
            "block_num": [1] * 7,
            "par_num": [1] * 7,
            "line_num": [1] * 7,
            "word_num": list(range(1, 8)),
            "conf": [90] * 7,
            "text": ["Attestation", "d'inscrip-", "tion", "IIT", "2026", "dossier", "complet"],
        }

        with (
            patch.object(ocr_engine, "_resolve_tesseract_cmd", return_value="tesseract"),
            patch.object(ocr_engine.pytesseract, "get_tesseract_version", return_value="5.5.0"),
            patch.object(ocr_engine.pytesseract, "get_languages", return_value=["fra", "eng"]),
            patch.object(
                ocr_engine.pytesseract,
                "image_to_data",
                side_effect=[pass_1_weak, pass_2_strong],
            ) as mock_itd,
        ):
            res = run_ocr_on_image_bytes(
                _make_text_image_bytes(["Attestation IIT 2026", "Dossier complet"], fmt="PNG"),
                languages=["fra"],
            )

        assert mock_itd.call_count == 2
        assert res.attempts_count == 2
        assert res.selected_strategy == "adaptive_gaussian"
        assert "Attestation" in res.text
        assert res.raw_text != ""
        assert len(res.candidate_summaries) == 2

    def test_reduce_noise_preserves_table_vertical_borders(self):
        img = np.full((340, 600), 255, dtype=np.uint8)
        # Draw crisp 2px horizontal and vertical grid borders.
        img[40:42, 40:560] = 30
        img[300:302, 40:560] = 30
        img[40:302, 40:42] = 30
        img[40:302, 280:282] = 30
        img[40:302, 558:560] = 30

        denoised = reduce_noise(img)
        # Border intersections and 2px vertical ruling lines must stay intact (not broken into segments).
        assert np.array_equal(denoised[40:302, 280:282], img[40:302, 280:282])
        assert int(denoised[40, 280]) == 30


def _pick_latin_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def test_real_bordered_table_legitimate_pipes_codes_and_plain_text():
    """Verify bordered tables avoid fake `|` artifacts while preserving real `|` chars, codes, and plain docs."""

    status = is_ocr_available(["fra", "eng"])
    if not status.engine_available or "fra" not in status.available_languages:
        pytest.skip("Tesseract OCR avec pack 'fra' indisponible.")

    font_hdr = _pick_latin_font(28)
    font_cell = _pick_latin_font(26)

    # 1. Table with vertical and horizontal borders (07_table_french pattern).
    tbl = Image.new("RGB", (1350, 420), (255, 255, 255))
    draw_tbl = ImageDraw.Draw(tbl)
    col_x = [40, 460, 700, 1020, 1300]
    row_y = [45, 115, 190, 265, 340]
    for y in row_y:
        draw_tbl.line([(col_x[0], y), (col_x[-1], y)], fill=(35, 35, 35), width=2)
    for x in col_x:
        draw_tbl.line([(x, row_y[0]), (x, row_y[-1])], fill=(35, 35, 35), width=2)

    headers = ["Filière", "Durée", "Droits annuels", "Code"]
    rows = [
        ["Génie Informatique", "3 ans", "4800 DT", "ING-INFO"],
        ["Génie Industriel", "3 ans", "4500 DT", "ING-IND"],
        ["Data Science et IA", "2 ans", "5200 DT", "MAS-DSIA"],
    ]
    for ci, htxt in enumerate(headers):
        draw_tbl.text((col_x[ci] + 18, row_y[0] + 18), htxt, fill=(10, 10, 10), font=font_hdr)
    for ri, rvals in enumerate(rows):
        for ci, val in enumerate(rvals):
            draw_tbl.text((col_x[ci] + 18, row_y[ri + 1] + 20), val, fill=(20, 20, 20), font=font_cell)

    tbl_buf = io.BytesIO()
    tbl.save(tbl_buf, format="PNG")
    tbl.close()

    res_tbl = run_ocr_on_image_bytes(tbl_buf.getvalue(), languages=["fra"])
    assert res_tbl.has_text is True
    assert "|" not in res_tbl.text
    for expected in ("Filière", "4800 DT", "ING-INFO", "Data Science et IA", "MAS-DSIA"):
        assert expected in res_tbl.text

    # 2. Legitimate pipe characters and administrative codes inside document text.
    pipe_bytes = _make_text_image_bytes(
        [
            "Option A | Option B | Code ADM-2026-IIT",
            "Matricule 26GL0942B | Date 29/09/2026",
        ],
        fmt="PNG",
        size=(1150, 260),
    )
    res_pipe = run_ocr_on_image_bytes(pipe_bytes, languages=["fra"])
    assert res_pipe.has_text is True
    assert res_pipe.text.count("|") >= 2
    assert "ADM-2026-IIT" in res_pipe.text
    assert "26GL0942B" in res_pipe.text
    assert "29/09/2026" in res_pipe.text

    # 3. Document without tables (plain accented French text).
    plain_bytes = _make_text_image_bytes(
        [
            "Direction de la Scolarité et des Examens",
            "Les étudiants admis doivent déposer leur dossier.",
        ],
        fmt="PNG",
        size=(1200, 260),
    )
    res_plain = run_ocr_on_image_bytes(plain_bytes, languages=["fra"])
    assert res_plain.has_text is True
    assert "|" not in res_plain.text
    assert "Scolarité" in res_plain.text
    assert "étudiants" in res_plain.text


def test_phase2_small_char_upscaling_ink_detection_and_scoring():
    """Verify Phase 2 character-height upscaling, sparse-ink detection, paper noise masking, and scoring."""

    font_small = _pick_latin_font(12)
    img = Image.new("RGB", (1300, 560), (244, 244, 244))
    draw = ImageDraw.Draw(img)
    lines = [
        "Établissement : Institut International de Technologie",
        "Département : Génie Logiciel et Systèmes",
        "Référence : ADM/SCOL/2025-2026/048",
        "Année universitaire : 2025-2026 | Matricule : 25GL0942B",
    ]
    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(35, 35, 35), font=font_small)
        y += 28
    gray_small = np.asarray(img.convert("L"), dtype=np.uint8)
    img.close()

    # Sparse ink (<2% pixels) must still be detected as meaningful text, never blank.
    assert _has_meaningful_ink(gray_small) is True
    blank = np.full((560, 1300), 244, dtype=np.uint8)
    assert _has_meaningful_ink(blank) is False

    # Paper-only noise measurement ignores dense text edges cleanly.
    _, paper_p75 = _measure_paper_background_noise(gray_small)
    assert paper_p75 < 1.5

    # Character height triggers upscaling even though width >= 1200.
    ch = estimate_median_char_height(gray_small)
    assert 6.0 <= ch < 17.0
    upscaled = upscale_if_low_resolution(gray_small, char_height=ch)
    assert upscaled.shape[0] > gray_small.shape[0]
    assert upscaled.shape[1] > gray_small.shape[1]

    # High-confidence partial extraction over heavy ink must be flagged suspicious; merged words penalized.
    partial_words = [OcrWordConfidence(f"W{i}", 95.0, 1, 1, i + 1) for i in range(8)]
    partial_score = score_ocr_candidate(
        " ".join(w.text for w in partial_words),
        partial_words,
        foreground_ink_pixels=60_000,
    )
    assert partial_score["suspicious"] is True

    merged_words = [
        OcrWordConfidence("AnnéeuniversitaireRéférencedossier", 92.0, 1, 1, 1),
        OcrWordConfidence("ÉtablissementDépartementScolarité", 92.0, 1, 1, 2),
    ]
    split_words = [
        OcrWordConfidence(w, 92.0, 1, 1, i + 1)
        for i, w in enumerate(["Année", "universitaire", "Référence", "dossier", "Établissement", "Département", "Scolarité"])
    ]
    assert score_ocr_candidate(" ".join(w.text for w in split_words), split_words)["score"] > score_ocr_candidate(
        " ".join(w.text for w in merged_words), merged_words
    )["score"]


def test_real_small_font_french_png_accents_and_codes():
    """Real Tesseract test on a wide (>=1200px) small-font French administrative PNG."""

    status = is_ocr_available(["fra", "eng"])
    if not status.engine_available or "fra" not in status.available_languages:
        pytest.skip("Tesseract OCR avec pack 'fra' indisponible.")

    font_small = _pick_latin_font(13)
    img = Image.new("RGB", (1280, 420), (242, 242, 242))
    draw = ImageDraw.Draw(img)
    lines = [
        "Établissement : Institut International de Technologie (IIT)",
        "Département : Génie Logiciel et Systèmes d'Information",
        "Référence : ADM/SCOL/2025-2026/048 — Année universitaire : 2025-2026",
        "Étudiant : BEN SALAH Yassine — Matricule : 25GL0942B",
    ]
    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(40, 40, 40), font=font_small)
        y += 34
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    img.close()

    res = run_ocr_on_image_bytes(buf.getvalue(), languages=["fra", "eng"])
    assert res.has_text is True
    assert res.mean_confidence is not None and res.mean_confidence >= 88.0
    for expected in (
        "Établissement",
        "Département",
        "Référence",
        "ADM/SCOL/2025-2026/048",
        "Année universitaire",
        "2025-2026",
        "25GL0942B",
    ):
        assert expected in res.text
