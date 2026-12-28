# Verification

The default automated suite uses a deterministic provider and does not consume live USGS capacity.

It covers:

- request validation;
- coordinate ordering;
- duplicate identifiers;
- batch and request-body limits;
- provider no-data handling;
- elevation unit conversion;
- single and bulk API contracts;
- browser routes and static assets;
- notebook download allowlisting;
- notebook JSON validity; and
- synthetic Florida sample data.

## Local verification

From an activated Python 3.12 environment:

```powershell
python -m ruff check .
python -m pytest -m "not integration"
python -m mkdocs build --strict
```

The live integration test is not selected by the offline command.

## Continuous integration

Each pull request and each push to `main` runs lint, the offline tests, the documentation build, a
dependency audit, a container check, an image vulnerability scan and CodeQL analysis. The audit,
scans and CodeQL also run weekly.

## Live-provider test

The live test contacts USGS and runs only when enabled:

```powershell
$env:RUN_LIVE_USGS_TESTS = "1"
python -m pytest -m integration
```

It submits a limited request for a Tallahassee-area coordinate and checks for a finite, plausible result. It checks connectivity, not elevation accuracy.

Remove the temporary environment variable afterward:

```powershell
Remove-Item Env:RUN_LIVE_USGS_TESTS
```

## Public service checks

The following routes provide non-destructive operational checks:

```text
https://elevation.logiccloudgeo.com/health
https://elevation.logiccloudgeo.com/docs
https://elevation.logiccloudgeo.com/elevation/demo
```

`https://elevation.logiccloudgeo.com` is the primary address. `https://api.logiccloudgeo.com` reaches
the same service and stays available for existing callers.

To check real elevations as well as health:

```powershell
python scripts/smoke_check.py https://elevation.logiccloudgeo.com https://api.logiccloudgeo.com
```

It needs only Python. It requests a Tallahassee point, which must be 50 to 75 m, and a Gulf point,
which must be `no_data`. Temporary errors are retried up to six times. Each deployment runs the same
check on every hostname and fails if it does not pass. The new version is already live by then, so
a failure means someone must investigate or roll back.

The health route verifies that the FastAPI process is available without querying the upstream elevation provider. An elevation request additionally exercises the provider path.