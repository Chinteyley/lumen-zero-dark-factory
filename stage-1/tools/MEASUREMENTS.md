# Planner measurements (Stage 1)

Loss is the quarter's loss of spec §11, summed over the days of the world_1 quarter that each seed
makes. Lower is better. The reference is the starting policy of spec §14 (`PLANNER_POLICY=starting`).

## In-process model (`tools/model_loss.py`, `tools/sweep.py`)

The model is the spec's state plus the real `app/planner.py`. world_1 compares its exposures every
day, so the loss is the same one the simulator counts. Variants set planner module parameters:
`H` is HORIZON, `LIK` is USE_LIKELIHOOD, `NEWEST` is PREFER_NEWEST and `GAP` is GAP_POWER.

```
python stage-1/tools/sweep.py --seeds 1-8 --jobs 7 --variants "H=3" "H=5" "H=7" "H=10" "H=14" "H=7,LIK=0" "H=30,LIK=0"
```

| seed | starting | H=3 | H=5 | H=7 (LIK on) | H=10 | H=14 | **H=7, LIK=0 (default)** | H=30, LIK=0 |
|---|---|---|---|---|---|---|---|---|
| 1 | 71929400 | 37723025 | 37977843 | 38265483 | 38699063 | 38938723 | 38050230 | 38569542 |
| 2 | 71666129 | 34643877 | 34049523 | 33617656 | 34051433 | 34585542 | 32903294 | 34432805 |
| 3 | 79355806 | 35802753 | 35750879 | 35534955 | 36140274 | 36286994 | 35499838 | 37100485 |
| 4 | 65829032 | 34583554 | 33907133 | 34336094 | 34556031 | 34789538 | 34158641 | 35086468 |
| 5 | 69922675 | 28621216 | 28261255 | 28243453 | 28617799 | 29190079 | 27051275 | 28969431 |
| 6 | 60184221 | 25506094 | 25333262 | 25283771 | 25396628 | 25690570 | 25066874 | 26856063 |
| 7 | 80301721 | 38044491 | 38189616 | 38401229 | 38403871 | 39136175 | 37655455 | 39583543 |
| 8 | 59820337 | 30740455 | 30638997 | 31163208 | 32116173 | 32858754 | 30457422 | 32436202 |
| mean | 69876165 | -52.5% | -52.8% | -52.6% | -52.1% | -51.4% | **-53.3%** | -51.2% |

An earlier sweep on seeds 1–6: H=1 gave -51.8%, H=1 with the oldest target on a tie gave -48.7%,
H=30 gave -51.0% and H=30 with GAP=1 gave -42.1%. So the newest target on a tie is kept, and the
wait until the next window is not used.

Hold-out check on seeds 9–20, which were not used to choose the default:
`python stage-1/tools/sweep.py --seeds 9-20 --jobs 7 --variants "H=1" "H=7" "H=7,LIK=0"`.
The means against starting were -50.8%, -51.8% and **-52.7%**. The worst seed for the default was
-41.2%.

At the largest data volume of spec §2 (300 deployments, 600 advisories, 180 days):
`python stage-1/tools/sweep.py --size largest --seeds 1-3 --jobs 6 --variants "H=7" "H=7,LIK=0"`.

| seed | starting | H=7 | **H=7, LIK=0** |
|---|---|---|---|
| 1 | 237703958 | 119763887 | 118094241 |
| 2 | 183097991 | 73998627 | 73019655 |
| 3 | 245860043 | 127427901 | 122446883 |
| mean | 222220664 | -51.8% | **-53.0%** |

The slowest single plan was 30.7 ms at the largest volume, with 6 sweeps running in parallel.

## Model validated against the real service (fresh seeds 101–105)

These seeds were not used to tune anything. The real service is builder/core ebe7488 with this
branch's planner, run on the host as two processes: `PLANNER_POLICY=starting` on port 18081 and the
default on port 18082, each started with `DATA_DIR=... PORT=... python3.12 -m app`. It was measured
with `python stage-1/tools/measure_loss.py --seeds 101-105`. The model column comes from
`python stage-1/tools/sweep.py --seeds 101-105 --variants "H=7"`.

| seed | starting, service | starting, model | default, service | default, model | change |
|---|---|---|---|---|---|
| 101 | 60511049 | 60511049 | 33471276 | 33471276 | -44.7% |
| 102 | 78840320 | 78840320 | 40951244 | 40951244 | -48.1% |
| 103 | 66558863 | 66558863 | 32808681 | 32808681 | -50.7% |
| 104 | 58242202 | 58242202 | 32645517 | 32645517 | -43.9% |
| 105 | 50777632 | 50777632 | 25112205 | 25112205 | -50.5% |
| mean | 62986013 | 62986013 | 32997785 | 32997785 | **-47.6%** |

The service and the model give identical losses for both policies on every seed, and world_1.audit
was clean on all of them. The slowest response the simulator saw from the service was 0.166 s.

The model on fresh seeds 106–110 gave a change of -53.1% (worst seed -46.1%). Across seeds 101–110
the mean change is -50.5%.

## Containers (`tools/measure_loss.py --docker`), seeds 101–110

These seeds were not used to tune anything. The image was built from this branch, with main
97bc6bc merged in. One container ran with `PLANNER_POLICY=starting` and one with the default
policy, each with `--cpus 2 --memory 3g`. Commands: `python -u stage-1/tools/measure_loss.py --docker
--seeds 101`, then `--seeds 102-110` (two runs, because the first 10-seed run hit a 30-minute tool
limit). The model column is the in-process model on the same seeds (`tools/sweep.py`,
`tools/compare_reference.py`).

