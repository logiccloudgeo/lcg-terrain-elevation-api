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
Only network errors are retried. GDAL remembers a failed download until the process restarts, so after
a failure the provider skips that cache until a request succeeds. A timed-out call keeps its concurrency slot until it ends, and a
request that waits longer than `UPSTREAM_QUEUE_TIMEOUT_SECONDS` for a slot returns HTTP 503.
The default HyRiver cache is redirected to `/tmp/hyriver` in the container.

The initial deployment should use one application instance while behavior and request volume
are measured. A shared cache or distributed rate limiter can be added before horizontal
scaling.

## Missing data

USGS stores the map as many tiles. When one tile fails while another request is running, GDAL can
report the point as missing data without an error. The provider therefore checks every missing
value against its own tile. A point is `no_data` only when no tile covers it, or its tile has no
data there. Tiles are read with the same bilinear blending as the seamless map. A tile that cannot be read counts as a USGS failure and is retried.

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

### Verify client addresses in Azure

Do this on staging first, then after each change to the proxies in front of the app.

1. Follow the application log: `az webapp log tail --resource-group <group> --name <app>`.
2. Send one `/v1/point` request from your own network and one from another, such as a phone hotspot.
   Each `client` value must match that network's public address.
3. Send a request with a forged header:

    ```powershell
    curl.exe -H "X-Forwarded-For: 198.51.100.9" "https://<host>/v1/point?latitude=30.4383&longitude=-84.2807"
    ```

    `client` must still show your own address. If it shows `198.51.100.9`, `TRUSTED_PROXY_COUNT` is
    too high. If every client shows the same address, it is too low.

### Verify the SECP fallback

Test this separately, because its requests come from Azure instead of a browser.

1. Request a SECP point that needs terrain fallback. The `client` value must be one of the addresses
   in `SERVICE_CLIENT_ADDRESSES`.
2. Run the 70-point reference set. The expected sources are 61 raster and 9 terrain results.
3. Confirm that the log has no 429, 502, 503 or 504 responses for those addresses.

## Logs

The application writes one JSON line per request to standard output with the request ID, method,
path, status, duration, client address and point count. Query strings and bodies are not logged,
and successful health checks are skipped. `upstream_retry` and `elevation_failure` lines record
USGS problems.
