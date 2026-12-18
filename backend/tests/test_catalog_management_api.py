"""
SA-20 / SA-21 / SA-22 — Tests d'intégration de la gestion du catalogue (PostgreSQL réel).

SA-20 : CRUD spécialités, programmes pédagogiques, semestres, modules, matières,
        conditions d'admission ; recherche et filtres ; relations ; rôles.
SA-21 : tarifs (création, modification, statut, suppression), visibilité publique
        limitée aux tarifs publiés ET valides, modalités de paiement, dates.
SA-22 : champs obligatoires, relations, autorisations et codes d'erreur HTTP.

Chaque test remet le catalogue de démonstration dans son état initial.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import text

from tests.test_integration_api import API, PASSWORD, bearer, create_admin, login, register

TODAY = date.today()


# ---------------------------------------------------------------- fixtures


@pytest.fixture
def catalog(db):
    """Catalogue de démo intact avant et après le test (structure pédagogique vidée)."""
    import json

    from sqlalchemy.orm import Session

    from scripts.seed_demo import DATA_FILE, upsert_institutions, upsert_programs

    def reset():
        with db.begin() as conn:
            conn.execute(text("DELETE FROM subjects; DELETE FROM modules; DELETE FROM semesters; "
                              "DELETE FROM curricula; DELETE FROM specializations;"))
        codes = [p["code"] for p in json.loads(DATA_FILE.read_text(encoding="utf-8"))["programs"]]
        with db.begin() as conn:
            conn.execute(text(
                "DELETE FROM program_fees WHERE program_id IN "
                "(SELECT id FROM academic_programs WHERE NOT program_code = ANY(:c));"
                "DELETE FROM admission_requirements WHERE program_id IN "
                "(SELECT id FROM academic_programs WHERE NOT program_code = ANY(:c));"
            ).bindparams(c=codes))
            conn.execute(text("DELETE FROM academic_programs WHERE NOT program_code = ANY(:c)"), {"c": codes})
        with Session(db) as session, session.begin():
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            upsert_programs(session, data, upsert_institutions(session, data))

    reset()
    yield db
    reset()


@pytest.fixture
def users(client, catalog):
    """Jetons : admin, responsable IIT, responsable ISB, candidat."""
    create_admin(catalog)
    admin = login(client, "admin@test.example")["access_token"]
    for email, inst in (("resp.iit@test.example", "IIT"), ("resp.isb@test.example", "ISB")):
        r = client.post(f"{API}/auth/users", headers=bearer(admin), json={
            "email": email, "password": PASSWORD, "role": "responsable_academique", "institution_code": inst,
        })
        assert r.status_code == 201, r.text
    return {
        "admin": bearer(admin),
        "iit": bearer(login(client, "resp.iit@test.example")["access_token"]),
        "isb": bearer(login(client, "resp.isb@test.example")["access_token"]),
        "candidate": bearer(register(client)["access_token"]),
    }


def program_id(client, code):
    rows = client.get(f"{API}/catalog/programs", params={"search": code}).json()
    return next(p["id"] for p in rows if p["program_code"] == code)


def create(client, path, body, headers, expected=201):
    r = client.post(f"{API}/catalog/{path}", json=body, headers=headers)
    assert r.status_code == expected, r.text
    return r.json()


def build_chain(client, headers, code="IIT-ING-INFO"):
    """Formation -> spécialité -> programme pédagogique -> semestre -> module -> matière."""
    pid = program_id(client, code)
    spec = create(client, "specializations", {
        "program_id": pid, "specialization_name": "Génie logiciel", "specialization_description": "Option GL",
    }, headers)
    curr = create(client, "curricula", {"specialization_id": spec["id"], "curriculum_academic_year": "2026-2027"}, headers)
    sem = create(client, "semesters", {"curriculum_id": curr["id"], "semester_number": 1, "semester_label": "S1"}, headers)
    mod = create(client, "modules", {"semester_id": sem["id"], "module_name": "Algorithmique"}, headers)
    sub = create(client, "subjects", {
        "module_id": mod["id"], "subject_name": "Structures de données", "subject_credits": "4",
        "subject_coefficient": "1.5", "lecture_hours": "21", "practical_hours": "10.5", "lab_hours": "0",
    }, headers)
    return {"program": pid, "spec": spec, "curr": curr, "sem": sem, "mod": mod, "sub": sub}


# ================================================================== SA-20


def test_full_pedagogical_chain_crud(client, users):
    h = users["iit"]
    c = build_chain(client, h)
    assert c["curr"]["program_id"] == c["program"] and c["curr"]["specialization_name"] == "Génie logiciel"
    assert c["sub"]["subject_credits"] == "4.00" and c["sub"]["subject_coefficient"] == "1.500"

    # Consultation par identifiant (publique) et compteurs d'enfants.
    assert client.get(f"{API}/catalog/specializations/{c['spec']['id']}").json()["curriculum_count"] == 1
    assert client.get(f"{API}/catalog/curricula/{c['curr']['id']}").json()["semester_count"] == 1
    assert client.get(f"{API}/catalog/semesters/{c['sem']['id']}").json()["module_count"] == 1
    assert client.get(f"{API}/catalog/modules/{c['mod']['id']}").json()["subject_count"] == 1
    assert client.get(f"{API}/catalog/subjects/{c['sub']['id']}").json()["subject_name"] == "Structures de données"

    # Le détail public d'une formation liste ses spécialités.
    detail = client.get(f"{API}/catalog/programs/{c['program']}").json()
    assert [s["name"] for s in detail["specializations"]] == ["Génie logiciel"]

    # Modifications.
    for path, oid, body, key, value in (
        ("specializations", c["spec"]["id"], {"specialization_name": "Génie logiciel & IA"}, "specialization_name", "Génie logiciel & IA"),
        ("curricula", c["curr"]["id"], {"curriculum_academic_year": "2027-2028"}, "curriculum_academic_year", "2027-2028"),
        ("semesters", c["sem"]["id"], {"semester_label": "Semestre 1"}, "semester_label", "Semestre 1"),
        ("modules", c["mod"]["id"], {"module_description": "Bases"}, "module_description", "Bases"),
        ("subjects", c["sub"]["id"], {"lab_hours": "6"}, "lab_hours", "6.00"),
    ):
        r = client.patch(f"{API}/catalog/{path}/{oid}", json=body, headers=h)
        assert r.status_code == 200, r.text
        assert r.json()[key] == value

    # Suppression refusée tant qu'il reste des éléments dépendants (contraintes relationnelles).
    for path, oid in (("specializations", c["spec"]["id"]), ("curricula", c["curr"]["id"]),
                      ("semesters", c["sem"]["id"]), ("modules", c["mod"]["id"])):
        r = client.delete(f"{API}/catalog/{path}/{oid}", headers=h)
        assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT", r.text
    # Une formation possédant une spécialité ne peut pas être supprimée.
    assert client.delete(f"{API}/catalog/programs/{c['program']}", headers=h).status_code == 409

    # Suppression de bas en haut.
    for path, key in (("subjects", "sub"), ("modules", "mod"), ("semesters", "sem"),
                      ("curricula", "curr"), ("specializations", "spec")):
        assert client.delete(f"{API}/catalog/{path}/{c[key]['id']}", headers=h).status_code == 204
        assert client.get(f"{API}/catalog/{path}/{c[key]['id']}").status_code == 404


def test_uniqueness_and_relations_are_enforced(client, users):
    h = users["admin"]
    c = build_chain(client, h)
    # Même spécialité + même année universitaire : 409.
    dup = client.post(f"{API}/catalog/curricula", headers=h,
                      json={"specialization_id": c["spec"]["id"], "curriculum_academic_year": "2026-2027"})
    assert dup.status_code == 409
    # Même numéro de semestre dans un programme : 409 (création et modification).
    assert client.post(f"{API}/catalog/semesters", headers=h,
                       json={"curriculum_id": c["curr"]["id"], "semester_number": 1}).status_code == 409
    s2 = create(client, "semesters", {"curriculum_id": c["curr"]["id"], "semester_number": 2}, h)
    assert client.patch(f"{API}/catalog/semesters/{s2['id']}", headers=h,
                        json={"semester_number": 1}).status_code == 409

    # Parent inexistant : 404.
    for path, body in (
        ("specializations", {"program_id": 999999, "specialization_name": "X"}),
        ("curricula", {"specialization_id": 999999}),
        ("semesters", {"curriculum_id": 999999, "semester_number": 1}),
        ("modules", {"semester_id": 999999, "module_name": "X"}),
        ("subjects", {"module_id": 999999, "subject_name": "X"}),
        ("admission-requirements", {"program_id": 999999, "required_diploma": "Bac"}),
        ("fees", {"program_id": 999999, "fee_category": "X"}),
    ):
        assert client.post(f"{API}/catalog/{path}", json=body, headers=h).status_code == 404, path

    # Un Update ne peut pas déplacer une ressource vers un autre parent (champ refusé).
    assert client.patch(f"{API}/catalog/modules/{c['mod']['id']}", headers=h,
                        json={"semester_id": s2["id"]}).status_code == 422


@pytest.mark.parametrize("body", [
    {"subject_name": ""},
    {"subject_name": "   "},
    {"subject_name": "Maths", "subject_credits": "-1"},
    {"subject_name": "Maths", "subject_coefficient": "0"},
    {"subject_name": "Maths", "lecture_hours": "-2"},
    {"subject_name": "Maths", "practical_hours": "-0.5"},
    {"subject_name": "Maths", "lab_hours": "-3"},
    {"subject_name": "Maths", "subject_credits": "1000"},
    {"subject_name": "Maths", "inconnu": 1},
])
def test_subject_validation(client, users, body):
    c = build_chain(client, users["admin"])
    r = client.post(f"{API}/catalog/subjects", json={"module_id": c["mod"]["id"], **body}, headers=users["admin"])
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("path,body", [
    ("specializations", {"specialization_name": ""}),
    ("curricula", {"curriculum_academic_year": "2026/27"}),
    ("curricula", {"curriculum_academic_year": "2026-2028"}),
    ("semesters", {"semester_number": 0}),
    ("modules", {"module_name": ""}),
])
def test_required_fields_and_formats(client, users, path, body):
    c = build_chain(client, users["admin"])
    parent = {"specializations": {"program_id": c["program"]}, "curricula": {"specialization_id": c["spec"]["id"]},
              "semesters": {"curriculum_id": c["curr"]["id"]}, "modules": {"semester_id": c["sem"]["id"]}}[path]
    defaults = {"specializations": {}, "curricula": {}, "semesters": {}, "modules": {}}[path]
    r = client.post(f"{API}/catalog/{path}", json={**parent, **defaults, **body}, headers=users["admin"])
    assert r.status_code == 422, r.text
    # La valeur vide est aussi refusée à la modification.
    if path in ("specializations", "modules"):
        target = {"specializations": c["spec"]["id"], "modules": c["mod"]["id"]}[path]
        assert client.patch(f"{API}/catalog/{path}/{target}", json=body, headers=users["admin"]).status_code == 422


def test_search_and_filters(client, users):
    h = users["admin"]
    info = build_chain(client, h, "IIT-ING-INFO")
    isb_pid = program_id(client, "ISB-LIC-FINTECH")
    isb_spec = create(client, "specializations", {"program_id": isb_pid, "specialization_name": "Finance digitale"}, h)
    create(client, "curricula", {"specialization_id": info["spec"]["id"], "curriculum_academic_year": "2025-2026"}, h)
    create(client, "modules", {"semester_id": info["sem"]["id"], "module_name": "Réseaux"}, h)
    create(client, "subjects", {"module_id": info["mod"]["id"], "subject_name": "Algorithmique avancée"}, h)

    get = lambda path, **params: client.get(f"{API}/catalog/{path}", params=params).json()  # noqa: E731

    # Spécialités par formation, par établissement et par mot-clé.
    assert [s["specialization_name"] for s in get("specializations", program_id=info["program"])] == ["Génie logiciel"]
    assert [s["id"] for s in get("specializations", institution="isb")] == [isb_spec["id"]]
    assert [s["id"] for s in get("specializations", search="digitale")] == [isb_spec["id"]]
    # Programmes pédagogiques par spécialité et année universitaire.
    assert len(get("curricula", specialization_id=info["spec"]["id"])) == 2
    years = get("curricula", specialization_id=info["spec"]["id"], academic_year="2026-2027")
    assert [c["id"] for c in years] == [info["curr"]["id"]]
    assert len(get("curricula", program_id=info["program"])) == 2
    assert get("curricula", institution="ISB") == []
    # Semestres par programme pédagogique.
    assert [s["id"] for s in get("semesters", curriculum_id=info["curr"]["id"])] == [info["sem"]["id"]]
    # Modules par semestre et recherche.
    assert len(get("modules", semester_id=info["sem"]["id"])) == 2
    assert [m["module_name"] for m in get("modules", semester_id=info["sem"]["id"], search="rés")] == ["Réseaux"]
    # Matières par module et par nom.
    assert len(get("subjects", module_id=info["mod"]["id"])) == 2
    assert [s["subject_name"] for s in get("subjects", module_id=info["mod"]["id"], search="avancée")] == [
        "Algorithmique avancée"]
    assert len(get("subjects", semester_id=info["sem"]["id"])) == 2
    assert get("subjects", institution="ISB") == []
    # Conditions d'admission par formation et par établissement.
    reqs = get("admission-requirements", program_id=info["program"])
    assert reqs and all(r["program_id"] == info["program"] for r in reqs)
    isb_reqs = get("admission-requirements", institution="ISB")
    assert isb_reqs and isb_pid in {r["program_id"] for r in isb_reqs}
    assert info["program"] not in {r["program_id"] for r in isb_reqs}


def test_institution_scope_is_checked_through_the_whole_chain(client, users):
    c = build_chain(client, users["iit"])  # ressources IIT créées par le responsable IIT
    isb, cand = users["isb"], users["candidate"]

    # Lecture publique.
    assert client.get(f"{API}/catalog/subjects/{c['sub']['id']}").status_code == 200

    # Responsable ISB : aucune écriture sur l'IIT, à aucun niveau de la chaîne.
    forbidden = [
        ("post", "specializations", {"program_id": c["program"], "specialization_name": "X"}),
        ("post", "curricula", {"specialization_id": c["spec"]["id"], "curriculum_academic_year": "2030-2031"}),
        ("post", "semesters", {"curriculum_id": c["curr"]["id"], "semester_number": 5}),
        ("post", "modules", {"semester_id": c["sem"]["id"], "module_name": "X"}),
        ("post", "subjects", {"module_id": c["mod"]["id"], "subject_name": "X"}),
        ("post", "admission-requirements", {"program_id": c["program"], "required_diploma": "X"}),
        ("post", "fees", {"program_id": c["program"], "fee_category": "X"}),
        ("patch", f"specializations/{c['spec']['id']}", {"specialization_name": "X"}),
        ("patch", f"curricula/{c['curr']['id']}", {"curriculum_academic_year": "2031-2032"}),
        ("patch", f"semesters/{c['sem']['id']}", {"semester_label": "X"}),
        ("patch", f"modules/{c['mod']['id']}", {"module_name": "X"}),
        ("patch", f"subjects/{c['sub']['id']}", {"subject_name": "X"}),
        ("delete", f"subjects/{c['sub']['id']}", None),
        ("delete", f"modules/{c['mod']['id']}", None),
    ]
    for method, path, body in forbidden:
        kwargs = {"headers": isb} if body is None else {"headers": isb, "json": body}
        r = getattr(client, method)(f"{API}/catalog/{path}", **kwargs)
        assert r.status_code == 403, (method, path, r.text)
        # Candidat : 403 ; anonyme : 401.
        kwargs["headers"] = cand
        assert getattr(client, method)(f"{API}/catalog/{path}", **kwargs).status_code == 403
        kwargs.pop("headers")
        assert getattr(client, method)(f"{API}/catalog/{path}", **kwargs).status_code == 401

    # Rien n'a été modifié.
    assert client.get(f"{API}/catalog/subjects/{c['sub']['id']}").json()["subject_name"] == "Structures de données"

    # Le responsable ISB gère bien son propre établissement, et l'admin gère tout.
    create(client, "specializations", {"program_id": program_id(client, "ISB-LIC-FINTECH"),
                                       "specialization_name": "Audit"}, isb)
    assert client.patch(f"{API}/catalog/subjects/{c['sub']['id']}", json={"subject_name": "SDD"},
                        headers=users["admin"]).status_code == 200


def test_admission_requirements_crud(client, users):
    h = users["iit"]
    pid = program_id(client, "IIT-ING-CIVIL")
    assert client.post(f"{API}/catalog/admission-requirements", headers=h,
                       json={"program_id": pid}).status_code == 422
    assert client.post(f"{API}/catalog/admission-requirements", headers=h,
                       json={"program_id": pid, "required_diploma": "   "}).status_code == 422

    req = create(client, "admission-requirements", {
        "program_id": pid, "required_diploma": "Licence en génie civil",
        "admission_process": "Étude de dossier puis entretien", "required_documents": "Relevés de notes",
    }, h)
    assert client.get(f"{API}/catalog/admission-requirements/{req['id']}").json()["required_diploma"] == \
        "Licence en génie civil"
    detail = client.get(f"{API}/catalog/programs/{pid}").json()
    assert req["id"] in {r["id"] for r in detail["admission_requirements"]}

    r = client.patch(f"{API}/catalog/admission-requirements/{req['id']}", headers=h,
                     json={"additional_conditions": "Moyenne ≥ 12"})
    assert r.status_code == 200 and r.json()["additional_conditions"] == "Moyenne ≥ 12"
    # Vider tous les champs est refusé (au moins un contenu requis).
    empty = {k: None for k in ("required_diploma", "admission_process", "required_documents", "additional_conditions")}
    assert client.patch(f"{API}/catalog/admission-requirements/{req['id']}", headers=h, json=empty).status_code == 422

    assert client.delete(f"{API}/catalog/admission-requirements/{req['id']}", headers=users["isb"]).status_code == 403
    assert client.delete(f"{API}/catalog/admission-requirements/{req['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/catalog/admission-requirements/{req['id']}").status_code == 404


# ================================================================== SA-21


def public_fee_ids(client, **params):
    return {f["id"] for f in client.get(f"{API}/catalog/fees", params=params).json()}


def test_fee_lifecycle_and_publication_status(client, users):
    h = users["iit"]
    pid = program_id(client, "IIT-ING-CIVIL")
    fee = create(client, "fees", {
        "program_id": pid, "fee_category": "Frais d'inscription", "fee_amount": "300",
        "fee_currency": "tnd", "fee_period": "année", "fee_academic_year": "2026-2027",
    }, h)
    assert fee["status"] == "draft" and fee["currency"] == "TND"

    # Brouillon : invisible du public, des candidats et du responsable d'un autre établissement.
    assert fee["id"] not in public_fee_ids(client)
    assert client.get(f"{API}/catalog/fees/{fee['id']}").status_code == 404
    assert client.get(f"{API}/catalog/fees/{fee['id']}", headers=users["candidate"]).status_code == 404
    assert client.get(f"{API}/catalog/fees/{fee['id']}", headers=users["isb"]).status_code == 404
    assert client.get(f"{API}/catalog/fees/{fee['id']}", headers=h).status_code == 200
    assert fee["id"] not in {f["id"] for f in client.get(f"{API}/catalog/programs/{pid}").json()["fees"]}

    # Modification.
    r = client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h, json={"fee_amount": "350", "fee_notes": "Révisé"})
    assert r.status_code == 200 and r.json()["amount"] == "350.000"

    # Publication -> visible partout.
    r = client.patch(f"{API}/catalog/fees/{fee['id']}/status", headers=h, json={"status": "published"})
    assert r.status_code == 200 and r.json()["status"] == "published" and r.json()["is_currently_valid"]
    assert fee["id"] in public_fee_ids(client, program_id=pid)
    assert fee["id"] in {f["id"] for f in client.get(f"{API}/catalog/programs/{pid}").json()["fees"]}
    assert client.get(f"{API}/catalog/fees/{fee['id']}").status_code == 200

    # Statut inconnu : 422. Un tarif publié ne se supprime pas : 409.
    assert client.patch(f"{API}/catalog/fees/{fee['id']}/status", headers=h,
                        json={"status": "officiel"}).status_code == 422
    assert client.delete(f"{API}/catalog/fees/{fee['id']}", headers=h).status_code == 409

    # Archivage -> de nouveau invisible, puis suppression autorisée.
    assert client.patch(f"{API}/catalog/fees/{fee['id']}/status", headers=h,
                        json={"status": "archived"}).json()["status"] == "archived"
    assert fee["id"] not in public_fee_ids(client)
    assert client.delete(f"{API}/catalog/fees/{fee['id']}", headers=users["isb"]).status_code == 403
    assert client.delete(f"{API}/catalog/fees/{fee['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/catalog/fees/{fee['id']}", headers=h).status_code == 404


def test_only_published_and_currently_valid_fees_are_public(client, users):
    h = users["admin"]
    pid = program_id(client, "IIT-ING-INFO")
    tuition_id = client.get(f"{API}/catalog/programs/{pid}").json()["fees"][0]["id"]

    def make(category, **dates):
        fee = create(client, "fees", {"program_id": pid, "fee_category": category, "fee_amount": "100",
                                      "fee_currency": "TND", "valid_until": str(TODAY + timedelta(days=30)),
                                      "fee_status": "published"}, h)
        if dates:
            r = client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h, json={k: str(v) for k, v in dates.items()})
            assert r.status_code == 200, r.text
        return fee["id"]

    current = make("Valide", valid_from=TODAY, valid_until=TODAY)  # bornes incluses
    expired = make("Expiré", valid_from=TODAY - timedelta(days=60), valid_until=TODAY - timedelta(days=1))
    future = make("Futur", valid_from=TODAY + timedelta(days=1), valid_until=TODAY + timedelta(days=90))
    open_ended = make("Sans fin", valid_from=TODAY - timedelta(days=10))
    draft = create(client, "fees", {"program_id": pid, "fee_category": "Brouillon", "fee_amount": "1",
                                    "fee_currency": "TND"}, h)["id"]

    public = public_fee_ids(client, program_id=pid)
    assert {current, open_ended, tuition_id} <= public
    assert not {expired, future, draft} & public
    detail_ids = {f["id"] for f in client.get(f"{API}/catalog/programs/{pid}").json()["fees"]}
    assert detail_ids == public
    for fid in (expired, future, draft):
        assert client.get(f"{API}/catalog/fees/{fid}").status_code == 404

    # La liste de gestion montre tout, avec l'indicateur de validité.
    managed = {f["id"]: f for f in client.get(f"{API}/catalog/fees/manage", params={"program_id": pid},
                                              headers=h).json()}
    assert {current, expired, future, draft, open_ended} <= set(managed)
    assert managed[current]["is_currently_valid"] and not managed[expired]["is_currently_valid"]
    assert not managed[future]["is_currently_valid"]

    # Tarif de scolarité expiré : il disparaît aussi de la liste des formations.
    client.patch(f"{API}/catalog/fees/{tuition_id}", headers=h,
                 json={"valid_until": str(TODAY - timedelta(days=1))})
    listed = next(p for p in client.get(f"{API}/catalog/programs").json() if p["id"] == pid)
    assert listed["tuition"] is None


def test_assistant_only_uses_valid_published_fees(client, users):
    """SA-21 : l'agent IA ne cite pas un tarif expiré."""
    pid = program_id(client, "IIT-ING-INFO")
    tuition_id = client.get(f"{API}/catalog/programs/{pid}").json()["fees"][0]["id"]
    r = client.patch(f"{API}/catalog/fees/{tuition_id}", headers=users["admin"],
                     json={"valid_until": str(TODAY - timedelta(days=1))})
    assert r.status_code == 200
    v = {"X-Visitor-Token": client.post(f"{API}/sessions/visitor").json()["session_token"]}
    cid = client.post(f"{API}/conversations/", json={}, headers=v).json()["id"]
    reply = client.post(f"{API}/conversations/{cid}/messages", headers=v,
                        json={"content": "Combien coûte le cycle ingénieur en génie informatique ?"}).json()
    content = reply["assistant_message"]["content"].replace(" ", " ")
    assert "7 200" not in content and "non publié" in content


