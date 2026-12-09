
"""
SmartCampus AI — Routeur principal API v1.

Agrège tous les routeurs des domaines fonctionnels définis dans SA-5.
"""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    sessions,
    catalog,
    catalog_management,
    candidates,
    conversations,
    documents,
    official_documents,
    equivalences,
    pre_registrations,
    appointments,
    interviews,
)

api_router = APIRouter()

# Authentification et sessions
api_router.include_router(
    auth.router,
    prefix="/auth",
    tags=["Authentification"],
)

api_router.include_router(
    sessions.router,
    prefix="/sessions",
    tags=["Sessions visiteurs"],
)

# Catalogue académique
api_router.include_router(
    catalog.router,
    prefix="/catalog",
    tags=["Catalogue académique"],
)

api_router.include_router(
    catalog_management.router,
    prefix="/catalog",
    tags=["Catalogue — gestion"],
)

# Candidats et conversations
api_router.include_router(
    candidates.router,
    prefix="/candidates",
    tags=["Candidats"],
)

api_router.include_router(
    conversations.router,
    prefix="/conversations",
    tags=["Conversations"],
)

# Documents des candidats (préinscriptions)
api_router.include_router(
    documents.router,
    prefix="/documents",
    tags=["Documents"],
)

# Documents officiels (SA-42)
api_router.include_router(
    official_documents.router,
    prefix="/official-documents",
    tags=["Documents officiels"],
)

# Équivalences et préinscriptions
api_router.include_router(
    equivalences.router,
    prefix="/equivalences",
    tags=["Demandes d'équivalence"],
)

api_router.include_router(
    pre_registrations.router,
    prefix="/pre-registrations",
    tags=["Préinscriptions"],
)

# Rendez-vous et entretiens
api_router.include_router(
    appointments.router,
    prefix="/appointments",
    tags=["Rendez-vous"],
)

api_router.include_router(
    interviews.router,
    prefix="/interviews",
    tags=["Entretiens"],
)
