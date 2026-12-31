import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import text

from app.api import (
    accounts,
    auth,
    backup,
    cards,
    gmail,
    imports,
    networth,
    overview,
    recurring,
    reports,
    tags,
    transactions,
)
from app.api.deps import SessionDep, require_login
from app.backup.restore import RestoreSessions
from app.core.config import Settings, get_settings
from app.core.headers import ApiHeaders
from app.core.logs import configure_logging
from app.core.origin import SameOriginGuard
from app.gmail.oauth import OAuthService
from app.web import mount_ui

log = logging.getLogger(__name__)


def create_app(settings: Settings) -> FastAPI:
    """The API with its routers, middleware and (when built) the dashboard, configured by `settings`."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        app.state.oauth = OAuthService(settings)
        app.state.restore_sessions = RestoreSessions()
        yield

    docs = settings.enable_docs
    app = FastAPI(
        title="ArthaScope",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_middleware(SameOriginGuard, allowed_hosts=settings.trusted_hosts)
    app.add_middleware(ApiHeaders)  # outermost, so refusals from the guard get the headers too
    app.include_router(auth.router)
    app.include_router(auth.protected)
    app.include_router(backup.public)
    for router in (
        accounts.router,
        backup.router,
        cards.router,
        gmail.router,
        imports.router,
        networth.router,
        overview.router,
        recurring.router,
        reports.router,
        tags.router,
        transactions.router,
    ):
        app.include_router(router, dependencies=[Depends(require_login)])
    app.add_api_route("/api/health", health, methods=["GET"])
    mount_ui(app, settings.web_dir)
    return app


def health(session: SessionDep) -> dict[str, str]:
    """Ok only when the database answers."""
    try:
        session.execute(text("SELECT 1"))
    except Exception:
        log.exception("Health check: database unreachable")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unreachable") from None
    return {"status": "ok"}


app = create_app(get_settings())
