# Decisions log (stage 1: D1-D16, stage 2: D17 on)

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
  (`app/planner.py`), as a pure function over plain data, so that plan quality can be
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

## Stage 2

- **D17 — `ecosystem` values.** When present, `ecosystem` must be exactly one of the strings
  `plain`, `wren`, `heron`, `crane`; `null`, a non-string, or any other spelling (`Plain`,
  `""`) is `422 validation_failed`. Absent means `plain`. Reason: "Any other value is
  `422 validation_failed`", and `null` is a value. The same holds for the `ecosystem` query
  parameter of `GET /exposures` (an empty value is 422 there too: "every ecosystem" is
  expressed by omitting it).
- **D18 — `ecosystem` in records.** Every record that names a package (release, advisory,
  deployment `packages` entry, exposure, plan upgrade, yank) carries `"ecosystem"`, `plain`
  included, placed beside `package`. Reason: "Every record that names a package carries its
  ecosystem beside it." Stored responses completed by a stage-1 service are the exception:
  they are replayed exactly as they were (L282).
- **D19 — `GET /exposures` precedence.** As D12: an unknown or foreign `deployment_id` is 404
  before any 422 for `ecosystem`, `limit` or `after`.
- **D20 — which text a plan writes.** An upgrade's `version` is the release's text as it was
  released (the first, and only accepted, spelling of that version). Reason: the starting
  policy says so, "an upgrade as the plan wrote it" leaves it to the plan, and the release
  text is the only spelling guaranteed to be a released version.
- **D21 — the same version, everywhere.** "Released" means "the same version as a release":
  a second release of the same version in another spelling is `409 already_released`; a scan
  of another spelling of a released version is accepted and recorded in the scan's spelling;
  a yank of another spelling yanks that release and answers with its released text; a yank of
  an already-yanked release in any spelling is `409 already_yanked`. A scan listing the same
  (ecosystem, package) twice is 422; the same name in two ecosystems is two packages.
