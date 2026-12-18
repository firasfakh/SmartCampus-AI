"""Text extraction service for official documents (SA-44 Lot 1 + Lot 2 hybrid OCR)."""

import io
import logging
from pathlib import Path
from typing import Literal, Sequence
from zipfile import BadZipFile

import pypdfium2 as pdfium
from docx import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError

from app.core.config import settings
from app.services.ocr_engine import (
    OcrEngineError,
    OcrImageTooLargeError,
    OcrInvalidImageError,
    OcrLanguageNotAvailableError,
    OcrTimeoutError,
    OcrUnavailableError,
    is_ocr_available,
    run_ocr_on_image_bytes,
)

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".png", ".jpg", ".jpeg"}

SUPPORTED_EXTRACTION_MIME_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "image/png": ".png",
    "image/jpeg": ".jpg",
}

MIME_ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "application/pdf": {".pdf"},
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {".docx"},
    "image/png": {".png"},
    "image/jpeg": {".jpg", ".jpeg"},
}


class DocumentExtractionError(Exception):
    """Raised when a document cannot be processed."""


class DocumentOcrUnavailableError(DocumentExtractionError):
    """Raised when OCR is required for a document but Tesseract is unavailable."""


class DocumentOcrTimeoutError(DocumentExtractionError):
    """Raised when OCR processing exceeds the configured timeout."""


def _heading_prefix(style_name: str) -> str | None:
    """Return a Markdown heading prefix for DOCX heading styles, or None."""

    normalized = style_name.strip()
    if normalized == "Title":
        return "#"
    if normalized == "Subtitle":
        return "##"
    if normalized.startswith("Heading"):
        suffix = normalized[len("Heading"):].strip()
        if suffix.isdigit():
            level = max(1, min(int(suffix), 6))
            return "#" * level
        return "##"
    return None


def _extract_docx_table_block(table: Table) -> str:
    """Format a DOCX table into newline-separated pipe-delimited rows."""

    rows_text: list[str] = []
    for row in table.rows:
        seen_cells: set[int] = set()
        cells: list[str] = []
        for cell in row.cells:
            cell_id = id(cell._tc)
            if cell_id in seen_cells:
                continue
            seen_cells.add(cell_id)
            cells.append(" ".join(cell.text.split()))
        if any(cells):
            rows_text.append(" | ".join(cells))
    return "\n".join(rows_text)


def classify_pdf_page_for_ocr(
    native_text: str,
    page_images_count: int,
) -> Literal["native", "ocr", "blank"]:
    """Decide whether a PDF page has usable native text, requires OCR, or is blank.

    Combines non-whitespace character count, alphanumeric token count, and embedded
    image presence so punctuation artifacts or short isolated labels (such as a page
    number on a scanned page) do not skip OCR.
    """

    stripped = (native_text or "").strip()
    non_ws_chars = sum(1 for ch in stripped if not ch.isspace())
    alnum_tokens = [tok for tok in stripped.split() if any(c.isalnum() for c in tok)]
    word_count = len(alnum_tokens)
    has_images = page_images_count > 0

    if non_ws_chars == 0 or word_count == 0:
        return "ocr" if has_images else "blank"

    min_chars = max(1, int(settings.OCR_PDF_MIN_NATIVE_CHARS))
    min_words = max(1, int(settings.OCR_PDF_MIN_NATIVE_WORDS))

    if non_ws_chars < min_chars or word_count < min_words:
        return "ocr" if has_images else "native"

    return "native"


def _expand_requested_languages(languages: Sequence[str] | str | None) -> list[str]:
    """Expand language list or '+'/',' separated string into lowercase language codes."""

    if languages is None:
        raw_items: Sequence[str] = settings.OCR_DEFAULT_LANGUAGES
    elif isinstance(languages, str):
        raw_items = [languages]
    else:
        raw_items = languages

    expanded: list[str] = []
    for item in raw_items:
        for part in str(item).replace(",", "+").split("+"):
            cleaned = part.strip().lower()
            if cleaned and cleaned not in expanded:
                expanded.append(cleaned)
    return expanded


