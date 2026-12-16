# Lumen Zero Dark Factory

Lumen Zero is a generic, four-seat BAND Desktop software factory designed to build, verify, and optimize multi-stage software systems autonomously from specification to gated container delivery.

This document and [`mandates/`](./mandates/) contain everything another team needs to stand up the same factory on any track or software specification.

---

## 1. Factory Architecture & Seats

The factory separates **coordination**, **core implementation**, **objective/UI specialization**, and **independent verification** across four dedicated BAND seats, each running in its own Git worktree with strict file ownership and zero shared mutable branches.

| Seat | Handle | Role & File Ownership | Harness & Model | Effort |
|---|---|---|---|---|
| **Lead** | `kimteyley/lead` | Orchestration, requirement ledger (`LEDGER.md`), decision log (`DECISIONS.md`), handoffs, integration merges into `main`, stage tagging. Never writes product code. | Claude Code (`claude-opus-5-5`) | `high` |
| **Builder** | `kimteyley/builder` | Core service implementation (`app/` core, persistence, HTTP API, container packaging, unit tests). Works on `builder/*` branches in `wt/builder`. | Codex (`gpt-6.3-astra`) *(Claude Code `claude-opus-5-5` in Stages 1 & 3)* | `high` |
| **Specialist** | `kimteyley/specialist` | Parallel separable workstreams: UI surfaces, performance/concurrency, and measurable optimization objectives (`app/planner.py`, dashboard, benchmarks). Works on `specialist/*` branches in `wt/specialist`. | Codex (`gpt-6.3-astra`) *(Claude Code `claude-opus-5-5` in Stage 1)* | `high` |
| **Verifier** | `kimteyley/verifier` | Independent black-box acceptance suite (`acceptance/`, `COVERAGE.md`), adversarial fuzzing, review verdicts (`ACCEPT` / `REJECT`), and isolated stage gates. Never edits product code. | Claude Code (`claude-opus-5-5`) | `high` |

### Why Four Seats & Cross-Model Separation

1. **Structural independence beats self-review.** Verifier builds its acceptance suite and independent reference model directly from `LEDGER.md` and the spec *in parallel* with Builder and Specialist — before seeing any implementation code. Every item requires Verifier's reproducible `ACCEPT` before Lead merges it to `main`.
2. **True parallel execution.** While Builder implements core state/API logic, Specialist builds UI or optimization work behind a Lead-defined interface seam (`make_plan(...)`), and Verifier builds the black-box acceptance suite and fuzzers. All three streams progress simultaneously from minute one of each stage.
3. **Cross-model diversity (Codex + Claude Code).** Running implementers on Codex (`gpt-6.3-astra`) and the independent Lead/Verifier on Claude Code (`claude-opus-5-5`) eliminated shared blind spots — and simultaneously split token load across independent provider quota pools so no single 5-hour rate-limit window stalled a stage.
4. **Strict git worktree isolation.** Each seat operates in its own worktree (`/Users/Shared/dark-factory/band-work/wt/<seat>`) off `main`. Seats never touch another seat's files or push to `main`; Lead performs all integration merges only after Verifier's `ACCEPT` on an exact commit SHA.

---

## 2. Shared Band Protocol (Generic)

Every mandate in [`mandates/`](./mandates/) is 100% generic — zero track-specific vocabulary, endpoints, or domain terms — and embeds the following operating protocol:

- **Requirement Ledger & Decisions:** Lead distills the spec into numbered ledger lines (`LEDGER.md`) and resolves ambiguities in `DECISIONS.md` before or during execution. Every delegated handoff carries the full task scope and exact spec text.
- **Read only the current stage:** Seats read only the exact files named in their dispatch and earlier completed stage folders — never searching or listing ahead into future stages.
- **Evidence-based handoffs:** Every "done" or review handoff names the exact commit SHA, commands run, and verbatim output lines.
- **Single heavy-check slot:** On a single developer workstation, concurrent Docker builds or full-volume suites cause CPU contention and artificial timeouts. Seats coordinate via a room-level lock: announce `"running checks"` before starting a heavy container/harness run and `"slot free"` when done; lightweight unit tests and model sweeps run freely in parallel.
- **Per-stage rooms:** Each stage runs in a fresh BAND room (`room-1.json` … `room-4.json`) initialized with a single dispatch message to `@Lead`. No human messages are sent after dispatch.
- **Stage immutability:** Starting Stage `N+1` copies finalized `stage-N/` (without `.git`) into `stage-(N+1)/`. Earlier stage folders are never edited again and are checked with `git diff --stat <prev-final> <rev> -- stage-1 ... stage-N`.

