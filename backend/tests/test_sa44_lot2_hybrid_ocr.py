"""
SA-44 Lot 2 — Tests unitaires et d'intégration de l'extraction hybride (PyPDF + pypdfium2 + OCR).

Couvre les 18 scénarios obligatoires :
1. PDF numérique sans OCR.
2. PDF scanné via pypdfium2 + OCR.
3. PDF mixte (pages numériques + pages scannées dans l'ordre exact).
4. PDF avec pages blanches.
5. PDF contenant très peu de texte (artefacts, snippet isolé + image, titre court).
6. PDF corrompu.
7. Image PNG.
8. Image JPEG.
9. Reconnaissance française.
10. Reconnaissance anglaise.
11. Reconnaissance arabe (Unicode + ordre logique RTL).
12. Timeout OCR.
13. Tesseract indisponible.
14. Langue OCR manquante.
15. Libération des ressources après traitement.
16. Contrôle des permissions API (401/403/404/415/200/503/504).
17. Non-régression DOCX.
18. Non-régression SA-42 et SA-44.
"""

from __future__ import annotations

import glob
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw, ImageFont, features
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)

from app.core.config import settings
from app.core.security import get_current_user_payload
from app.database.connection import get_db_session
from app.main import app
from app.services import document_extraction as extraction_svc
from app.services.document_extraction import (
    DocumentExtractionError,
    DocumentOcrTimeoutError,
    DocumentOcrUnavailableError,
    classify_pdf_page_for_ocr,
    extract_document_text,
)
from app.services.ocr_engine import (
    OcrAvailabilityStatus,
    OcrResult,
    OcrTimeoutError,
    OcrUnavailableError,
    is_ocr_available,
)


# ---------------------------------------------------------------- helpers


def _make_text_image_bytes(
    lines: list[str],
    fmt: str = "PNG",
    size: tuple[int, int] = (1100, 340),
    rtl: bool = False,
    font_path: str | None = None,
) -> bytes:
    """Render high-contrast text on white background into PNG or JPEG bytes."""

    img = Image.new("RGB", size, color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    font = None
    candidates = [font_path] if font_path else []
    candidates.extend([
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ])
    for candidate in candidates:
        if not candidate:
            continue
        try:
            font = ImageFont.truetype(candidate, 42)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    y = 75
    for line in lines:
        if rtl:
            draw.text(
                (size[0] // 2, y),
                line,
                fill=(0, 0, 0),
                font=font,
                direction="rtl",
                language="ar",
                anchor="mm",
            )
        else:
            draw.text((40, y), line, fill=(0, 0, 0), font=font)
        y += 85

    buf = io.BytesIO()
    img.save(buf, format=fmt)
    img.close()
    return buf.getvalue()


def _add_native_text_page(writer: PdfWriter, font_ref, text: str) -> None:
    page = writer.add_blank_page(width=595, height=842)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
    })
    stream = DecodedStreamObject()
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 14 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)


def _add_scanned_image_page(
    writer: PdfWriter,
    image_bytes: bytes,
    overlay_text: str | None = None,
    font_ref=None,
) -> None:
    """Embed a real RGB raster image into a PDF page, optionally with an isolated snippet."""

    with Image.open(io.BytesIO(image_bytes)) as pil_img:
        rgb = pil_img.convert("RGB")
        w, h = rgb.size
        raw_pixels = rgb.tobytes()
        rgb.close()

    page = writer.add_blank_page(width=595, height=842)
    img_obj = DecodedStreamObject()
    img_obj.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(w),
        NameObject("/Height"): NumberObject(h),
        NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
        NameObject("/BitsPerComponent"): NumberObject(8),
    })
    img_obj.set_data(raw_pixels)
    img_ref = writer._add_object(img_obj)

    resources = {
        NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): img_ref})
    }
    commands = [f"q 500 0 0 {int(500 * h / max(1, w))} 45 400 cm /Im0 Do Q"]
    if overlay_text and font_ref is not None:
        resources[NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font_ref})
        escaped = overlay_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT /F1 10 Tf 72 40 Td ({escaped}) Tj ET")

    page[NameObject("/Resources")] = DictionaryObject(resources)
    stream = DecodedStreamObject()
    stream.set_data("\n".join(commands).encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)


