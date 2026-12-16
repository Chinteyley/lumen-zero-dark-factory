# Stage 4 requirement ledger (stage 1 lines carried forward, stage 2 lines from L200, stage 3 lines from L400, stage 4 lines from L500)

Sources: `challenges/exposure/spec/stage-1.md` (L001-L191) and `challenges/exposure/spec/stage-2.md`
(L200-L314) and `challenges/exposure/spec/stage-3.md` (L400 on). "The stage-1 and stage-2 requirements continue to apply, with the changes below." Stage 1 lines
that stage 2 changes are marked **[S2: see Lxxx]**; lines stage 3 changes are marked in the stage 3 section. Every testable statement,
one per line, quoting the spec's words. This ledger is the contract; the supplied sample
checks are smoke tests only. Section numbers refer to the spec. Interpretations of unclear
text are recorded in `DECISIONS.md` (D-numbers) and referenced here.

## Invariants (§1)

- L001 §1.1 "What a deployment runs is what its latest scan reported. Nothing else changes it." (plans, changes, releases never alter `packages`)
- L002 §1.2 "A deployment is exposed to an advisory exactly while it runs the advisory's package at a version inside one of the advisory's ranges."
- L003 §1.3 "A plan upgrades only deployments whose windows include the plan's day"
- L004 §1.3 "only packages the deployment runs"
- L005 §1.3 "only to a released version newer than the one it runs"
- L006 §1.3 "It makes at most `slots` upgrades" **[S2: counts slots, see L250-L253]**
- L007 §1.3 "and at most one per deployment and package."
- L008 **[S2: counts slots, see L253]** §1.4 "A plan makes fewer than `slots` upgrades only when no further upgrade allowed by 3 would close an open exposure."
- L009 §1.5 "An exposure's fix-by day is set when the exposure opens and never changes." (not by severity, criticality or window changes)
- L010 §1 All the above "apply to all operations, including concurrent requests and retries".
- L011 §1 "Days are integers and all arithmetic is exact." (no floats in weights/risk/loss)

## Delivery and limits (§2)

- L020 §2 Deliver an HTTP service, a `Dockerfile` and a `RUN.md` "with a command that builds and starts the service without manual setup."
- L021 §2 Image "started with `-e PORT=<port>` and a port mapping"; service listens on `$PORT` (on all interfaces).
- L022 §2 "Runtime networking has no outbound access." (no runtime downloads; deps installed at build)
- L023 §2 Limits: 2 vCPU, 3 GiB memory.
- L024 §2 "Start to first healthy response" ≤ 60 s (including after a restart with a full data volume).
- L025 §2 "Concurrent requests: up to 50 in flight" — all served correctly.
- L026 §2 Data volume up to "20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories, 30 packages per deployment and 180 days".
- L027 §2 "Per-request timeout 1 s (10 s for `POST /_test/reset` and `POST /_test/import`)" — at full data volume, every endpoint incl. `POST /plans`, `GET /summary`, `GET /_test/export`.
- L028 §2 "Disk: kept across a restart of the container".
- L029 §2 "State survives a restart of the container, including one that gives the process no chance to shut down: every response the service has sent stays true after it." (durable before responding; SIGKILL-safe)

## Days, versions, ranges, names (§3)

- L030 §3 "Every request that changes state carries `day`, an integer 0 or more." (missing/negative/non-integer/bool → 422)
- L031 §3 "The service takes the day from the request and never from its own clock."
- L032 §3 "A request whose `day` is lower than the highest `day` the service has accepted is refused with `409 stale_time`, changing nothing." (equal day is accepted)
- L033 §3 "The highest accepted `day` rises only with a `200` or `201` response." (a refused request with a higher day does not raise it)
- L034 §3 "A day `d` is in a deployment's windows when `d mod 7` is one of its `windows`."
- L035 **[S2: `plain` only; see L210-L245]** §3 "is `MAJOR.MINOR.PATCH`: three non-negative integers of at most 9 digits each, separated by dots, with no leading zero (`0` itself is allowed) and nothing else." (reject `01.0.0`, `1.0`, `1.0.0.0`, `v1.0.0`, ` 1.0.0`, `1.0.0-rc1`, `1234567890.0.0`, `+1.0.0`, non-ASCII digits, non-strings)
- L036 §3 "Versions compare component by component, as numbers: `1.10.0` is newer than `1.9.0`."
- L037 §3 "Any other text where a version is expected is `422 validation_failed`."
- L038 §3 Range "is `{"introduced": <version or null>, "fixed": <version or null>}`." (both keys required; extra key → 422, D3)
- L039 §3 "A version `v` is inside it when `introduced` is null or `v` is at least `introduced`, and `fixed` is null or `v` is older than `fixed`."
- L040 §3 "When both are versions, `introduced` is older than `fixed`." (otherwise 422)
- L041 §3 "A package name matches `^[a-z0-9][a-z0-9-]{0,63}$`." (else 422; full match, no trailing newline)
- L042 §3 "Ids (`team_id`, `deployment_id`, `advisory_id`) match `^[A-Za-z0-9_.:-]{1,64}$`." (else 422 in bodies)
- L043 §3 "Wherever names or ids give an order, they compare as strings, character by character." (code-point order, not locale/natural)

## Runtime contract (§4)