---

## 3. Standing Up the Factory From Scratch

### Prerequisites

- macOS or Linux host with **Docker** (OrbStack or Docker Desktop), **Git**, **Python 3.12+**, and **BAND Desktop** (`band` CLI installed).
- **Claude Code** (`claude`) and **Codex** (`codex`) CLIs authenticated to your model providers (direct accounts or an OpenAI/Anthropic-compatible proxy hub).

### Step 1: Isolated `SEAT_HOME` Environment

Give all seats a clean `HOME` so personal `CLAUDE.md`, `AGENTS.md`, skills, plugins, and MCP servers never leak into judged runs. Create `/path/to/band-factory/bin/seat-env.sh`:

```bash
SEAT_HOME="/path/to/band-factory/seat-home"
export HOME="$SEAT_HOME"
export CODEX_HOME="$SEAT_HOME/.codex"
export CLAUDE_CONFIG_DIR="$SEAT_HOME/.claude"
export ENABLE_CLAUDEAI_MCP_SERVERS=false
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

# Per-seat Git author identity so git log attributes every commit to its seat
case "${JAM_SESSION:-}" in seat-*) SEAT="${JAM_SESSION#seat-}" ;; *) SEAT="lead" ;; esac
SEAT_NAME="$(printf '%s' "$SEAT" | cut -c1 | tr a-z A-Z)$(printf '%s' "$SEAT" | cut -c2-)"
export GIT_AUTHOR_NAME="$SEAT_NAME (Lumen Zero seat)"
export GIT_COMMITTER_NAME="$SEAT_NAME (Lumen Zero seat)"
export GIT_AUTHOR_EMAIL="$SEAT@lumen-zero.invalid"
export GIT_COMMITTER_EMAIL="$SEAT@lumen-zero.invalid"
```

Create lightweight seat launcher wrappers (`claude-seat` and `codex-seat`) that source `seat-env.sh` and exec `claude --model <model> --effort high "$@"` or `codex "$@"`. Disable Codex bundled skills and persistent memory in `$SEAT_HOME/.codex/config.toml`:

```toml
model = "gpt-6.3-astra"
model_reasoning_effort = "high"

[features]
memories = false

[skills.bundled]
enabled = false
```

### Step 2: Workspace & Worktrees

```bash
WORKSPACE=/Users/Shared/dark-factory
mkdir -p "$WORKSPACE/band-work/result" "$WORKSPACE/band-work/checks" "$WORKSPACE/band-work/wt"
git -C "$WORKSPACE/band-work/result" init -b main
git -C "$WORKSPACE/band-work/result" commit --allow-empty -m "Initialize result repository"

for seat in builder specialist verifier; do
  git -C "$WORKSPACE/band-work/result" worktree add --detach "$WORKSPACE/band-work/wt/$seat" main
done
```

### Step 3: Configure the Four Seats in BAND Desktop

Create four local agents in BAND Desktop (`Lead`, `Builder`, `Specialist`, `Verifier`), all with working directory `$WORKSPACE`:
1. **Instructions:** Paste the corresponding file from [`mandates/`](./mandates/) (`lead.md`, `builder.md`, `specialist.md`, `verifier.md`).
2. **Runtime:** Point Claude Code seats (`Lead`, `Verifier`) to `claude-seat` (`bypassPermissions` / no tool confirmation prompts), and Codex seats (`Builder`, `Specialist`) to `codex-seat` (`Never ask` + `Full access`).
3. **Verify hygiene:** Ensure `$SEAT_HOME/.claude/projects/.../memory/` is empty before any judged run.

### Step 4: Dispatch & Gate

