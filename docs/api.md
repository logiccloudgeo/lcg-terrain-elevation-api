# API reference

Interactive OpenAPI documentation is available at `/docs` when the application is running.

## Coordinate order

The named JSON fields remove coordinate-order ambiguity:

- `longitude`: x-coordinate in EPSG:4326 decimal degrees
- `latitude`: y-coordinate in EPSG:4326 decimal degrees

The internal Py3DEP provider sends tuples in `(longitude, latitude)` order.

## Single point

```http
GET /v1/point?longitude=-84.2807&latitude=30.4383&units=meters
```

`units` can be `meters` or `feet`. Feet are international feet.

## Bulk points

```http
POST /v1/batch
Content-Type: application/json
```

```json
{
  "units": "meters",
  "points": [
    {
      "db_key": "FL-TALLAHASSEE",
      "latitude": 30.4383,
      "longitude": -84.2807
    },
    {
      "db_key": "FL-GULF-01",
      "latitude": 27.0,
      "longitude": -85.0
    }
  ]
}
```

The service preserves row order. A point for which the source has no elevation is returned
with `status: "no_data"` and `elevation: null`.

## Validation

- Latitude must be a JSON number from -90 through 90.
- Longitude must be a JSON number from -180 through 180.
- `db_key` must be unique in the request, contain 1–64 characters, begin with a letter or
  number, and otherwise contain only letters, numbers, underscores, periods, or hyphens.
- Unexpected JSON fields are rejected.
- The default maximum batch size is 500 points.
- The default maximum request-body size is 1,000,000 bytes.

Structurally invalid requests return HTTP 422 without contacting the elevation provider.
Oversized batches and request bodies return HTTP 413. Validation errors name the field and the
problem but do not repeat the submitted value.

## Coverage and upstream errors

USGS 3DEP covers the United States and its territories. Points outside its coverage return
`status: "no_data"`.

- HTTP 429: the client passed its request limit. The default limits are 60 point requests and 30
  batch requests per minute.
- HTTP 502: the USGS query failed.
- HTTP 503: every upstream slot is busy.
- HTTP 504: the query did not finish within 60 seconds, including any wait for a slot.

All four are temporary and include `Retry-After`. Wait that many seconds before trying again, and
stop after a few tries. An uncached point can take several seconds, so allow at least 65 seconds
for a response. Send several points in one batch instead of many single requests.

Every response has an `X-Request-ID` header that identifies the request in the service logs.