- L050 §4 "`GET /health` returns `200` once the service is ready." (no auth)
- L051 §4 "Errors are `{"error": {"code": "<code>", "message": "<text>"}}` with the status given in this document."
- L052 §4 "A malformed body, a missing field, a wrong type or a value out of range is `422 validation_failed`." (non-JSON, JSON not an object, bool where int expected, floats where int expected)
- L053 §4 "A request body, or an object inside it, with a field that is not named for it is `422 validation_failed`." (incl. nested range / package / team / deployment objects)
- L054 §4 "An unknown id in a path is `404 not_found`."
- L055 §4 Check order: "the token, what the caller may do, the ids in the path, the body, a repeated key (§12), `stale_time` (§3), then the state the request needs." First failure is the response.
- L056 §4 "`POST /_test/reset` replaces all state with the body below and returns `204`."
- L057 §4 reset: "An invalid body is `422 validation_failed` and changes nothing."
- L058 §4 reset body has exactly `teams`, `deployments`, `feed_token`, `scanner_token`, `ops_token`; team = {team_id, token}; deployment = {deployment_id, team_id, criticality, windows}.
- L059 §4 "Ids and tokens are unique non-empty strings." (duplicate team_id / deployment_id / any token across all callers → 422)
- L060 §4 "`criticality` is an integer from 1 to 5."
- L061 §4 "`windows` is a non-empty list of distinct integers from 0 to 6."
- L062 §4 "Every deployment's `team_id` is a listed team."
- L063 §4 "After a reset the highest accepted `day` is 0 and there are no releases, advisories, scans or plans." (also no exposures, idempotency records, rotated tokens)
- L064 §4 `/_test/` endpoints need no token (§5).

## Callers and tokens (§5)

- L070 §5 "Every endpoint except `/health` and the `/_test/` endpoints requires `Authorization: Bearer <token>`."
- L071 §5 "A missing or unknown token is `401 unauthenticated`."
- L072 §5 "A token that is known but not allowed to make the call is `403 forbidden`."
- L073 §5 feed may "publish releases and advisories; flag an advisory exploited" (only).
- L074 §5 scanner may "report scans" (only).
- L075 §5 team may "read its own deployments and their exposures" (GET /deployments/{id} own, GET /exposures own).
- L076 §5 ops may "ask for plans; change deployments; give new tokens; read every deployment, exposure and advisory, and the summary".
- L077 §5 "Another team's deployment is `404 not_found` to a team, not `403`."
- L078 §5 `POST /tokens` (ops) body `{"team_id"|"role", "token", "day"}` → `200 {"token": {"team_id": "t1", "day": 12}}` (D1: `role` is `feed` or `scanner`; answer echoes `role` or `team_id`).
- L079 §5 "The body names exactly one of `role`, `feed` or `scanner`, and `team_id`; anything else is `422 validation_failed`." (D1: both or neither of role/team_id → 422; role other than feed/scanner → 422)
- L080 §5 "An unknown team is `404 not_found`."
- L081 §5 "A token that any caller holds or has held is `409 token_taken`." (incl. ops token, reset tokens, earlier rotated-out tokens)
- L082 §5 "From then on the caller's old token is unknown and the new one acts as that caller." (old → 401)
- L083 §5 "The answer does not repeat the token."

## Releases (§6)

- L090 §6 `POST /releases` (feed) `{"package","version","day"}` → `201 {"release": {"package","version","day"}}`.
- L091 §6 "A package exists once it has a release."
- L092 §6 "Releasing a package and version that are already released is `409 already_released`."
- L093 §6/§3 Releases may arrive in any version order; "newer"/"oldest newer" use version order, not publication order.

## Advisories (§7)

- L100 §7 `POST /advisories` (feed) body `advisory_id, package, ranges, severity, likelihood, day`.
- L101 §7 "`ranges` holds 1 to 10 ranges."
- L102 §7 "`severity` is an integer from 0 to 100 and `likelihood` an integer from 0 to 1,000 (per mille)."
- L103 §7 "The package need not have a release yet."
- L104 §7 "A known `advisory_id` is `409 already_exists`."
- L105 §7 Accepted: `201 {"advisory": {advisory_id, package, ranges, severity, likelihood, "published_day": <day>, "exploited_day": null}}`.
- L106 §7 `POST /advisories/{advisory_id}/exploited` (feed) `{"day": 9}` → `200 {"advisory": {..., "exploited_day": 9}}`.
- L107 §7 "An advisory already flagged is `409 already_exploited`."
- L108 §7 "`GET /advisories/{advisory_id}` (ops) returns `{"advisory": {...}}`." (unknown → 404)
- L109 §9 Publishing an advisory opens exposures on its `day` for every deployment currently running an affected version.

## Deployments and scans (§8)

- L110 §8 `POST /deployments/{deployment_id}/scans` (scanner) `{"day", "packages": [{"package","version"}]}` → `200 {"deployment": {...}}`.
- L111 §8 "The list replaces everything the deployment runs; an empty list means it runs nothing."
- L112 §8 "A package listed twice is `422 validation_failed`."
- L113 §8 "A package and version that have not been released is `409 unknown_release`."
- L114 §8 `GET /deployments/{id}` (team own, ops) → `{"deployment": {deployment_id, team_id, criticality, windows, packages, last_scan_day}}`.
- L115 §8 "`packages` is in package order." (string order)
- L116 §8 "`last_scan_day` is `null` before the first scan."
- L117 §8 `POST /deployments/{id}/changes` (ops) `{"day", "criticality"?, "windows"?}` → `200 {"deployment": {...}}`.
- L118 §8 "A change carries `day` and at least one of `criticality` and `windows`, each as in §4." (neither → 422; windows validated like reset)
- L119 §8 "From the change's `day` on, the deployment has the new values: its record, its weights (§11) and the plans asked for after the change (§10) use them."
- L120 §8 "A change does not move the fix-by day of an exposure already open."
- L121 D2 `windows` in records are returned in ascending order.

## Exposures (§9)