For each stage:
1. Create a fresh BAND room with all four seats.
2. Send **one** dispatch message mentioning `@Lead` with the workspace paths, exact stage spec file, simulator path, previous final commit/tag, and gate requirements (`--mode isolated`, immutability of earlier stages, final tag).
3. Do not send any further messages in the room. Wait for Lead to tag `stage-N-final` and post the final report.
4. Stop all agents in the room, export `⋮ → Download → Full transcript` as `room-N.json`, and repeat for the next stage.
5. After the final stage, generate `usage.json`:

```bash
python -m harness usage "$WORKSPACE" \
  --home "$SEAT_HOME/.claude" \
  --home "$SEAT_HOME/.codex" \
  --out "$WORKSPACE/band-work/result/usage.json"
```

---

## 4. Measured Time, Activity, and Model Spend

All figures below come directly from the unchanged room exports (`room-1.json` … `room-4.json`), [`usage.json`](./usage.json), and `git log` on `main`.

### Per-Stage Wall-Clock Time & Room Activity

| Stage | Room File & ID | Seat Split | Active Wall Time | Transcript Events | Conversational Messages (Lead / Builder / Specialist / Verifier) | REJECT / ACCEPT Messages | Human Messages After Dispatch |
|---|---|---|---|---:|---|---:|---:|
| **Stage 1** | [`room-1.json`](./room-1.json) (`1a7fe981`) | 4× Claude Opus 5.5 | 5h 18m (`10:10Z`–`15:28Z` Dec 15) | 1,832 | 83 (`35 / 16 / 16 / 16`) | 6 / 17 | 0* |
| **Stage 2** | [`room-2.json`](./room-2.json) (`8cc82580`) | 2× Opus 5.5 + 2× GPT-6.3-Astra | 1h 49m (`05:23Z`–`07:13Z` Dec 16) | 1,776 | 58 (`25 / 8 / 10 / 15`) | 3 / 17 | 0 |
| **Stage 3** | [`room-3.json`](./room-3.json) (`ea6783c5`) | 3× Opus 5.5 + 1× GPT-6.3-Astra | 6h 21m (`11:28Z`–`17:49Z` Dec 16)† | 2,476 | 79 (`18 / 19 / 20 / 22`) | 6 / 16 | 0 |
| **Stage 4** | [`room-4.json`](./room-4.json) (`ef61b398`) | 2× Opus 5.5 + 2× GPT-6.3-Astra | **1h 21m** (`18:20Z`–`19:41Z` Dec 16) | 2,370 | 76 (`22 / 16 / 24 / 14`) | 8 / 20 | 0 |
| **Total** | 4 per-stage rooms | 16 seat sessions | **14h 49m** | **8,454** | **296 agent** (302 total) | **23 / 70** | **0** |

*\*In `room-1.json`, pasting the Stage 1 dispatch into the desktop composer split the initial prompt across 3 back-to-back chunks within 69 seconds (`10:10:11Z`–`10:11:20Z`) before Lead completed its first turn; zero human messages were sent afterward. Stages 2–4 used `band room send` for a single atomic dispatch message.*
*†Stage 3 wall time includes ~2 hours inside the first container gate where Verifier caught the Docker TCP Nagle keep-alive bug (`D40`), plus one macOS Band UI permission click on Lead's `rm -rf` of temporary handoff drafts (no room message). Once `TCP_NODELAY` landed, Stage 3's full container re-gate dropped from >2 hours to 14 minutes, and all of Stage 4 finished in 1h 21m.*

### Work Distribution Across Seats (`git log` on `main`)

Total commits on `main` across Stages 1–4: **148 commits** (every seat contributed substantially; no single seat carried the repository):
- **Specialist (`Specialist (Lumen Zero seat)`):** 55 commits (37.2%) — Stage 1–4 planners, Stage 2 dashboard UI, rule checkers, loss sweeps, measurements
- **Lead (`Lead (Lumen Zero seat)`):** 45 commits (30.4%) — `LEDGER.md`, `DECISIONS.md` (`D01–D53`), stage scaffolding, integration merges, stage tags
- **Verifier (`Verifier (Lumen Zero seat)`):** 26 commits (17.6%) — independent acceptance suites (`stage-1..4/acceptance/`), `model4.py` bitemporal oracle, `COVERAGE.md`, adversarial latency/fuzz tools
- **Builder (`Builder (Lumen Zero seat)`):** 22 commits (14.9%) — core HTTP service, append-only durability log, bitemporal history, cross-stage export/import, `TCP_NODELAY` fix, container limits proofs