def _compute_render_dpi(width_pt: float, height_pt: float) -> int:
    """Compute a safe DPI within configured OCR image dimension and pixel bounds."""

    target_dpi = max(72, int(settings.OCR_PDF_RENDER_DPI))
    max_dim = max(1, int(settings.OCR_MAX_IMAGE_DIMENSION))
    max_pixels = max(1, int(settings.OCR_MAX_IMAGE_PIXELS))

    if width_pt <= 0 or height_pt <= 0:
        raise DocumentExtractionError("Dimensions de page PDF invalides.")

    scale = target_dpi / 72.0
    est_w = width_pt * scale
    est_h = height_pt * scale

    if est_w > max_dim or est_h > max_dim or (est_w * est_h) > max_pixels:
        dim_ratio = (
            min(max_dim / est_w, max_dim / est_h)
            if (est_w > 0 and est_h > 0)
            else 1.0
        )
        px_ratio = (
            (max_pixels / (est_w * est_h)) ** 0.5
            if (est_w * est_h) > 0
            else 1.0
        )
        clamped_dpi = int(target_dpi * min(dim_ratio, px_ratio, 1.0))
        if clamped_dpi < 72:
            raise DocumentExtractionError(
                "Une page du PDF dépasse les limites maximales de résolution pour l'OCR."
            )
        return clamped_dpi

    return target_dpi


def _render_pdf_page_to_png_bytes(
    pdf_doc: pdfium.PdfDocument,
    page_index: int,
) -> bytes:
    """Render a single PDF page with pypdfium2 to PNG bytes and free native resources."""

    pdf_page = None
    bitmap = None
    pil_image = None

    try:
        pdf_page = pdf_doc[page_index]
        width_pt, height_pt = pdf_page.get_size()
        dpi = _compute_render_dpi(width_pt, height_pt)
        bitmap = pdf_page.render(scale=dpi / 72.0)
        pil_image = bitmap.to_pil()
        buffer = io.BytesIO()
        pil_image.save(buffer, format="PNG")
        return buffer.getvalue()
    finally:
        if pil_image is not None:
            pil_image.close()
        if bitmap is not None:
            bitmap.close()
        if pdf_page is not None:
            pdf_page.close()


def _map_ocr_error_to_extraction_error(exc: OcrEngineError) -> DocumentExtractionError:
    """Translate controlled OCR engine exceptions into DocumentExtractionError subclasses."""

    if isinstance(exc, OcrUnavailableError):
        return DocumentOcrUnavailableError(str(exc))
    if isinstance(exc, OcrTimeoutError):
        return DocumentOcrTimeoutError(str(exc))
    if isinstance(
        exc,
        (OcrLanguageNotAvailableError, OcrImageTooLargeError, OcrInvalidImageError),
    ):
        return DocumentExtractionError(str(exc))
    return DocumentExtractionError(str(exc))