- L130 §9 "An exposure is one deployment exposed to one advisory (§1, rule 2)."
- L131 §9 "It opens on the day rule 2 starts to hold, through a scan or through the advisory's publication, and closes on the day it stops holding."
- L132 §9 "An exposure that closes and later holds again is a new exposure." (new opened_day, new fix_by)
- L133 §9 A rescan that keeps the deployment inside a range (same or other affected version) keeps the exposure open with its original opened_day/fix_by; `version` shows the current version (D4).
- L134 §9 Exposure record: `deployment_id, advisory_id, package, version, opened_day, fix_by, exploited, overdue`.
- L135 §9 "`version` is the version the deployment runs."
- L136 §9 "`fix_by = opened_day + 7` for `severity` 90 or more, `+ 30` for 70 to 89, `+ 90` for 40 to 69 and `+ 180` below 40."
- L137 §9 "`exploited` is true once the advisory has an `exploited_day`."
- L138 §9 "`overdue` is true when the highest accepted `day` is greater than `fix_by`."
- L139 §9 "`GET /exposures` returns `{"exposures": [...], "has_more": bool}`: the open exposures in `deployment_id` order, then `advisory_id`."
- L140 §9 "A team sees only its own deployments' exposures; ops sees all."
- L141 §9 Query `deployment_id` "(only that deployment's)".
- L142 §9 `limit` "(1 to 500, default 100)".
- L143 §9 `after` "(`<deployment_id>/<advisory_id>`: the list continues with the exposures that sort after it)" (the named pair need not exist).
- L144 §9 "A `deployment_id` that is unknown, or is another team's to a team, is `404 not_found`."
- L145 §9 "A `limit` outside its range or an `after` that is not two ids joined by `/` is `422 validation_failed`." (non-integer limit → 422; unknown query parameter → 422, D5)
- L146 §9 `has_more` true exactly when more exposures follow the returned page.

## Plans (§10)

- L150 §10 `POST /plans` (ops) `{"day","slots"}` → `201 {"plan": {"day","slots","upgrades": [{"deployment_id","package","version"}]}}`.
- L151 §10 "`slots` is an integer from 0 to 1,000."
- L152 §10 "The plan follows rules 3 and 4 of §1." (L003–L008)
- L153 §10 "There is one plan per day: asking for a plan for a day that already has one is `409 already_planned`."
- L154 §10 "An upgrade closes an exposure when the advisory's ranges do not contain the upgrade's version."
- L155 §10 "A plan changes nothing a deployment runs (§1, rule 1)."
- L156 §10/§8 Plans use criticality/windows in force on the plan's day (changes up to and including that day).

## Risk, summary, loss (§11)

- L160 §11 "weight = criticality × severity × (10 if the advisory's exploited_day ≤ d else 1) × (5 if d > fix_by else 1)".
- L161 §11 "with the criticality the deployment has on day `d` (§8)."
- L162 §11 "`GET /summary` (ops) returns the fleet as of the highest accepted `day`": `{"day","open_exposures","overdue","exploited_open","risk"}`.
- L163 §11 "`exploited_open` counts open exposures whose `exploited` is true."
- L164 §11 "`risk` is the sum of the weights of the open exposures on that day."
- L165 §11 Loss is "the sum, over its days, of the weights of the exposures that hold once that day's plan has been carried out." (objective for the planner; not an endpoint)

## Retries (§12)

- L170 §12 `POST /releases`, `/advisories`, `/advisories/{id}/exploited`, `/deployments/{id}/scans`, `/deployments/{id}/changes`, `/tokens`, `/plans` "require an `Idempotency-Key` header of 1 to 200 characters; a missing or invalid one is `422 validation_failed`."
- L171 §12 "Keys are scoped to the caller, not to its token: a caller keeps its keys when it gets a new token." (two different callers may use the same key independently)
- L172 §12 "Repeating a request with the same key and the same body returns the first response again, status and body, and changes nothing"
- L173 §12 "That includes a first response that was a refusal." (e.g. a 409 already_released / 409 stale_time / 422 body error stored and replayed — subject to check order L055: errors before the key stage are not stored, D6)
- L174 §12 "The same key with a different body or on a different path is `409 idempotency_key_reuse`."
- L175 §12 "A repeat is recognised before the `stale_time` check, so a retry of an earlier request still returns its response."
- L176 §12 "A repeat is recognised after a restart of the container (§2)."
- L177 §12/§2 Concurrent duplicates of the same key+body produce one effect and identical responses.

## State transfer (§13)

- L180 §13 "`GET /_test/export` returns a JSON document from which `POST /_test/import` restores the service"
- L181 §13 Export covers "the teams, deployments and tokens of the reset, every release, advisory, scan, change, new token, exposure and plan, the highest accepted `day`, and the completed responses of §12."
- L182 §13 "A successful import returns `204`."
- L183 §13 "After an import, the service behaves as the exporting one would have." (incl. idempotent replays, stale_time, token_taken, already_planned, closed-exposure history)
- L184 §13 "The format of the document is the service's own."
- L185 §13 "An import of a document the service did not produce is `422 validation_failed` and changes nothing."
- L186 §13/§2 Imported state is durable across restart.

## Starting policy and objective (§14)

- L190 §14 Starting policy (baseline, not required): candidates = open exposures on deployments whose windows include the day and which some newer released version would close; rank by weight on that day desc, tie lower deployment_id then lower advisory_id; for each, if no upgrade yet for that deployment+package, add one to "the oldest released version newer than the one the deployment runs that lies outside every range of that advisory"; stop at `slots` or end of list.
- L191 §14 "A service that plans better than this policy ends the same quarter with a lower one." (objective: minimise §11 loss without breaking L003–L008)

---

# Stage 2 additions (spec `stage-2.md`)

## Ecosystems

- L200 "Every package belongs to an **ecosystem**: `plain`, `wren`, `heron` or `crane`."
- L201 "A package is its ecosystem and its name together: `libz` in `wren` and `libz` in `crane` are two packages, each with its own releases and advisories. A deployment may run both."
- L202 "A release, an advisory and each entry of a scan's `packages` may carry `"ecosystem"`. Without it, the package is in `plain`."
- L203 "Any other value is `422 validation_failed`." (incl. null, non-string, wrong case — D17)
- L204 "Wherever §1-§14 speak of a package, they mean a package in its ecosystem." (already_released, unknown_release, "listed twice" in a scan, one upgrade per deployment+package, advisory matching, exposures — all keyed by (ecosystem, package))
- L205 "Every record that names a package carries its ecosystem beside it" — release, advisory, deployment `packages` entries, exposure, plan upgrade; `plain` too (D18).
- L206 "A deployment's `packages` are in order of ecosystem name, then package name, each compared as a string (§3)."
- L207 "`GET /exposures` takes one more optional query parameter, `ecosystem`: only the exposures of packages in that ecosystem." (combines with deployment_id, limit, after)
- L208 `GET /exposures?ecosystem=` "Any other value is `422 validation_failed`." (empty value too; 404 for deployment_id still first, D12/D19)

