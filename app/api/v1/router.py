from fastapi import APIRouter

from app.api.v1.endpoints import assessments, auth, consent, patients, reports

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(patients.router)
api_router.include_router(assessments.router)
api_router.include_router(consent.router)
api_router.include_router(reports.router)
