"""
SA-44 — Tests unitaires et d'intégration pour l'extraction de texte des documents officiels.

Couvre :
- Extraction PDF (texte simple, multi-pages, PDF vide, PDF scanné sans texte,
  PDF corrompu, PDF chiffré, suppression de fichier).
- Extraction DOCX (paragraphes, titres hiérarchiques, tableaux, ordre de lecture,
  DOCX vide, DOCX corrompu).
- Validation des types MIME et extensions (fichiers sans extension dans le stockage,
  extensions non supportées, incohérence MIME/extension).
- Contrat Swagger/OpenAPI et intégration complète de l'endpoint
  POST /api/v1/official-documents/{document_id}/versions/{version_id}/extract
  (authentification, autorisations par rôle et établissement, appartenance version/document,
  erreurs contrôlées sans fuite de chemins internes).
"""

from __future__ import annotations

import io
from pathlib import Path
from uuid import uuid4

import pytest
from docx import Document as DocxDocument
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)
from sqlalchemy import text

from app.core.config import settings
from app.services.document_extraction import (
    DocumentExtractionError,
    DocumentOcrUnavailableError,
    extract_document_text,
)
from app.services.ocr_engine import is_ocr_available
from tests.test_integration_api import API, PASSWORD, bearer, create_admin, login, register


PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# ---------------------------------------------------------------- helpers


