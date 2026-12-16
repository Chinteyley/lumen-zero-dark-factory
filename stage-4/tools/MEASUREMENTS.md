# Stage 4 planner measurements

These measurements cover the initial Stage 4 policy at `0facc31`.
See [the HTTP comparison and retry experiments](STAGE4_TRIAL.md)
for the current D50 planner and its independent confirmation seeds.

The Stage 4 default reduced loss on all 12 paired 90-day quarters below.
Across those quarters loss fell **65.92%** in total, from 4,048,385,308
to 1,379,686,029. The [policy trials](POLICY_TRIAL.md) explain why the default
keeps the seven-day forecast and 50% shared-slot discount.

## Policy and scope

The starting policy skips accepted exposures before ranking. It restarts the
ranked walk after a move, trying the oldest feasible closing release. When
singles fail it selects the first closable exposure and a smallest feasible
set of simultaneous moves. The default scores the total estimated risk
removed per slot, subtracting the risk opened by each possible target.
Retaining an accepted exposure costs zero. Closing only accepted exposures
never consumes required capacity. A dependency or a free shared upgrade may
still close an accepted exposure. Neither policy assumes a plan succeeded.
Both use the latest scans available to the service.

Measurements use the planner at `c6aec86` and the model at `3fb5c59` with
the published `world_4.World.play` and its own post-plan loss accounting.
Each pair starts from the same quarter. The simulator decides upgrade
failures, late reports and risk acceptances as the plans progress. The model
rebuilds opening dates after late scans and audits current reads only.
The independent HTTP run uses `world_4.audit` for history and known-day reads.
The timings below cover planner calls only. They exclude service overhead.
The organizers' private quarter scores are unknown.

## Default-size quarters

The simulator checked rules 3 and 4 on 2,160 plans. The slowest planner
call took 130.1 ms. Change compares the mean loss to the starting policy.

### standard

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Starting | 188756047 | 251525573 | 321582000 | 253954540.0 | — |
| Acceptance-aware default | 74712129 | 123953981 | 132248679 | 110304929.7 | -56.57% |

### shared

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Starting | 290200302 | 358072574 | 427395683 | 358556186.3 | — |
| Acceptance-aware default | 67115545 | 112546625 | 146639581 | 108767250.3 | -69.67% |

### staggered

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Starting | 290221206 | 354488785 | 429795911 | 358168634.0 | — |
| Acceptance-aware default | 69799265 | 120913146 | 144312367 | 111674926.0 | -68.82% |

### interrupted

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Starting | 302247618 | 383476436 | 450623173 | 378782409.0 | — |
| Acceptance-aware default | 83223214 | 139827112 | 164394385 | 129148237.0 | -65.90% |

## Largest generated quarters

Seed 541 covers 300 deployments, 20 teams and 180 days per profile.
The generator reserves space for extra releases and advisories in shared,
staggered and interrupted.

The simulator checked 1,440 daily plans. The largest planner time was 241.8 ms.

| Profile | Seed | Starting | Default | Change | Peak |
|---|---:|---:|---:|---:|---:|
| standard | 541 | 1051957708 | 432972270 | -58.84% | 98.3ms |
| shared | 541 | 1375898607 | 370444996 | -73.08% | 205.3ms |
| staggered | 541 | 1502953276 | 378097019 | -74.84% | 241.8ms |
| interrupted | 541 | 1494396597 | 422807972 | -71.71% | 153.9ms |

## Focused checks

All six acceptance tests passed, including 200 randomized comparisons of
interval scoring against direct enumeration. The plain-package checker
passed 500 plans in 20 trials, with 232 plans under capacity. The synthetic
stress test checked input immutability and order independence. Across eight
shapes, the maximum was 141.6 ms on 155,681 exposures. At 180,000 exposures
and ten simultaneous triples, starting took 98.6 ms and default took 130.4 ms.

## Reproduce

Run from `stage-4/` at `0facc31` with the harness Python. Supply `--sim` to the simulator
tools if the directory containing `world_4.py` is in a different location.

```sh
python tools/test_acceptance_planner.py
python tools/stress_planner.py
python tools/check_plan_rules.py --model --trials 20
python tools/check_plan_rules.py --model --quarters 3 --seed 501 --jobs 4
python tools/check_plan_rules.py --model --size largest --quarters 1 --seed 541 --jobs 4
python tools/model_loss.py --seeds 501 --profile interrupted
```

To check the **integrated** Stage 4 service over HTTP, the following starts
two isolated local instances with temporary data directories and audits both.

```sh
python tools/measure_loss.py --local --seeds 501 --profile interrupted
```