def extract_pdf_text(
    file_path: Path,
    languages: Sequence[str] | str | None = None,
) -> dict:
    """Extract text from a PDF using native PyPDF first and selective OCR on scanned pages."""

    if not file_path.is_file():
        raise DocumentExtractionError("Le fichier physique est introuvable.")

    try:
        reader = PdfReader(str(file_path), strict=False)
        warnings: list[str] = []

        if reader.is_encrypted:
            try:
                decrypted = reader.decrypt("")
            except Exception as exc:
                logger.warning("Échec de déchiffrement PDF (%s): %s", file_path.name, exc)
                raise DocumentExtractionError(
                    "Le PDF est protégé par un mot de passe."
                ) from exc

            if not decrypted:
                raise DocumentExtractionError(
                    "Le PDF est protégé par un mot de passe."
                )
            warnings.append(
                "Le PDF était protégé contre l'édition mais a pu être lu sans mot de passe."
            )

        page_records: list[dict] = []
        ocr_page_indices: list[int] = []
        failed_native_pages = 0
        has_any_images = False

        for page_index, page in enumerate(reader.pages):
            page_number = page_index + 1
            try:
                native_text = (page.extract_text() or "").strip()
                try:
                    images_count = len(page.images)
                except Exception:
                    images_count = 0

                if images_count > 0:
                    has_any_images = True

                decision = classify_pdf_page_for_ocr(native_text, images_count)

                if decision == "native":
                    page_records.append({
                        "page": page_number,
                        "source": "native",
                        "ocr_attempted": False,
                        "text": native_text,
                        "ocr_confidence": None,
                        "word_count": None,
                        "warnings": [],
                        "failed": False,
                    })
                elif decision == "blank":
                    page_warning = f"Aucun texte extractible à la page {page_number}."
                    warnings.append(page_warning)
                    page_records.append({
                        "page": page_number,
                        "source": "empty",
                        "ocr_attempted": False,
                        "text": "",
                        "ocr_confidence": None,
                        "word_count": None,
                        "warnings": [page_warning],
                        "failed": False,
                    })
                else:
                    ocr_page_indices.append(page_index)
                    page_records.append({
                        "page": page_number,
                        "source": "empty",
                        "ocr_attempted": False,
                        "text": "",
                        "ocr_confidence": None,
                        "word_count": None,
                        "warnings": [],
                        "failed": False,
                        "had_minimal_native": bool(native_text),
                    })

            except Exception as exc:
                failed_native_pages += 1
                logger.warning(
                    "Erreur d'extraction sur la page %s (%s): %s",
                    page_number,
                    file_path.name,
                    exc,
                )
                page_warning = f"Erreur lors de l'extraction de la page {page_number}."
                warnings.append(page_warning)
                page_records.append({
                    "page": page_number,
                    "source": "empty",
                    "ocr_attempted": False,
                    "text": "",
                    "ocr_confidence": None,
                    "word_count": None,
                    "warnings": [page_warning],
                    "failed": True,
                })

        if page_records and failed_native_pages == len(page_records):
            raise DocumentExtractionError(
                "Le fichier PDF est corrompu ou illisible."
            )

        ocr_attempted_pages: list[int] = []
        ocr_pages_with_text: list[int] = []
        ocr_confidences: list[float] = []
        ocr_failed_pages = 0
        ocr_limit_truncated = False

        if ocr_page_indices:
            requested_langs = _expand_requested_languages(languages)
            availability = is_ocr_available(required_languages=requested_langs)
            if not availability.engine_available:
                raise DocumentOcrUnavailableError(
                    availability.error or "Tesseract OCR n'est pas disponible sur ce système."
                )
            if availability.missing_languages:
                raise DocumentExtractionError(
                    f"Langue(s) OCR indisponible(s) dans Tesseract : "
                    f"{', '.join(availability.missing_languages)}."
                )

            max_ocr_pages = max(1, int(settings.OCR_PDF_MAX_PAGES))
            indices_to_process = ocr_page_indices[:max_ocr_pages]
            skipped_ocr_indices = ocr_page_indices[max_ocr_pages:]

            if skipped_ocr_indices:
                ocr_limit_truncated = True
                warnings.append(
                    f"Limite OCR atteinte ({max_ocr_pages} pages maximum par document) : "
                    f"{len(skipped_ocr_indices)} page(s) scannée(s) non traitée(s)."
                )

            pdf_doc: pdfium.PdfDocument | None = None
            try:
                pdf_doc = pdfium.PdfDocument(str(file_path))

                for page_index in indices_to_process:
                    record = page_records[page_index]
                    page_number = record["page"]
                    png_bytes: bytes | None = None
                    try:
                        png_bytes = _render_pdf_page_to_png_bytes(pdf_doc, page_index)
                        ocr_res = run_ocr_on_image_bytes(png_bytes, languages=requested_langs)
                        del png_bytes
                        png_bytes = None

                        record["ocr_attempted"] = True
                        ocr_attempted_pages.append(page_number)
                        if ocr_res.has_text:
                            ocr_pages_with_text.append(page_number)
                            record["source"] = "ocr"
                            record["text"] = ocr_res.text
                            record["ocr_confidence"] = ocr_res.mean_confidence
                            record["word_count"] = ocr_res.word_count
                            if ocr_res.mean_confidence is not None:
                                ocr_confidences.append(ocr_res.mean_confidence)

                            if record.get("had_minimal_native"):
                                note = (
                                    f"Page {page_number} traitée par OCR "
                                    "(texte natif insuffisant sur une page contenant une image)."
                                )
                            else:
                                note = f"Page {page_number} extraite par OCR."
                            record["warnings"].append(note)
                            warnings.append(note)
                        else:
                            empty_note = (
                                f"Aucun texte extractible à la page {page_number} "
                                "(page scannée sans texte reconnu)."
                            )
                            record["warnings"].append(empty_note)
                            warnings.append(empty_note)

                    except (OcrUnavailableError, OcrLanguageNotAvailableError, OcrTimeoutError) as exc:
                        raise _map_ocr_error_to_extraction_error(exc) from exc
                    except (OcrEngineError, DocumentExtractionError) as exc:
                        ocr_failed_pages += 1
                        record["failed"] = True
                        err_note = f"Échec OCR à la page {page_number} : {exc}"
                        record["warnings"].append(err_note)
                        warnings.append(err_note)
                    except Exception as exc:
                        ocr_failed_pages += 1
                        record["failed"] = True
                        logger.warning(
                            "Erreur de rendu/OCR sur la page %s (%s): %s",
                            page_number,
                            file_path.name,
                            exc,
                        )
                        err_note = f"Impossible de rendre ou reconnaître la page {page_number}."
                        record["warnings"].append(err_note)
                        warnings.append(err_note)
                    finally:
                        if png_bytes is not None:
                            del png_bytes

            except DocumentExtractionError:
                raise
            except Exception as exc:
                logger.warning("Impossible d'ouvrir le PDF avec pypdfium2 (%s): %s", file_path.name, exc)
                raise DocumentExtractionError(
                    "Impossible de convertir les pages scannées du PDF pour l'OCR."
                ) from exc
            finally:
                if pdf_doc is not None:
                    pdf_doc.close()

        total_failed = failed_native_pages + ocr_failed_pages
        if page_records and total_failed == len(page_records):
            raise DocumentExtractionError(
                "Le fichier PDF est corrompu ou illisible."
            )

        full_text = "\n\n".join(
            record["text"] for record in page_records if record["text"]
        )

        has_native_text = any(
            record["source"] == "native" and record["text"]
            for record in page_records
        )
        has_ocr_text = any(
            record["source"] == "ocr" and record["text"]
            for record in page_records
        )
        ocr_used = bool(ocr_attempted_pages)

        if has_native_text and has_ocr_text:
            extraction_method: Literal["native", "ocr", "hybrid"] = "hybrid"
        elif has_ocr_text or (ocr_used and not has_native_text):
            extraction_method = "ocr"
        else:
            extraction_method = "native"

        mean_ocr_confidence = (
            round(sum(ocr_confidences) / len(ocr_confidences), 2)
            if ocr_confidences
            else None
        )

        if not full_text.strip():
            if not page_records:
                warnings.append("Le PDF ne contient aucune page exploitable.")
            elif has_any_images:
                warnings.append(
                    "Aucun texte extractible. Le PDF contient des images sans texte reconnu."
                )
            else:
                warnings.append(
                    "Aucun texte extractible. Le PDF est peut-être scanné."
                )

        if not full_text.strip():
            status_val: Literal["success", "empty", "partial"] = "empty"
        elif total_failed > 0 or ocr_limit_truncated:
            status_val = "partial"
        else:
            status_val = "success"

        clean_pages = [
            {
                "page": r["page"],
                "source": r["source"],
                "ocr_attempted": r["ocr_attempted"],
                "text": r["text"],
                "ocr_confidence": r["ocr_confidence"],
                "word_count": r["word_count"],
                "warnings": r["warnings"],
            }
            for r in page_records
        ]

        return {
            "text": full_text,
            "page_count": len(page_records),
            "warnings": warnings,
            "status": status_val,
            "extraction_method": extraction_method,
            "ocr_used": ocr_used,
            "ocr_pages": ocr_pages_with_text,
            "ocr_attempted_pages": ocr_attempted_pages,
            "ocr_confidence": mean_ocr_confidence,
            "pages": clean_pages,
        }

    except DocumentExtractionError:
        raise
    except (PdfReadError, PdfStreamError, OSError, ValueError) as exc:
        logger.warning("Impossible de lire le PDF (%s): %s", file_path.name, exc)
        raise DocumentExtractionError(
            "Le fichier PDF est corrompu ou illisible."
        ) from exc
    except Exception as exc:
        logger.warning("Erreur inattendue lors de la lecture PDF (%s): %s", file_path.name, exc)
        raise DocumentExtractionError(
            "Le fichier PDF est corrompu ou illisible."
        ) from exc


