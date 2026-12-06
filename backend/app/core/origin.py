"""Refuses requests a malicious web page could make through the user's browser.

The API has no login (it is meant for a trusted local network), so a page open in the same browser must
not be able to drive it: cross-site form posts could otherwise merge accounts, import files or start
Gmail syncs. Two checks, both on headers browsers set themselves and pages cannot forge:
- `Host` must be one we serve (stops DNS-rebinding, where a hostile name points at this server);
- state-changing requests must come from this site: `Sec-Fetch-Site` same-origin (or none) and any
  `Origin` equal to `Host`. Clients that send neither header (curl, scripts) are unaffected.
"""

from collections.abc import Collection
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class SameOriginGuard:
    def __init__(self, app: ASGIApp, allowed_hosts: Collection[str]) -> None:
        self.app = app
        self.allowed_hosts = {h.lower() for h in allowed_hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        if (urlsplit(f"//{host}").hostname or "") not in self.allowed_hosts:
            await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)
            return
        if scope["method"] not in SAFE_METHODS and not _same_origin(headers, host):
            await PlainTextResponse("Cross-site request refused", status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _same_origin(headers: Headers, host: str) -> bool:
    if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return False
    origin = headers.get("origin")
    return origin is None or urlsplit(origin).netloc.lower() == host