def build_text_pdf_bytes(pages_text: list[str]) -> bytes:
    """Create a valid PDF in memory containing extractable text on each page."""

    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)

    for content in pages_text:
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): font_ref,
            })
        })
        stream = DecodedStreamObject()
        escaped = (
            content.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def build_empty_pdf_bytes() -> bytes:
    """Create a blank single-page PDF with no text or images."""

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def build_scanned_pdf_bytes() -> bytes:
    """Create an image-only PDF with no extractable text."""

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

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def build_encrypted_pdf_bytes(password: str = "Secret123!") -> bytes:
    """Create a password-encrypted PDF."""

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def build_structured_docx_bytes() -> bytes:
    """Create a DOCX containing headings, paragraphs, and a table in order."""

    doc = DocxDocument()
    doc.add_heading("Guide Officiel IIT", level=1)
    doc.add_paragraph("Ce document présente les conditions d'admission.")

    table = doc.add_table(rows=3, cols=2)
    table.cell(0, 0).text = "Filière"
    table.cell(0, 1).text = "Frais annuels"
    table.cell(1, 0).text = "Génie Informatique"
    table.cell(1, 1).text = "7 200 TND"
    table.cell(2, 0).text = "Génie Civil"
    table.cell(2, 1).text = "6 900 TND"

    doc.add_heading("Pièces requises", level=2)
    doc.add_paragraph("Relevés de notes et copie du baccalauréat.")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_empty_docx_bytes() -> bytes:
    """Create a valid DOCX file without any text."""

    doc = DocxDocument()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ================================================================== Unit tests


class TestDocumentExtractionService:
    """Tests unitaires du service d'extraction (sans base de données)."""

    def test_pdf_text_extraction_multipage(self, tmp_path: Path):
        pdf_path = tmp_path / "brochure.pdf"
        pdf_path.write_bytes(
            build_text_pdf_bytes([
                "Page 1: Cycle Ingenieur Informatique",
                "Page 2: Conditions d admission",
            ])
        )

        result = extract_document_text(pdf_path)

        assert result["status"] == "success"
        assert result["page_count"] == 2
        assert result["warnings"] == []
        assert "Page 1: Cycle Ingenieur Informatique" in result["text"]
        assert "Page 2: Conditions d admission" in result["text"]

    def test_docx_headings_paragraphs_and_tables_order(self, tmp_path: Path):
        docx_path = tmp_path / "reglement.docx"
        docx_path.write_bytes(build_structured_docx_bytes())

        result = extract_document_text(docx_path)

        assert result["status"] == "success"
        assert result["page_count"] is None
        assert result["warnings"] == []
        text_out = result["text"]
        assert "# Guide Officiel IIT" in text_out
        assert "Ce document présente les conditions d'admission." in text_out
        assert "Filière | Frais annuels\nGénie Informatique | 7 200 TND\nGénie Civil | 6 900 TND" in text_out
        assert "## Pièces requises" in text_out
        assert "Relevés de notes et copie du baccalauréat." in text_out

        # L'ordre relatif titre -> paragraphe -> tableau -> sous-titre est préservé.
        assert text_out.index("# Guide Officiel IIT") < text_out.index("Filière | Frais annuels")
        assert text_out.index("Filière | Frais annuels") < text_out.index("## Pièces requises")

    def test_empty_pdf_detection(self, tmp_path: Path):
        pdf_path = tmp_path / "empty.pdf"
        pdf_path.write_bytes(build_empty_pdf_bytes())

        result = extract_document_text(pdf_path)

        assert result["status"] == "empty"
        assert result["page_count"] == 1
        assert result["text"] == ""
        assert result["warnings"]

    def test_empty_docx_detection(self, tmp_path: Path):
        docx_path = tmp_path / "empty.docx"
        docx_path.write_bytes(build_empty_docx_bytes())

        result = extract_document_text(docx_path)

        assert result["status"] == "empty"
        assert result["page_count"] is None
        assert result["text"] == ""
        assert result["warnings"]

    def test_scanned_pdf_without_extractable_text(self, tmp_path: Path):
        pdf_path = tmp_path / "scanned.pdf"
        pdf_path.write_bytes(build_scanned_pdf_bytes())

        ocr_status = is_ocr_available(["fra", "eng"])
        if ocr_status.engine_available and not ocr_status.missing_languages:
            result = extract_document_text(pdf_path)
            assert result["status"] == "empty"
            assert result["page_count"] == 1
            assert result["text"] == ""
            assert result["ocr_used"] is True
            assert result["warnings"]
        else:
            with pytest.raises(DocumentOcrUnavailableError):
                extract_document_text(pdf_path)

    def test_corrupted_pdf_raises_controlled_error(self, tmp_path: Path):
        pdf_path = tmp_path / "broken.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n%%%broken_content_without_eof")

        with pytest.raises(DocumentExtractionError) as exc_info:
            extract_document_text(pdf_path)

        msg = str(exc_info.value)
        assert "corrompu" in msg.lower() or "illisible" in msg.lower()
        assert str(tmp_path) not in msg

    def test_corrupted_docx_raises_controlled_error(self, tmp_path: Path):
        docx_path = tmp_path / "broken.docx"
        docx_path.write_bytes(b"this is not a zip archive")

        with pytest.raises(DocumentExtractionError) as exc_info:
            extract_document_text(docx_path)

        msg = str(exc_info.value)
        assert "corrompu" in msg.lower() or "illisible" in msg.lower()
        assert str(tmp_path) not in msg

    def test_encrypted_pdf_raises_controlled_error(self, tmp_path: Path):
        pdf_path = tmp_path / "locked.pdf"
        pdf_path.write_bytes(build_encrypted_pdf_bytes())

        with pytest.raises(DocumentExtractionError) as exc_info:
            extract_document_text(pdf_path)

        assert "mot de passe" in str(exc_info.value).lower()

    def test_unsupported_extension_raises_error(self, tmp_path: Path):
        txt_path = tmp_path / "notes.txt"
        txt_path.write_text("Contenu texte brut", encoding="utf-8")

        with pytest.raises(DocumentExtractionError):
            extract_document_text(txt_path)

    def test_missing_file_raises_error(self, tmp_path: Path):
        missing_path = tmp_path / "absent.pdf"

        with pytest.raises(DocumentExtractionError) as exc_info:
            extract_document_text(missing_path)

        assert "introuvable" in str(exc_info.value).lower()

    def test_extensionless_stored_file_dispatched_by_mime_type(self, tmp_path: Path):
        stored_pdf = tmp_path / uuid4().hex
        stored_pdf.write_bytes(build_text_pdf_bytes(["Stored PDF payload"]))

        result = extract_document_text(
            stored_pdf,
            mime_type=PDF_MIME,
            filename="brochure.pdf",
        )
        assert result["status"] == "success"
        assert "Stored PDF payload" in result["text"]

        stored_docx = tmp_path / uuid4().hex
        stored_docx.write_bytes(build_structured_docx_bytes())

        docx_result = extract_document_text(
            stored_docx,
            mime_type=DOCX_MIME,
            filename="reglement.docx",
        )
        assert docx_result["status"] == "success"
        assert "# Guide Officiel IIT" in docx_result["text"]

    def test_mismatched_extension_and_mime_type_rejected(self, tmp_path: Path):
        stored = tmp_path / uuid4().hex
        stored.write_bytes(build_text_pdf_bytes(["Payload"]))

        with pytest.raises(DocumentExtractionError):
            extract_document_text(
                stored,
                mime_type=PDF_MIME,
                filename="notes.txt",
            )

    def test_partial_page_pdf_extracts_text_and_warns_blank_page(self, tmp_path: Path):
        writer = PdfWriter()
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        font_ref = writer._add_object(font)

        page1 = writer.add_blank_page(width=595, height=842)
        page1[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 72 720 Td (Page 1 content) Tj ET")
        page1[NameObject("/Contents")] = writer._add_object(stream)
        writer.add_blank_page(width=595, height=842)

        pdf_path = tmp_path / "partial.pdf"
        with open(pdf_path, "wb") as f:
            writer.write(f)

        result = extract_document_text(pdf_path)
        assert result["status"] == "success"
        assert result["page_count"] == 2
        assert "Page 1 content" in result["text"]
        assert any("page 2" in w.lower() for w in result["warnings"])

    def test_owner_only_encrypted_pdf_readable_with_warning(self, tmp_path: Path):
        writer = PdfWriter()
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        font_ref = writer._add_object(font)
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 72 720 Td (Owner protected) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.encrypt("", "OwnerSecret")

        pdf_path = tmp_path / "owner_locked.pdf"
        with open(pdf_path, "wb") as f:
            writer.write(f)

        result = extract_document_text(pdf_path)
        assert result["status"] == "success"
        assert "Owner protected" in result["text"]
        assert any("protégé" in w.lower() for w in result["warnings"])

    def test_zero_page_pdf_returns_empty_status(self, tmp_path: Path):
        writer = PdfWriter()
        pdf_path = tmp_path / "zero_pages.pdf"
        with open(pdf_path, "wb") as f:
            writer.write(f)

        result = extract_document_text(pdf_path)
        assert result["status"] == "empty"
        assert result["page_count"] == 0
        assert result["warnings"]

    def test_docx_merged_cells_subtitle_and_bullet_list(self, tmp_path: Path):
        doc = DocxDocument()
        doc.add_paragraph("Sous-titre", style="Subtitle")
        doc.add_paragraph("Premier point", style="List Bullet")
        table = doc.add_table(rows=1, cols=2)
        merged = table.cell(0, 0).merge(table.cell(0, 1))
        merged.text = "Cellule fusionnée"

        docx_path = tmp_path / "merged.docx"
        doc.save(docx_path)

        result = extract_document_text(docx_path)
        assert result["status"] == "success"
        assert "## Sous-titre" in result["text"]
        assert "- Premier point" in result["text"]
        assert result["text"].count("Cellule fusionnée") == 1


# ================================================================== OpenAPI / Swagger


def test_extraction_endpoint_registered_in_openapi(client):
    schema = client.get("/openapi.json").json()
    path_key = "/api/v1/official-documents/{document_id}/versions/{version_id}/extract"
    assert path_key in schema["paths"]
    post_op = schema["paths"][path_key]["post"]
    assert "200" in post_op["responses"]
    assert client.get("/docs").status_code == 200


# ================================================================== Integration tests


@pytest.fixture
def official_docs_env(db, tmp_path: Path, monkeypatch):
    """Environnement isolé avec répertoire temporaire d'upload et nettoyage des documents."""

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))

    def cleanup():
        with db.begin() as conn:
            conn.execute(text("DELETE FROM official_document_versions; DELETE FROM official_documents;"))

    cleanup()
    yield db, tmp_path
    cleanup()


