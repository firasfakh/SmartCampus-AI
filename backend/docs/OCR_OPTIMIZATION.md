# SmartCampus AI — SA-44 OCR Engine Optimization

Documentation technique des optimisations apportées au moteur OCR de SmartCampus AI (`SA-44 Lot 2`), axées sur la qualité de reconnaissance des documents administratifs universitaires français tout en préservant l'anglais (`eng`) et l'arabe (`ara`), la compatibilité API/frontend et les performances FastAPI.

---

## 1. Architecture précédente vs nouvelle architecture

### Architecture initiale (avant optimisation)
- **Prétraitement (`ocr_engine.py`)** : conversion EXIF + niveaux de gris, agrandissement `INTER_CUBIC` uniquement si `min(h,w) < 600` et `max(h,w) < 1200`, CLAHE déclenché uniquement sur contraste global faible (`std_dev < 42` et `p98 - p2 < 160`), débruitage bilatéral simple.
- **Limites identifiées** :
  - Aucune correction d'inclinaison (*deskew*) → échec complet (`CER = 1.0`) sur un scan incliné à `-6,2°`.
  - Aucune normalisation d'éclairement hétérogène → chute sévère (`CER = 0,365` à `0,625`) sur les ombres ou éclairages obliques.
  - Aucun filtre médian sur le bruit impulsionnel (*salt-and-pepper*).
  - Une seule passe Tesseract grayscale sans repli adaptatif ni filtrage des faux positifs non alphanumériques.
  - Rendu PDF à `200 DPI` par défaut (`OCR_PDF_RENDER_DPI=200`).

### Nouvelle architecture modulaire
1. **Extraction native prioritaire (`document_extraction.py`)** : inchangée pour PyPDF (pages numériques), `python-docx` et détection sélective (`classify_pdf_page_for_ocr`).
2. **Rendu PDF sélectif (`pypdfium2`)** : porté par défaut à `250 DPI` (`OCR_PDF_RENDER_DPI=250`), borné automatiquement pour respecter `OCR_MAX_IMAGE_DIMENSION` (`6000px`) et `OCR_MAX_IMAGE_PIXELS` (`25M px`).
3. **Prétraitement CV modulaire (`ocr_engine.py`)** :
   - `normalize_image_mode()` : correction EXIF, composition alpha sur fond blanc, niveaux de gris `uint8`.
   - Détection de contenu d'encre (`_has_meaningful_ink()`) : évite tout multi-passage inutile sur pages blanches.
   - `reduce_noise()` : nettoyage sélectif des impulsions strictement isolées (voisins 8-connexes `dilate`/`erode`, préservant les bordures continues de tableaux ainsi que les traits fins `< 300px`), suivi d'un `fastNlMeansDenoising` pour fort grain (`median >= 6`) ou d'un `bilateralFilter` doux (`sigmaColor=40`) sur grain léger (`p75 >= 2`).
   - `upscale_if_low_resolution()` : rééchantillonnage `INTER_CUBIC` `2×` pour les documents réellement basse résolution (`min(h,w) < 650` et `max(h,w) < 1200`).
   - `estimate_skew_angle()` & `deskew_image()` : profil de projection horizontale sur masque binaire adaptatif (`-15°..+15°`), garde anti-rotation sur documents droits (`>= 0,5°` et gain `> 6 %`), remplissage de bordure couleur papier sans rognage.
   - `normalize_illumination_and_contrast()` : correction d'ombrage par fermeture morphologique / division de fond lorsque l'hétérogénéité `4×4` atteint `>= 28`, suivie d'un CLAHE modéré si le contraste réel `p95 - p1` reste faible.
   - Binarisations dédiées : `binarize_otsu()`, `binarize_adaptive_gaussian()`, `binarize_adaptive_mean()`.
