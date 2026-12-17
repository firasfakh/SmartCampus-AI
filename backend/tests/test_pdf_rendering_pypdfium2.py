"""Tests for pypdfium2 PDF opening, configurable DPI rendering, and resource cleanup.

Note: These tests validate pypdfium2 directly in preparation for Lot 2,
without connecting pypdfium2 to Tesseract OCR or modifying document_extraction.py.
"""

from __future__ import annotations

import glob
import importlib.util
import io
from pathlib import Path

import numpy as np
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def _build_sample_pdf_bytes(page_texts: list[str]) -> bytes:
    """Create a multi-page A4 PDF (595x842 pt) with visible text and graphic strokes."""

    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)

    for text in page_texts:
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): font_ref,
            })
        })
        stream = DecodedStreamObject()
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content = (
            "0 0 0 rg 72 680 420 6 re f "
            f"BT /F1 24 Tf 72 720 Td ({escaped}) Tj ET"
        )
        stream.set_data(content.encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _render_pdf_page_to_png_bytes(
    pdf_source: bytes | Path,
    page_index: int = 0,
    dpi: int = 150,
) -> tuple[bytes, tuple[int, int]]:
    """Open a PDF with pypdfium2, render one page at `dpi`, and release all native resources."""

    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(pdf_source)
    page = None
    bitmap = None
    pil_image = None

    try:
        page = pdf[page_index]
        bitmap = page.render(scale=dpi / 72.0)
        pil_image = bitmap.to_pil()
        size = pil_image.size
        out = io.BytesIO()
        pil_image.save(out, format="PNG")
        return out.getvalue(), size
    finally:
        if pil_image is not None:
            pil_image.close()
        if bitmap is not None:
            bitmap.close()
        if page is not None:
            page.close()
        pdf.close()


def test_pymupdf_is_removed_and_pypdfium2_is_available():
    assert importlib.util.find_spec("fitz") is None
    assert importlib.util.find_spec("pymupdf") is None

    import pypdfium2 as pdfium
    import pypdfium2.version as pv

    assert hasattr(pdfium, "PdfDocument")
    assert str(pv.PYPDFIUM_INFO).startswith("5.")


def test_open_pdf_and_inspect_metadata():
    import pypdfium2 as pdfium

    pdf_bytes = _build_sample_pdf_bytes(["Page 1", "Page 2"])
    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        assert len(pdf) == 2
        page = pdf[0]
        try:
            width, height = page.get_size()
            assert round(width) == 595
            assert round(height) == 842
        finally:
            page.close()
    finally:
        pdf.close()
        assert pdf.raw is None


def test_real_pdf_to_image_conversion_renders_visible_content(tmp_path: Path):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(
        _build_sample_pdf_bytes(["SmartCampus PDF Page 1", "SmartCampus PDF Page 2"])
    )

    # Selective rendering of page index 1 (second page)
    png_bytes, size = _render_pdf_page_to_png_bytes(pdf_path, page_index=1, dpi=150)

    assert size[0] > 1000
    assert size[1] > 1500
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    with Image.open(io.BytesIO(png_bytes)) as rendered:
        assert rendered.size == size
        arr = np.asarray(rendered.convert("L"), dtype=np.uint8)
        dark_pixels = int((arr < 128).sum())
        bright_pixels = int((arr > 240).sum())
        assert dark_pixels > 1000
        assert bright_pixels > 100_000


def test_configurable_dpi_resolution_scales_proportionally():
    pdf_bytes = _build_sample_pdf_bytes(["Resolution Test"])

    _, size_72 = _render_pdf_page_to_png_bytes(pdf_bytes, page_index=0, dpi=72)
    _, size_150 = _render_pdf_page_to_png_bytes(pdf_bytes, page_index=0, dpi=150)
    _, size_300 = _render_pdf_page_to_png_bytes(pdf_bytes, page_index=0, dpi=300)

    assert size_72 == (595, 842)
    assert abs(size_150[0] - round(595 * 150 / 72)) <= 1
    assert abs(size_150[1] - round(842 * 150 / 72)) <= 1
    assert abs(size_300[0] - round(595 * 300 / 72)) <= 1
    assert abs(size_300[1] - round(842 * 300 / 72)) <= 1
    assert size_72[0] < size_150[0] < size_300[0]
    assert size_72[1] < size_150[1] < size_300[1]


def test_resources_are_released_after_rendering(tmp_path: Path):
    import pypdfium2 as pdfium

    pdf_path = tmp_path / "cleanup.pdf"
    pdf_path.write_bytes(_build_sample_pdf_bytes(["Cleanup Check"]))

    fds_before = (
        len(glob.glob("/proc/self/fd/*")) if Path("/proc/self/fd").is_dir() else None
    )

    for _ in range(3):
        pdf = pdfium.PdfDocument(pdf_path)
        page = pdf[0]
        bitmap = page.render(scale=100 / 72.0)
        pil_img = bitmap.to_pil()

        assert pdf.raw is not None
        assert page.raw is not None
        assert bitmap.raw is not None

        pil_img.close()
        bitmap.close()
        page.close()
        pdf.close()

        assert bitmap.raw is None
        assert page.raw is None
        assert pdf.raw is None

    # On Windows especially, unlinking verifies that PDFium did not retain a file lock.
    pdf_path.unlink()
    assert not pdf_path.exists()

    if fds_before is not None:
        fds_after = len(glob.glob("/proc/self/fd/*"))
        assert fds_after <= fds_before