## Versions

- L210 "Each ecosystem has its own version text and its own order"
- L211 "Where a version is expected (a release, a range, a scan), text that is not a version of the package's ecosystem, or is longer than 64 characters, is `422 validation_failed`." (also yank `version`; non-ASCII → 422)
- L212 "A range's bounds are in its advisory's ecosystem." (and `introduced` older than `fixed` in that order; same version → 422)
- L213 "Two versions are **the same version** when neither is older than the other, even when they are written differently."
- L214 "Every rule that compares versions uses this order, and every rule about a released version means the same version, not the same text." (releasing `2.0.0` after `2.0` in heron → 409 already_released; scan of `0!2.0` when `2.0` is released is accepted; yank of `2.0.0` names `2.0`)
- L215 "Records keep a version as the request that gave it wrote it: a release as released, ranges as published, a deployment's `packages` and an exposure's `version` as the latest scan wrote them, and an upgrade as the plan wrote it." (a rescan with the same version written differently updates the text, exposure continues — D4)
- L216 "a **number** is a non-negative integer written in decimal with at most 9 digits and no leading zero (`0` itself is allowed)."
- L217 "Strings compare character by character as in §3."
### plain
- L220 plain: "As §3: `MAJOR.MINOR.PATCH`, three numbers separated by dots, compared component by component."
### wren
- L221 wren: "`MAJOR.MINOR.PATCH`, optionally followed by `-` and a pre-release, optionally followed by `+` and build metadata: `1.4.0`, `1.4.0-rc.2`, `1.4.0+exp.7`, `1.4.0-rc.2+exp.7`."
- L222 wren: "`MAJOR`, `MINOR` and `PATCH` are numbers."
- L223 wren: "A pre-release and build metadata are each one or more identifiers separated by dots. An identifier is one or more of the characters `0-9`, `A-Z`, `a-z` and `-`." (empty identifier, `1.0.0-`, `1.0.0+`, `1.0.0-a..b` → 422)
- L224 wren: "A pre-release identifier made only of digits is numeric and must be a number. Any other identifier is alphanumeric." (`1.0.0-01` → 422; `1.0.0+01` valid; `1.0.0-0a` alphanumeric)
- L225 wren order 1: "`MAJOR.MINOR.PATCH`, as in `plain`."
- L226 wren order 2: "A version without a pre-release is newer than one with a pre-release."
- L227 wren order 3: "Two pre-releases compare identifier by identifier from the left, at the first pair that differs: two numeric identifiers as numbers, two alphanumeric identifiers as strings, and a numeric identifier is newer than an alphanumeric one."
- L228 wren order 3b: "A pre-release whose identifiers are all equal to the first identifiers of a longer one is older than it."
- L229 wren order 4: "Build metadata is ignored." (`1.0.0+a` and `1.0.0+b` and `1.0.0` are the same version)
### heron
- L230 heron: "An optional epoch and `!`, then a release, then at most one suffix: `2.0`, `1.4.2`, `1!0.3`, `2.0rc1`, `2.0.post3`, `3.1.dev0`."
- L231 heron: "The epoch is a number. A version without one has epoch 0."
- L232 heron: "The release is one to five numbers separated by dots." (6 numbers → 422)
- L233 heron: "The suffix is one of `a`, `b` or `rc` followed by a number, or `.post` or `.dev` followed by a number. Nothing else may follow the release." (`2.0.rc1`, `2.0post1`, `2.0rc`, `2.0a01`, `2.0rc1.post1` → 422)
- L234 heron order 1: "The epoch, as a number."
- L235 heron order 2: "The release, component by component as numbers, the shorter one taken as followed by zeros." (`1.0` == `1.0.0` == `0!1`)
- L236 heron order 3: "The suffix: `.dev` is older than `a`, which is older than `b`, then `rc`, then no suffix, then `.post`."
- L237 heron order 4: "Two suffixes of the same kind, by their number."
### crane
- L240 crane: "An optional epoch and `:`, then an upstream part, then optionally `-` and a revision: `1.2`, `1.2-3`, `2:0.9~rc1-1`, `1.10+dfsg.1`."
- L241 crane: "The epoch is a number. A version without one has epoch 0."
- L242 crane: "The upstream part starts with a digit. The upstream part and the revision are each one or more of the characters `0-9`, `A-Z`, `a-z`, `.`, `+` and `~`. A run of digits in either is at most 9 digits long and may have leading zeros." (`-` only as the one separator; `1-2-3`, `a1`, `1.0-`, 10-digit run → 422)
- L243 crane: "A version without a revision has revision `0`." (`1.0` == `1.0-0` == `0:1.0`)
- L244 crane order: "Two `crane` versions compare by the epoch, as a number, then the upstream parts, then the revisions. Two parts compare by splitting each, from the left, into alternating runs: a run of characters that are not digits (perhaps empty), then a run of digits (perhaps empty), and so on to the end."
- L245 crane runs: "Two digit runs compare as numbers; an empty run is 0. Two non-digit runs compare character by character. In this order, `~` is older than the end of a run, which is older than any letter; letters are older than `.`, which is older than `+`. Letters compare as strings." (`1.0~rc1` < `1.0`; `1.0` < `1.0a` < `1.0.1`... `1.0+x` > `1.0.x`; `01` == `1`)

## Plans (slots)

