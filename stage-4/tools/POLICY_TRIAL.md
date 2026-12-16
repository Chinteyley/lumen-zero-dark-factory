# Stage 3 policy follow-up

## Fresh-seed comparison

With the policy frozen before evaluation, pooled mean loss changed by **-3.63%** across 60 quarters. The candidate improved 42 of 60 quarters. Its largest individual regression was +3.25% on staggered seed 419. Changes are relative to the integrated default and the mean rows compare mean losses.

| Profile | Integrated mean | Candidate mean | Change | Wins | Slowest candidate plan |
|---|---:|---:|---:|---:|---:|
| standard | 80255084.45 | 77694814.30 | -3.19% | 14/20 | 45.9 ms |
| shared | 81059018.70 | 77151532.30 | -4.82% | 14/20 | 37.9 ms |
| staggered | 74625460.40 | 72538990.50 | -2.80% | 14/20 | 77.6 ms |

| Seed | Standard base | Candidate | Change | Shared base | Candidate | Change | Staggered base | Candidate | Change |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 401 | 137847057 | 141172343 | +2.41% | 157191931 | 150746671 | -4.10% | 133767311 | 135132264 | +1.02% |
| 402 | 73640665 | 69666326 | -5.40% | 71005703 | 69305793 | -2.39% | 72362001 | 70309961 | -2.84% |
| 403 | 67117096 | 57213042 | -14.76% | 60351193 | 45563886 | -24.50% | 63173916 | 56139930 | -11.13% |
| 404 | 123777157 | 118919910 | -3.92% | 123034431 | 114822166 | -6.67% | 121246425 | 118945433 | -1.90% |
| 405 | 72835696 | 71852433 | -1.35% | 76115157 | 72378531 | -4.91% | 62086642 | 61110009 | -1.57% |
| 406 | 102495758 | 94636464 | -7.67% | 139762351 | 132946078 | -4.88% | 88313877 | 82273460 | -6.84% |
| 407 | 82008184 | 84300735 | +2.80% | 67634699 | 69754119 | +3.13% | 73620450 | 70924797 | -3.66% |
| 408 | 75691686 | 73116166 | -3.40% | 66443802 | 64018180 | -3.65% | 68586046 | 65699283 | -4.21% |
| 409 | 82685467 | 75053017 | -9.23% | 82592605 | 70584982 | -14.54% | 69021255 | 63780132 | -7.59% |
| 410 | 96890875 | 95957935 | -0.96% | 81392479 | 82130080 | +0.91% | 93033906 | 93191454 | +0.17% |
| 411 | 55116776 | 51902236 | -5.83% | 57216236 | 53501924 | -6.49% | 51062401 | 47436640 | -7.10% |
| 412 | 60211126 | 61400555 | +1.98% | 62819180 | 62985539 | +0.26% | 58155332 | 59881569 | +2.97% |
| 413 | 59234484 | 61132132 | +3.20% | 63115518 | 64861514 | +2.77% | 58517272 | 59881872 | +2.33% |
| 414 | 90406070 | 84072560 | -7.01% | 92281443 | 81642108 | -11.53% | 85627030 | 79018523 | -7.72% |
| 415 | 58384505 | 58804277 | +0.72% | 58277946 | 57780556 | -0.85% | 56943188 | 56642959 | -0.53% |
| 416 | 62367007 | 56182674 | -9.92% | 62769561 | 56321480 | -10.27% | 58903921 | 53547184 | -9.09% |
| 417 | 84555703 | 82539275 | -2.38% | 80068914 | 75111948 | -6.19% | 78153667 | 74347924 | -4.87% |
| 418 | 37025184 | 37175593 | +0.41% | 34449666 | 35223106 | +2.25% | 35572147 | 36200238 | +1.77% |
| 419 | 83780691 | 82120172 | -1.98% | 90662310 | 92255466 | +1.76% | 74940334 | 77375283 | +3.25% |
| 420 | 99030502 | 96678441 | -2.38% | 93995249 | 91096519 | -3.08% | 89422087 | 88940895 | -0.54% |


The evaluated code is `03e2460` on `specialist/s3-policy`. The planner
blob was frozen at `9fc52c0e32f72262561247144c9a786ca1007554` before
playing seeds 401–420. On the largest generated inputs, candidate-only
seed 451 gave the following results.

| Profile | Loss | Slowest plan |
|---|---:|---:|
| Standard | 267619746 | 27.3 ms |
| Shared | 184083397 | 36.1 ms |
| Staggered | 180823071 | 44.5 ms |

The separate unmodified simulator check on seed 452 passed 540 plans in
six quarters across both the starting and candidate policies. The slowest
plan was 70.6 ms. The candidate's losses of 91900454, 102487977 and 82490060
matched the comparison script exactly. All 1,246 planner tests passed.
These are local model results. They do not establish HTTP or container
performance, or scores on the organizers’ private quarters.

## Rationale and constraints

