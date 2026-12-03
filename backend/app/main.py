"""FastAPI application entry point."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.core.config import get_settings
from app.core.logging import setup_logging

settings = get_settings()
setup_logging(settings.app_env)
logger = logging.getLogger("ora_di")


def create_app() -> FastAPI:
    # Interactive API docs are handy in development but are switched off in production.
    docs_url = None if settings.is_production else "/docs"
    openapi_url = None if settings.is_production else "/openapi.json"

    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        docs_url=docs_url,
        redoc_url=None,
        openapi_url=openapi_url,
    )

    # Only the listed web origins may call the API from a browser.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Tells monitoring tools (and us) that the API is alive."""
        return {
            "status": "ok",
            "app": settings.app_name,
            "version": __version__,
            "environment": settings.app_env,
        }

    logger.info("Application created (environment=%s)", settings.app_env)
    return application


app = create_app()
