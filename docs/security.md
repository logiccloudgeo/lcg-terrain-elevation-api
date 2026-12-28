# Security model

The API is public and anonymous. It stores no accounts or user data, and callers cannot supply
URLs, file paths or commands.

## What needs protecting

- Availability of the service and of its shared access to USGS.
- Correct elevations: missing data must never look like a measurement.
- The code, container image and deployment pipeline.
- Visitors' browsers.

## Threats and controls

| Threat | Controls |
| --- | --- |
| One client uses up the service | Per-client rate limits, a 500-point batch limit and a request-body limit |
| Slow USGS responses block everyone | Fixed upstream concurrency, a bounded wait and an overall time limit |
| Visitors crowd out the subsurface service | A separate, higher limit for its listed addresses |
| A client forges its address | Only the entry added by the trusted proxy is used |
| Malformed input | Strict request models, and error responses that do not repeat the input |
| Corrupt or missing upstream data | Values outside a plausible range become `no_data` |
| A compromised script host | Exact script versions with integrity hashes, and a Content Security Policy |
| A compromised or vulnerable dependency | Hashed lock files, pinned actions and base image, and CI scans |
| A flaw in the running container | Non-root user and no build tools in the image |

## Accepted risks

- **Anonymous access.** The service is meant to be open, so abuse is limited rather than blocked.
- **Limits per process.** Each instance counts requests separately.
- **External services.** The map and API documentation pages need third-party hosts.
- **`orjson` advisories.** PYSEC-2026-4403 to PYSEC-2026-4406 have no fixed release. The default
  `tep` source does not call `orjson`; the `tnm` source uses it to read USGS responses. The latest
  release, 3.13.0, was still affected on December 26, 2026.
  **Review by March 26, 2027.** After that date the weekly audit fails until someone checks for a
  fix, then removes the exceptions or sets a new date in `.github/workflows/ci.yml` and here.
