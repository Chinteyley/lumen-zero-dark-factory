# Exposure — Stage 2

## Build and run

From the repository root:

```sh
docker build -t exposure-s2 stage-2 && docker run -e PORT=8080 -p 8080:8080 exposure-s2
```

The service listens on `$PORT` (default `8080`) on all interfaces and answers
`GET /health` with `200` once it is ready. No manual setup and no network access at run time
are needed: the image uses only the Python 3.12 standard library.

## Dashboard

Open `http://localhost:8080/dashboard` and enter the ops token issued at reset.
The page uses the service's own summary and exposure endpoints. The page itself
is public, and the data requests require authorization.

## State

State lives in `$DATA_DIR` (default `/data`, inside the container) as an append-only log,
`state.log`. Each accepted request is written and fsync'd before its response is sent, and
the log is replayed at start-up, so a container restart — even after `docker kill` — keeps
every answer the service has given. `POST /_test/reset` and `POST /_test/import` rewrite
the log atomically. To keep state on a named volume, add `-v exposure-data:/data`.

To migrate from stage 1, start stage 2 with a separate data directory or volume.
Transfer the JSON returned by stage 1 `GET /_test/export` to stage 2
`POST /_test/import`. A successful import returns 204 and replaces the destination
state. Imported packages use `plain`. Retrying an earlier key returns the original
stage 1 response. Subsequent exports use format version 2. Treat exports as
sensitive because they include token history.

## Planner

`PLANNER_POLICY=starting` (`docker run -e PLANNER_POLICY=starting ...`) selects the spec §14
starting policy; by default the improved policy plans.

## Without Docker (development)

```sh
cd stage-2 && DATA_DIR=/tmp/exposure-data PORT=8080 python3 -m app
```

## Tests

The unit tests use pytest (not needed by the image), for example the harness virtualenv:

```sh
cd stage-2 && /Users/Shared/dark-factory/starfield-buildathon-2026/.venv/bin/python -m pytest -q tests
```

Any Python 3.12+ with `pytest` installed works the same: `python -m pytest -q tests`.