@pytest.fixture
def doc_users(client, official_docs_env):
    """Comptes : admin, responsable IIT, responsable ISB, candidat."""

    db, _ = official_docs_env
    create_admin(db)
    admin_token = login(client, "admin@test.example")["access_token"]
    for email, inst in (("resp.iit@test.example", "IIT"), ("resp.isb@test.example", "ISB")):
        r = client.post(
            f"{API}/auth/users",
            headers=bearer(admin_token),
            json={
                "email": email,
                "password": PASSWORD,
                "role": "responsable_academique",
                "institution_code": inst,
            },
        )
        assert r.status_code == 201, r.text

    institutions = client.get(f"{API}/catalog/institutions").json()
    inst_ids = {row["institution_code"]: row["id"] for row in institutions}

    return {
        "admin": bearer(admin_token),
        "iit": bearer(login(client, "resp.iit@test.example")["access_token"]),
        "isb": bearer(login(client, "resp.isb@test.example")["access_token"]),
        "candidate": bearer(register(client)["access_token"]),
        "institutions": inst_ids,
    }


def _create_document(client, headers: dict, institution_id: int, title: str = "Guide IIT") -> dict:
    r = client.post(
        f"{API}/official-documents/",
        headers=headers,
        json={
            "title": title,
            "description": "Document officiel de test",
            "category": "admission_conditions",
            "institution_id": institution_id,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _upload_version(
    client,
    headers: dict,
    document_id: str,
    filename: str,
    content: bytes,
    mime_type: str,
) -> dict:
    r = client.post(
        f"{API}/official-documents/{document_id}/versions",
        headers=headers,
        files={"file": (filename, content, mime_type)},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_extract_valid_pdf_and_docx_versions(client, doc_users):
    iit_headers = doc_users["iit"]
    iit_id = doc_users["institutions"]["IIT"]
    doc = _create_document(client, iit_headers, iit_id)

    pdf_version = _upload_version(
        client,
        iit_headers,
        doc["id"],
        "conditions.pdf",
        build_text_pdf_bytes(["Conditions admission 2026", "Frais scolarite IIT"]),
        PDF_MIME,
    )
    r_pdf = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{pdf_version['id']}/extract",
        headers=iit_headers,
    )
    assert r_pdf.status_code == 200, r_pdf.text
    pdf_body = r_pdf.json()
    assert pdf_body["document_id"] == doc["id"]
    assert pdf_body["version_id"] == pdf_version["id"]
    assert pdf_body["filename"] == "conditions.pdf"
    assert pdf_body["status"] == "success"
    assert pdf_body["page_count"] == 2
    assert pdf_body["warnings"] == []
    assert pdf_body["extraction_method"] == "native"
    assert pdf_body["ocr_used"] is False
    assert pdf_body["ocr_pages"] == []
    assert len(pdf_body["pages"]) == 2
    assert [p["source"] for p in pdf_body["pages"]] == ["native", "native"]
    assert "Conditions admission 2026" in pdf_body["text"]
    assert "Frais scolarite IIT" in pdf_body["text"]

    docx_version = _upload_version(
        client,
        iit_headers,
        doc["id"],
        "reglement.docx",
        build_structured_docx_bytes(),
        DOCX_MIME,
    )
    r_docx = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{docx_version['id']}/extract",
        headers=iit_headers,
    )
    assert r_docx.status_code == 200, r_docx.text
    docx_body = r_docx.json()
    assert docx_body["status"] == "success"
    assert docx_body["page_count"] is None
    assert docx_body["extraction_method"] == "native"
    assert docx_body["ocr_used"] is False
    assert "# Guide Officiel IIT" in docx_body["text"]
    assert "Génie Informatique | 7 200 TND" in docx_body["text"]


def test_extract_empty_and_scanned_pdf_versions(client, doc_users):
    iit_headers = doc_users["iit"]
    iit_id = doc_users["institutions"]["IIT"]
    doc = _create_document(client, iit_headers, iit_id, title="PDF Scanné")

    empty_v = _upload_version(
        client, iit_headers, doc["id"], "blank.pdf", build_empty_pdf_bytes(), PDF_MIME
    )
    r_empty = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{empty_v['id']}/extract",
        headers=iit_headers,
    )
    assert r_empty.status_code == 200, r_empty.text
    assert r_empty.json()["status"] == "empty"
    assert r_empty.json()["warnings"]

    scanned_v = _upload_version(
        client, iit_headers, doc["id"], "scan.pdf", build_scanned_pdf_bytes(), PDF_MIME
    )
    r_scan = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{scanned_v['id']}/extract",
        headers=iit_headers,
    )
    ocr_status = is_ocr_available(["fra", "eng"])
    if ocr_status.engine_available and not ocr_status.missing_languages:
        assert r_scan.status_code == 200, r_scan.text
        scan_body = r_scan.json()
        assert scan_body["status"] == "empty"
        assert scan_body["ocr_used"] is True
        assert scan_body["warnings"]
    else:
        assert r_scan.status_code == 503, r_scan.text


