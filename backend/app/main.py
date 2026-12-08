"""FastAPI application entry point for CareLoop AI."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.database import close_db_pool, init_db_pool
from app.services.recovery_worker import ManagedRecoveryWorker, RecoveryWorkerConfig


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage startup/shutdown of shared database pool and optional embedded recovery worker."""
    init_db_pool()
    settings = get_settings()
    worker = None
    if settings.recovery_worker_embedded_enabled and settings.is_db_configured:
        worker = ManagedRecoveryWorker(RecoveryWorkerConfig.from_settings())
        worker.start()
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()
        close_db_pool()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    app = FastAPI(
        title="CareLoop AI API",
        version="0.1.0",
        description="Voice-first patient registration, Verified Action Engine, Recovery Ledger, and Staff Handoff API",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