@pytest.mark.parametrize("body,fragment", [
    ({"valid_from": "2026-10-01", "valid_until": "2026-09-01"}, "fin de validité"),
    ({"fee_currency": "DINAR"}, "ISO"),
    ({"fee_amount": "-5"}, ""),
    ({"fee_academic_year": "2026"}, "AAAA-AAAA"),
    ({"installments_count": 0}, ""),
    ({"installments_count": 3, "payment_schedule": [
        {"label": "1er versement", "amount": "500"}, {"label": "2e versement", "amount": "500"}]}, "nombre de versements"),
    ({"installments_count": 2, "payment_schedule": [
        {"label": "1er", "amount": "400"}, {"label": "2e", "amount": "500"}]}, "somme des échéances"),
    ({"payment_schedule": [{"label": "1er", "percentage": "60"}, {"label": "2e", "percentage": "30"}]}, "100"),
    ({"payment_schedule": [{"label": "1er", "percentage": "50"}, {"label": "2e", "amount": "500"}]}, "uniquement"),
    ({"payment_schedule": [{"label": "1er", "percentage": "50", "amount": "500"}]}, "soit un montant"),
    ({"payment_schedule": [{"label": "A", "percentage": "50", "due_date": "2026-12-01"},
                           {"label": "B", "percentage": "50", "due_date": "2026-10-01"}]}, "chronologique"),
    ({"fee_status": "published", "fee_amount": None}, "sans montant"),
    ({"fee_status": "published", "valid_until": "2020-01-01"}, "expiré"),
])
def test_fee_validation_rules(client, users, body, fragment):
    pid = program_id(client, "IIT-ING-INFO")
    base = {"program_id": pid, "fee_category": "Test", "fee_amount": "1000", "fee_currency": "TND"}
    r = client.post(f"{API}/catalog/fees", json={**base, **body}, headers=users["admin"])
    assert r.status_code == 422, r.text
    assert fragment in r.text


