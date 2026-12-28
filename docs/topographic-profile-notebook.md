# Jupyter topographic-profile workflow

The notebook converts an ordered set of WGS 84 points into a reproducible
topographic profile using the deployed elevation API.

Notebook:

```text
notebooks/topographic_profile.ipynb
```

Demonstration input:

```text
sample_data/florida_profile_points.csv
```

## What the notebook does

1. Establishes explicit configuration and finds the input and output folders.
2. Checks the service's `/health` route without calling the upstream elevation provider.
3. Reads an ordered CSV, TSV or pasted table with coordinates and a sequence.
4. Validates the profile identifier, coordinate types, coordinate ranges, and sequence values locally.
5. Divides the points into sequential batches no larger than the service limit.
6. Sends each batch to `POST /v1/batch` over HTTPS.
7. Generates a key for each point and confirms that every returned key is present and remains in the expected order.
8. Calculates segment and cumulative distance using the WGS 84 ellipsoid.
9. Preserves `no_data` results as gaps rather than inventing elevations.
10. Plots the profile and exports CSV, GeoJSON, PNG, and response metadata.

## Why distance is calculated by the client

The API accepts independent geographic points and returns elevations for those points. It does
not assume that a batch represents a line or that points are ordered along one. That keeps the
API useful for wells, permit locations, grids, and other point collections.

The profile client supplies the line-specific interpretation. It uses `pyproj.Geod` with the
WGS 84 ellipsoid to calculate the geodesic distance from each ordered point to the next. It
does not treat decimal degrees as feet or meters, and it does not require a single projected
coordinate system merely to calculate a geographic profile.

For engineering or survey work, use the project's authoritative horizontal and vertical
reference systems and accuracy requirements. The approximately 10-meter 3DEP elevation source
is not a surveyed surface.

## Install and open the notebook

The notebook works on its own, without the repository:

```powershell
python -m pip install jupyterlab matplotlib pandas pyproj requests shapely
python -m jupyter lab
```

Open `notebooks/topographic_profile.ipynb` and confirm that its kernel is the same virtual
environment used for the installation.

The notebook dependency group contains:

| Package | Purpose |
| --- | --- |
| JupyterLab and ipykernel | Interactive notebook execution |
| pandas | Tabular input, validation, results, and CSV export |
| requests | HTTPS calls to the elevation service |
| pyproj | WGS 84 ellipsoidal segment distances |
| shapely | Self-crossing check on the ordered line |
| matplotlib | Profile visualization and PNG export |

## Input table contract

Column names are not case-sensitive. The table needs:

| Column | Requirement |
| --- | --- |
| `latitude` or `YCoord` | EPSG:4326 latitude from -90 through 90 |
| `longitude` or `XCoord` | EPSG:4326 longitude from -180 through 180 |
| `sequence` or `ORIG_SEQ` | Unique whole number, 1 or higher; rows are sorted by it |

Optional columns:

| Column | Behavior |
| --- | --- |
| `profile_id` or `ORIG_FID` | Identifies the line; one profile per run |
| `db_key`, `label` and others | Kept in the output, not sent to the API |

The notebook generates the API keys. Coordinates must be longitude and latitude in EPSG:4326 even
if the source features use a projected ArcGIS coordinate system.

The included Florida coordinates form a synthetic southwest-to-northeast transect for testing
the software workflow. They do not represent a surveyed alignment.

## Configuration cell

The notebook exposes these values near the top:

```python
SERVICE_BASE_URL = "https://elevation.logiccloudgeo.com"
ELEVATION_UNITS = "feet"
HORIZONTAL_UNITS = "miles"
BATCH_SIZE = 250
REQUEST_TIMEOUT_SECONDS = 90
PAUSE_BETWEEN_BATCHES_SECONDS = 0.5
INPUT_MODE = "pasted_text"
```

By default the notebook reads `PASTED_TABLE`, which holds the same points as the sample file. Set
`INPUT_MODE` to `"file"` to read `INPUT_PATH` instead.

