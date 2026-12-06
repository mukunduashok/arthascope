"""Serves the built dashboard (frontend/dist) from the API server, so the UI and `/api` share one origin."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import Scope

SECURITY_HEADERS = {
    # Charts set style attributes, hence 'unsafe-inline' for styles only; scripts stay 'self'.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class _SinglePageApp(StaticFiles):
    """Static files; any other non-API path gets index.html so client-side routes survive a reload."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            response = await super().get_response("index.html", scope)
        immutable = path.startswith("assets/")  # Vite puts a content hash in these file names
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-cache"
        response.headers.update(SECURITY_HEADERS)
        return response


def mount_ui(app: FastAPI, directory: Path) -> None:
    """Mount last, after the API routers. Skipped when the UI isn't built (backend-only development)."""
    if (directory / "index.html").is_file():
        app.mount("/", _SinglePageApp(directory=directory, html=True), name="ui")
