"""FastAPI entrypoint and middleware lifecycle."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.v1 import auth, reporting
from app.api.v1.schemas import SCHEMA_VERSION
from app.core.auth import AuthService, SignInThrottle
from app.core.config import Settings, get_settings
from app.core.dataset_store import DatasetStore
from app.export.pdf import ChromiumOptions, ChromiumPdfRenderer
from app.core.security import (
    MULTIPART_OVERHEAD_BYTES,
    AuthMiddleware,
    BodySizeLimitMiddleware,
    BrowserIsolationMiddleware,
    NetlifySignatureMiddleware,
    SecurityHeadersMiddleware,
    SlidingWindowRateLimiter,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    production = settings.environment == "production"

    # The interactive docs describe every endpoint to anyone; they stay off in production.
    app = FastAPI(
        title="Reporting Dashboard API",
        version="1.0.0",
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.datasets = DatasetStore(settings.cache_ttl_seconds, settings.max_datasets, settings.max_datasets_per_client)
    app.state.rate_limiters = {
        "upload": SlidingWindowRateLimiter(settings.upload_rate_limit_per_minute, 60),
        "query": SlidingWindowRateLimiter(settings.query_rate_limit_per_minute, 60),
        "export": SlidingWindowRateLimiter(settings.export_rate_limit_per_minute, 60),
    }
    # Starts no browser until the first export. Tests replace this with a fake.
    app.state.pdf_renderer = ChromiumPdfRenderer(
        ChromiumOptions(
            executable_path=settings.chromium_path,
            sandbox=settings.chromium_sandbox,
            timeout_seconds=settings.export_timeout_seconds,
            max_concurrent=settings.export_max_concurrent,
            max_page_px=settings.export_max_page_px,
            max_pages=settings.export_max_pages,
        )
    )

    # Sign-in (S15) exists only when accounts are configured; otherwise the host is the gate.
    app.state.auth = AuthService(settings) if settings.sign_in_enabled else None
    app.state.sign_in_throttle = SignInThrottle()

    # Middleware added last runs first. Order of a request: security headers (on every response),
    # then CORS, then browser isolation (refuses writes started by other sites), then the sign-in
    # gate, then the Netlify signature (both reject outsiders before any body is read), then the
    # size guard, then the routes.
    app.add_middleware(BodySizeLimitMiddleware, max_body_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES)
    app.add_middleware(NetlifySignatureMiddleware, secret=settings.netlify_signing_secret.get_secret_value())
    app.add_middleware(AuthMiddleware)
    app.add_middleware(BrowserIsolationMiddleware, allowed_origins=settings.cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        # Lets a dashboard on another address read the PDF's file name (client + period).
        expose_headers=["Content-Disposition"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(auth.router)
    app.include_router(reporting.router)

    # Both spellings answer 200 directly: Render's probe adds a trailing slash, and a redirect or
    # a 401 there fails the deploy.
    @app.get("/api/health")
    @app.get("/api/health/", include_in_schema=False)
    def health() -> dict[str, str | int]:
        return {"status": "ok", "schema_version": SCHEMA_VERSION}

    # The built dashboard, served from the same address as the API (one Cloud Run container).
    # Mounted last, so every /api route above takes precedence.
    if settings.static_dir:
        static = Path(settings.static_dir)
        if not (static / "index.html").is_file():
            raise RuntimeError(f"DASH_STATIC_DIR={static} does not contain index.html")
        app.mount("/", StaticFiles(directory=static, html=True), name="dashboard")

    return app


app = create_app()
