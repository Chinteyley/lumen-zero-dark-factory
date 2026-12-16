# Exposure — Stage 3

## Build and run

From the repository root:

```sh
docker build -t exposure-s3 stage-3 && docker run -e PORT=8080 -p 8080:8080 exposure-s3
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

The log also keeps the history that reads of the past (`as_of` on `GET /exposures`,
`GET /summary` and `GET /deployments/{id}`) are answered from, so they survive a restart too.

To migrate from stage 2 (or stage 1), start stage 3 with a separate data directory or
volume. Transfer the JSON returned by the earlier service's `GET /_test/export` to stage 3
`POST /_test/import`. A successful import returns 204 and replaces the destination state.
Imported releases require nothing; stage 1 packages use `plain`, stage 2 packages keep their
ecosystem. Retrying an earlier key returns the original response exactly as that stage sent
it (a stage 2 release without `requires`). An earlier stage's document carries no history,
so after importing one, `as_of` must be at least the highest day the document records.
Subsequent exports use format version 3, which carries the whole history: a stage 3 export
imported into another stage 3 service answers every `as_of` the same. Treat exports as
sensitive because they include token history.

## Planner

`PLANNER_POLICY=starting` (`docker run -e PLANNER_POLICY=starting ...`) selects the spec §14
starting policy; by default the improved policy plans.

## Without Docker (development)

```sh
cd stage-3 && DATA_DIR=/tmp/exposure-data PORT=8080 python3 -m app
```

## Tests

The unit tests use pytest (not needed by the image), for example the harness virtualenv:

```sh
cd stage-3 && /Users/Shared/dark-factory/starfield-buildathon-2026/.venv/bin/python -m pytest -q tests
```

Any Python 3.12+ with `pytest` installed works the same: `python -m pytest -q tests`.