### Token Spend & Estimated API-Equivalent Cost ([`usage.json`](./usage.json))

Generated directly from the isolated `SEAT_HOME` logs (`--exclude` applied only to 4 pre-run setup smoke-test pings in `scratch/`, leaving the exact 16 judged seat sessions):

| Model | Sessions | Input Tokens | Cache Write Tokens | Cache Read Tokens | Output Tokens | Estimated Cost |
|---|---:|---:|---:|---:|---:|---:|
| `claude-opus-5-5` | 11 | 4,044 | 21,458,129 | 300,610,997 | 1,320,706 | **$193.84** *(harness `PRICES`)* |
| `gpt-6.3-astra` | 5 | 1,499,289 | 0 | 132,434,353 | 223,334 | **~$73.90** *(unpriced in harness; est. at `gpt-6.2-astra` rates)* |
| **Total** | **16** | **1,503,333** | **21,458,129** | **433,045,350** | **1,544,040** | **~$267.74** |

- Prompt caching hit rate was **93.3%** on Claude (`300.6M` read vs `21.5M` write) and **98.9%** on Codex (`132.4M` read vs `1.5M` uncached input), keeping a full 4-stage factory build + multi-seed optimization + 965-test container verification under ~$270 API equivalent.
- **Design tradeoff & cost of per-stage rooms:** Splitting into 4 rooms reset seat context between stages (preventing context bloat and enabling quota checks between stages) at the cost of a small cold-start cache write (~$3–5 per stage) as seats read the previous stage's final code. That tradeoff paid for itself multiple times over: when earlier development runs hit 5-hour provider rate limits mid-stage, Band's safety guard prevented auto-redelivery without human input; per-stage rooms plus cross-pool routing (`Claude` + `Factory` + `Codex` pools) eliminated mid-stage quota stalls completely across Stages 1–4.

---

## 5. How the Factory Catches & Recovers From Bad Work

The factory never ships unreviewed code: Verifier writes an independent black-box suite and adversarial probes directly from the spec, and Lead merges only after a reproducible `ACCEPT`. Across Stages 1–4, Verifier issued **23 `REJECT` / defect findings** that materially changed the shipped product before gating. Six representative catches:

1. **Stage 3 Gate REJECT — Docker TCP Nagle + Delayed-ACK Stall (`D40`, commit `26dca76`):**
   - *Caught:* `6a67ce5` passed the isolated harness (`claimed stage: 3`) and 738 container tests, yet Verifier's container `world_3` run hit a 2-hour timeout while local process runs finished in 20 s. Verifier isolated the root cause: `server.py` wrote HTTP headers (`end_headers()`) and body in two separate writes without `TCP_NODELAY`, causing Linux Nagle + delayed ACK to add **44 ms to every keep-alive HTTP request** inside `--cpus 2 --memory 3g` containers (**100 GETs took 4.40 s**).
   - *Fixed & Verified:* Builder set `TCP_NODELAY` on every accepted socket and combined headers + body into a single `sendall` write (`26dca76`). Keep-alive latency dropped **~100×** (`4.40 s → 0.036–0.051 s` for 100 GETs), full Stage 3 `world_3` container quarters dropped from >20 min to **32 s**, and the fix carried forward into Stage 4.
2. **Stage 3 Planner REJECT — Exponential Dependency-Chain Search Blowup (`c6ac06a → bc52d9c`):**
   - *Caught:* Specialist's initial Stage 3 planner passed 63,000 random rule-3/4 plans, but Verifier wrote an adversarial dependency-chain generator (`planner_chain_s3.py`) where a chain of `N` packages needed all `N` upgrades together with `N−1` slots available. At `N=12, V=5`, `make_plan` took **10.985 s** (11× over the 1 s SLA), and realistic `N=5, V=30` took **2.007 s**.
   - *Fixed & Verified:* Specialist grouped equivalent closure targets and memoized failed subsearches (`bc52d9c`). The `N=12` chain dropped from **10.985 s → 0.000 s**, and a full 300-deployment × 29-package × 100-release fleet chain dropped from **8.54 s → 0.032–0.094 s**.