- L250 "In a plan, the upgrades of one `wren`, `heron` or `crane` package to the same version take one slot together, on however many deployments."
- L251 "Each upgrade of a `plain` package takes a slot of its own."
- L252 Rule 3: "A plan's upgrades take at most `slots` slots, with at most one upgrade per deployment and package." (slots=0 → no upgrades)
- L253 Rule 4: "A plan's upgrades take fewer than `slots` slots only when no further upgrade allowed by 3 would close an open exposure."
- L254 Example: "Upgrades of `heron libz` to `2.0` on `d1`, `d2` and `d3` take one slot; an upgrade of `heron libz` to `2.1` on `d4` takes a second, and one of `crane libz` to `2.0` a third."
- L255 Plan upgrade record: `{"deployment_id", "ecosystem", "package", "version"}`; version names the release as it was released (D20).

## Yanked releases

- L260 `POST /yanks` (feed) `{"ecosystem"?, "package", "version", "day"}` → `200 {"yank": {"ecosystem", "package", "version", "day"}}`.
- L261 "`ecosystem` is optional, as for a release; `version` names a released version, and the answer names that release as it was released." (request `2.0.0`, released `2.0` → answer `2.0`)
- L262 "A version that has not been released is `409 unknown_release`"
- L263 "a release already yanked is `409 already_yanked`." (also when written differently)
- L264 "A yank takes an `Idempotency-Key` as in §12." (required; replay; reuse → 409)
- L265 "From the yank on, no plan upgrades to the yanked release: rule 3 of §1 allows only released versions that are not yanked."
- L266 "A scan may still report a yanked release." (no unknown_release; exposures computed normally)
- L267 Only feed may yank: scanner/team/ops → 403; no token → 401. Version invalid for the ecosystem → 422. Stale day → 409 stale_time.

## Freezes

- L270 `POST /freezes` "team (own deployments), ops" `{"deployment_id", "from", "until", "day"}` → `201 {"freeze": {"deployment_id", "from", "until", "day"}}`.
- L271 "`from` is a day, at least `day`; `until` is a day, at least `from`." (else 422)
- L272 "An unknown deployment, or another team's to a team, is `404 not_found`." (feed/scanner → 403)
- L273 "A freeze takes an `Idempotency-Key` as in §12."
- L274 "A deployment is frozen on every day from `from` to `until` of each of its freezes." (inclusive; freezes accumulate)
- L275 "On a day it is frozen, a plan has no upgrade of it, whatever its windows (rule 3 of §1)." (rule 4 then ignores it)

## Upgrades (import of a stage-1 export)

- L280 "`POST /_test/import` also accepts a document exported by the stage-1 service."
- L281 "Every package in it is in `plain`, and the quarter continues from where the export left it." (day, exposures with opened_day/fix_by, plans/already_planned, tokens/token_taken, keys)
- L282 "A response completed before the export is repeated exactly as it was." (stored stage-1 bodies replayed byte-for-byte equal JSON, without `ecosystem`)
- L283 Export/import of stage 2 state covers yanks and freezes too (§13 "behaves as the exporting one would have"); a document neither service produced → 422, changes nothing.

## Dashboard

- L290 "`GET /dashboard` serves a page for the operations team and needs no token."
- L291 "It is served by the service itself and loads nothing from any other host." (inline CSS/JS only)
- L292 "The page must expose the `data-testid` attributes below."
- L293 `dashboard-token`: "Text input for the ops token"
- L294 `dashboard-open`: "Button. Reads the fleet with the token in `dashboard-token` and shows it"
- L295 `dashboard-refresh`: "Button. Reads the fleet again, keeping the token and the ecosystem filter"
- L296 `dashboard-error`: "Visible, with a message, when the token is not the ops token. No part of the fleet is shown with it. Absent or hidden otherwise" (team/feed/scanner token → error; unknown → error; previously shown fleet hidden)
- L297 `summary-day`, `summary-open-exposures`, `summary-overdue`, `summary-exploited-open`, `summary-risk`: "The five fields of `GET /summary`, each as a plain decimal integer"
- L298 `exposures-ecosystem`: "`select` with five options, whose values are the empty string (every ecosystem) and the four ecosystems. Choosing one shows the matching exposures"
- L299 `exposures`: "Container. Its children are the exposure rows: the first 50 exposures of `GET /exposures` in the chosen ecosystem, in that order" (no header/other children)
- L300 `exposure-{deployment_id}/{advisory_id}`: "One exposure's row"
- L301 `…-package`: "The ecosystem and the package, as `heron libz`"
- L302 `…-version`: "The exposure's `version`" (as the scan wrote it)
- L303 `…-due`: "The exposure's `fix_by`, as a plain decimal integer"
- L304 `…-state`: "`exploited` when the exposure is exploited, else `overdue` when it is overdue, else `open`"
- L305 "Before `dashboard-open` succeeds, no `summary-*` or `exposure-*` element is visible."

## Starting policy (baseline; PLANNER_POLICY=starting)

- L310 "The policy of §14 applies, with every package in its ecosystem, every version compared in that ecosystem's order, slots counted as in "Plans", no deployment frozen on the plan's day and no yanked release."
- L311 "The version an upgrade moves to is the oldest that closes the exposure and leaves the plan's upgrades taking at most `slots` slots"
- L312 "an exposure that no such version closes is passed over, and the walk goes on to the end of the list."
- L313 "The upgrade it adds names the release as it was released."
- L314 Objective: the default policy must have a lower quarter loss than this policy on world_2 quarters, without breaking L003-L008/L250-L275.

---

# Stage 3 (`stage-3.md`): dependencies and reading the past

Stage 3 changes: rule 3 of §1 (L003-L007, L250-L253) gains L420-L422; rule 4 (L008, L253) is
**replaced** by L423; §11 `GET /summary` (L162) and §9 `GET /exposures` (L130s) gain `as_of`;
§8 `GET /deployments/{id}` gains `as_of`; import (L280-L283) gains the stage-2 document; the
starting policy (L190, L310-L313) is changed by L470-L475. Decisions D30 on.

## Requirements on releases