`BATCH_SIZE` may not exceed the API limit of 500. Sequential chunking allows an ArcGIS line
to contain more than 500 points without sending one invalid request. The short pause avoids
turning one notebook into a burst of simultaneous upstream requests.

The API can return elevation in meters or international feet. Horizontal display units are a
separate client choice because elevation units and distance-along-profile units describe
different axes.

## Local validation before HTTP

The notebook refuses to submit data when it finds:

- fewer than two points, or missing required columns;
- column names that repeat when case is ignored;
- latitude and `YCoord`, or longitude and `XCoord`, that disagree;
- a blank `profile_id`, or more than one profile;
- consecutive points with the same coordinates;
- a nonnumeric or nonfinite coordinate;
- a latitude or longitude outside EPSG:4326 bounds;
- a blank, fractional, duplicate, or less-than-1 sequence value; or
- an invalid batch size.

Local validation provides a point-specific explanation before network or upstream capacity is
used. The API also validates every request.

## Response and quality control

The service response includes metadata describing units, dataset, provider, approximate
resolution, horizontal CRS, and vertical reference. The notebook saves this separately from
the point table and checks that metadata remains identical across multiple batches.

For every point, inspect:

- `status`: `success` or `no_data`;
- `elevation`: numeric for success and blank for no data;
- `message`: explanatory text when supplied by the service;
- `segment_distance_m`: distance from the preceding point;
- `distance_m`, `distance_km`, and `distance_miles`: cumulative distance;
- `segment_slope_percent`: elevation change divided by horizontal segment length.

A `no_data` result is valid service output, not automatically an error. The plot leaves a gap
and the CSV retains the status so the user can investigate the source coordinate. The notebook
does not interpolate or replace missing elevations silently.

## Generated outputs

Running the export cell creates an ignored local `output/` directory containing:

```text
output/topographic_profile_results.csv
output/topographic_profile.geojson
output/topographic_profile.png
output/topographic_profile_metadata.json
```

The CSV is the easiest review and interchange table. The GeoJSON contains the WGS 84 profile
line plus a point feature for every sample. The PNG is a portable rendering of the current
profile. The metadata JSON preserves the source description returned by the API.

Git ignores the `output/` directory.

## Relationship to ArcGIS Pro

The existing ArcGIS line-to-points tool can feed this workflow after it:

1. assigns a line sequence;
2. projects or transforms the point geometry to WGS 84;
3. exports `XCoord`, `YCoord`, `ORIG_SEQ`, and `ORIG_FID`;
4. retains the original feature identifier for joining results back to the geodatabase.

The notebook proves the transport, ordering, distance, quality-control, and visualization
pattern independently of ArcPy. A later ArcGIS geoprocessing tool can reuse the same request
contract while writing results directly to feature-class fields.

## Relationship to the public web interface

The browser demonstration follows the same steps:

1. collect or draw an ordered line;
2. sample it into keyed WGS 84 points;
3. call the bulk endpoint;
4. calculate or retain distance along the line;
5. display the map and profile together;
6. expose no-data and source metadata rather than hiding them.

## Troubleshooting

### The input file cannot be found

Inside the repository, the notebook reads files from `sample_data`. Anywhere else, it looks in the
folder where the kernel started. Edit `INPUT_PATH` to use another location.

### Health succeeds but an elevation request fails

The health route does not contact the elevation provider. Review the HTTP status and response
body printed by the notebook. A 422 response indicates input validation, 413 indicates an
oversized batch, 429 indicates too many requests, and 502–504 indicate an upstream failure or
timeout. The notebook retries temporary errors up to four times before it stops.

### Profile points appear in the wrong order

Inspect the `sequence` or `ORIG_SEQ` values. Do not sort geographic profiles by
latitude, longitude, or `db_key` unless that field truly represents distance order.

### Plot has gaps

Inspect the rows whose status is `no_data`. Confirm that they are on land, use longitude and
latitude in the correct fields, and fall within the intended alignment. Do not automatically
interpolate until the reason for each gap is understood.

### The service rejects a large profile

Keep `BATCH_SIZE` at or below 500. The notebook may contain more points; it sends sequential
chunks and reassembles them in original order.