4. **Exécution Tesseract & sélection multi-critères (`score_ocr_candidate()`)** :
   - **Fast Path (1 passe)** lorsque la passe initiale dépasse les seuils de qualité (`OCR_FAST_PATH_CONFIDENCE`, tokens alphanumériques valides, absence d'illumination asymétrique sous-extraite).
   - **Repli borné (`OCR_MAX_ATTEMPTS = 3`)** en `adaptive_gaussian` (PSM 3 / PSM 6) ou `otsu` (PSM 4 / PSM 6) uniquement lorsque la passe 1 est vide, ambiguë ou de faible complétude.
   - Rejet explicite des hallucinations purement ponctuationnelles (`alnum_chars == 0`, ex. bordures graphiques lues comme `|`).
5. **Post-traitement conservateur (`postprocess_ocr_text()`)** :
   - Normalisation Unicode `NFC`, suppression des caractères de contrôle invisibles, réassemblage prudent des coupures de mots en minuscules en fin de ligne (`inscrip-\ntion` → `inscription`), sans altérer les matricules (`ADM-2026-IIT-04819`, `26GL0942B`), dates ni caractères arabes.
   - Texte brut conservé dans `OcrResult.raw_text`.

---

## 2. Configuration Tesseract et langues (`config.py`)

| Paramètre | Défaut | Rôle |
|---|---|---|
| `OCR_DEFAULT_LANGUAGES` | `["fra", "eng"]` | Priorité français + support anglais sans charger `ara` systématiquement |
| `OCR_REQUIRED_LANGUAGES` | `["fra", "eng", "ara"]` | Langues vérifiées individuellement via `is_ocr_available()` |
| `OCR_OEM` | `3` | OCR Engine Mode Tesseract |
| `OCR_DEFAULT_PSM` | `3` | Segmentation de page automatique par défaut (replis PSM 6 / 4 si besoin) |
| `OCR_USER_DEFINED_DPI` | `None` | Estimation adaptative native par défaut (configurable explicitement si souhaité) |
| `OCR_PDF_RENDER_DPI` | `250` | Résolution de rendu `pypdfium2` pour les pages PDF scannées |
| `OCR_UPSCALE_ENABLED` / `MIN_DIMENSION` | `True` / `650` | Suréchantillonnage contrôlé basse résolution (`max < 1200`) |
| `OCR_DESKEW_ENABLED` / `MIN` / `MAX` | `True` / `0.5°` / `15.0°` | Détection et redressage borné des scans inclinés |
| `OCR_DENOISE_ENABLED` / `STRENGTH` | `True` / `"auto"` | Débruitage médian / bilatéral / NLM adaptatif |
| `OCR_PREPROCESSING_STRATEGY` | `"auto"` | Stratégie primaire (`auto`, `grayscale`, `clahe`, `illumination`, `otsu`, `adaptive_gaussian`, `adaptive_mean`) |
| `OCR_MAX_ATTEMPTS` | `3` | Plafond de passes OCR par image |
| `OCR_FAST_PATH_CONFIDENCE` / `MIN_WORDS` | `86.0` / `6` | Critères d'arrêt rapide en 1 passe |
| `OCR_POSTPROCESS_ENABLED` | `True` | Activation du post-traitement typographique conservateur |

---

## 3. Méthodologie de benchmark et résultats mesurés (CER / WER)

Script reproductible : `backend/scripts/ocr_benchmark.py`
Jeu de référence (14 documents + vérités terrain `.gt.txt`) : `backend/tests/fixtures/ocr_benchmark/`

Formules évaluées sur texte normalisé (espaces unifiés) :
- **CER** = Distance de Levenshtein caractère / Nombre de caractères de référence (`0.0` si les deux sont vides ; `1.0` si faux positif sur page blanche).
- **WER** = Distance de Levenshtein mot / Nombre de mots de référence.

### Résultats comparatifs dans Docker (`python:3.12-slim`, `Tesseract 5.5.0`)

| Cas | Avant (CER / WER) | Après (CER / WER) | Confiance (Avant → Après) | Temps ms (Avant → Après) |
|---|---:|---:|---:|---:|
| `01_clean_french` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 95.4 → 95.4 | 1295 → 422 |
| `02_low_res_french` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 92.8 → 92.8 | 4418 → 412 |
| `03_noisy_french` | 0.0155 / 0.1053 | **0.0078 / 0.0263** | 88.0 → 91.1 | 2697 → 629 |
| `04_rotated_french` (`-6.2°`) | 1.0000 / 1.0000 (`empty`) | **0.0000 / 0.0000** | `-` → 95.1 | 976 → 524 |
| `05_uneven_lighting` | 0.3651 / 0.4211 | **0.0000 / 0.0000** | 87.5 → 95.5 | 1394 → 416 |
| `06_small_font_french` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 95.4 → 95.4 | 2924 → 468 |
| `07_table_french` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 93.9 → 94.0 | 670 → 362 |
| `08_admin_codes` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 91.9 → 92.4 | 1122 → 430 |
| `09_english_admission` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 95.9 → 95.9 | 782 → 618 |
| `10_arabic_registration` | 0.2542 / 0.3000 | **0.0000 / 0.0000** | 91.9 → 92.7 | 662 → 408 |
| `11_mixed_fr_en` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | 94.8 → 94.8 | 709 → 357 |
| `12_multipage_scanned_pdf` | 0.6245 / 0.8286 | **0.0000 / 0.0000** | 86.7 → 95.4 | 3012 → 3357 |
| `13_mixed_native_scanned_pdf` | 0.0051 / 0.0357 | **0.0000 / 0.0000** | 93.8 → 94.3 | 1788 → 1712 |
| `14_blank_page_pdf` | 0.0000 / 0.0000 | **0.0000 / 0.0000** | `-` → `-` | 2762 → 2015 |
| **Moyenne globale (Docker)** | **0.1617 / 0.1922** | **0.0006 / 0.0019** | **92.33 → 94.21** | **25 211 → 12 130** |

### Résultats comparatifs sous Windows (`Python 3.13.5`, `Tesseract 5.5.3`)
- **Avant** : `avg_CER = 0.1432`, `avg_WER = 0.1662`, `avg_conf = 92.83`, `total_ms = 36 346 ms`.
- **Après** : `avg_CER = 0.0011`, `avg_WER = 0.0038`, `avg_conf = 94.35`, `total_ms = 16 207 ms`.

---

## 4. Limites restantes connues

1. **Tableaux fortement dégradés avec bordures brisées** : les tableaux avec filets continus sont désormais extraits sans faux `|`, mais un scan extrêmement abîmé où les bordures verticales seraient physiquement discontinues reste susceptible de générer un séparateur ponctuel.
2. **Déformations géométriques extrêmes** : le *deskew* couvre les inclinaisons usuelles jusqu'à `±15°` (rotation affine), mais ne corrige pas les distorsions perspectives fortes (photos prises très en biais) ni les pages à l'envers à `180°` sans métadonnée EXIF.
3. **Écriture manuscrite et tampons superposés** : Tesseract LSTM reste optimisé pour l'imprimé.
4. **Images embarquées dans les DOCX** : volontairement hors périmètre SA-44 Lot 2 (l'extraction DOCX native reste inchangée).

---

## 5. Exécution des tests et ajout de nouveaux documents de test

### Lancer les tests unitaires et de non-régression (Windows PowerShell)
```powershell
cd d:\SmartCampus-AI\backend
.\.venv\Scripts\python.exe -m unittest test_sa44_extraction.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_ocr_engine.py tests/test_sa44_lot2_hybrid_ocr.py tests/test_sa44_document_extraction.py tests/test_pdf_rendering_pypdfium2.py tests/test_api_routes.py tests/test_main.py tests/test_errors.py -v
```

### Lancer la validation complète dans Docker
```powershell
cd d:\SmartCampus-AI\backend
docker build -t smartcampus-backend:sa44-lot2 .
docker run --rm -v "C:/Windows/Fonts:/winfonts:ro" smartcampus-backend:sa44-lot2 sh -c "python -m unittest test_sa44_extraction.py -v && pytest tests/test_ocr_engine.py tests/test_sa44_lot2_hybrid_ocr.py tests/test_pdf_rendering_pypdfium2.py tests/test_api_routes.py tests/test_main.py tests/test_errors.py -v"
```

### Exécuter le benchmark CER / WER
```powershell
cd d:\SmartCampus-AI\backend
.\.venv\Scripts\python.exe scripts/ocr_benchmark.py --label custom-run
```

### Ajouter un document de référence au benchmark
1. Déposer le fichier image (`.png`, `.jpg`) ou `.pdf` dans `backend/tests/fixtures/ocr_benchmark/`.
2. Créer son fichier vérité terrain exact `<nom>.gt.txt` encodé en UTF-8 dans le même dossier.
3. Ajouter l'entrée correspondante (`id`, `category`, `file`, `gt`, `languages`) dans `backend/tests/fixtures/ocr_benchmark/manifest.json` et relancer `scripts/ocr_benchmark.py`.
