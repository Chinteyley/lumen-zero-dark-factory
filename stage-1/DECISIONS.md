# Stage 1 decisions log

Ambiguities resolved inside the band, with the reading the spec text most directly supports.
Owner: lead. Later entries may be added by any seat via the lead.

- **D1 — token body (§5).** The text "names exactly one of `role`, `feed` or `scanner`, and
  `team_id`" is read as: the body names exactly one of `role` (whose value is `"feed"` or
  `"scanner"`) and `team_id`, plus `token` (non-empty string) and `day`. Both or neither of
  `role`/`team_id`, or a `role` other than `feed`/`scanner` (ops cannot be re-tokened), is
  `422 validation_failed`. The answer echoes the named field: `{"token": {"role": "feed",
  "day": 0}}` or `{"token": {"team_id": "t1", "day": 12}}`. Reason: the `{"role": "feed"}`
  form is the only shape consistent with "exactly one of"; the response example shows the
  named field echoed with the day and no token.
- **D2 — windows order.** Records return `windows` sorted ascending. Reason: windows are a set
  (distinct values); a canonical order makes records comparable. Plans use set membership.
- **D3 — ranges objects.** Both `introduced` and `fixed` keys are required in every range
  (each may be null); a missing key is a missing field (422), an extra key is an unnamed
  field (422). A range with both null is valid (covers every version).
- **D4 — exposure continuity.** An exposure stays the same exposure (same `opened_day`,
  `fix_by`) while rule 2 keeps holding across scans, even if the version changes to another
  affected version; `version` always shows what the deployment currently runs. Reason: §9
  says it closes "on the day it stops holding" and §1.5 says fix-by never changes.
- **D5 — unknown query parameters on `GET /exposures`** are `422 validation_failed`, by analogy
  with §4's unnamed-field rule. Repeated query parameters are 422.
- **D6 — which refusals are stored for retries (§12).** Following the check order of §4, a
  request is matched against stored keys after token, permission, path ids and body checks.
  Failures at those earlier stages are not stored (a retry re-evaluates them). Every response
  produced at or after the key stage — success, `409 stale_time`, and every state refusal — is
  stored and replayed.
- **D7 — "same body" (§12)** means the same parsed JSON value (object key order and whitespace
  ignored). The path is compared exactly.
- **D8 — exposure opening on the same day.** All state changes on a day apply in request
  order. An exposure opened and closed by requests with the same `day` simply ends closed;
  it is not listed and has no weight.
- **D9 — Implementation stack.** Python 3.12 (standard library preferred, any pinned
  dependency installed at `docker build` time allowed), in-memory state guarded by one lock,
  with every accepted state change written durably (fsync) before its response is sent and
  replayed at start-up. Reason: data volume is small (≤ 300 deployments × 30 packages,
  600 advisories), the simplest design that meets L025/L027/L029.
- **D10 — Planner seam.** The plan algorithm lives in its own module owned by the specialist
  (`stage-1/app/planner.py`), as a pure function over plain data, so that plan quality can be
  improved without touching the HTTP core. An environment variable `PLANNER_POLICY=starting`
  selects the §14 starting policy (used only to measure the baseline loss); the default is
  the improved policy.
- **D11 — reset ids.** `team_id` and `deployment_id` in the reset body must match the §3 id
  pattern, or the reset is `422 validation_failed`. Reason: §3 says ids match that pattern,
  with no exception for the reset.
- **D12 — `GET /exposures` precedence.** The `deployment_id` query parameter names a resource
  the way a path id does, so its `404 not_found` comes before `422` for `limit`/`after`,
  following the §4 order (path ids before the body).
- **D13 — methods and paths.** A known path with a method it does not serve is
  `405 method_not_allowed`; an unknown path is `404 not_found`. The spec does not cover
  either case.
- **D14 — `limit` syntax.** Only plain ASCII digits are accepted (no sign, spaces, or
  leading `+`), value 1–500. Anything else is `422 validation_failed`.
- **D15 — unreadable bodies.** A body that cannot be read or decoded (a bad Content-Length,
  one over the 64 MiB cap, invalid UTF-8, invalid JSON) is a malformed body:
  `422 validation_failed`, never `400`. The token and permission checks still come first
  where the request line and headers allow it. Reason: §4 names 422 for a malformed body.
- **D16 — token history and reset.** `409 token_taken` covers tokens held or held before
  *since the last reset or import*. A reset "replaces all state" and leaves no rotated tokens
  (L063), so a token rotated in before a reset may be given out again afterwards (`200`).
  An import likewise replaces the token history with the exported one. Reason: the reset
  replaces all state, and suites that reset between cases reuse the same new-token values.