| seed | starting, container | improved, container | change | equals the model |
|---|---|---|---|---|
| 101 | 60511049 | 33471276 | -44.7% | yes, both |
| 102 | 78840320 | 40951244 | -48.1% | yes, both |
| 103 | 66558863 | 32808681 | -50.7% | yes, both |
| 104 | 58242202 | 32645517 | -43.9% | yes, both |
| 105 | 50777632 | 25112205 | -50.5% | yes, both |
| 106 | 64641994 | 34854627 | -46.1% | yes, both |
| 107 | 62466235 | 30207545 | -51.6% | yes, both |
| 108 | 89762033 | 35734851 | -60.2% | yes, both |
| 109 | 86220043 | 40763304 | -52.7% | yes, both |
| 110 | 61433599 | 29523203 | -51.9% | yes, both |
| mean | 67945397 | 33607245 | **-50.5%** (mean quarter_score 50.0) | |

world_1.audit was clean on all 20 quarters. The slowest response the simulator saw from a
container was 0.307 s (seed 101, improved). Every other response was at most 0.214 s.

## POST /plans through the container at dense states (`tools/time_plan_http.py`)

Same image, one container with `--cpus 2 --memory 3g`, slots=1000, 5 plans per state, nothing
carried out between them. This core is main 97bc6bc, so it does not yet include the builder's
fa7ff60 view caching.

| state | open exposures | improved, slowest / median | starting, slowest / median |
|---|---|---|---|
| 1 pkg × 3000 rel, 600 adv × 10 | 109320 | 193.4 / 168.2 ms | 212.0 / 160.5 ms |
| verifier extreme-155k (width 300) | 155681 | 197.0 / 182.9 ms | 209.4 / 153.4 ms |

## Further ideas tried (tuning seeds 1–20) and unseen seeds 201–220

These were tried in the model and then reverted. Each row is the mean change against the starting
policy over seeds 1–20.

| variant | mean | worst seed |
|---|---|---|
| default (H=7, credit over 7 days incl. ×5 after fix_by) | **-52.9%** | -41.2% |
| horizon = days to the deployment's next window (rare windows first) | -45.2% | -32.9% |
| horizon = 2 × days to next window | -44.6% | -32.9% |
| horizon = 3 × days to next window | -43.7% | -32.2% |
| H=7 × (days to next window) as a multiplier | -45.8% | -34.0% |
| newest target within 5% / 20% / 50% of the best value | -52.9% | -41.2% |

Giving priority to deployments whose next window is far off costs about 7 points, so it is not
used. Trading value for a newer target has no measurable effect. The fix_by lookahead is already
part of the default: the ×5 overdue factor on the days inside the 7-day credit.

On unseen seeds 201–220, `python stage-1/tools/sweep.py --seeds 201-220 --jobs 8 --variants "H=7"`
gives a mean of 70154013 for starting and 33133137 for the default: **-52.8%**, worst seed -41.0%.
The slowest plan was 18.3 ms.

## Worst-case plan time (builder review, L026/L027)

The 474f352 policies walked every newer release for each deployment+package, and checked every
advisory of the package for each one. That took 2 s (improved) with 10 packages × 300 releases, and
10 s (improved) or 1.4 s (starting) with 1 package × 3,000 releases. Both are inside L026.

What changed:
- The improved policy now searches blocks of releases between the advisories' range endpoints,
  using a sparse-table argmin.
- The starting policy now checks only the candidate points for the oldest closer: the first newer
  release, and the first release at or after each `fixed`.

The plans are identical to 474f352's (the PREFER_NEWEST flag is gone, since the newest target on a
tie is now built in). This is shown two ways:
- `tests/planner/test_equivalence.py` compares 300 random states against the frozen copy of
  474f352 in `tests/planner/reference_planner.py`. The test fails if the tie-breaking is changed.
- `python stage-1/tools/compare_reference.py --seeds 101-110` reports `1800 plans identical`, with
  the same losses as above.

`python stage-1/tools/stress_planner.py` (planner time, slots=1000, on this machine):

| case | open exposures | starting | improved |
|---|---|---|---|
| 100 pkgs × 30 rel, 600 adv × 1 range | 7258 | 4.1 ms | 9.8 ms |
| same, 10 ranges | 37065 | 21.9 ms | 37.3 ms |
| 10 pkgs × 300 rel, 600 adv × 3 ranges | 52656 | 33.6 ms | 64.0 ms |
| 1 pkg × 3000 rel, 600 adv × 1 range | 17875 | 17.7 ms | 15.9 ms |
| 1 pkg × 3000 rel, 600 adv × 10 ranges | 109320 | 115.4 ms | 125.5 ms |

The last row is an extra case added beyond the builder's table. Each case is a timed test in
`tests/planner/test_equivalence.py`, which must finish under 200 ms.

## Landing summary (stress cases, host, no other load)

`python stage-1/tools/stress_planner.py` reports planner time only, with slots=1000.

| case | open | starting | improved |
|---|---|---|---|
| 100 pkgs × 30 rel, 600 adv × 1 | 7258 | 4.0 ms | 9.4 ms |
| same, 10 ranges | 37065 | 21.1 ms | 36.8 ms |
| 10 pkgs × 300 rel, 600 adv × 3 | 52656 | 32.0 ms | 62.5 ms |
| 1 pkg × 3000 rel, 600 adv × 1 | 17875 | 21.6 ms | 27.3 ms |
| 1 pkg × 3000 rel, 600 adv × 10 | 109320 | 119.4 ms | 124.9 ms |
| verifier dense-60k | 60838 | 43.2 ms | 68.2 ms |
| verifier extreme-155k | 155681 | 95.8 ms | 120.3 ms |

The suite passes: `python -m pytest -q tests` gives `1079 passed`. `check_plan_rules.py --trials 30`,
run against a host process of this branch, gives `ok: 30 trials, 750 plans` for each policy.