def test_extract_corrupted_and_encrypted_files_return_controlled_422(
    client, doc_users, official_docs_env
):
    _, tmp_path = official_docs_env
    iit_headers = doc_users["iit"]
    iit_id = doc_users["institutions"]["IIT"]
    doc = _create_document(client, iit_headers, iit_id, title="Fichiers invalides")

    bad_pdf = _upload_version(
        client, iit_headers, doc["id"], "bad.pdf", b"%PDF-1.4\nbroken", PDF_MIME
    )
    bad_docx = _upload_version(
        client, iit_headers, doc["id"], "bad.docx", b"not-a-docx-zip", DOCX_MIME
    )
    enc_pdf = _upload_version(
        client, iit_headers, doc["id"], "locked.pdf", build_encrypted_pdf_bytes(), PDF_MIME
    )

    for version in (bad_pdf, bad_docx, enc_pdf):
        r = client.post(
            f"{API}/official-documents/{doc['id']}/versions/{version['id']}/extract",
            headers=iit_headers,
        )
        assert r.status_code == 422, r.text
        body = r.json()
        assert body["success"] is False
        assert body["detail"]
        assert str(tmp_path) not in body["detail"]
        assert "Traceback" not in r.text


def test_extract_unsupported_and_missing_files_and_ownership(
    client, doc_users, official_docs_env
):
    _, tmp_path = official_docs_env
    admin_headers = doc_users["admin"]
    iit_headers = doc_users["iit"]
    isb_headers = doc_users["isb"]
    cand_headers = doc_users["candidate"]
    iit_id = doc_users["institutions"]["IIT"]
    isb_id = doc_users["institutions"]["ISB"]

    doc_iit = _create_document(client, iit_headers, iit_id, title="Doc IIT")
    doc_isb = _create_document(client, isb_headers, isb_id, title="Doc ISB")

    pdf_v = _upload_version(
        client,
        iit_headers,
        doc_iit["id"],
        "valid.pdf",
        build_text_pdf_bytes(["Contenu IIT"]),
        PDF_MIME,
    )
    isb_v = _upload_version(
        client,
        isb_headers,
        doc_isb["id"],
        "isb.pdf",
        build_text_pdf_bytes(["Contenu ISB"]),
        PDF_MIME,
    )
    png_v = _upload_version(
        client,
        iit_headers,
        doc_iit["id"],
        "image.png",
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
        "image/png",
    )
    spoofed_txt_v = _upload_version(
        client,
        iit_headers,
        doc_iit["id"],
        "notes.txt",
        b"texte brut",
        PDF_MIME,
    )

    # 1. TXT upload avec text/plain est refusé dès l'upload (415).
    r_txt_upload = client.post(
        f"{API}/official-documents/{doc_iit['id']}/versions",
        headers=iit_headers,
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert r_txt_upload.status_code == 415

    # 2. Image PNG désormais prise en charge par OCR (200 si Tesseract dispo, 503 sinon)
    # et TXT avec MIME falsifié toujours refusé (415).
    r_png = client.post(
        f"{API}/official-documents/{doc_iit['id']}/versions/{png_v['id']}/extract",
        headers=iit_headers,
    )
    ocr_status = is_ocr_available(["fra", "eng"])
    if ocr_status.engine_available and not ocr_status.missing_languages:
        assert r_png.status_code in (200, 422), r_png.text
    else:
        assert r_png.status_code == 503, r_png.text

    r_spoofed = client.post(
        f"{API}/official-documents/{doc_iit['id']}/versions/{spoofed_txt_v['id']}/extract",
        headers=iit_headers,
    )
    assert r_spoofed.status_code == 415, r_spoofed.text

    # 3. Accès non autorisé : anonyme -> 401, JWT invalide -> 401, candidat -> 403, responsable ISB sur doc IIT -> 403.
    extract_url = f"{API}/official-documents/{doc_iit['id']}/versions/{pdf_v['id']}/extract"
    assert client.post(extract_url).status_code == 401
    assert (
        client.post(extract_url, headers={"Authorization": "Bearer invalid-jwt"}).status_code
        == 401
    )
    assert client.post(extract_url, headers=cand_headers).status_code == 403
    assert client.post(extract_url, headers=isb_headers).status_code == 403
    # Admin autorisé sur tous les établissements.
    assert client.post(extract_url, headers=admin_headers).status_code == 200

    # 4. Version inexistante ou appartenant à un autre document -> 404.
    doc_iit_2 = _create_document(client, iit_headers, iit_id, title="Doc IIT 2")
    iit_2_v = _upload_version(
        client,
        iit_headers,
        doc_iit_2["id"],
        "other_iit.pdf",
        build_text_pdf_bytes(["Autre doc IIT"]),
        PDF_MIME,
    )
    assert (
        client.post(
            f"{API}/official-documents/{doc_iit['id']}/versions/{uuid4()}/extract",
            headers=iit_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/official-documents/{doc_iit['id']}/versions/{isb_v['id']}/extract",
            headers=iit_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/official-documents/{doc_iit['id']}/versions/{iit_2_v['id']}/extract",
            headers=iit_headers,
        ).status_code
        == 404
    )

    # 5. Fichier physique supprimé sur disque -> 404 contrôlé.
    for stored_file in tmp_path.iterdir():
        stored_file.unlink()
    r_missing = client.post(extract_url, headers=iit_headers)
    assert r_missing.status_code == 404
    assert "introuvable" in r_missing.json()["detail"].lower()


def test_sa42_official_document_lifecycle_unaffected(client, doc_users):
    """Vérifie que le cycle de vie SA-42 reste intact après l'ajout de SA-44."""

    admin_headers = doc_users["admin"]
    iit_headers = doc_users["iit"]
    iit_id = doc_users["institutions"]["IIT"]

    # 1. Création en brouillon + listing gestion + mise à jour.
    doc = _create_document(client, iit_headers, iit_id, title="Règlement SA-42")
    assert doc["status"] == "draft"
    managed = client.get(f"{API}/official-documents/manage", headers=iit_headers)
    assert managed.status_code == 200
    assert any(d["id"] == doc["id"] for d in managed.json())

    patched = client.patch(
        f"{API}/official-documents/{doc['id']}",
        headers=iit_headers,
        json={"title": "Règlement SA-42 v2"},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Règlement SA-42 v2"

    # 2. Upload JPEG (autorisé par SA-42, OCR en Lot 2) puis PDF.
    jpeg_v = _upload_version(
        client,
        iit_headers,
        doc["id"],
        "scan.jpg",
        b"\xff\xd8\xff\xe0\x00\x10JFIF",
        "image/jpeg",
    )
    r_jpeg = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{jpeg_v['id']}/extract",
        headers=iit_headers,
    )
    ocr_status = is_ocr_available(["fra", "eng"])
    if ocr_status.engine_available and not ocr_status.missing_languages:
        # En-tête JPEG tronqué sans données image complètes -> erreur contrôlée 422.
        assert r_jpeg.status_code == 422, r_jpeg.text
    else:
        assert r_jpeg.status_code == 503, r_jpeg.text

    pdf_bytes = build_text_pdf_bytes(["Texte officiel publie"])
    pdf_v = _upload_version(
        client, iit_headers, doc["id"], "reglement.pdf", pdf_bytes, PDF_MIME
    )
    assert pdf_v["version_number"] == 2

    dl_managed = client.get(
        f"{API}/official-documents/{doc['id']}/versions/{pdf_v['id']}/download",
        headers=iit_headers,
    )
    assert dl_managed.status_code == 200
    assert dl_managed.content == pdf_bytes

    # 3. Publication -> visible publiquement + téléchargement public.
    pub = client.post(f"{API}/official-documents/{doc['id']}/publish", headers=iit_headers)
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"

    public_list = client.get(f"{API}/official-documents/")
    assert public_list.status_code == 200
    assert any(d["id"] == doc["id"] for d in public_list.json())

    public_get = client.get(f"{API}/official-documents/public/{doc['id']}")
    assert public_get.status_code == 200

    dl_public = client.get(
        f"{API}/official-documents/public/{doc['id']}/versions/{pdf_v['id']}/download"
    )
    assert dl_public.status_code == 200
    assert dl_public.content == pdf_bytes

    # 4. Archivage -> invisible publiquement, puis suppression définitive (admin).
    arch = client.post(f"{API}/official-documents/{doc['id']}/archive", headers=iit_headers)
    assert arch.status_code == 200
    assert arch.json()["status"] == "archived"
    assert client.get(f"{API}/official-documents/public/{doc['id']}").status_code == 404

    assert client.delete(f"{API}/official-documents/{doc['id']}", headers=iit_headers).status_code == 403
    assert client.delete(f"{API}/official-documents/{doc['id']}", headers=admin_headers).status_code == 204
    assert client.get(f"{API}/official-documents/{doc['id']}", headers=admin_headers).status_code == 404


def test_extract_png_and_jpeg_versions_via_api(client, doc_users):
    """Vérifie l'upload et l'extraction OCR des images PNG et JPEG via l'endpoint SA-44."""

    from PIL import Image, ImageDraw

    iit_headers = doc_users["iit"]
    iit_id = doc_users["institutions"]["IIT"]
    doc = _create_document(client, iit_headers, iit_id, title="Images Scannées SA-44")

    img = Image.new("RGB", (500, 180), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((40, 70), "ADMISSION IIT 2026", fill=(0, 0, 0))
    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG")
    jpg_buf = io.BytesIO()
    img.save(jpg_buf, format="JPEG")
    img.close()

    png_v = _upload_version(
        client, iit_headers, doc["id"], "notice.png", png_buf.getvalue(), "image/png"
    )
    jpg_v = _upload_version(
        client, iit_headers, doc["id"], "notice.jpg", jpg_buf.getvalue(), "image/jpeg"
    )

    ocr_status = is_ocr_available(["fra", "eng"])
    for version in (png_v, jpg_v):
        r = client.post(
            f"{API}/official-documents/{doc['id']}/versions/{version['id']}/extract",
            headers=iit_headers,
        )
        if ocr_status.engine_available and not ocr_status.missing_languages:
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["extraction_method"] == "ocr"
            assert body["ocr_used"] is True
            assert body["ocr_pages"] == [1]
        else:
            assert r.status_code == 503, r.text


def test_extract_multipage_blank_page_consistency_via_api(client, doc_users):
    """Vérifie la cohérence de ocr_pages, pages et ocr_confidence sur un PDF multipage avec page blanche."""

    from PIL import Image, ImageDraw, ImageFont
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    iit_headers = doc_users["iit"]
    iit_id = doc_users["institutions"]["IIT"]
    doc = _create_document(client, iit_headers, iit_id, title="PDF Multipage Page Blanche SA-44")

    # 1. PDF numérique 3 pages (P.1 texte, P.2 page blanche, P.3 texte) -> pas d'OCR.
    digital_pdf = build_text_pdf_bytes(
        ["Page 1 : Premier chapitre officiel avec contenu suffisant.", "", "Page 3 : Troisième chapitre officiel avec contenu suffisant."]
    )
    digital_v = _upload_version(
        client, iit_headers, doc["id"], "multipage_natif_blanc.pdf", digital_pdf, PDF_MIME
    )
    r_dig = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{digital_v['id']}/extract",
        headers=iit_headers,
    )
    assert r_dig.status_code == 200, r_dig.text
    dig_body = r_dig.json()
    assert dig_body["page_count"] == 3
    assert dig_body["ocr_used"] is False
    assert dig_body["ocr_pages"] == []
    assert dig_body["ocr_attempted_pages"] == []
    assert [p["source"] for p in dig_body["pages"]] == ["native", "empty", "native"]
    assert dig_body["pages"][1]["text"] == ""

    # 2. PDF scanné 3 pages (P.1 texte image, P.2 image blanche, P.3 texte image).
    def _png_with_text(text: str | None) -> bytes:
        img = Image.new("RGB", (1000, 320), color=(255, 255, 255))
        if text:
            draw = ImageDraw.Draw(img)
            font = None
            for candidate in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "arial.ttf",
                "C:/Windows/Fonts/arial.ttf",
            ):
                try:
                    font = ImageFont.truetype(candidate, 40)
                    break
                except OSError:
                    continue
            draw.text((40, 120), text, fill=(0, 0, 0), font=font or ImageFont.load_default())
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        img.close()
        return buf.getvalue()

    writer = PdfWriter()
    for raw_png in (
        _png_with_text("Page Un Document Scanne"),
        _png_with_text(None),
        _png_with_text("Page Trois Document Scanne"),
    ):
        with Image.open(io.BytesIO(raw_png)) as pil_img:
            rgb = pil_img.convert("RGB")
            w, h = rgb.size
            pixels = rgb.tobytes()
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
        img_obj.set_data(pixels)
        img_ref = writer._add_object(img_obj)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): img_ref})
        })
        content = DecodedStreamObject()
        content.set_data(f"q 500 0 0 {int(500 * h / max(1, w))} 45 400 cm /Im0 Do Q".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(content)

    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)
    writer.close()

    scanned_v = _upload_version(
        client, iit_headers, doc["id"], "05_pdf_scane_multipage_avec_page_blanche.pdf", pdf_buf.getvalue(), PDF_MIME
    )
    r_scan = client.post(
        f"{API}/official-documents/{doc['id']}/versions/{scanned_v['id']}/extract",
        headers=iit_headers,
    )
    ocr_status = is_ocr_available(["fra", "eng"])
    if ocr_status.engine_available and not ocr_status.missing_languages:
        assert r_scan.status_code == 200, r_scan.text
        scan_body = r_scan.json()
        assert scan_body["page_count"] == 3
        assert scan_body["ocr_used"] is True
        assert scan_body["ocr_pages"] == [1, 3]
        assert scan_body["ocr_attempted_pages"] == [1, 2, 3]
        assert [p["source"] for p in scan_body["pages"]] == ["ocr", "empty", "ocr"]
        assert [p["ocr_attempted"] for p in scan_body["pages"]] == [True, True, True]
        assert scan_body["pages"][1]["text"] == ""
        assert scan_body["pages"][1]["ocr_confidence"] is None
    else:
        assert r_scan.status_code == 503, r_scan.text