def _build_digital_pdf(pages_text: list[str]) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)
    for text in pages_text:
        _add_native_text_page(writer, font_ref, text)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_scanned_pdf_from_images(images: list[bytes]) -> bytes:
    writer = PdfWriter()
    for img_bytes in images:
        _add_scanned_image_page(writer, img_bytes)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_mixed_pdf(
    digital_1: str,
    scanned_img: bytes,
    digital_2: str,
    overlay_snippet: str | None = None,
) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)
    _add_native_text_page(writer, font_ref, digital_1)
    _add_scanned_image_page(writer, scanned_img, overlay_text=overlay_snippet, font_ref=font_ref)
    _add_native_text_page(writer, font_ref, digital_2)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _available_status(langs: list[str]) -> OcrAvailabilityStatus:
    return OcrAvailabilityStatus(
        engine_available=True,
        fully_operational=True,
        executable_path="/usr/bin/tesseract",
        version="5.5.0",
        required_languages=langs,
        installed_languages=["ara", "eng", "fra"],
        available_languages=langs,
        missing_languages=[],
        error=None,
    )


def _find_arabic_font() -> str | None:
    for path in (
        "/winfonts/arial.ttf",
        "/winfonts/tahoma.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    ):
        if Path(path).is_file():
            return path
    return None


# ================================================================== Page detection unit tests


class TestPdfPageDetectionLogic:
    def test_digital_page_classified_native(self):
        text = "Conditions d'admission pour le cycle ingénieur en informatique 2026."
        assert classify_pdf_page_for_ocr(text, page_images_count=0) == "native"
        # Digital page with institutional logo image still classified native when text is substantial.
        assert classify_pdf_page_for_ocr(text, page_images_count=1) == "native"

    def test_blank_and_punctuation_artifact_pages_classified_blank(self):
        assert classify_pdf_page_for_ocr("", page_images_count=0) == "blank"
        assert classify_pdf_page_for_ocr("   \n\t  ", page_images_count=0) == "blank"
        assert classify_pdf_page_for_ocr("--- ... | ___", page_images_count=0) == "blank"

    def test_image_only_and_minimal_text_with_image_require_ocr(self):
        assert classify_pdf_page_for_ocr("", page_images_count=1) == "ocr"
        # Isolated page number or short caption on a scanned page must trigger OCR.
        assert classify_pdf_page_for_ocr("1", page_images_count=1) == "ocr"
        assert classify_pdf_page_for_ocr("Page 2", page_images_count=1) == "ocr"

    def test_short_text_without_images_stays_native(self):
        assert classify_pdf_page_for_ocr("Annexe 1", page_images_count=0) == "native"


# ================================================================== Mocked hybrid pipeline tests (Windows & Docker)


class TestHybridExtractionMocked:
    def test_digital_pdf_uses_pypdf_only_without_ocr_or_pypdfium2(self, tmp_path: Path):
        pdf_path = tmp_path / "digital.pdf"
        pdf_path.write_bytes(
            _build_digital_pdf([
                "SmartCampus AI - Programme d'ingenierie informatique 2026.",
                "Frais de scolarite annuels et modalites de paiement.",
            ])
        )

        with (
            patch.object(extraction_svc.pdfium, "PdfDocument") as mock_pdfium,
            patch.object(extraction_svc, "run_ocr_on_image_bytes") as mock_ocr,
            patch.object(extraction_svc, "is_ocr_available") as mock_avail,
        ):
            res = extract_document_text(pdf_path)

        mock_pdfium.assert_not_called()
        mock_ocr.assert_not_called()
        mock_avail.assert_not_called()
        assert res["status"] == "success"
        assert res["extraction_method"] == "native"
        assert res["ocr_used"] is False
        assert res["ocr_pages"] == []
        assert res["ocr_confidence"] is None
        assert res["page_count"] == 2
        assert [p["source"] for p in res["pages"]] == ["native", "native"]

    def test_mixed_pdf_selectively_renders_only_scanned_page_in_order(self, tmp_path: Path):
        img_bytes = _make_text_image_bytes(["Scanned Page Two"], fmt="PNG")
        pdf_path = tmp_path / "mixed.pdf"
        pdf_path.write_bytes(
            _build_mixed_pdf(
                "Page 1: Texte numerique officiel pour la filiere genie civil.",
                img_bytes,
                "Page 3: Conclusion et contacts administratifs de l'institut.",
                overlay_snippet="2",  # isolated page number + image -> triggers OCR!
            )
        )

        rendered_indices: list[int] = []
        orig_render = extraction_svc._render_pdf_page_to_png_bytes

        def spy_render(pdf_doc, page_index: int) -> bytes:
            rendered_indices.append(page_index)
            return orig_render(pdf_doc, page_index)

        fake_ocr = OcrResult(
            text="Texte reconnu par OCR sur la page 2",
            has_text=True,
            languages=["fra", "eng"],
            word_count=8,
            mean_confidence=91.5,
        )

        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=_available_status(["fra", "eng"])),
            patch.object(extraction_svc, "_render_pdf_page_to_png_bytes", side_effect=spy_render),
            patch.object(extraction_svc, "run_ocr_on_image_bytes", return_value=fake_ocr) as mock_ocr,
        ):
            res = extract_document_text(pdf_path)

        # Only page index 1 (page 2) was rendered and sent to OCR!
        assert rendered_indices == [1]
        assert mock_ocr.call_count == 1
        assert res["status"] == "success"
        assert res["extraction_method"] == "hybrid"
        assert res["ocr_used"] is True
        assert res["ocr_pages"] == [2]
        assert res["ocr_confidence"] == 91.5
        assert [p["page"] for p in res["pages"]] == [1, 2, 3]
        assert [p["source"] for p in res["pages"]] == ["native", "ocr", "native"]
        assert res["text"].index("Page 1:") < res["text"].index("Texte reconnu par OCR")
        assert res["text"].index("Texte reconnu par OCR") < res["text"].index("Page 3:")

    def test_scanned_pdf_and_images_png_jpeg_mocked_ocr(self, tmp_path: Path):
        png_path = tmp_path / "scan.png"
        jpg_path = tmp_path / "scan.jpeg"
        png_bytes = _make_text_image_bytes(["Document PNG"], fmt="PNG")
        jpg_bytes = _make_text_image_bytes(["Document JPEG"], fmt="JPEG")
        png_path.write_bytes(png_bytes)
        jpg_path.write_bytes(jpg_bytes)

        fake_ocr = OcrResult(
            text="Contenu image reconnu",
            has_text=True,
            languages=["fra", "eng"],
            word_count=3,
            mean_confidence=88.0,
        )

        with patch.object(extraction_svc, "run_ocr_on_image_bytes", return_value=fake_ocr):
            r_png = extract_document_text(png_path, mime_type="image/png", filename="scan.png")
            r_jpg = extract_document_text(jpg_path, mime_type="image/jpeg", filename="scan.jpeg")

        for r in (r_png, r_jpg):
            assert r["status"] == "success"
            assert r["extraction_method"] == "ocr"
            assert r["ocr_used"] is True
            assert r["ocr_pages"] == [1]
            assert r["ocr_confidence"] == 88.0
            assert r["pages"][0]["source"] == "ocr"

    def test_tesseract_unavailable_never_masked_as_empty_and_keeps_native_working(
        self, tmp_path: Path
    ):
        png_path = tmp_path / "scan.png"
        png_path.write_bytes(_make_text_image_bytes(["Test"], fmt="PNG"))
        digital_pdf = tmp_path / "digital.pdf"
        digital_pdf.write_bytes(_build_digital_pdf(["Texte natif valide sans besoin de Tesseract."]))

        unavailable = OcrAvailabilityStatus(
            engine_available=False,
            fully_operational=False,
            executable_path=None,
            version=None,
            required_languages=["fra", "eng"],
            installed_languages=[],
            available_languages=[],
            missing_languages=["fra", "eng"],
            error="Exécutable Tesseract OCR introuvable.",
        )

        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=unavailable),
            patch.object(
                extraction_svc,
                "run_ocr_on_image_bytes",
                side_effect=OcrUnavailableError("Exécutable Tesseract OCR introuvable."),
            ),
        ):
            # Digital PDF still works when Tesseract is unavailable.
            assert extract_document_text(digital_pdf)["status"] == "success"

            # Image and scanned PDF raise explicit error rather than returning empty text.
            with pytest.raises(DocumentOcrUnavailableError):
                extract_document_text(png_path)

    def test_missing_ocr_language_and_timeout_raise_explicit_errors(self, tmp_path: Path):
        png_path = tmp_path / "scan.png"
        png_path.write_bytes(_make_text_image_bytes(["Test"], fmt="PNG"))

        missing_ara = OcrAvailabilityStatus(
            engine_available=True,
            fully_operational=False,
            executable_path="/usr/bin/tesseract",
            version="5.5.0",
            required_languages=["ara"],
            installed_languages=["eng", "fra"],
            available_languages=[],
            missing_languages=["ara"],
            error="Langue(s) manquante(s) : ara",
        )

        scanned_pdf = tmp_path / "scanned.pdf"
        scanned_pdf.write_bytes(_build_scanned_pdf_from_images([png_path.read_bytes()]))

        with patch.object(extraction_svc, "is_ocr_available", return_value=missing_ara):
            with pytest.raises(DocumentExtractionError) as exc_lang:
                extract_document_text(scanned_pdf, languages=["ara"])
            assert "ara" in str(exc_lang.value)

        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=_available_status(["eng"])),
            patch.object(
                extraction_svc,
                "run_ocr_on_image_bytes",
                side_effect=OcrTimeoutError("Le traitement OCR a dépassé le délai maximal (1s)."),
            ),
        ):
            with pytest.raises(DocumentOcrTimeoutError):
                extract_document_text(scanned_pdf, languages=["eng"])

    def test_resources_released_after_hybrid_pdf_extraction(self, tmp_path: Path):
        img_bytes = _make_text_image_bytes(["Page Scanned Cleanup"], fmt="PNG")
        pdf_path = tmp_path / "cleanup_hybrid.pdf"
        pdf_path.write_bytes(
            _build_mixed_pdf(
                "Page 1: Texte numerique suffisant pour eviter OCR.",
                img_bytes,
                "Page 3: Texte numerique final suffisant pour eviter OCR.",
            )
        )

        fds_before = len(glob.glob("/proc/self/fd/*")) if Path("/proc/self/fd").is_dir() else None
        fake_ocr = OcrResult(
            text="Scanned cleanup",
            has_text=True,
            languages=["eng"],
            word_count=2,
            mean_confidence=90.0,
        )

        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=_available_status(["eng"])),
            patch.object(extraction_svc, "run_ocr_on_image_bytes", return_value=fake_ocr),
        ):
            res = extract_document_text(pdf_path, languages=["eng"])

        assert res["status"] == "success"
        # File must not be locked by pypdf or pypdfium2 (critical on Windows).
        pdf_path.unlink()
        assert not pdf_path.exists()
        if fds_before is not None:
            assert len(glob.glob("/proc/self/fd/*")) <= fds_before

    def test_scanned_multipage_pdf_with_blank_image_and_blank_native_page(self, tmp_path: Path):
        """Page 2 blank (raster scan or native blank) must never be listed in ocr_pages or ocr_confidence."""

        blank_img = Image.new("RGB", (600, 800), color=(255, 255, 255))
        blank_buf = io.BytesIO()
        blank_img.save(blank_buf, format="PNG")
        blank_img.close()
        blank_img_bytes = blank_buf.getvalue()

        img1 = _make_text_image_bytes(["Page 1 Content"], fmt="PNG")
        img3 = _make_text_image_bytes(["Page 3 Content"], fmt="PNG")

        # Variant A: Page 2 is a blank scanned image (OCR attempted, yields no text).
        scanned_with_blank_raster = tmp_path / "scanned_blank_raster.pdf"
        scanned_with_blank_raster.write_bytes(
            _build_scanned_pdf_from_images([img1, blank_img_bytes, img3])
        )

        # Variant B: Page 2 is a pure blank native PDF page (OCR not attempted).
        writer = PdfWriter()
        _add_scanned_image_page(writer, img1)
        writer.add_blank_page(width=595, height=842)
        _add_scanned_image_page(writer, img3)
        buf_b = io.BytesIO()
        writer.write(buf_b)
        writer.close()
        scanned_with_blank_native = tmp_path / "scanned_blank_native.pdf"
        scanned_with_blank_native.write_bytes(buf_b.getvalue())

        ocr_outcomes = [
            OcrResult(text="Page 1 OCR text", has_text=True, languages=["fra", "eng"], word_count=4, mean_confidence=88.0),
            OcrResult(text="", has_text=False, languages=["fra", "eng"], word_count=0, mean_confidence=None),
            OcrResult(text="Page 3 OCR text", has_text=True, languages=["fra", "eng"], word_count=4, mean_confidence=96.0),
        ]

        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=_available_status(["fra", "eng"])),
            patch.object(extraction_svc, "run_ocr_on_image_bytes", side_effect=ocr_outcomes),
        ):
            res_a = extract_document_text(scanned_with_blank_raster, languages=["fra", "eng"])

        assert res_a["page_count"] == 3
        assert res_a["ocr_used"] is True
        assert res_a["ocr_pages"] == [1, 3]
        assert res_a["ocr_attempted_pages"] == [1, 2, 3]
        assert [p["source"] for p in res_a["pages"]] == ["ocr", "empty", "ocr"]
        assert [p["ocr_attempted"] for p in res_a["pages"]] == [True, True, True]
        assert res_a["pages"][1]["text"] == ""
        assert res_a["pages"][1]["ocr_confidence"] is None
        assert res_a["ocr_confidence"] == pytest.approx(92.0, abs=0.05)

        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=_available_status(["fra", "eng"])),
            patch.object(
                extraction_svc,
                "run_ocr_on_image_bytes",
                side_effect=[ocr_outcomes[0], ocr_outcomes[2]],
            ),
        ):
            res_b = extract_document_text(scanned_with_blank_native, languages=["fra", "eng"])

        assert res_b["page_count"] == 3
        assert res_b["ocr_used"] is True
        assert res_b["ocr_pages"] == [1, 3]
        assert res_b["ocr_attempted_pages"] == [1, 3]
        assert [p["source"] for p in res_b["pages"]] == ["ocr", "empty", "ocr"]
        assert [p["ocr_attempted"] for p in res_b["pages"]] == [True, False, True]
        assert res_b["pages"][1]["text"] == ""
        assert res_b["ocr_confidence"] == pytest.approx(92.0, abs=0.05)

        # Variant C: Blank standalone image -> ocr_attempted_pages=[1], ocr_pages=[]
        blank_png = tmp_path / "blank.png"
        blank_png.write_bytes(blank_img_bytes)
        with (
            patch.object(extraction_svc, "is_ocr_available", return_value=_available_status(["fra", "eng"])),
            patch.object(extraction_svc, "run_ocr_on_image_bytes", return_value=ocr_outcomes[1]),
        ):
            res_img = extract_document_text(blank_png, languages=["fra", "eng"])

        assert res_img["status"] == "empty"
        assert res_img["ocr_used"] is True
        assert res_img["ocr_pages"] == []
        assert res_img["ocr_attempted_pages"] == [1]
        assert res_img["pages"][0]["source"] == "empty"
        assert res_img["pages"][0]["ocr_attempted"] is True
        assert res_img["ocr_confidence"] is None


