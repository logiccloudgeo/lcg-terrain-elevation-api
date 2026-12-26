"""Browser security headers for every response."""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAPLIBRE_SOURCE = "https://unpkg.com/maplibre-gl@5.24.0/"
SWAGGER_SOURCE = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0/"
REDOC_SOURCE = "https://cdn.jsdelivr.net/npm/redoc@2.5.4/"
MAP_TILE_SOURCES = "https://tiles.openfreemap.org https://s3.amazonaws.com/elevation-tiles-prod/"
DOCS_PATHS = frozenset({"/docs", "/redoc"})

SHARED_POLICY = (
    "default-src 'self'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self' https://logiccloudgeo.com",
    "object-src 'none'",
    "font-src https://fonts.gstatic.com",
    "worker-src blob:",
)
SITE_POLICY = "; ".join(
    (
        *SHARED_POLICY,
        f"script-src 'self' {MAPLIBRE_SOURCE}",
        f"style-src 'self' {MAPLIBRE_SOURCE} https://fonts.googleapis.com",
        f"img-src 'self' data: blob: {MAP_TILE_SOURCES}",
        f"connect-src 'self' {MAP_TILE_SOURCES}",
    )
)
DOCS_POLICY = "; ".join(
    (
        *SHARED_POLICY,
        f"script-src 'self' {SWAGGER_SOURCE} {REDOC_SOURCE}",
        f"style-src 'unsafe-inline' {SWAGGER_SOURCE}",
        "img-src 'self' data: https://cdn.redoc.ly",
    )
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        policy = DOCS_POLICY if scope["path"] in DOCS_PATHS else SITE_POLICY

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = policy
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Strict-Transport-Security"] = "max-age=31536000"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        await self.app(scope, receive, send_with_headers)