def test_payment_terms_are_stored_and_returned(client, users):
    h = users["iit"]
    pid = program_id(client, "IIT-ING-INFO")
    start = TODAY
    fee = create(client, "fees", {
        "program_id": pid, "fee_category": "Frais de scolarité échelonnés", "fee_amount": "1000",
        "fee_currency": "TND", "fee_period": "année", "valid_from": str(start),
        "valid_until": str(start + timedelta(days=365)),
        "payment_terms": "Paiement par virement ou chèque.", "installments_count": 2,
        "payment_schedule": [
            {"label": "1er versement", "percentage": "60", "due_date": str(start + timedelta(days=10))},
            {"label": "2e versement", "percentage": "40", "due_date": str(start + timedelta(days=100))},
        ],
    }, h)
    assert fee["installments_count"] == 2 and fee["payment_terms"].startswith("Paiement")
    assert [i["percentage"] for i in fee["payment_schedule"]] == ["60.00", "40.00"]
    assert fee["payment_schedule"][0]["due_date"] == str(start + timedelta(days=10))

    # PATCH : la cohérence est vérifiée sur l'état fusionné (ancien + nouveau).
    assert client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h, json={"installments_count": 3}).status_code == 422
    assert client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h,
                        json={"valid_until": str(start - timedelta(days=1))}).status_code == 422
    # Échéance hors période de validité.
    assert client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h,
                        json={"valid_until": str(start + timedelta(days=50))}).status_code == 422
    r = client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h, json={
        "installments_count": 1, "payment_schedule": [{"label": "Paiement unique", "amount": "1000"}],
    })
    assert r.status_code == 200 and r.json()["payment_schedule"][0]["amount"] == "1000.000"

    # Publication puis lecture publique des modalités.
    client.patch(f"{API}/catalog/fees/{fee['id']}/status", headers=h, json={"status": "published"})
    public = client.get(f"{API}/catalog/fees/{fee['id']}").json()
    assert public["payment_terms"] and public["installments_count"] == 1
    # Un tarif publié doit garder un montant.
    assert client.patch(f"{API}/catalog/fees/{fee['id']}", headers=h,
                        json={"fee_amount": None, "payment_schedule": None, "installments_count": None}).status_code == 422