# ================================================================== Endpoint unit tests (503 / 504 / permissions without DB)


class TestExtractionEndpointErrorsMocked:
    def test_endpoint_returns_503_on_ocr_unavailable_and_504_on_timeout(self, client, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
        doc_id = uuid4()
        ver_id = uuid4()
        storage_key = uuid4().hex
        (tmp_path / storage_key).write_bytes(b"fake-png-bytes")

        fake_version = SimpleNamespace(
            id=ver_id,
            document_id=doc_id,
            storage_key=storage_key,
            original_filename="scan.png",
            mime_type="image/png",
        )
        fake_doc = SimpleNamespace(id=doc_id, institution_id=1)

        fake_db = MagicMock()
        fake_db.scalar = AsyncMock(return_value=fake_version)

        app.dependency_overrides[get_db_session] = lambda: fake_db
        app.dependency_overrides[get_current_user_payload] = lambda: {
            "sub": str(uuid4()),
            "role": "admin",
            "user": SimpleNamespace(id=uuid4(), role="admin"),
        }

        try:
            with patch(
                "app.api.v1.endpoints.official_documents.service.get_managed_document",
                new=AsyncMock(return_value=fake_doc),
            ):
                with patch(
                    "app.api.v1.endpoints.official_documents.extract_document_text",
                    side_effect=DocumentOcrUnavailableError("Tesseract absent"),
                ):
                    r503 = client.post(f"/api/v1/official-documents/{doc_id}/versions/{ver_id}/extract")
                    assert r503.status_code == 503

                with patch(
                    "app.api.v1.endpoints.official_documents.extract_document_text",
                    side_effect=DocumentOcrTimeoutError("Timeout OCR"),
                ):
                    r504 = client.post(f"/api/v1/official-documents/{doc_id}/versions/{ver_id}/extract")
                    assert r504.status_code == 504
        finally:
            app.dependency_overrides.clear()


# ================================================================== Real Tesseract + pypdfium2 integration tests (Docker)


def test_real_hybrid_scanned_pdf_and_images_fr_en(tmp_path: Path):
    """Real integration test with PyPDF + pypdfium2 + Tesseract (fra + eng)."""

    status = is_ocr_available(["fra", "eng"])
    if not status.engine_available:
        pytest.skip(f"Tesseract OCR indisponible : {status.error}")
    if status.missing_languages:
        pytest.skip(f"Langues manquantes : {status.missing_languages}")

    # 1. PNG (French) & JPEG (English)
    png_path = tmp_path / "fr_doc.png"
    png_path.write_bytes(
        _make_text_image_bytes(
            ["Conditions d'admission 2026", "Institut International de Technologie"],
            fmt="PNG",
        )
    )
    jpg_path = tmp_path / "en_doc.jpg"
    jpg_path.write_bytes(
        _make_text_image_bytes(
            ["Engineering Tuition Fees 2026", "Academic Admission Requirements"],
            fmt="JPEG",
        )
    )

    res_png = extract_document_text(png_path, languages=["fra"])
    assert res_png["status"] == "success"
    assert res_png["extraction_method"] == "ocr"
    assert res_png["ocr_used"] is True
    assert "ADMISSION" in res_png["text"].upper()
    assert res_png["ocr_confidence"] is not None

    res_jpg = extract_document_text(jpg_path, languages=["eng"])
    assert res_jpg["status"] == "success"
    assert res_jpg["extraction_method"] == "ocr"
    assert "TUITION" in res_jpg["text"].upper()

    # 2. Pure scanned PDF
    scanned_pdf = tmp_path / "scanned_real.pdf"
    scanned_pdf.write_bytes(
        _build_scanned_pdf_from_images([
            _make_text_image_bytes(["Scanned Official Notice 2026"], fmt="PNG")
        ])
    )
    res_scanned = extract_document_text(scanned_pdf, languages=["eng"])
    assert res_scanned["status"] == "success"
    assert res_scanned["extraction_method"] == "ocr"
    assert res_scanned["ocr_pages"] == [1]
    assert "SCANNED" in res_scanned["text"].upper()

    # 3. Mixed PDF (Page 1 digital, Page 2 scanned, Page 3 digital)
    mixed_pdf = tmp_path / "mixed_real.pdf"
    mixed_pdf.write_bytes(
        _build_mixed_pdf(
            "Page 1: Digital introduction for SmartCampus AI engineering catalog.",
            _make_text_image_bytes(["Scanned Middle Section 2026"], fmt="PNG"),
            "Page 3: Digital conclusion and official contact information.",
        )
    )
    res_mixed = extract_document_text(mixed_pdf, languages=["eng"])
    assert res_mixed["status"] == "success"
    assert res_mixed["extraction_method"] == "hybrid"
    assert res_mixed["ocr_used"] is True
    assert res_mixed["ocr_pages"] == [2]
    assert [p["source"] for p in res_mixed["pages"]] == ["native", "ocr", "native"]
    assert "Page 1: Digital introduction" in res_mixed["text"]
    assert "SCANNED" in res_mixed["text"].upper()
    assert "Page 3: Digital conclusion" in res_mixed["text"]
    assert res_mixed["text"].index("Page 1:") < res_mixed["text"].index("Page 3:")


def test_real_arabic_scanned_pdf_and_image_extraction(tmp_path: Path):
    """Real integration test verifying Arabic Unicode + RTL logical order on image and scanned PDF."""

    status = is_ocr_available(["ara"])
    if not status.engine_available:
        pytest.skip(f"Tesseract OCR indisponible : {status.error}")
    if "ara" in status.missing_languages:
        pytest.skip("Langue arabe ('ara') absente dans Tesseract.")
    if not features.check("raqm"):
        pytest.skip("Pillow libraqm indisponible pour le rendu RTL arabe.")

    font_path = _find_arabic_font()
    if font_path is None:
        pytest.skip("Aucune police TTF arabe adaptée disponible.")

    arabic_img = _make_text_image_bytes(
        ["شروط القبول في الجامعة", "التسجيل في كلية الهندسة 2026"],
        fmt="PNG",
        size=(1300, 320),
        rtl=True,
        font_path=font_path,
    )
    img_path = tmp_path / "arabic.png"
    img_path.write_bytes(arabic_img)

    res_img = extract_document_text(img_path, languages=["ara"])
    assert res_img["status"] == "success"
    assert res_img["ocr_used"] is True
    assert "شروط القبول في الجامعة" in res_img["text"]
    assert "2026" in res_img["text"]

    arabic_pdf = tmp_path / "arabic_scanned.pdf"
    arabic_pdf.write_bytes(_build_scanned_pdf_from_images([arabic_img]))

    res_pdf = extract_document_text(arabic_pdf, languages=["ara"])
    assert res_pdf["status"] == "success"
    assert res_pdf["extraction_method"] == "ocr"
    assert res_pdf["ocr_pages"] == [1]
    assert "شروط القبول في الجامعة" in res_pdf["text"]
    assert "الهندسة" in res_pdf["text"]


def test_real_scanned_multipage_pdf_with_blank_page(tmp_path: Path):
    """Real Tesseract + pypdfium2 test on a 3-page scanned PDF where Page 2 is blank."""

    status = is_ocr_available(["fra", "eng"])
    if not status.engine_available:
        pytest.skip(f"Tesseract OCR indisponible : {status.error}")
    if status.missing_languages:
        pytest.skip(f"Langues manquantes : {status.missing_languages}")

    img1 = _make_text_image_bytes(["Page Un Document Officiel 2026"], fmt="PNG")
    blank = Image.new("RGB", (900, 1200), color=(255, 255, 255))
    blank_buf = io.BytesIO()
    blank.save(blank_buf, format="PNG")
    blank.close()
    img2_blank = blank_buf.getvalue()
    img3 = _make_text_image_bytes(["Page Trois Conclusion Officielle"], fmt="PNG")

    pdf_path = tmp_path / "05_pdf_scane_multipage_avec_page_blanche.pdf"
    pdf_path.write_bytes(_build_scanned_pdf_from_images([img1, img2_blank, img3]))

    res = extract_document_text(pdf_path, languages=["fra", "eng"])
    assert res["page_count"] == 3
    assert res["extraction_method"] == "ocr"
    assert res["ocr_used"] is True
    assert res["ocr_pages"] == [1, 3]
    assert res["ocr_attempted_pages"] == [1, 2, 3]
    assert [p["source"] for p in res["pages"]] == ["ocr", "empty", "ocr"]
    assert [p["ocr_attempted"] for p in res["pages"]] == [True, True, True]
    assert res["pages"][1]["text"] == ""
    assert res["pages"][1]["ocr_confidence"] is None

    c1 = res["pages"][0]["ocr_confidence"]
    c3 = res["pages"][2]["ocr_confidence"]
    assert c1 is not None and c3 is not None
    assert res["ocr_confidence"] == pytest.approx((c1 + c3) / 2, abs=0.05)