3. **Stage 2 Dashboard Defect — JavaScript `>2^53` Exact Integer Rounding & Trailing-Whitespace Token Guard (`D29`, commits `4d65059`, `35a9c6a`, `0e89f9e`):**
   - *Caught:* Standard `JSON.parse()` in the browser silently rounded integer day/deadline fields above `Number.MAX_SAFE_INTEGER` (`2^53`), and HTTP header trimming risked accepting a trailing-whitespace ops token on the client.
   - *Fixed & Verified:* Specialist added a raw-JSON exact-integer pre-parser and explicit client-side token validation (`35a9c6a`), and Verifier added Playwright Chromium regression tests (`0e89f9e`, 6/6 green) proving exact rendering past `2^53` on both load and refresh.
4. **Stage 1 Core REJECT — Request-Body Validation & Dense-State Performance (`ebe7488 → 2b04b6a → fa7ff60`):**
   - *Caught:* Verifier rejected Builder's initial Stage 1 core on 3 request-body edge cases (400 vs. 422 precedence) and benchmarked dense-state planning at 155,681 open exposures.
   - *Fixed & Verified:* Builder fixed all 3 validation cases (`2b04b6a`) and optimized core plan preparation from **~75 ms → 2–4 ms** at 155k open exposures, keeping full container dense plans at **≤0.161 s**.
5. **Stage 4 Tools REJECT & Stale-Scan Wording Fix (`3a33d0a → 517265d`, `ab436a5 → 8a8c333`):**
   - *Caught:* Verifier caught a `KeyError` in Specialist's Stage 4 model tool that masked a broken-planner rule-3 test (`not_run-rule 3`), plus a `409 stale_time` error message on Builder's Stage 4 core that named the wrong cutoff bound when a Stage 3 import floor applied.
   - *Fixed & Verified:* Specialist fixed the tools without altering the validated planner (`517265d`, 1,494 unit tests passing); Builder fixed new `409` messages while preserving byte-identical replay of already-stored refusals across restart and import (`8a8c333`).
6. **Evidence-Based Policy Discipline (Rejecting Bad Optimizations):**
   - Every policy candidate had to beat the baseline on **fresh, untouched held-out seeds** across profiles without a single rule 3/4 break. In Stage 4, Specialist tested and **discarded** a higher shared-slot credit (`+0.98%` loss) and five retry-guard heuristics that failed to eliminate seed regressions, keeping `D50` clean (`−2.98%` pooled across all 4 profiles, **`−5.27%`** on `interrupted`).

---

## 6. Design Tradeoffs & Known Gaps

- **Zero third-party runtime dependencies:** Building the service on Python 3.12's standard library (`http.server`, `sqlite3`/append-only JSONL, pure-Python planner) kept Docker builds under 5 seconds, peak memory at ~308 MiB under maximum load, and eliminated dependency drift — at the cost of having to catch low-level socket defaults like `TCP_NODELAY` ourselves (which Verifier's container gate caught in Stage 3).
- **HTTP/0.9 edge case (Stage 3–4):** An HTTP/0.9 request (`GET /health\r\n\r\n` with no protocol token) gets an empty reply after the single-write `server.py` optimization; the server stays healthy and HTTP/1.0+1.1 are unaffected.
- **Dashboard whitespace token guard (`D29`):** Browsers trim leading/trailing whitespace on custom request headers per the Fetch spec, so a real ops token with trailing whitespace is rejected client-side rather than silently truncated.
- **Held-quarter scoring:** The judges' held-quarter key is not present locally; all reported Exposure reductions (`−50.5%` to `−77.1%`) were measured against the shipped `world_1.py`–`world_4.py` simulators on fresh generated seeds across all profiles (`standard`, `shared`, `staggered`, `interrupted`).