def extract_image_text(
    file_path: Path,
    languages: Sequence[str] | str | None = None,
) -> dict:
    """Extract text from a PNG or JPEG image using the OCR engine."""

    if not file_path.is_file():
        raise DocumentExtractionError("Le fichier physique est introuvable.")

    max_bytes = max(1, int(settings.OCR_MAX_IMAGE_BYTES))
    file_size = file_path.stat().st_size
    if file_size > max_bytes:
        raise DocumentExtractionError(
            f"L'image dépasse la taille maximale autorisée ({max_bytes} octets)."
        )

    try:
        image_bytes = file_path.read_bytes()
    except OSError as exc:
        logger.warning("Impossible de lire l'image (%s): %s", file_path.name, exc)
        raise DocumentExtractionError("Impossible de lire le fichier image.") from exc

    try:
        ocr_res = run_ocr_on_image_bytes(image_bytes, languages=languages)
    except OcrEngineError as exc:
        raise _map_ocr_error_to_extraction_error(exc) from exc
    finally:
        del image_bytes

    warnings: list[str] = []
    if not ocr_res.has_text:
        warnings.append("Aucun texte détecté dans l'image.")

    page_entry = {
        "page": 1,
        "source": "ocr" if ocr_res.has_text else "empty",
        "ocr_attempted": True,
        "text": ocr_res.text,
        "ocr_confidence": ocr_res.mean_confidence,
        "word_count": ocr_res.word_count,
        "warnings": list(warnings),
    }

    return {
        "text": ocr_res.text,
        "page_count": 1,
        "warnings": warnings,
        "status": "success" if ocr_res.has_text else "empty",
        "extraction_method": "ocr",
        "ocr_used": True,
        "ocr_pages": [1] if ocr_res.has_text else [],
        "ocr_attempted_pages": [1],
        "ocr_confidence": ocr_res.mean_confidence,
        "pages": [page_entry],
    }


