"""Reproducible OCR quality benchmark suite (CER, WER, confidence, timing) for SmartCampus AI.

Measures Character Error Rate (CER) and Word Error Rate (WER) across a controlled
14-case dataset (images + single/multipage PDFs) before and after OCR optimizations.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.document_extraction import extract_document_text  # noqa: E402
from app.services.ocr_engine import is_ocr_available  # noqa: E402

FIXTURES_DIR = BACKEND_ROOT / "tests" / "fixtures" / "ocr_benchmark"
MANIFEST_PATH = FIXTURES_DIR / "manifest.json"


# =========================================================
# METRICS: LEVENSHTEIN CER & WER
# =========================================================


def _levenshtein(seq_a: list[str] | str, seq_b: list[str] | str) -> int:
    """Compute exact Levenshtein edit distance (O(min(N, M)) memory)."""

    n, m = len(seq_a), len(seq_b)
    if n < m:
        seq_a, seq_b = seq_b, seq_a
        n, m = m, n
    if m == 0:
        return n

    prev = list(range(m + 1))
    for i in range(1, n + 1):
        curr = [i] + [0] * m
        a_i = seq_a[i - 1]
        for j in range(1, m + 1):
            cost = 0 if a_i == seq_b[j - 1] else 1
            curr[j] = min(
                prev[j] + 1,       # deletion
                curr[j - 1] + 1,   # insertion
                prev[j - 1] + cost,  # substitution
            )
        prev = curr
    return prev[m]


def normalize_for_eval(text: str) -> str:
    """Normalize line-wrapping whitespace for fair CER/WER comparison."""

    return re.sub(r"\s+", " ", (text or "").strip())


def compute_cer(reference: str, hypothesis: str) -> float:
    """Character Error Rate = edits / len(reference). 0.0 when both empty; 1.0 on false positive over blank."""

    ref_norm = normalize_for_eval(reference)
    hyp_norm = normalize_for_eval(hypothesis)
    if not ref_norm:
        return 0.0 if not hyp_norm else 1.0
    edits = _levenshtein(ref_norm, hyp_norm)
    return round(edits / len(ref_norm), 4)


def compute_wer(reference: str, hypothesis: str) -> float:
    """Word Error Rate = word_edits / len(reference_words)."""

    ref_words = normalize_for_eval(reference).split()
    hyp_words = normalize_for_eval(hypothesis).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    edits = _levenshtein(ref_words, hyp_words)
    return round(edits / len(ref_words), 4)


# =========================================================
# FIXTURE GENERATION (REALISTIC SCANNED DEGRADATIONS)
# =========================================================


def _load_font(size: int, *, serif: bool = False, mono: bool = False, arabic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if arabic:
        candidates = [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/tahoma.ttf",
            "/winfonts/arial.ttf",
            "/winfonts/tahoma.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        ]
    elif mono:
        candidates = [
            "C:/Windows/Fonts/cour.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    elif serif:
        candidates = [
            "C:/Windows/Fonts/times.ttf",
            "C:/Windows/Fonts/georgia.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    else:
        candidates = [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]

    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _render_lines_canvas(
    lines: list[str],
    size: tuple[int, int] = (1400, 950),
    font_size: int = 34,
    *,
    bg_color: tuple[int, int, int] = (252, 252, 250),
    ink_color: tuple[int, int, int] = (18, 18, 22),
    serif: bool = False,
    mono: bool = False,
    rtl: bool = False,
    line_spacing: int = 58,
    margin_x: int = 75,
    margin_y: int = 70,
) -> np.ndarray:
    img = Image.new("RGB", size, color=bg_color)
    draw = ImageDraw.Draw(img)
    font = _load_font(font_size, serif=serif, mono=mono, arabic=rtl)
    y = margin_y
    for line in lines:
        if line:
            if rtl:
                draw.text(
                    (size[0] - margin_x, y),
                    line,
                    fill=ink_color,
                    font=font,
                    direction="rtl",
                    language="ar",
                    anchor="ra",
                )
            else:
                draw.text((margin_x, y), line, fill=ink_color, font=font)
        y += line_spacing
    arr = np.asarray(img, dtype=np.uint8)
    img.close()
    return arr


def _add_noise_and_blur(
    arr: np.ndarray,
    rng: np.random.Generator,
    *,
    gaussian_sigma: float = 0.0,
    salt_pepper_prob: float = 0.0,
    blur_ksize: int = 0,
) -> np.ndarray:
    out = arr.astype(np.float32)
    if blur_ksize >= 3:
        out = cv2.GaussianBlur(out, (blur_ksize, blur_ksize), 0)
    if gaussian_sigma > 0:
        out += rng.normal(0.0, gaussian_sigma, size=out.shape).astype(np.float32)
    out = np.clip(out, 0, 255).astype(np.uint8)
    if salt_pepper_prob > 0:
        mask = rng.random(out.shape[:2])
        out[mask < (salt_pepper_prob / 2.0)] = 20
        out[mask > (1.0 - salt_pepper_prob / 2.0)] = 245
    return out


def _add_uneven_lighting(arr: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # Strong diagonal illumination gradient (mobile capture shadow on right-bottom).
    illum = 1.0 - 0.42 * (xx / max(1, w)) - 0.25 * (yy / max(1, h))
    # Soft shadow blob
    cx, cy = w * 0.65, h * 0.55
    blob = np.exp(-(((xx - cx) ** 2) / (2 * (w * 0.35) ** 2) + ((yy - cy) ** 2) / (2 * (h * 0.35) ** 2)))
    illum = np.clip(illum - 0.22 * blob, 0.32, 1.05)
    lit = arr.astype(np.float32) * illum[:, :, None]
    lit += rng.normal(0.0, 5.0, size=lit.shape).astype(np.float32)
    return np.clip(lit, 0, 255).astype(np.uint8)


def _rotate_with_border(arr: np.ndarray, angle_deg: float, border_color: tuple[int, int, int] = (232, 230, 224)) -> np.ndarray:
    h, w = arr.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    cos = abs(mat[0, 0])
    sin = abs(mat[0, 1])
    new_w = int(math.ceil(h * sin + w * cos)) + 40
    new_h = int(math.ceil(h * cos + w * sin)) + 40
    mat[0, 2] += (new_w - w) / 2.0
    mat[1, 2] += (new_h - h) / 2.0
    return cv2.warpAffine(
        arr,
        mat,
        (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_color,
    )


def _encode_image(arr: np.ndarray, fmt: str = "PNG", jpeg_quality: int = 85) -> bytes:
    img = Image.fromarray(arr)
    buf = io.BytesIO()
    if fmt.upper() == "JPEG":
        img.save(buf, format="JPEG", quality=jpeg_quality)
    else:
        img.save(buf, format="PNG")
    img.close()
    return buf.getvalue()


def _pdf_from_page_specs(specs: list[dict[str, Any]]) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)

    for spec in specs:
        kind = spec["type"]
        if kind == "native":
            page = writer.add_blank_page(width=595, height=842)
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
            })
            y = 750
            cmds = []
            for line in spec["lines"]:
                escaped = (
                    line.encode("latin-1", "replace")
                    .decode("latin-1")
                    .replace("\\", "\\\\")
                    .replace("(", "\\(")
                    .replace(")", "\\)")
                )
                cmds.append(f"BT /F1 12 Tf 55 {y} Td ({escaped}) Tj ET")
                y -= 22
            stream = DecodedStreamObject()
            stream.set_data("\n".join(cmds).encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)
        elif kind == "image":
            with Image.open(io.BytesIO(spec["bytes"])) as pil_img:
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
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): img_ref})
            })
            draw_w = 520
            draw_h = min(760, int(draw_w * h / max(1, w)))
            y_pos = 800 - draw_h
            stream = DecodedStreamObject()
            stream.set_data(f"q {draw_w} 0 0 {draw_h} 38 {y_pos} cm /Im0 Do Q".encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)
        else:
            writer.add_blank_page(width=595, height=842)

    buf = io.BytesIO()
    writer.write(buf)
    writer.close()
    return buf.getvalue()


def generate_dataset(force: bool = False) -> list[dict[str, Any]]:
    """Create the deterministic 14-document OCR evaluation dataset on disk."""

    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    if MANIFEST_PATH.is_file() and not force:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        # Ensure all referenced files exist.
        if all((FIXTURES_DIR / item["file"]).is_file() and (FIXTURES_DIR / item["gt"]).is_file() for item in manifest):
            return manifest

    rng = np.random.default_rng(42)
    cases: list[dict[str, Any]] = []

    def _register(case_id: str, category: str, filename: str, payload: bytes, gt_text: str, languages: list[str]) -> None:
        (FIXTURES_DIR / filename).write_bytes(payload)
        gt_name = f"{case_id}.gt.txt"
        (FIXTURES_DIR / gt_name).write_text(gt_text, encoding="utf-8")
        cases.append({
            "id": case_id,
            "category": category,
            "file": filename,
            "gt": gt_name,
            "languages": languages,
        })

    # 1. Clean French administrative document
    fr_clean_lines = [
        "INSTITUT INTERNATIONAL DE TECHNOLOGIE",
        "Direction de la Scolarité et des Examens",
        "Objet : Modalités d'inscription administrative 2026-2027",
        "Les candidats admis doivent déposer leur dossier complet",
        "avant le 15 septembre 2026 auprès du service scolarité.",
        "Pièces exigées : relevé de notes certifié, attestation de réussite",
        "et copie de la carte d'identité nationale.",
    ]
    _register(
        "01_clean_french",
        "Clean French document",
        "01_clean_french.png",
        _encode_image(_render_lines_canvas(fr_clean_lines, size=(1450, 620), font_size=34)),
        "\n".join(fr_clean_lines),
        ["fra"],
    )

    # 2. Low-resolution French scan (downscaled + JPEG compression artifacts)
    fr_lowres_lines = [
        "RÈGLEMENT INTÉRIEUR DES ÉTUDES D'INGÉNIEUR",
        "Article 12 : L'assiduité aux travaux dirigés et aux",
        "travaux pratiques est strictement obligatoire.",
        "Toute absence dépassant vingt pour cent entraîne",
        "l'ajournement automatique à la session principale.",
    ]
    hi = _render_lines_canvas(fr_lowres_lines, size=(1350, 460), font_size=30, serif=True)
    small = cv2.resize(hi, (int(hi.shape[1] * 0.42), int(hi.shape[0] * 0.42)), interpolation=cv2.INTER_AREA)
    _register(
        "02_low_res_french",
        "Low-resolution French scan",
        "02_low_res_french.jpg",
        _encode_image(small, fmt="JPEG", jpeg_quality=65),
        "\n".join(fr_lowres_lines),
        ["fra"],
    )

    # 3. Noisy scanned French document
    fr_noisy_lines = [
        "ATTESTATION D'INSCRIPTION UNIVERSITAIRE",
        "Le Doyen de la Faculté certifie que l'étudiant",
        "Yassine BEN SALAH, né le 14/03/2004, est régulièrement",
        "inscrit en troisième année Génie Logiciel et Systèmes.",
        "Délivrée à l'intéressé pour servir et valoir ce que de droit.",
    ]
    noisy = _render_lines_canvas(fr_noisy_lines, size=(1450, 480), font_size=32, bg_color=(242, 240, 234))
    noisy = _add_noise_and_blur(noisy, rng, gaussian_sigma=16.0, salt_pepper_prob=0.018, blur_ksize=3)
    _register(
        "03_noisy_french",
        "Noisy scanned document",
        "03_noisy_french.png",
        _encode_image(noisy, fmt="PNG"),
        "\n".join(fr_noisy_lines),
        ["fra"],
    )

    # 4. Rotated / skewed French scan (-6.2 degrees)
    fr_rot_lines = [
        "CALENDRIER DES EXAMENS DU SECOND SEMESTRE",
        "Session principale : du 18 mai au 30 mai 2026.",
        "Session de rattrapage : du 15 juin au 24 juin 2026.",
        "La présentation de la carte d'étudiant est exigée",
        "à l'entrée de chaque salle d'examen.",
    ]
    rot_base = _render_lines_canvas(fr_rot_lines, size=(1400, 480), font_size=33, bg_color=(246, 245, 240))
    rot_base = _add_noise_and_blur(rot_base, rng, gaussian_sigma=5.0)
    tilted = _rotate_with_border(rot_base, angle_deg=-6.2)
    _register(
        "04_rotated_french",
        "Rotated document",
        "04_rotated_french.jpg",
        _encode_image(tilted, fmt="JPEG", jpeg_quality=82),
        "\n".join(fr_rot_lines),
        ["fra"],
    )

    # 5. Uneven lighting / shadow gradient + faint ink
    fr_shadow_lines = [
        "BOURSE D'EXCELLENCE ET AIDE SOCIALE",
        "Les demandes de bourse universitaire doivent être",
        "déposées via le portail officiel avant le 10 octobre 2026.",
        "Un justificatif de revenu familial et un relevé",
        "bancaire complet sont requis pour l'instruction du dossier.",
    ]
    shadow_base = _render_lines_canvas(
        fr_shadow_lines, size=(1450, 480), font_size=32, bg_color=(245, 243, 238), ink_color=(58, 58, 62)
    )
    shadowed = _add_uneven_lighting(shadow_base, rng)
    _register(
        "05_uneven_lighting",
        "Document with uneven lighting",
        "05_uneven_lighting.jpg",
        _encode_image(shadowed, fmt="JPEG", jpeg_quality=80),
        "\n".join(fr_shadow_lines),
        ["fra"],
    )

    # 6. Small fonts French document (16px font on tight canvas)
    fr_small_lines = [
        "Extrait du décret ministériel relatif aux équivalences académiques",
        "Article 4 : Toute unité d'enseignement validée avec une note égale ou",
        "supérieure à dix sur vingt confère les crédits ECTS correspondants.",
        "Le conseil scientifique statue sur les demandes de dérogation.",
    ]
    small_font_arr = _render_lines_canvas(
        fr_small_lines, size=(920, 210), font_size=16, serif=True, line_spacing=36, margin_x=32, margin_y=28
    )
    small_font_arr = _add_noise_and_blur(small_font_arr, rng, gaussian_sigma=3.5)
    _register(
        "06_small_font_french",
        "Document with small fonts",
        "06_small_font_french.png",
        _encode_image(small_font_arr, fmt="PNG"),
        "\n".join(fr_small_lines),
        ["fra"],
    )

    # 7. Document containing a bordered table
    tbl_img = Image.new("RGB", (1350, 420), color=(255, 255, 255))
    draw = ImageDraw.Draw(tbl_img)
    font_hdr = _load_font(28)
    font_cell = _load_font(26)
    headers = ["Filière", "Durée", "Droits annuels", "Code"]
    rows = [
        ["Génie Informatique", "3 ans", "4800 DT", "ING-INFO"],
        ["Génie Industriel", "3 ans", "4500 DT", "ING-IND"],
        ["Data Science et IA", "2 ans", "5200 DT", "MAS-DSIA"],
    ]
    col_x = [40, 460, 700, 1020, 1300]
    row_y = [45, 115, 190, 265, 340]
    for y in row_y:
        draw.line([(col_x[0], y), (col_x[-1], y)], fill=(35, 35, 35), width=2)
    for x in col_x:
        draw.line([(x, row_y[0]), (x, row_y[-1])], fill=(35, 35, 35), width=2)
    for ci, htxt in enumerate(headers):
        draw.text((col_x[ci] + 18, row_y[0] + 18), htxt, fill=(10, 10, 10), font=font_hdr)
    for ri, rvals in enumerate(rows):
        for ci, val in enumerate(rvals):
            draw.text((col_x[ci] + 18, row_y[ri + 1] + 20), val, fill=(20, 20, 20), font=font_cell)
    tbl_arr = _add_noise_and_blur(np.asarray(tbl_img, dtype=np.uint8), rng, gaussian_sigma=4.0)
    tbl_img.close()
    tbl_gt = " ".join(headers) + "\n" + "\n".join(" ".join(r) for r in rows)
    _register(
        "07_table_french",
        "Document containing tables",
        "07_table_french.png",
        _encode_image(tbl_arr, fmt="PNG"),
        tbl_gt,
        ["fra"],
    )

    # 8. Administrative codes & student matricules
    codes_lines = [
        "FICHE ADMINISTRATIVE CANDIDAT",
        "Référence dossier : ADM-2026-IIT-04819",
        "Matricule étudiant : 26GL0942B",
        "Code PIN académique : 8472-1903-XZ",
        "Date limite de paiement : 29/09/2026",
        "Contact scolarité : +216 74 862 110",
    ]
    codes_arr = _render_lines_canvas(codes_lines, size=(1350, 500), font_size=31, mono=True, bg_color=(248, 248, 246))
    codes_arr = _add_noise_and_blur(codes_arr, rng, gaussian_sigma=6.0)
    _register(
        "08_admin_codes",
        "Document containing administrative codes",
        "08_admin_codes.png",
        _encode_image(codes_arr, fmt="PNG"),
        "\n".join(codes_lines),
        ["fra"],
    )

    # 9. English document
    en_lines = [
        "INTERNATIONAL ADMISSION GUIDELINES 2026",
        "Applicants holding a Bachelor of Science degree",
        "may submit certified academic transcripts and",
        "two recommendation letters before August 20, 2026.",
    ]
    en_arr = _render_lines_canvas(en_lines, size=(1380, 420), font_size=32, bg_color=(247, 247, 247))
    en_arr = _add_noise_and_blur(en_arr, rng, gaussian_sigma=5.0)
    _register(
        "09_english_admission",
        "English document",
        "09_english_admission.png",
        _encode_image(en_arr, fmt="PNG"),
        "\n".join(en_lines),
        ["eng"],
    )

    # 10. Arabic document (requires libraqm during generation if regenerating; otherwise keeps existing PNG)
    ar_lines = [
        "إعلان التسجيل الجامعي 2026",
        "شروط القبول في كلية الهندسة",
        "تقديم ملف الطالب والشهادة الأصلية",
        "آخر أجل للتسجيل يوم 15 سبتمبر",
    ]
    ar_path = FIXTURES_DIR / "10_arabic_registration.png"
    ar_gt_path = FIXTURES_DIR / "10_arabic_registration.gt.txt"
    if features.check("raqm") and Path("C:/Windows/Fonts/arial.ttf").is_file() or Path("/winfonts/arial.ttf").is_file() or Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf").is_file():
        try:
            ar_arr = _render_lines_canvas(
                ar_lines,
                size=(1450, 460),
                font_size=44,
                rtl=True,
                line_spacing=85,
                margin_x=80,
                margin_y=80,
            )
            ar_arr = _add_noise_and_blur(ar_arr, rng, gaussian_sigma=4.0)
            _register(
                "10_arabic_registration",
                "Arabic document",
                "10_arabic_registration.png",
                _encode_image(ar_arr, fmt="PNG"),
                "\n".join(ar_lines),
                ["ara"],
            )
        except Exception:
            if ar_path.is_file() and ar_gt_path.is_file():
                cases.append({
                    "id": "10_arabic_registration",
                    "category": "Arabic document",
                    "file": "10_arabic_registration.png",
                    "gt": "10_arabic_registration.gt.txt",
                    "languages": ["ara"],
                })
    elif ar_path.is_file() and ar_gt_path.is_file():
        cases.append({
            "id": "10_arabic_registration",
            "category": "Arabic document",
            "file": "10_arabic_registration.png",
            "gt": "10_arabic_registration.gt.txt",
            "languages": ["ara"],
        })

    # 11. Mixed French + English document
    mixed_lang_lines = [
        "PROGRAMME DE MOBILITÉ INTERNATIONALE",
        "Les étudiants sélectionnés pour le semestre d'échange",
        "must validate thirty ECTS credits in Computer Science",
        "et transmettre le contrat pédagogique signé.",
    ]
    mixed_lang_arr = _render_lines_canvas(mixed_lang_lines, size=(1420, 420), font_size=31)
    _register(
        "11_mixed_fr_en",
        "Mixed French and English document",
        "11_mixed_fr_en.png",
        _encode_image(mixed_lang_arr, fmt="PNG"),
        "\n".join(mixed_lang_lines),
        ["fra", "eng"],
    )

    # 12. Multipage scanned PDF (Page 1 rotated + Page 2 uneven shadow)
    p1_lines = [
        "CHARTE UNIVERSITAIRE DES PROJETS",
        "Tout projet de fin d'études fait l'objet d'un suivi",
        "hebdomadaire par un encadrant académique.",
    ]
    p2_lines = [
        "ANNEXE FINANCIÈRE DU PROGRAMME",
        "Les frais d'inscription couvrent l'accès aux laboratoires",
        "et à la bibliothèque numérique universitaire.",
    ]
    p1_img = _rotate_with_border(
        _add_noise_and_blur(_render_lines_canvas(p1_lines, size=(1350, 420), font_size=32), rng, gaussian_sigma=4.0),
        angle_deg=4.5,
    )
    p2_img = _add_uneven_lighting(
        _render_lines_canvas(p2_lines, size=(1350, 420), font_size=32, ink_color=(45, 45, 48)),
        rng,
    )
    pdf_multi = _pdf_from_page_specs([
        {"type": "image", "bytes": _encode_image(p1_img, fmt="PNG")},
        {"type": "image", "bytes": _encode_image(p2_img, fmt="PNG")},
    ])
    _register(
        "12_multipage_scanned_pdf",
        "Multipage scanned PDF",
        "12_multipage_scanned_pdf.pdf",
        pdf_multi,
        "\n".join(p1_lines + p2_lines),
        ["fra"],
    )

    # 13. Mixed native/scanned PDF
    nat_lines = [
        "GUIDE DE L'ETUDIANT SMARTCAMPUS",
        "Chapitre 1 : Presentation generale des formations et debouches.",
    ]
    scan_p2_lines = [
        "ANNEXE SCANNÉE : PROCÉDURE D'ÉVALUATION",
        "La note finale intègre le contrôle continu et l'examen écrit.",
    ]
    scan_p2_img = _rotate_with_border(
        _add_noise_and_blur(_render_lines_canvas(scan_p2_lines, size=(1350, 360), font_size=31), rng, gaussian_sigma=6.0),
        angle_deg=-3.8,
    )
    pdf_hybrid = _pdf_from_page_specs([
        {"type": "native", "lines": nat_lines},
        {"type": "image", "bytes": _encode_image(scan_p2_img, fmt="PNG")},
    ])
    _register(
        "13_mixed_native_scanned_pdf",
        "Mixed native/scanned PDF",
        "13_mixed_native_scanned_pdf.pdf",
        pdf_hybrid,
        "\n".join(nat_lines + scan_p2_lines),
        ["fra"],
    )

    # 14. Blank scanned PDF (with faint paper grain, no text -> must return empty)
    blank_arr = np.full((850, 1200, 3), 248, dtype=np.uint8)
    blank_arr = _add_noise_and_blur(blank_arr, rng, gaussian_sigma=1.5)
    blank_pdf = _pdf_from_page_specs([{"type": "image", "bytes": _encode_image(blank_arr, fmt="PNG")}])
    _register(
        "14_blank_page_pdf",
        "Blank pages",
        "14_blank_page_pdf.pdf",
        blank_pdf,
        "",
        ["fra"],
    )

    MANIFEST_PATH.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return cases


# =========================================================
# BENCHMARK RUNNER
# =========================================================


@dataclass
class CaseMetric:
    id: str
    category: str
    languages: list[str]
    cer: float
    wer: float
    mean_confidence: float | None
    recognized_words: int
    duration_ms: int
    status: str
    error: str | None = None


def run_benchmark(label: str, *, regenerate: bool = False) -> dict[str, Any]:
    cases = generate_dataset(force=regenerate)
    results: list[CaseMetric] = []

    for item in cases:
        file_path = FIXTURES_DIR / item["file"]
        gt_text = (FIXTURES_DIR / item["gt"]).read_text(encoding="utf-8")
        langs = item["languages"]

        avail = is_ocr_available(langs)
        if not avail.engine_available or avail.missing_languages:
            results.append(
                CaseMetric(
                    id=item["id"],
                    category=item["category"],
                    languages=langs,
                    cer=1.0,
                    wer=1.0,
                    mean_confidence=None,
                    recognized_words=0,
                    duration_ms=0,
                    status="SKIPPED",
                    error=avail.error,
                )
            )
            continue

        started = time.monotonic()
        try:
            ext = extract_document_text(file_path, languages=langs)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            hyp_text = ext.get("text", "")
            cer = compute_cer(gt_text, hyp_text)
            wer = compute_wer(gt_text, hyp_text)
            pages = ext.get("pages") or []
            word_count = sum(
                p.get("word_count") or len((p.get("text") or "").split())
                for p in pages
            )
            results.append(
                CaseMetric(
                    id=item["id"],
                    category=item["category"],
                    languages=langs,
                    cer=cer,
                    wer=wer,
                    mean_confidence=ext.get("ocr_confidence"),
                    recognized_words=word_count,
                    duration_ms=elapsed_ms,
                    status=ext.get("status", "unknown"),
                )
            )
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            results.append(
                CaseMetric(
                    id=item["id"],
                    category=item["category"],
                    languages=langs,
                    cer=1.0,
                    wer=1.0,
                    mean_confidence=None,
                    recognized_words=0,
                    duration_ms=elapsed_ms,
                    status="ERROR",
                    error=str(exc),
                )
            )

    evaluated = [r for r in results if r.status != "SKIPPED"]
    non_blank_eval = [r for r in evaluated if r.id != "14_blank_page_pdf" and r.status != "ERROR"]
    failures = sum(1 for r in evaluated if r.status == "ERROR")
    confs = [r.mean_confidence for r in non_blank_eval if r.mean_confidence is not None]

    summary = {
        "label": label,
        "cases_total": len(results),
        "cases_evaluated": len(evaluated),
        "cases_skipped": len(results) - len(evaluated),
        "ocr_failures": failures,
        "avg_cer": round(sum(r.cer for r in evaluated) / max(1, len(evaluated)), 4),
        "avg_wer": round(sum(r.wer for r in evaluated) / max(1, len(evaluated)), 4),
        "avg_cer_non_blank": round(sum(r.cer for r in non_blank_eval) / max(1, len(non_blank_eval)), 4),
        "avg_wer_non_blank": round(sum(r.wer for r in non_blank_eval) / max(1, len(non_blank_eval)), 4),
        "avg_confidence": round(sum(confs) / len(confs), 2) if confs else None,
        "total_duration_ms": sum(r.duration_ms for r in evaluated),
        "total_recognized_words": sum(r.recognized_words for r in evaluated),
        "per_case": [asdict(r) for r in results],
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SmartCampus OCR CER/WER benchmark.")
    parser.add_argument("--label", default="current", help="Label for benchmark run.")
    parser.add_argument("--regenerate", action="store_true", help="Force regenerate fixture files.")
    parser.add_argument("--out-json", type=Path, default=None, help="Save full JSON report.")
    args = parser.parse_args()

    report = run_benchmark(args.label, regenerate=args.regenerate)

    print(f"\n=== SmartCampus OCR Benchmark ({report['label']}) ===")
    print(
        f"{'ID':30s} {'Status':8s} {'CER':7s} {'WER':7s} {'Conf':6s} {'Words':5s} {'Time(ms)':8s}"
    )
    print("-" * 78)
    for row in report["per_case"]:
        conf_str = f"{row['mean_confidence']:.1f}" if row["mean_confidence"] is not None else "-"
        print(
            f"{row['id']:30s} {row['status']:8s} "
            f"{row['cer']:<7.4f} {row['wer']:<7.4f} {conf_str:6s} "
            f"{row['recognized_words']:<5d} {row['duration_ms']:<8d}"
        )
    print("-" * 78)
    print(
        f"Overall ({report['cases_evaluated']} evaluated, {report['ocr_failures']} failures): "
        f"avg_CER={report['avg_cer']:.4f} | avg_WER={report['avg_wer']:.4f} | "
        f"avg_conf={report['avg_confidence']} | total_ms={report['total_duration_ms']}"
    )

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
