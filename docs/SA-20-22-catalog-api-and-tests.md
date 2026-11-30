# SA-18, SA-20, SA-21 et SA-22 — Données de démo, API catalogue et tests

## SA-18 — Données de démonstration
`python -m scripts.seed_demo` (idempotent) charge depuis `scripts/data/demo_catalog.json` :
2 établissements, 9 formations, frais de scolarité 2026-2027 (statut `published`), conditions
d'admission, débouchés et 6 comptes de démonstration (un par rôle). Ces données proviennent de
`frontend/src/data/officialPrograms.ts` : **à faire valider par l'administration** avant toute
communication officielle (chaque frais porte une note en ce sens). Refusé si `ENVIRONMENT=production`.

## SA-20 — Gestion des formations et des programmes
Lecture publique ; écriture réservée à l'**administrateur** (tous établissements) ou au
**responsable académique de l'établissement concerné**. L'établissement est vérifié en remontant
toute la chaîne (matière → module → semestre → programme pédagogique → spécialité → formation).
Un `PATCH` ne peut pas changer le parent d'une ressource (champ refusé, 422).

| Ressource | Routes | Filtres (SQL) |
|---|---|---|
| Établissements | `GET /catalog/institutions` | — |
| Formations | `GET/POST /catalog/programs`, `GET/PATCH/DELETE /catalog/programs/{id}` | `institution`, `program_type`, `search` |
| Spécialités | `GET/POST /catalog/specializations`, `GET/PATCH/DELETE …/{id}` | `program_id`, `institution`, `search` |
| Programmes pédagogiques | `GET/POST /catalog/curricula`, `GET/PATCH/DELETE …/{id}` | `specialization_id`, `program_id`, `academic_year`, `institution` |
| Semestres | `GET/POST /catalog/semesters`, `GET/PATCH/DELETE …/{id}` | `curriculum_id`, `institution` |
| Modules | `GET/POST /catalog/modules`, `GET/PATCH/DELETE …/{id}` | `semester_id`, `curriculum_id`, `search`, `institution` |
| Matières | `GET/POST /catalog/subjects`, `GET/PATCH/DELETE …/{id}` | `module_id`, `semester_id`, `search` (nom), `institution` |
| Conditions d'admission | `GET/POST /catalog/admission-requirements`, `GET/PATCH/DELETE …/{id}` | `program_id`, `institution` |

Erreurs : 401 (non connecté), 403 (rôle ou établissement), 404 (ressource ou parent absent),
409 (doublon spécialité+année ou programme+n° de semestre ; suppression d'un élément qui a encore
des enfants), 422 (validation : noms vides, année `AAAA-AAAA`, crédits/heures ≥ 0, coefficient > 0…).

## SA-21 — Tarifs et conditions d'admission
Migration `sa21_fees_001` (colonnes ajoutées à `program_fees`, données conservées) :
`valid_from`, `valid_until` (bornes incluses), `payment_terms`, `installments_count`,
`payment_schedule` (JSONB : `[{label, due_date, amount | percentage}]`) et statut contrôlé
`draft` / `published` / `archived` (défaut `draft` ; les anciens statuts sont normalisés).

**Visibilité publique** (routes publiques ET assistant IA) : statut `published` ET
`valid_from` absent ou atteint ET `valid_until` absent ou non dépassé (`app/services/catalog_rules.py`).

| Méthode | Route | Accès |
|---|---|---|
| GET | `/catalog/fees?program_id=&institution=&academic_year=` | public (publiés et valides) |
| GET | `/catalog/fees/{id}` | public si visible ; sinon gestionnaire habilité (404 pour les autres) |
| GET | `/catalog/fees/manage?program_id=&status=&academic_year=&institution=` | admin / responsable (son établissement) |
| POST / PATCH / DELETE | `/catalog/fees…` | admin / responsable de l'établissement |
| PATCH | `/catalog/fees/{id}/status` `{"status": "published"}` | idem |

Règles : fin ≥ début ; devise ISO à 3 lettres si montant ; échéancier = nombre de versements,
dates croissantes et dans la période, somme des montants = montant ou somme des pourcentages = 100 ;
un tarif sans montant ou déjà expiré ne peut pas être publié ; un tarif publié ne se supprime pas
(409 : l'archiver d'abord). Les conditions d'admission (sans statut de publication) sont gérées
par les routes SA-20 ci-dessus.

## SA-22 — Tests
```cmd
cd backend
python -m pytest -q
```
75 tests : unitaires (sécurité, mémoire, détection d'intention) + intégration sur PostgreSQL réel.
`tests/test_catalog_management_api.py` (SA-20/21) : CRUD de toute la chaîne pédagogique, unicité et
relations, validations, recherche et filtres, périmètre d'établissement à chaque niveau (403/401),
conditions d'admission, cycle de vie des tarifs, visibilité publiée+valide (expiré, futur, brouillon),
assistant IA, modalités de paiement, migration réversible. `tests/test_integration_api.py` : catalogue et filtres, périmètre IIT/ISB, inscription/connexion,
politique de mot de passe, rôles et désactivation, isolation des visiteurs, assistant + mémoire,
limites (429), archivage, purge des sessions expirées, rattachement et révocation du jeton.

Les tests d'intégration ciblent **uniquement** `smartcampus_test` (garde-fou dans `tests/conftest.py`)
et sont ignorés si cette base est absente. Frontend : `npm run build`.
