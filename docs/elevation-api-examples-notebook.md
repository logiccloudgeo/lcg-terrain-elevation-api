# Elevation API examples notebook

The compact examples notebook demonstrates the two primary API request patterns.

Notebook:

```text
notebooks/elevation_api_examples.ipynb
```

## Workflows demonstrated

1. Submit one WGS 84 latitude and longitude.
2. Review the returned elevation and source metadata.
3. Submit an ordered list of uniquely keyed points.
4. Preserve each user-supplied `db_key`.
5. Join results back to the original table.
6. Export results to CSV.

## Start the notebook

The notebook works on its own, without the repository:

```powershell
python -m pip install jupyterlab pandas requests
python -m jupyter lab
```

Open the notebook and select the same Python environment as its kernel. Results go to `output` in the
repository, or in the folder where the kernel started.

Temporary errors (429, 502, 503 and 504) are retried up to four times, after the wait the service
asks for.

## Service URL

The public endpoint is:

```text
https://elevation.logiccloudgeo.com
```

Users may change the notebook configuration to `http://127.0.0.1:8000` when running the API locally.

## Coordinate convention

Requests use named fields:

- `longitude`: EPSG:4326 x-coordinate
- `latitude`: EPSG:4326 y-coordinate

Named fields prevent the ambiguity that can occur with positional coordinate pairs.

## Data interpretation

The returned elevation is a DEM sample, not a surveyed benchmark. Preserve the response metadata and review `status`, `elevation`, units, source, resolution, horizontal reference, and vertical reference before using the result.