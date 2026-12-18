
import tempfile
import unittest
from pathlib import Path

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)

from app.services.document_extraction import (
    DocumentExtractionError,
    DocumentOcrUnavailableError,
    extract_document_text,
)
from app.services.ocr_engine import is_ocr_available


def _write_text_pdf(path: Path, pages_text: list[str]) -> None:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)

    for text in pages_text:
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): font_ref,
            })
        })
        stream = DecodedStreamObject()
        escaped = (
            text.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    with open(path, "wb") as file:
        writer.write(file)


def _write_scanned_pdf(path: Path) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    image = DecodedStreamObject()
    image.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(1),
        NameObject("/Height"): NumberObject(1),
        NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
        NameObject("/BitsPerComponent"): NumberObject(8),
    })
    image.set_data(b"\xff\x00\x00")
    image_ref = writer._add_object(image)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({
            NameObject("/Im0"): image_ref,
        })
    })
    stream = DecodedStreamObject()
    stream.set_data(b"q 100 0 0 100 50 600 cm /Im0 Do Q")
    page[NameObject("/Contents")] = writer._add_object(stream)

    with open(path, "wb") as file:
        writer.write(file)


class TestSA44Extraction(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_pdf_extraction(self):
        path = self.directory / "guide.pdf"
        _write_text_pdf(
            path,
            [
                "SmartCampus Admission Guide",
                "Engineering Tuition Fees",
            ],
        )

        result = extract_document_text(path)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["page_count"], 2)
        self.assertEqual(result["warnings"], [])
        self.assertIn("SmartCampus Admission Guide", result["text"])
        self.assertIn("Engineering Tuition Fees", result["text"])

    def test_docx_extraction(self):
        path = self.directory / "test.docx"

        document = Document()
        document.add_heading("Admission", level=1)
        document.add_paragraph("Conditions d'admission IIT.")

        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Formation"
        table.cell(0, 1).text = "Informatique"

        document.add_heading("Contact", level=2)
        document.add_paragraph("admissions@iit.example")

        document.save(path)

        result = extract_document_text(path)

        self.assertEqual(result["status"], "success")
        self.assertIsNone(result["page_count"])
        self.assertIn("# Admission", result["text"])
        self.assertIn("Conditions d'admission IIT.", result["text"])
        self.assertIn("Formation | Informatique", result["text"])
        self.assertIn("## Contact", result["text"])
        self.assertLess(
            result["text"].index("Formation | Informatique"),
            result["text"].index("## Contact"),
        )

    def test_empty_pdf(self):
        path = self.directory / "empty.pdf"

        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)

        with open(path, "wb") as file:
            writer.write(file)

        result = extract_document_text(path)

        self.assertEqual(result["status"], "empty")
        self.assertTrue(result["warnings"])

    def test_scanned_pdf_without_text(self):
        path = self.directory / "scanned.pdf"
        _write_scanned_pdf(path)

        status = is_ocr_available(["fra", "eng"])
        if status.engine_available and not status.missing_languages:
            result = extract_document_text(path)
            self.assertEqual(result["status"], "empty")
            self.assertEqual(result["page_count"], 1)
            self.assertEqual(result["text"], "")
            self.assertTrue(result["ocr_used"])
            self.assertTrue(result["warnings"])
        else:
            with self.assertRaises(DocumentOcrUnavailableError):
                extract_document_text(path)

    def test_corrupted_pdf(self):
        path = self.directory / "corrupted.pdf"
        path.write_bytes(b"%PDF-1.4\ncorrupted-stream-without-eof")

        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text(path)

        self.assertNotIn(str(self.directory), str(ctx.exception))

    def test_corrupted_docx(self):
        path = self.directory / "corrupted.docx"
        path.write_bytes(b"not-a-valid-zip-docx")

        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text(path)

        self.assertNotIn(str(self.directory), str(ctx.exception))

    def test_encrypted_pdf(self):
        path = self.directory / "encrypted.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        writer.encrypt("SecretPass123")

        with open(path, "wb") as file:
            writer.write(file)

        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text(path)

        self.assertIn("mot de passe", str(ctx.exception).lower())

    def test_unsupported_extension(self):
        path = self.directory / "test.txt"
        path.write_text("Test", encoding="utf-8")

        with self.assertRaises(DocumentExtractionError):
            extract_document_text(path)

    def test_missing_file(self):
        path = self.directory / "missing.pdf"

        with self.assertRaises(DocumentExtractionError):
            extract_document_text(path)

    def test_extensionless_storage_key_with_mime_type(self):
        path = self.directory / "9b4f8c2a1e0d4c3b9f12"
        _write_text_pdf(path, ["Stored without extension"])

        result = extract_document_text(
            path,
            mime_type="application/pdf",
            filename="official.pdf",
        )

        self.assertEqual(result["status"], "success")
        self.assertIn("Stored without extension", result["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
