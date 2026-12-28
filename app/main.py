"""ASGI application entry point."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import router
from app.config import get_settings
from app.errors import validation_error_response
from app.middleware import MaxRequestBodySizeMiddleware
from app.rate_limit import RateLimiter, RateLimitMiddleware
from app.request_log import RequestLogMiddleware, configure_logging
from app.security_headers import SecurityHeadersMiddleware
from app.web import STATIC_ROOT
from app.web import router as web_router

configure_logging()
settings = get_settings()
rate_limiters = {
    "/v1/point": RateLimiter(settings.point_requests_per_minute),
    "/v1/batch": RateLimiter(settings.batch_requests_per_minute),
}
service_limiter = RateLimiter(settings.service_requests_per_minute)

app = FastAPI(
    docs_url=None,
    redoc_url=None,
    title="Logic Cloud Geo Terrain Elevation API",
    summary="Retrieve bare-earth elevations for one point or an ordered batch of points.",
    description=(
        "Coordinates are WGS 84 geographic longitude/latitude values (EPSG:4326). "
        "Elevations are samples from a USGS 3DEP DEM and are not surveyed benchmarks."
    ),
    version=__version__,
    license_info={
        "name": "MIT",
        "url": "https://opensource.org/license/mit",
    },
)
app.add_middleware(
    MaxRequestBodySizeMiddleware,
    max_bytes=settings.max_request_body_bytes,
)
app.add_middleware(
    RateLimitMiddleware,
    limiters=rate_limiters,
    service_limiter=service_limiter,
    service_networks=settings.service_client_networks,
    trusted_proxy_count=settings.trusted_proxy_count,
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestLogMiddleware, trusted_proxy_count=settings.trusted_proxy_count)
app.add_exception_handler(RequestValidationError, validation_error_response)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC_ROOT), name="static")
app.include_router(web_router)
