"""Root v1 API router."""

from fastapi import APIRouter

from app.api.v1 import availability, bookings, callbacks, conversation, health, intake, internal_worker, knowledge, lab_reports, lifecycle, patients, sessions, staff, voice

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(internal_worker.router)
api_router.include_router(sessions.router)
api_router.include_router(lifecycle.router)
api_router.include_router(intake.router)
api_router.include_router(conversation.router)
api_router.include_router(patients.router)
api_router.include_router(availability.router)
api_router.include_router(bookings.router)
api_router.include_router(staff.router)
api_router.include_router(voice.router)
api_router.include_router(knowledge.router)
api_router.include_router(lab_reports.router)
api_router.include_router(callbacks.router)