The reference here is the integrated **default** at `6a67ce5`. The starting
policy stays unchanged. These are generated quarters in a local model.

On seeds 301 and 302 across the three profiles, plain packages accounted
for 67.3–77.5% of post-plan loss. Added wave packages accounted for 0.2–0.9%
on the two wave profiles. Between 30.3% and 46.4% of loss was overdue.
On days within a deployment's window, exposures with a newer unyanked fix
accounted for 24.6–30.2% of total loss. That last measure includes fixes
blocked by dependencies or freezes, so it overstates what the planner could
recover on those days.

A plain upgrade costs a separate slot for every deployment. An update in
another ecosystem may share a slot across many deployments, including on
a later day if the work is deferred. The candidate halves the aggregated
forecast benefit of shared versions in the dependency-aware allocation
pass. It also applies already-selected shared versions to more eligible
deployments. Additional moves must be newer, outside every current advisory,
and compatible with the final versions of both their dependencies and
their clients. Each extra move costs zero slots and updates the state
checked by the next one. They can increase the number of deployments
touched even when today's exposure count stays the same.

### Development trials

I tested four changes individually against the integrated policy. The
first divides the benefit of a plain move by one plus the number of direct
companions it would force. The second halves shared benefit. The third
doubles the forecast horizon from 7 to 14 days. The fourth reuses clean
versions on already-paid shared slots. The final trial adds the second
change to the fourth. This combination had the lowest pooled mean, though
reuse alone was slightly better in the shared development profile.

| Variant | Profile | 301 | 302 | 303 | 304 | 305 | Mean | Change |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Integrated | standard | 50205284 | 70822272 | 72326430 | 73943442 | 75663458 | 68592177.2 | — |
| Direct plain companion cost | standard | 49731071 | 72755468 | 71454311 | 72534319 | 75929856 | 68481005.0 | -0.16% |
| Half shared gain | standard | 51623849 | 65327829 | 74153860 | 73823211 | 72918594 | 67569468.6 | -1.49% |
| 14-day forecast | standard | 50937879 | 70345604 | 72416203 | 74355976 | 77085020 | 69028136.4 | 0.64% |
| Reuse clean shared versions | standard | 50964533 | 67946751 | 71812115 | 73980273 | 73640287 | 67668791.8 | -1.35% |
| Reuse plus half shared gain | standard | 50743616 | 61337305 | 72066615 | 73614183 | 69779920 | 65508327.8 | -4.50% |
| Integrated | shared | 45803673 | 60415746 | 74210474 | 81540891 | 64833615 | 65360879.8 | — |
| Direct plain companion cost | shared | 44433154 | 62941929 | 69630720 | 79314628 | 66736182 | 64611322.6 | -1.15% |
| Half shared gain | shared | 45472419 | 55804440 | 77116807 | 82714786 | 64403658 | 65102422.0 | -0.40% |
| 14-day forecast | shared | 45627101 | 59862273 | 72928512 | 80698858 | 66111127 | 65045574.2 | -0.48% |
| Reuse clean shared versions | shared | 44600299 | 57033002 | 73510572 | 80323266 | 61767284 | 63446884.6 | -2.93% |
| Reuse plus half shared gain | shared | 44111966 | 53711537 | 77129637 | 81812287 | 60913672 | 63535819.8 | -2.79% |
| Integrated | staggered | 46522242 | 65109249 | 68845325 | 68635508 | 71910959 | 64204656.6 | — |
| Direct plain companion cost | staggered | 45526215 | 67336017 | 65270082 | 66106265 | 70275453 | 62902806.4 | -2.03% |
| Half shared gain | staggered | 47555664 | 56595920 | 71659478 | 67724423 | 68106335 | 62328364.0 | -2.92% |
| 14-day forecast | staggered | 47046850 | 63580541 | 69266182 | 67116084 | 71361522 | 63674235.8 | -0.83% |
| Reuse clean shared versions | staggered | 46044350 | 62824174 | 67557429 | 67147644 | 68712474 | 62457214.2 | -2.72% |
| Reuse plus half shared gain | staggered | 46774274 | 54659510 | 71392641 | 67787173 | 65906558 | 61304031.2 | -4.52% |

## Reproduction

Run from `stage-3/` inside the result repository with the harness Python.
The script loads the reference from Git. It calls the Stage 3 simulator's
plan checks, applies the moves, and uses its daily loss calculation. It
caches advisory matches for each version until that package gains another
advisory. To keep this run small, it skips display comparisons and historical
copies. A separate rule-checker run uses the unmodified simulator.

```sh
python tools/policy_trial.py --only reference --diagnose --seeds 301-302
python tools/policy_trial.py --seeds 401-420
python tools/policy_trial.py --only candidate --largest --seeds 451
python tools/check_plan_rules.py --model --quarters 1 --jobs 1 --seed 452
python tools/policy_trial.py --only candidate --seeds 452
python -m pytest -q tests/planner
```
