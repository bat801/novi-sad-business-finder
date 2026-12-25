"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1.companies import router as companies_router
from app.api.v1.contacts import router as contacts_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.discovery import router as discovery_router
from app.api.v1.duplicates import router as duplicates_router
from app.api.v1.enrichment import router as enrichment_router
from app.api.v1.export import router as export_router
from app.api.v1.health import router as health_router
from app.api.v1.imports import router as imports_router
from app.api.v1.sources import router as sources_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(dashboard_router)
api_router.include_router(companies_router)
api_router.include_router(contacts_router)
api_router.include_router(sources_router)
api_router.include_router(export_router)
api_router.include_router(duplicates_router)
api_router.include_router(discovery_router)
api_router.include_router(enrichment_router)
api_router.include_router(imports_router)