def extract_docx_text(file_path: Path) -> dict:
    """Extract headings, paragraphs, and tables from a DOCX document in reading order."""

    if not file_path.is_file():
        raise DocumentExtractionError("Le fichier physique est introuvable.")

    try:
        document = DocxDocument(str(file_path))
        sections: list[str] = []

        for child in document.element.body.iterchildren():
            if isinstance(child, CT_P):
                paragraph = Paragraph(child, document)
                content = paragraph.text.strip()
                if not content:
                    continue

                style_name = paragraph.style.name if paragraph.style else ""
                heading_prefix = _heading_prefix(style_name)
                if heading_prefix:
                    sections.append(f"{heading_prefix} {content}")
                elif style_name.startswith("List Bullet"):
                    sections.append(f"- {content}")
                else:
                    sections.append(content)

            elif isinstance(child, CT_Tbl):
                table = Table(child, document)
                table_block = _extract_docx_table_block(table)
                if table_block:
                    sections.append(table_block)

        full_text = "\n\n".join(sections).strip()

        warnings: list[str] = []
        if not full_text:
            warnings.append("Aucun texte extractible dans le DOCX.")

        return {
            "text": full_text,
            "page_count": None,
            "warnings": warnings,
            "status": "success" if full_text else "empty",
            "extraction_method": "native",
            "ocr_used": False,
            "ocr_pages": [],
            "ocr_attempted_pages": [],
            "ocr_confidence": None,
            "pages": [],
        }

    except DocumentExtractionError:
        raise
    except (BadZipFile, PackageNotFoundError, KeyError, OSError, ValueError) as exc:
        logger.warning("Impossible de lire le DOCX (%s): %s", file_path.name, exc)
        raise DocumentExtractionError(
            "Le fichier DOCX est corrompu ou illisible."
        ) from exc
    except Exception as exc:
        logger.warning("Erreur inattendue lors de la lecture DOCX (%s): %s", file_path.name, exc)
        raise DocumentExtractionError(
            "Le fichier DOCX est corrompu ou illisible."
        ) from exc


def extract_document_text(
    file_path: Path,
    mime_type: str | None = None,
    filename: str | None = None,
    languages: Sequence[str] | str | None = None,
) -> dict:
    """Extract text according to the document extension or MIME type."""

    if not file_path.is_file():
        raise DocumentExtractionError(
            "Le fichier physique est introuvable."
        )

    filename_ext = Path(filename).suffix.lower() if filename else ""

    if mime_type is not None:
        normalized_mime = mime_type.split(";")[0].strip().lower()
        if normalized_mime not in SUPPORTED_EXTRACTION_MIME_TYPES:
            raise DocumentExtractionError(
                "Format non pris en charge. Utilisez PDF, DOCX, PNG ou JPEG."
            )
        allowed_exts = MIME_ALLOWED_EXTENSIONS[normalized_mime]
        if filename_ext and filename_ext not in SUPPORTED_EXTENSIONS:
            raise DocumentExtractionError(
                "Format non pris en charge. Utilisez PDF, DOCX, PNG ou JPEG."
            )
        if filename_ext and filename_ext not in allowed_exts:
            raise DocumentExtractionError(
                "L'extension du fichier ne correspond pas à son type MIME."
            )
        extension = SUPPORTED_EXTRACTION_MIME_TYPES[normalized_mime]
    else:
        extension = filename_ext or file_path.suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            raise DocumentExtractionError(
                "Format non pris en charge. Utilisez PDF, DOCX, PNG ou JPEG."
            )

    if extension == ".pdf":
        return extract_pdf_text(file_path, languages=languages)

    if extension == ".docx":
        return extract_docx_text(file_path)

    if extension in {".png", ".jpg", ".jpeg"}:
        return extract_image_text(file_path, languages=languages)

    raise DocumentExtractionError(
        "Format non pris en charge. Utilisez PDF, DOCX, PNG ou JPEG."
    )