def test_fee_management_scope(client, users):
    iit_pid, isb_pid = program_id(client, "IIT-ING-INFO"), program_id(client, "ISB-LIC-FINTECH")
    create(client, "fees", {"program_id": isb_pid, "fee_category": "Brouillon ISB"}, users["isb"])

    def managed(headers, **params):
        r = client.get(f"{API}/catalog/fees/manage", params=params, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()

    isb_rows = managed(users["isb"])
    isb_programs = {p["id"] for p in client.get(f"{API}/catalog/programs", params={"institution": "ISB"}).json()}
    assert isb_rows and {f["program_id"] for f in isb_rows} <= isb_programs
    assert "draft" in {f["status"] for f in isb_rows}
    # Même en demandant l'IIT, un responsable ISB ne voit que l'ISB.
    assert managed(users["isb"], program_id=iit_pid) == []
    assert managed(users["isb"], institution="IIT") == []
    assert len(managed(users["admin"])) == len(managed(users["iit"])) + len(isb_rows)
    assert [f["status"] for f in managed(users["admin"], status="draft")] == ["draft"]

    assert client.get(f"{API}/catalog/fees/manage", headers=users["candidate"]).status_code == 403
    assert client.get(f"{API}/catalog/fees/manage").status_code == 401
    assert client.post(f"{API}/catalog/fees", headers=users["isb"],
                       json={"program_id": iit_pid, "fee_category": "X"}).status_code == 403


def test_sa21_migration_is_reversible_and_keeps_fees(catalog):
    """La migration SA-21 se rejoue (downgrade puis upgrade) sans perdre de tarif."""
    from alembic import command
    from alembic.config import Config

    from tests.conftest import BACKEND_DIR

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    with catalog.connect() as conn:
        before = conn.execute(text("SELECT count(*), sum(fee_amount) FROM program_fees")).one()
    command.downgrade(cfg, "sa14_align_001")
    try:
        with catalog.connect() as conn:
            cols = conn.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name='program_fees'"
            )).scalars().all()
            assert "valid_from" not in cols
            assert tuple(conn.execute(text("SELECT count(*), sum(fee_amount) FROM program_fees")).one()) == tuple(before)
    finally:
        command.upgrade(cfg, "head")
    with catalog.connect() as conn:
        assert tuple(conn.execute(text("SELECT count(*), sum(fee_amount) FROM program_fees")).one()) == tuple(before)
        assert conn.execute(text("SELECT count(*) FROM program_fees WHERE fee_status = 'published'")).scalar() == 9
