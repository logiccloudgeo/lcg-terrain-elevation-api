"""HTTP routes for the elevation service."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app import __version__
from app.config import get_settings
from app.dependencies import get_elevation_service
from app.models import (
    BulkElevationRequest,
    BulkElevationResponse,
    BulkPoint,
    ElevationUnits,
    HealthResponse,
    SingleElevationResponse,
)
from app.providers.base import (
    ElevationProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.service import BatchTooLargeError, ElevationService

logger = logging.getLogger(__name__)
router = APIRouter()

RETRY_AFTER_SECONDS = "5"

LatitudeQuery = Annotated[
    float,
    Query(ge=-90.0, le=90.0, allow_inf_nan=False, description="EPSG:4326 latitude"),
]
LongitudeQuery = Annotated[
    float,
    Query(ge=-180.0, le=180.0, allow_inf_nan=False, description="EPSG:4326 longitude"),
]
ServiceDependency = Annotated[ElevationService, Depends(get_elevation_service)]


def _raise_http_error(exc: Exception) -> None:
    if isinstance(exc, BatchTooLargeError):
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={
                "code": "batch_too_large",
                "message": str(exc),
                "maximum": exc.maximum,
            },
        ) from exc
    if isinstance(exc, ElevationProviderError):
        cause = exc.__cause__ or exc
        logger.warning(
            "elevation_failure",
            extra={"fields": {"error": type(exc).__name__, "cause": type(cause).__name__}},
        )
    if isinstance(exc, ProviderUnavailableError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "provider_unavailable", "message": str(exc)},
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        ) from exc
    if isinstance(exc, ProviderTimeoutError):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail={"code": "provider_timeout", "message": str(exc)},
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        ) from exc
    if isinstance(exc, ElevationProviderError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "upstream_failure", "message": str(exc)},
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        ) from exc
    raise exc


@router.get("/health", response_model=HealthResponse, tags=["Operations"])
async def health() -> HealthResponse:
    """Report process health without calling the upstream USGS service."""

    settings = get_settings()
    return HealthResponse(
        status="ok",
        service="LCG Terrain Elevation API",
        version=__version__,
        provider=settings.provider,
    )


@router.get(
    "/v1/point",
    response_model=SingleElevationResponse,
    tags=["Elevation"],
)
async def point_elevation(
    http_request: Request,
    longitude: LongitudeQuery,
    latitude: LatitudeQuery,
    service: ServiceDependency,
    units: ElevationUnits = ElevationUnits.METERS,
) -> SingleElevationResponse:
    """Return a 3DEP bare-earth elevation for one EPSG:4326 coordinate."""

    http_request.state.point_count = 1
    point = BulkPoint(db_key="point", latitude=latitude, longitude=longitude)
    try:
        bulk_response = await service.query([point], units)
    except Exception as exc:
        _raise_http_error(exc)
        raise

    result = bulk_response.results[0].model_copy(update={"db_key": None})
    metadata = bulk_response.model_dump(exclude={"results"})
    return SingleElevationResponse(**metadata, result=result)


@router.post(
    "/v1/batch",
    response_model=BulkElevationResponse,
    tags=["Elevation"],
)
async def bulk_elevations(
    http_request: Request,
    request: BulkElevationRequest,
    service: ServiceDependency,
) -> BulkElevationResponse:
    """Return elevations for an ordered list of keyed EPSG:4326 points."""

    http_request.state.point_count = len(request.points)
    try:
        return await service.query(request.points, request.units)
    except Exception as exc:
        _raise_http_error(exc)
        raise
