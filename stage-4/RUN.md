# Exposure — Stage 4

## Build and run

From the repository root:

```sh
docker build -t exposure-s4 stage-4 && docker run -e PORT=8080 -p 8080:8080 exposure-s4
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

## History and migration

Use `as_of` on `GET /exposures`, `GET /summary` or `GET /deployments/{id}` to read
an earlier day. Those answers include later corrections. For the first two endpoints,
add `known` to use only information available at the end of that day of knowledge.
For example, `/summary?as_of=8&known=11` includes a scan for day 7 that arrived
on day 10, but excludes one that arrived on day 12.

To migrate from stages 1, 2 or 3, start stage 4 with a separate data directory or
volume. POST the JSON from the source's `GET /_test/export` to the destination's
`/_test/import`. A successful import returns 204 and replaces the destination state.
Treat exports as sensitive because they include token history.

- Prior keys replay their original responses. Advisories start with no amendments or
  withdrawals, and the fleet starts with no risk acceptances.
- After importing an earlier stage, scans and `known` cannot predate its highest
  accepted day. The usual 14-day limit on late scans also applies.
- Stage 3 retains its `as_of` history. Stages 1 and 2 set the earliest `as_of` to
  the imported day. Their releases have no requirements. Stage 1 packages use `plain`.
- Format 4 exports retain the full history, including these limits and every
  correction. Restarting the service or importing a format 4 export preserves both
  `as_of` and `known` reads.

## Planner

The default uses the improved policy. To select the stage 4 starting policy, add
`-e PLANNER_POLICY=starting` to `docker run`. This policy omits exposures accepted
on the plan day. Plans leave reported package versions unchanged until a scan arrives.

## Without Docker (development)

```sh
cd stage-4 && DATA_DIR=/tmp/exposure-data-s4 PORT=8080 python3 -m app
```

## Tests

Run the unit tests from the repository root in an environment with pytest installed.

```sh
cd stage-4 && python3 -m pytest -q tests
```

Any Python 3.12+ with `pytest` installed works the same: `python -m pytest -q tests`.
