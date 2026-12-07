"""FastAPI application entry point."""

import logging
import mimetypes
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import admin, auth, projects
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.risk_policy import public_policy
from app.schemas.projects import Meta

settings = get_settings()
setup_logging(settings.app_env)

# Browsers only run module scripts served as JavaScript. On Windows, Python reads file types
# from the registry, where ".js" is sometimes "text/plain", so the types are pinned here.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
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

    web_root = Path(__file__).resolve().parents[2] / "frontend"
    if (web_root / "assets").is_dir():
        application.mount("/assets", StaticFiles(directory=web_root / "assets"), name="assets")

        @application.get("/", include_in_schema=False)
        def dashboard() -> FileResponse:
            return FileResponse(web_root / "index.html")

    # Only the listed web origins may call the API from a browser.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/auth"):
            response.headers["Cache-Control"] = "no-store"
        https = request.url.scheme == "https"
        if https or settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path not in ("/docs", "/openapi.json"):
            # The Swagger page loads its own scripts from a CDN, so it is the only exception.
            # No inline scripts or styles anywhere: the dashboard sets bar widths from script.
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
            )
        return response

    application.include_router(auth.router)
    application.include_router(admin.router)
    application.include_router(projects.router)

    @application.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Tells monitoring tools (and us) that the API is alive."""
        return {
            "status": "ok",
            "app": settings.app_name,
            "version": __version__,
            "environment": settings.app_env,
        }

    @application.get("/meta", tags=["system"], response_model=Meta)
    def meta() -> dict:
        """Version and the risk thresholds the dashboard uses to colour and label scores."""
        return {
            "app": settings.app_name,
            "version": __version__,
            "environment": settings.app_env,
            "risk_policy": public_policy(),
        }

    logger.info("Application created (environment=%s)", settings.app_env)
    return application


app = create_app()
