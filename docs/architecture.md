# Architecture

The HTTP and elevation-provider layers are intentionally separate. API clients depend only
on the versioned JSON contract, not on Py3DEP.

1. FastAPI and Pydantic validate the HTTP request.
2. `ElevationService` enforces the batch limit and preserves input order.
3. `Py3DEPProvider` converts named coordinates to `(longitude, latitude)` tuples.
4. The provider makes one paired-coordinate call through `py3dep.elevation_bycoords`.
5. The service converts meters to international feet if requested and formats the response.

This provider boundary will allow a future USGS EPQS, Seamless3DEP, or locally hosted DEM
implementation without changing ArcGIS Pro, notebook, or browser clients.

## Upstream resilience

The provider runs blocking geospatial work outside FastAPI's event loop. It also applies a
configurable timeout, retry count, exponential delay, and per-process concurrency limit.
`UPSTREAM_TIMEOUT_SECONDS` limits the whole query: the wait for a slot, every attempt and the delays
between them. A call that is still running when time is up keeps its slot until it ends.
Only network errors are retried. A timed-out call keeps its concurrency slot until it ends, and a
request that waits longer than `UPSTREAM_QUEUE_TIMEOUT_SECONDS` for a slot returns HTTP 503.
The default HyRiver cache is redirected to `/tmp/hyriver` in the container.

The initial deployment should use one application instance while behavior and request volume
are measured. A shared cache or distributed rate limiter can be added before horizontal
scaling.

## Rate limits and client addresses

Rate limits are kept in memory for each process, so each extra instance or worker adds its own
allowance. `TRUSTED_PROXY_COUNT` is the number of proxies in front of the application. The client
address is read that many entries from the end of `X-Forwarded-For`, because earlier entries can be
forged. The container sets it to 1 for Azure App Service. Raise it to 2 if Azure Front Door or
another proxy is added.

The SECP subsurface service also calls this API, for land elevations its own data lacks. All of its
users arrive from a few Azure addresses, so they would share one visitor's limit. List those
addresses in `SERVICE_CLIENT_ADDRESSES`, separated by commas. Each one then gets
`SERVICE_REQUESTS_PER_MINUTE` (600 by default) across both routes. Addresses can be single IPs or
networks such as `198.51.100.0/28`. Azure can share these addresses with other customers' apps, so
the list raises the limit but does not remove it.

## Logs

The application writes one JSON line per request to standard output with the request ID, method,
path, status, duration, client address and point count. Query strings and bodies are not logged,
and successful health checks are skipped. `upstream_retry` and `elevation_failure` lines record
USGS problems.