- **D22 — freeze check order.** The freeze's `deployment_id` is in the body, so its
  `404 not_found` (unknown deployment, or another team's to a team) is a state check that
  comes after the body checks, the repeated-key check and `stale_time`, as for `POST /tokens`'
  unknown team (L080). Body checks (422): `deployment_id` an id, `from`/`until`/`day`
  integers ≥ 0 (not bools), `from >= day`, `until >= from`, no other fields. feed and scanner
  are `403 forbidden`.
- **D23 — yank check order.** Body (422: ecosystem per D17, package name, version valid in the
  ecosystem and ≤ 64 characters, day), key, `stale_time`, then state: `409 unknown_release`,
  then `409 already_yanked`. The answer is `200`.
- **D24 — freezes and plans.** A plan for day `d` excludes a deployment when `from <= d <= until`
  for any of its freezes accepted before the plan. A freeze accepted on the plan's own day
  after the plan was made does not change that plan (plans are immutable records).
- **D25 — stage-1 import.** The stage-2 service recognises its own stage-1 export format
  (the document `stage-1/` produces) and converts it: every package `plain`, every stored
  §12 response replayed byte-for-byte as stored, no yanks or freezes. A document neither
  service produced is 422 and changes nothing. After such an import, `GET /_test/export`
  writes the stage-2 format.
- **D26 — dashboard data.** The page renders client-side: on `dashboard-open`/`refresh` it
  calls `GET /summary` and `GET /exposures?limit=50[&ecosystem=…]` on the same origin with
  `Authorization: Bearer <token>`. Any non-200 (401 or 403: a token that is not the ops token)
  shows `dashboard-error` and hides every `summary-*`/`exposure-*` element. Changing
  `exposures-ecosystem` after a successful open reads the exposures again with the filter.
  `GET /dashboard` answers `200 text/html; charset=utf-8`.
- **D27 — starting policy, slots.** The stage-2 starting policy walks the whole ranked list
  (it no longer stops at `slots` upgrades): for each exposure whose deployment+package has no
  upgrade yet, it takes the oldest non-yanked released version newer than the running one,
  outside every range of the advisory, whose addition keeps the plan within `slots` slots
  (a version that joins an existing slot always fits); if none, it passes the exposure over.
- **D28 — default policy revision (specialist 4aee76a).** The improved policy's ranking counts
  a missed window as 5% more risk per extra day and gives later days 25% of the advisory's
  exploit likelihood. Adopted after measurement on fresh generated seeds 201-220: mean loss
  21,053,171 against 21,490,693 for the accepted ranking (−2.04%) and 58,557,361 for the
  starting policy (−64.05%), lower on 19 of 20 seeds (seed 219 is 0.49% higher). Rules 3 and
  4 (in slots), freezes and yanks are unchanged and audited. The starting policy is untouched.
  Adoption is conditional on the verifier's ACCEPT and a re-gate of the planner-dependent checks.
- **D29 — dashboard tokens and exact integers.** The page renders every integer of
  `GET /summary` and `GET /exposures` from its exact JSON text, so days and `fix_by` beyond
  2^53 display exactly (L297, L303). Tokens: the Fetch standard strips trailing HTTP
  whitespace from header values. If the page sent a typed token ending in a space or tab,
  "<ops token> " would reach the service as the ops token and show the fleet, which breaks
  L296. So the page keeps its local guard: a token that ends in whitespace shows
  `dashboard-error` without any request (verified in Chromium against 17f8b61 by the builder;
  leading-space and Unicode tokens are sent exactly and work). Known limitation: a real ops
  token that itself ends in whitespace (valid under §4) cannot be used from the page. A
  separate token-in-body endpoint was rejected as unneeded surface beyond the spec.

## Stage 3

- **D30 — `requires` in a release.** Absent means `[]`. Present, it must be a list (`null` or
  any other type is 422) of at most 10 objects, each with exactly the fields `package` (a §3
  package name, not the release's own, not repeated in the list) and `range` (a range per D3,
  bounds being version text of the release's ecosystem, ≤ 64 characters, `introduced` older
  than `fixed` when both are versions). Any other field in an entry, `ecosystem` included, is
  422: the spec names a package "of the same ecosystem", so the release's ecosystem is implied.
  The record shows `requires` in request order, each entry `{"package", "range":
  {"introduced", "fixed"}}` with the text as written. These are body checks (before the key,
  `stale_time` and `409 already_released`).
- **D31 — which release's requirements apply.** A deployment's package requires what the
  release that is the same version (D21) as the running version lists, whatever spelling the
  scan used, and also when that release is yanked.
- **D32 — `via` edges.** Package A reaches B when A's running release lists B and the
  deployment runs B, whether or not the requirement holds. `via` names are sorted as strings
  (requirements stay within one ecosystem, so they share the exposure's ecosystem).
- **D33 — `as_of` syntax.** As `limit` (D14): plain ASCII digits only, value 0 to the highest
  accepted day (and at least the import floor, D34). Empty, repeated, signed, non-digit or
  above the highest day is `422 validation_failed`. On `GET /exposures` it is checked after
  `deployment_id` (404), `ecosystem`, `limit` and `after`. On `GET /deployments/{id}` it is
  checked after the token, the permission and the path id. Unknown query parameters on
  `GET /summary` and `GET /deployments/{id}` are 422 as on `GET /exposures` (D5).
- **D34 — import and history.** A stage-1 or stage-2 document carries no history: after
  importing one, `as_of` below the highest `day` the document records is 422 (the floor is
  that day). The stage-3 export carries the history (and any floor), so a stage-3 import
  answers every `as_of` exactly as the exporting service did.
- **D35 — "end of day d".** The state after the last accepted request whose `day` ≤ d. Since
  `day` never decreases (§3), this is the state just before the first accepted request with a
  later day; for d = the highest accepted day it is the current state.
- **D36 — planner seam for requirements.** `make_plan` gains a seventh argument, `requires`:
  `{package: {version_key: ((dep_package, (intro_key or None, fixed_key or None)), ...)}}`
  over every release, yanked ones included, `package` being `(ecosystem, name)`. The core
  also re-checks the new rule 3 clauses before publishing a plan (defect guard, as
  `check_rule_3`).
- **D37 — Stage 3 starting policy walk and set tie-break.** A walk takes the ranked list in
  order; as soon as it adds an upgrade (which rule 3 allows), the list is rebuilt and the walk
  starts again from the top ("When a walk adds an upgrade, walk the list again"). Only a walk
  that reaches the end adding nothing goes to the set step (L474). Among sets of the fewest
  upgrades that close the first such exposure, the one found first is taken: the exposure's
  package versions oldest first, then at each step the lexicographically first package whose
  requirement is broken, its versions oldest first. Reason: this is what the specialist built
  and the verifier's independent reference confirmed; the "finish the walk, then re-walk"
  reading gives the same plan in 62,975 of 63,000 fuzzed cases (22 differ, 3 are ties between
  equally small sets). The starting policy is only the baseline for measurement; the graded
  reference loss is the judges' own.
- **D38 — import floor.** "The highest `day` the document records" (D34) is the highest
  accepted day of the imported stage-1 or stage-2 document, the day the quarter continues
  from (L452). A refused request stored with a higher day does not raise it.
- **D39 — `as_of` digits.** As `limit` under D14, leading zeros are accepted: `as_of=013`
  means day 13.
- **D40 — gate REJECT of 6a67ce5: response latency on kept-alive connections.** The verifier's
  container gate found every keep-alive request taking about 44 ms: headers and body went out
  as two small writes, and without `TCP_NODELAY` Nagle's algorithm held the body until the
  client's delayed ACK. Every other gate check passed (clean build, harness isolated
  "claimed stage: 3", 738 container tests, world_3 on processes). Fix: set `TCP_NODELAY` on
  each accepted socket in `stage-3/app/server.py` (S3-F). `stage-1/` and `stage-2/` keep
  the same pattern; they are final and stay unchanged.
- **D41 — default policy revision S3-E (specialist f841197).** Adopted. In the
  dependency-aware ranking the shared-slot gain is halved. After the plan is built,
  deployments in window and not frozen may also move to a shared clean version the plan
  already pays for: newer than the running version, outside every advisory range, never
  yanked, no new slot, and every requirement of and on the moved package holding. This can
  upgrade deployments that are not exposed, which rule 3 allows.

  Evidence for adopting it: −3.63% mean model loss on 60 held-out quarters (seeds 401-420,
  all three profile means lower, 14/20 wins per profile), and −0.80% over HTTP on the
  verifier's 9 quarters (seeds 1-3, 6 lower, 3 higher, worst +4.90%). The verifier found no
  rule failures in 126,000 fuzzed plans and an extension worst case of 0.204 s. The starting
  policy is unchanged.

## Stage 4 (D42 on)

- **D42 — check order of the new requests.** Amendments and withdrawals: token (401), feed
  only (403), advisory id in the path (404), body (422: amendment `day` plus at least one of
  `ranges`/`severity` as in §7 in the advisory's ecosystem, no other field; withdrawal `day`
  only), repeated key (§12), `stale_time` (§3), then state: `409 withdrawn`. Acceptances, as
  freezes (D22): token, team or ops (feed/scanner 403), body (422: `deployment_id` and
  `advisory_id` ids, `day` and `until` integers ≥ 0 and not bools, `until >= day`, no other
  field), key, `stale_time`, then state: `404 not_found` (unknown deployment, or another
  team's to a team), then `409 not_exposed`. Flags: `since` is part of the body check (422:
  integer, not bool, 0 ≤ since ≤ day).
- **D43 — withdrawn advisories stay readable.** `GET /advisories/{id}` of a withdrawn advisory
  is 200 with `withdrawn_day` set; its ranges and severity are the last ones it had.
- **D44 — order of the flag's state refusals.** `409 withdrawn`, then `409 already_exploited`,
  then `409 before_publication`. Reason: the withdrawal rule names flagging explicitly and
  applies to the advisory as a whole; an advisory already flagged cannot be flagged again
  whatever `since` says.
- **D45 — `known` syntax and scope.** As `as_of` (D33/D39): plain ASCII digits, leading zeros
  allowed, one occurrence. It is checked after `as_of`; `known` without `as_of`, below
  `as_of`, above the highest accepted day, or below the stage-3-import floor (L594) is 422.
  `GET /deployments/{id}` does not accept `known` (unknown query parameter, 422, D5).
- **D46 — "accepted a request" (Reading what was known).** A request the service accepted is
  one answered `200` or `201` (the same requests that raise the highest accepted day, §3).
  Refusals and replays of a stored response (§12) are not new acceptances. The cut for
  `known = k` is the acceptance sequence number of the first accepted request with `day > k`;
  everything accepted before that is visible, everything from it on is not.
- **D47 — amendments.** `ranges` given replaces the whole range list; `severity` given replaces
  severity; a field not given is unchanged. An amendment that repeats the current values is
  still accepted and sets `amended_day`. `likelihood` cannot be amended (not named → 422).
- **D48 — acceptances by pair.** An acceptance belongs to the (deployment, advisory) pair, so it
  also covers a later exposure of the same pair on days within `from..until`. Several
  acceptances of one pair are allowed while it has an open exposure; `accepted_until` is the
  highest covering `until`.
- **D49 — planner seam for stage 4.** `make_plan` keeps its seven arguments. `advisories`
  omits withdrawn advisories and carries current `ranges`/`severity`/`exploited_day`.
  Each exposure dict gains `"accepted": bool` (accepted on the plan's day, L565); its `fix_by`
  is computed from the current severity (L536). The planner treats accepted exposures as
  weight 0 and does not count them for rule 4 (L568); the core's rule-3 re-check is unchanged.
- **D50 — planner seam extension: recent attempts (specialist #2, retry policy).** `make_plan`
  keeps seven arguments. Every deployment view on plan day `d` gains three optional fields:
  `team_id` (str); `last_scan_day` (int or None: the highest scan day known now); and
  `recent_attempts`, a dict `{package_key: (plan_day, version_key)}`. For each package of the
  deployment upgraded by the plans of `d-2` or `d-1`, take the latest such plan and record the
  version key the deployment ran immediately before that plan, by moment order as known when
  the plan was accepted. The map is empty when there are none. The core records that
  reference when it accepts a plan, normal or forced replay, and never rewrites it after a
  late scan. The planner keeps today's behaviour when the fields are absent, and the starting
  policy ignores them. All three facts come from requests the service accepted earlier.
  Evidence: on fresh seeds 621-625 mean model loss fell 4.590% standard, 0.498% shared,
  0.851% staggered and 5.269% interrupted (2.984% pooled), after wins on seeds 611-613.
  9,000 plans passed the rule checks; the slowest took 168.1 ms. The verifier must confirm it
  before the merge.
- **D51 — the reply to a late scan.** The `200 {"deployment": {...}}` reply to a scan shows the
  deployment as it is now (§8): what its latest scan by moment order reports. After a late
  scan that is still the later scan's packages, and `last_scan_day` is the highest scan day
  (L542, L543). Raised by the verifier.
- **D52 — the late-scan window after a stage-4 import.** A stage-4 document restores the
  exporting service exactly (§13), so scans may still go up to 14 days below its highest day.
  Only a stage-1, stage-2 or stage-3 document sets a floor (L594, D34). Raised by the verifier.
- **D53 — closing and reopening on the same day.** When one moment closes an exposure and a
  later moment of the same day makes rule 2 hold again (such as two amendments, or an
  amendment and a scan), the second is a new exposure with `opened_day` that day (L132, L534).
  The first is not open at the end of the day (D8). world_4's `moment` derives it the same
  way. Raised by the verifier.