- L400 "A release may carry `"requires"`: a list of up to 10 requirements" (0-10 entries; 11 or more, or not a list, or `null` → 422, D30)
- L401 "each naming another package of the same ecosystem and a range of its versions": entry `{"package": <name>, "range": {"introduced", "fixed"}}`; a missing field, an unnamed field (incl. `ecosystem`), a bad package name → 422 (D30)
- L402 "A release without `requires` requires nothing."
- L403 "Ranges are as in §3, in the ecosystem's order ("Versions")." (bounds: version text of the release's ecosystem, ≤ 64 chars, both keys present per D3, `introduced` older than `fixed` when both are versions; else 422)
- L404 "A requirement names a package other than the release's own" (own name → 422)
- L405 "at most once per release" (same package twice → 422)
- L406 "The package it names need not have a release yet." (unknown required package is accepted, 201)
- L407 "The release record always shows `requires`, `[]` when there is none." (in the `201` response and its §12 replay; entries in request order, bounds as written, D30)
- L408 "A package **requires** another on a deployment when the release of the version the deployment runs lists it." (the release that is the same version, D31; yanked releases still count)
- L409 "The requirement **holds** when the deployment runs the required package at a version inside the requirement's range." (required package not run → does not hold)

## Top-level packages and `via`

- L410 "A package a deployment runs is **top-level** when no other package the deployment runs requires it." (whether or not the requirement holds, D32)
- L411 "Every exposure gains `via`" (every row of `GET /exposures`, with or without `as_of`, any caller)
- L412 "the top-level packages from which the exposure's package can be reached by following requirements between packages the deployment runs" (transitive, edges only between packages the deployment runs)
- L413 "including the package itself when it is top-level."
- L414 "Each is named by its package name, in package order, without repeats" (names only, no ecosystem; sorted as strings)
- L415 "the list is empty when no top-level package reaches it." (e.g. a requirement cycle with no top-level package above it → `[]`)
- L416 `via` follows the deployment's latest scan: a new scan recomputes it (L001).

## Plans (rules 3 and 4 changed)

- L420 Rule 3 (all earlier parts kept: windows, freezes, yanks, released newer version, one per deployment+package, at most `slots` slots per L250-L253): "After a deployment's upgrades in a plan are carried out together, every requirement of an upgraded package holds" (the requirements listed by the release of the upgraded-to version hold on the deployment's post-plan packages)
- L421 "and so does every requirement on an upgraded package." (every package the deployment runs after the plan whose release lists an upgraded package must have it in range)
- L422 "A deployment's upgrades on one day are carried out at the same time." (rule 3 is checked on the combined result, not one upgrade at a time)
- L423 Rule 4 replaced: "A plan's upgrades take fewer than `slots` slots only when no set of upgrades of one deployment, which rule 3 allows to be added to the plan together, would close an open exposure." (a set may include upgrades that close nothing, such as clients; oracle is world_3 `World.closing`)
- L424 Worked example (spec "Plans"): deployment runs `libz`, `api`, `worker` at `1.0.0`; both clients' 1.0.0 require `libz` below `1.1.0`; advisory covers `libz` below `1.1.0`; `api 2.0.0` requires `libz >= 1.1.0`; `worker 2.0.0` requires `libz [1.1.0, 2.0.0)`; `libz 1.1.0` and `2.0.0` released. Three slots, deployment in window: the plan must close the exposure (api→2.0.0, worker→2.0.0, libz→1.1.0). `libz 2.0.0` breaks the worker. Two slots (plain packages, one slot each): no set fits, the exposure may stay open.
- L425 Rule 3 forbids upgrading a package alone when the running dependants' requirements on it would break (e.g. `libz` → `1.1.0` alone above while `api 1.0.0` requires it below `1.1.0`).
- L426 A requirement of a non-upgraded package on a non-upgraded package does not constrain the plan (only requirements of or on an upgraded package).

## Reading the past (`as_of`)

- L430 "`GET /exposures` and `GET /summary` accept an `as_of` query parameter: a day, an integer from 0 to the highest accepted `day`."
- L431 "Anything else is `422 validation_failed`" (above the highest day, negative, non-digits, empty, repeated → 422, D33)
- L432 "checked after `limit` and `after`." (and after the `deployment_id` 404 of D12/D19; a request bad in both `limit` and `as_of` fails on `limit`)
- L433 "With `as_of`, the response shows the fleet as it stood at the end of that day, after every request whose `day` was at most `as_of`, and nothing later" (D35)
- L434 "The exposures are those open at the end of that day, with the `version` and `via` they had then." (`opened_day`, `fix_by` as they were; exposures opened later are absent; exposures closed later are present)
- L435 "`exploited` is whether the advisory's `exploited_day` is at most `as_of`"
- L436 "and `overdue` whether `as_of` is greater than `fix_by`."
- L437 "The summary's `day` is `as_of`, and its counts and `risk` are worked out from those exposures with weights on that day (§11)." (criticality in force on day `as_of`)
- L438 "Every other query parameter of `GET /exposures` applies as without `as_of`." (`deployment_id`, `ecosystem`, `limit`, `after`, team visibility, order)
- L439 "`GET /deployments/{deployment_id}` accepts `as_of` too, with the same rule" (0..highest day else 422; token, permission, path-id 404 first)
- L440 "and shows the deployment as it stood at the end of that day: the criticality and windows it had then"
- L441 "what its latest scan up to that day reported, and that scan's `day` as `last_scan_day` (`null` when there was none)." (`packages` empty and `last_scan_day` null before the first scan)
- L442 Without `as_of`, every endpoint answers exactly as in stage 2 (plus `via`, `requires`).
- L443 `as_of` equal to the highest accepted day answers the current state.
- L444 Reads of the past survive a restart (log replay) and are within the 1 s request limit at full data volume (L025-L029).

## Upgrades (import of a stage-2 export)

- L450 "`POST /_test/import` also accepts a document exported by the stage-2 service." (the stage-1 document stays accepted, L280; D34)
- L451 "Its releases require nothing" (release records then show `requires: []`)
- L452 "every package keeps its ecosystem, and the quarter continues from where the export left it." (day, exposures with `opened_day`/`fix_by`, plans, yanks, freezes, tokens, keys)
- L453 "A response completed before the export is repeated exactly as it was." (stored stage-2 bodies replayed exactly: a release body without `requires`)
- L454 "After such an import, `as_of` must also be at least the highest `day` the document records; earlier is `422 validation_failed`."
- L455 A stage-3 export imported into a stage-3 service restores the whole history: every `as_of` the exporting service answered is answered the same (§13 "behaves as the exporting one would have", D34).

## Starting policy (baseline; PLANNER_POLICY=starting)

- L470 "The policy of §14 applies, with one change: an upgrade is added only when rule 3 allows it to be added to the plan"
- L471 "the version it moves to is the oldest that closes the exposure and that rule 3 allows."
- L472 "An exposure that no such version closes is passed over."
- L473 "When a walk adds an upgrade, walk the list again."
- L474 "When a walk adds nothing, take the first exposure on the list that a set of upgrades of its deployment, which rule 3 allows to be added to the plan together, would close; add such a set with the fewest upgrades and walk again."
- L475 "Stop when there is none."
- L476 Objective: the default policy's quarter loss (§11) on world_3 quarters (all profiles: `standard`, `shared`, `staggered`) is lower than this policy's, without breaking L003-L007, L250-L275, L420-L426, and every plan answers within 1 s.
- L477 world_3 `audit` (exposures with `via`, summaries, deployments, and reads of the past) passes on every generated quarter: a misreport scores the quarter 0.

---

# Stage 4 (L500 on)

Source: `challenges/exposure/spec/stage-4.md`. "The requirements of stages 1 to 3 continue to
apply, with the changes below." Lines L001-L477 above still apply except where marked
superseded here:

- **L009** (fix-by never changes) is **superseded by L536**: fix_by follows the advisory's severity on the day read.
- **L032** (stale_time) is **narrowed by L540** for scans only; every other request keeps it (L541).
- **L002 / L131 / L132 / L133** are **restated by moment** (L530-L535).
- **L137 / L435** `exploited` uses the advisory's current `exploited_day`, which a late flag may set to an earlier `since` (L522).
- **L138 / L436 / L160** `overdue` and weight are changed for accepted exposures (L564-L566).
- **L441** `last_scan_day` is restated by L543.
- **L470-L475** starting policy gains L580.
- **L451-L454** import gains the stage-3 document (L590-L594).
Interpretations are recorded in `DECISIONS.md` from D42.

## Amendments and withdrawals

- L500 `POST /advisories/{advisory_id}/amendments` (feed) with `{"day", "ranges"?, "severity"?}` → `200 {"advisory": {...}}`.
- L501 "An amendment carries `day` and at least one of `ranges` and `severity`" (neither → 422 validation_failed; any other field → 422, §4).
- L502 `ranges` and `severity` "each as in §7" (1-10 ranges, §3 range rules in the advisory's ecosystem order; severity integer 0-100; else 422).
- L503 "From then on, the advisory has the new values." (a field not given keeps its value; exposures are re-evaluated at the amendment's moment, L531)
- L504 `POST /advisories/{advisory_id}/withdrawal` (feed) with `{"day"}` → `200 {"advisory": {...}}`. "A withdrawal carries `day` only." (any other field → 422)
- L505 "From then on, the advisory exposes nothing." (every exposure to it closes at the withdrawal's moment; no new one opens)
- L506 "Both take an `Idempotency-Key` as in §12." (missing/invalid key → 422; retry replays; same key other body/path → 409 idempotency_key_reuse)
- L507 "Amending, withdrawing or flagging (§7) a withdrawn advisory is `409 withdrawn`."
- L508 Unknown advisory id in the path → 404 not_found (§4); non-feed caller → 403; no/unknown token → 401 (§5). Check order L055 (D42).
- L509 Both are state-changing requests with `day`: §3 stale_time applies (L541); a 200 raises the highest accepted day.
- L510 "The advisory record shows its current `ranges` and `severity`" (POST /advisories reply, amendments/withdrawal/exploited replies, GET /advisories/{id}).
- L511 The record "always carries `amended_day` (the day of its last amendment, or `null`)" (also in the POST /advisories 201 response).
- L512 The record always carries "`withdrawn_day` (or `null`)".
- L513 GET /advisories/{id} of a withdrawn advisory still answers 200 with its record (D43).

## Exploits found late

- L520 `POST /advisories/{advisory_id}/exploited` body may carry `since`: "the day from which the advisory has been exploited, an integer from 0 to the flag's `day`."
- L521 "Anything else is `422 validation_failed`." (null, bool, float, string, negative, > day)
- L522 "A `since` earlier than the advisory's `published_day` is `409 before_publication`."
- L523 "The advisory's `exploited_day` becomes `since`; without it, the flag's `day`, as in §7."
- L524 Already flagged → 409 already_exploited (§7), withdrawn → 409 withdrawn (L507); order among the state refusals per D44.
- L525 `exploited` on any day read (now, `as_of`) is `exploited_day <= day read`: a late flag makes earlier days read as exploited ("Reading the past shows each day as it is known now"), and raises their weight in `risk`.

## Exposures over time (rule 2, §9 and rule 5 restated by moment)

- L530 "Requests are ordered by `day`, and requests with the same `day` by the order the service accepted them." (a moment = (day, acceptance order))
- L531 "A deployment runs, at a moment, what its last scan up to that moment reported."
- L532 "An advisory has, at a moment, the `ranges` and `severity` of its last amendment up to that moment, or those it was published with."
- L533 An advisory "covers nothing before its publication or after its withdrawal."
- L534 "An exposure of a deployment to an advisory runs from the moment rule 2 starts to hold until the moment it stops." (an amendment can open or close exposures; a withdrawal closes them; a scan opens/closes; continuing across moments keeps the same exposure, D4)
- L535 "Its `opened_day` is the day of its first moment." (an exposure that stops and later holds again is a new exposure, L132; one that starts and stops at moments of the same day is never open at the end of that day, D8)
- L536 Rule 5: "an exposure's `fix_by` is its `opened_day` plus the days §9 gives for the advisory's `severity` on the day read: the highest accepted `day`, or `as_of`." (severity at the end of that day; with `known`, as known then)
- L537 "An open exposure is one that holds now." (GET /exposures without as_of, summary, plans, acceptances' not_exposed)
- L538 "Reading the past" shows each day as it is known now, including what a late scan received afterwards says about it." (as_of reads change after a late scan/late flag; no stale cache)
- L539 `version`, `via` of an exposure on a day read follow the deployment's last scan up to the end of that day by moment order (L531).

## Late scans

- L540 "A scan's `day` may be up to 14 lower than the highest accepted `day`. Any lower is `409 stale_time`." (day >= highest-14 accepted; highest-15 → 409)
- L541 "Every other request keeps §3's rule." (releases, advisories, amendments, withdrawals, flags, changes, freezes, yanks, tokens, plans, acceptances: lower than highest → 409 stale_time)
- L542 "A scan with a lower `day` than another scan of the same deployment changes what that deployment runs only until the later scan." (GET /deployments now still shows the latest-by-moment scan's packages)
- L543 "`last_scan_day` is the highest `day` among the deployment's scans." (with as_of: among scans with day <= as_of)
- L544 A late scan does not lower the highest accepted day; it is a 200 (raises nothing since its day is below highest). Its release check (409 unknown_release) applies as in §8.
- L545 A late scan rewrites exposures of the days it covers: exposures may open with an earlier `opened_day`, or close earlier, or split (re-derived by moment, L534).

## Reading what was known

- L550 "`GET /exposures` and `GET /summary` also accept `known` together with `as_of`: a day from `as_of` up to the highest accepted `day`."
- L551 "Anything else, or `known` without `as_of`, is `422 validation_failed`, checked after `as_of`." (syntax as D33: plain digits; repeated/empty → 422; known < as_of → 422; known > highest → 422)
- L552 "With `known`, the response shows day `as_of` as the service knew it at the end of day `known`: as if the only requests made were those it accepted before it first accepted a request with a `day` greater than `known`." (a cut in acceptance order; late scans accepted after that point are invisible, as are late flags, amendments, acceptances)
- L553 With `known` the summary's `day` is `as_of`; counts/risk from those exposures with that knowledge (criticality, severity, exploited_day, acceptances as known then).
- L554 `known` equal to the highest accepted day answers the same as `as_of` alone.
- L555 `known` on `GET /deployments/{id}` is an unknown query parameter → 422 (D33/D5, D45).
- L556 Answers with `known` are fixed for good once later-day requests arrive (world_4 audits them after later requests) and survive restarts and export/import.

## Accepted risk

- L560 `POST /acceptances` (team for own deployments, ops) with `{"deployment_id", "advisory_id", "until", "day"}` → `201 {"acceptance": {"deployment_id", "advisory_id", "from": <day>, "until"}}`.
- L561 "`until` is a day, at least `day`." (integer >= day, else 422; ids per §3 else 422; unnamed fields → 422)
- L562 "An unknown deployment, or another team's to a team, is `404 not_found`."
- L563 "An advisory to which the deployment has no open exposure, including an unknown one, is `409 not_exposed`." (open = holds now, L537; a withdrawn advisory → not_exposed)
- L564 "An acceptance is idempotent as in §12." (Idempotency-Key required; replay; reuse 409) and is a state-changing request with stale_time (L541)
- L565 "An exposure is **accepted** on a day when an acceptance of its deployment and advisory has `from` at most that day and `until` at least that day." (by (deployment, advisory) pair, whichever exposure instance)
- L566 "Every exposure record carries `accepted_until`: the highest `until` among the acceptances covering the day read, or `null`." (GET /exposures, with/without as_of/known)
- L567 "On a day it is accepted, an exposure is not `overdue` and its weight (§11) is 0." (summary `overdue` and `risk`; `open_exposures` and `exploited_open` still count it)
- L568 "Rule 4 does not count an exposure accepted on the plan's day." (a plan may leave slots unused rather than close accepted exposures; it may still close them)
- L569 Quarter loss: accepted exposures weigh 0 on days they are accepted.
- L570 A second acceptance of the same pair is allowed while the exposure is open (no duplicate-refusal code in the spec); accepted_until is the max covering until.

## Upgrades that fail

- L575 "A team may fail to carry out an upgrade of a plan. The deployment then runs what it ran before, and the scanner reports a change only when there is one (§8)." (no service change: a plan never alters `packages`, L001; the exposure stays open and later plans may plan it again)

## Upgrades (import of a stage-3 export)

- L590 "`POST /_test/import` also accepts a document exported by the stage-3 service." (stage-1/2 documents stay accepted)
- L591 "Its advisories were never amended or withdrawn" (amended_day/withdrawn_day null), "there are no acceptances" (accepted_until null)
- L592 "and the quarter continues from where the export left it."
- L593 "A response completed before the export is repeated exactly as it was." (stage-3 bodies replay exactly: advisory record without amended_day/withdrawn_day)
- L594 "After such an import, a scan dated before the highest `day` the document records is `409 stale_time`, and `known` must also be at least that day; earlier is `422 validation_failed`." (as_of reads of the stage-3 history still answered; stage-1/2 floors as D34)
- L595 A stage-4 export imported into a stage-4 service restores everything incl. late-scan history, amendments, withdrawals, acceptances, and answers every as_of/known the same (§13).

## Starting policy (baseline; PLANNER_POLICY=starting)

- L580 "The policy of stage 3 applies, with every open exposure accepted on the plan's day left off the list."
- L581 Objective: the default policy's quarter loss on world_4 quarters (profiles standard, shared, staggered, interrupted) is lower than this policy's, without breaking any rule, every plan within 1 s; scored by held.py (a rule break, late answer or misreport scores the quarter 0).
- L582 world_4 `audit` (stage 3 audit incl. `accepted_until`, plus every kept (known, as_of) read) passes on every generated quarter.
