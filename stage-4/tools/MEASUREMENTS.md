# Stage 3 planner measurements

The results below describe the integrated policy at `6a67ce5` and its
predecessors. [The follow-up experiment](POLICY_TRIAL.md) compares the
new candidate with that integrated default on untouched seeds.

The default reduced total loss on all 60 generated quarters below. Each row
compares policies on the same events. Change is the percentage change in
loss relative to the starting policy. The mean row compares mean losses.
These are generated inputs. Scores on the organizers’ held quarters are unknown.

## What the planner compares

The reference restarts the weight-ordered walk after each selection. When
no single works, it chooses a smallest feasible set for the first exposure
that can be closed. Among equal sizes it tries older closing versions first,
then visits forced packages in package order and tries older versions first.

The default ranks candidates by estimated seven-day risk removed, grouping
deployments that want the same shared slot. It tries the preferred version,
then searches other closing versions if dependencies or the slot budget
prevent that move. It tries newer companion versions first. Both policies
check the combined result, including clients whose old version no longer
accepts the library. A deployment with a frozen window contributes no moves.

The rule checker uses the published `world_3.World.play` for both policies.
It checks plan legality, simultaneous requirements, slot use, remaining
closing sets and the daily exposure listing. Its end-of-quarter model audit
covers current reads. The HTTP measurement also checks historical reads
with `world_3.audit`. Run commands inside `stage-3/` with the harness Python
and optionally pass `--sim` pointing to the directory containing `world_3.py`.

## Default-size quarters

```console
python tools/check_plan_rules.py --model --quarters 20 --seed 301 --jobs 8
```

| Seed | Standard start | Default | Change | Shared start | Default | Change | Staggered start | Default | Change |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 301 | 110357993 | 50205284 | -54.51% | 226010320 | 45803673 | -79.73% | 227631520 | 46522242 | -79.56% |
| 302 | 185789220 | 70822272 | -61.88% | 244283528 | 60415746 | -75.27% | 246523098 | 65109249 | -73.59% |
| 303 | 154992527 | 72326430 | -53.34% | 246597225 | 74210474 | -69.91% | 243478507 | 68845325 | -71.72% |
| 304 | 147020438 | 73943442 | -49.71% | 295227348 | 81540891 | -72.38% | 257624552 | 68635508 | -73.36% |
| 305 | 198471517 | 75663458 | -61.88% | 312043926 | 64833615 | -79.22% | 311561358 | 71910959 | -76.92% |
| 306 | 213465302 | 92422994 | -56.70% | 293296677 | 108687872 | -62.94% | 301547670 | 92405008 | -69.36% |
| 307 | 164938304 | 65852107 | -60.07% | 264834594 | 63929457 | -75.86% | 258840981 | 62182682 | -75.98% |
| 308 | 190218652 | 59533155 | -68.70% | 294537357 | 87483292 | -70.30% | 242756038 | 55708812 | -77.05% |
| 309 | 163365054 | 53610994 | -67.18% | 244694535 | 52159172 | -78.68% | 245657702 | 51706474 | -78.95% |
| 310 | 140273148 | 49674422 | -64.59% | 235250209 | 42512823 | -81.93% | 232488801 | 45831342 | -80.29% |
| 311 | 238908372 | 77672203 | -67.49% | 372697780 | 106948056 | -71.30% | 347432347 | 74037147 | -78.69% |
| 312 | 201281918 | 78179635 | -61.16% | 353490646 | 92773895 | -73.75% | 304168651 | 68047614 | -77.63% |
| 313 | 313325676 | 73456502 | -76.56% | 407819216 | 86361102 | -78.82% | 394239915 | 70874724 | -82.02% |
| 314 | 157667106 | 58954943 | -62.61% | 279375907 | 55605969 | -80.10% | 273883622 | 55810817 | -79.62% |
| 315 | 226524905 | 66749448 | -70.53% | 332575350 | 84909638 | -74.47% | 301261431 | 57231701 | -81.00% |
| 316 | 237996806 | 75920810 | -68.10% | 292612229 | 95705519 | -67.29% | 273018566 | 72436490 | -73.47% |
| 317 | 129606276 | 46067657 | -64.46% | 194740816 | 38539309 | -80.21% | 226508343 | 43310773 | -80.88% |
| 318 | 157203878 | 48654536 | -69.05% | 266853450 | 50323081 | -81.14% | 257789000 | 45752031 | -82.25% |
| 319 | 160928962 | 57994814 | -63.96% | 256035161 | 60936278 | -76.20% | 260500999 | 60452873 | -76.79% |
| 320 | 225799482 | 80404775 | -64.39% | 288249190 | 91043432 | -68.42% | 282951293 | 80605300 | -71.51% |
| **Mean** | 185906776.8 | 66405494.0 | −64.28% | 285061273.2 | 72236164.7 | −74.66% | 274493219.7 | 62870853.5 | −77.10% |

The revised planner at `bc52d9c` completed 120 quarters and 10,800 daily
plans with no rule failures. The longest planner call was 258.8 ms while
eight workers played independent quarters. All 120 loss figures matched
the initial run at `32b22de` before the dependency search optimizations.

## Largest generated quarters

```console
python tools/check_plan_rules.py --model --quarters 1 --seed 351 --jobs 3 --size largest
```

The generator selected 300 deployments, 20 teams and 180 days, with package
and advisory counts adjusted for the extra waves. The run at `bc52d9c` checked
1,080 plans on six quarters.

| Profile | Seed | Starting loss | Default loss | Change | Slowest plan |
|---|---:|---:|---:|---:|---:|
| Standard | 351 | 1734773136 | 520128232 | −70.02% | 363.7 ms |
| Shared | 351 | 1588426664 | 306186418 | −80.72% | 156.1 ms |
| Staggered | 351 | 1626209343 | 304057555 | −81.30% | 213.2 ms |

## HTTP integration

The combined tree `1938389ec2ff14213a6a47eac3168fac6d5d26f1` comes from
`git merge-tree --write-tree bc52d9c e477072`. The planner and the service
ran together over loopback HTTP, with a separate temporary state directory
for each policy. The default-size checks ran for 90 days on 200 deployments.
The short checks use 12 deployments, 18 base packages, 20 base advisories,
two teams and ten days. All twelve `world_3.audit` calls passed, including
the sampled historical reads. On seed 301 both HTTP losses matched the
model in each profile.

```sh
for p in standard shared staggered; do
    python tools/measure_loss.py --local --profile "$p" --seeds 301
    python tools/measure_loss.py --local --profile "$p" --seeds 521 --size smoke
done
```

| Profile | Seed | Starting loss | Default loss | Change | Longest request |
|---|---:|---:|---:|---:|---:|
| Standard | 301 | 110357993 | 50205284 | −54.5% | 40 ms |
| Shared | 301 | 226010320 | 45803673 | −79.7% | 51 ms |
| Staggered | 301 | 227631520 | 46522242 | −79.6% | 44 ms |
| Standard | 521 | 43107 | 37970 | −11.9% | 1 ms |
| Shared | 521 | 60928 | 42743 | −29.8% | 1 ms |
| Staggered | 521 | 47516 | 42975 | −9.6% | 3 ms |

## Planner latency

```console
python -m pytest -q tests/planner
python tools/stress_planner.py
```

At `bc52d9c` the planner tests reported `1243 passed in 5.56s`. The stress
suite measured up to 133.4 ms across both policies. Its largest exposure
case runs 30 packages on each of 300 deployments with 3,000 releases, 600
advisories and 1,000 available slots. Every advisory affects every deployment.
Ten sets of three packages must move together, making 9,000 upgrades. The
reference took 91.9 ms and the default took 116.4 ms on that input.

On the combined tree, each HTTP request for that same input returned
9,000 upgrades. The following command resets a local test service and runs
five calls to `POST /plans`. Repeat it once per policy on its own service.

```console
python tools/time_plan_http.py --url http://127.0.0.1:8080 --plans 5
```

| Policy | Median | Maximum |
|---|---:|---:|
| Starting | 135.2 ms | 135.7 ms |
| Default | 176.0 ms | 208.7 ms |

These HTTP measurements use local Python processes. The Docker daemon
was unavailable, so the numbers do not include Docker resource limits.

The chain regression exercises one slot short and an exact fit. Every
package requires the next one in the chain. Upgrading the last package
forces all its clients to change in the same plan. With 300 deployments
running 30 packages with 100 releases each, an infeasible 29-slot plan
took 8.19 s for the reference and 8.54 s for the default at `c6e34e8`.
At `bc52d9c`, the two capacities together took 0.20 s for the reference
and 0.14 s for the default. The search groups eligible versions only when
they have identical requirements, membership in every incoming range,
and slot cost. The first version in policy order represents its group.

```console
python -m pytest -q tests/planner/test_dependency_plans.py -k chain_one_slot --durations=6
```

A separate regression covers seven clients when one has no newer release.
The initial default took 1.78 s across 300 deployments. Checking all forced
clients before branching brought the test below 5 ms. In the general case
the number of distinct compatible version combinations can grow exponentially.
The timings describe the tested inputs and do not establish a universal bound.

---

# Stage 2 planner measurements

## Updated ranking on 20 fresh quarters

The revised default lowered mean loss by **2.04%** relative to the first stage 2
planner (`b875c7c`, also in `f15f20e`) and by **64.05%** relative to the stage 2 starting
policy. It improved 19 of 20 generated quarters over the first planner. Seed 219
regressed by 0.49%. Results are local measurements on generated quarters.

Only the ranking changed. Each additional day before the deployment’s next window
adds 5% of its original value to its priority, up to 30%. Given equal risk, this
favors a deployment that must wait a week over one we could patch tomorrow.
For the six days after today in the forecast, the planner uses one quarter of
the reported exploitation likelihood, rounded down to whole per mille. It
keeps today’s weight exact and uses the full multiplier for known exploitation.
The seven-day forecast still accounts for both closed and newly opened exposures.

The first six quarters were used to compare parameters. On the remaining 14,
the window adjustment alone lowered mean loss by 1.4%, and adding the discounted
likelihood lowered it by 2.1% relative to the first planner. Doubling the window
adjustment alone also yielded 1.4% on those 14. The smaller adjustment retained
a narrower range of possible changes in priority.

| Seed | Starting | First planner | Window only | Revised | Revised vs first |
|---:|---:|---:|---:|---:|---:|
| 201 | 66939916 | 27172402 | 27022488 | 26994334 | -0.66% |
| 202 | 37814165 | 15929640 | 15789716 | 15624375 | -1.92% |
| 203 | 49573581 | 17433755 | 16577309 | 16802180 | -3.62% |
| 204 | 50552530 | 23418490 | 23212193 | 23046103 | -1.59% |
| 205 | 64321027 | 26715055 | 26342631 | 26474796 | -0.90% |
| 206 | 55895348 | 21158771 | 20833116 | 20368019 | -3.74% |
| 207 | 64982592 | 19293023 | 19053247 | 19146867 | -0.76% |
| 208 | 47557765 | 17469179 | 17443141 | 17216456 | -1.45% |
| 209 | 67337268 | 23167274 | 22836316 | 22285561 | -3.81% |
| 210 | 48691943 | 22097193 | 22005061 | 21613814 | -2.19% |
| 211 | 80746782 | 30388534 | 29829853 | 29940161 | -1.48% |
| 212 | 50224278 | 17746751 | 16718916 | 16934186 | -4.58% |
| 213 | 79981916 | 24518692 | 24063665 | 23726293 | -3.23% |
| 214 | 71001291 | 23825217 | 24009560 | 23083530 | -3.11% |
| 215 | 61905180 | 23354525 | 22981128 | 22750223 | -2.59% |
| 216 | 73302241 | 21181271 | 20955881 | 20642568 | -2.54% |
| 217 | 53275462 | 21233699 | 21034277 | 21002685 | -1.09% |
| 218 | 35855265 | 14975314 | 14776277 | 14920167 | -0.37% |
| 219 | 54788279 | 18260067 | 17928904 | 18350064 | 0.49% |
| 220 | 56400390 | 20475009 | 20138102 | 20141042 | -1.63% |
| **Mean** | 58557361 | 21490693 | 21177589 | 21053171 | -2.04% |

The baseline HTTP run used the app in integrated candidate `49e89dc` with the
measurement tools from `f15f20e`. The revised HTTP run used the same app with
only `app/planner.py` replaced. Each HTTP run used temporary data directories,
loopback ports and the world_2 audit. All 60 HTTP audits passed. The revised
loss matched the model on every seed. The window-only column comes from the
in-process model. Use these commands in the integrated `stage-2/` directory with
the harness interpreter. For the first planner’s HTTP results, use its original
`app/planner.py` in an isolated checkout.

```console
python tools/measure_loss.py --local --seeds 201-220
python tools/sweep.py --seeds 201-220 --jobs 4 --audit --variants B=0,E=0 B=5,E=0 B=5,E=25 B=10,E=0
python tools/compare_reference.py --seeds 201-203
540 plans identical; planner time 0.51 s, reference 0.66 s
python -m pytest -q tests/planner
974 passed in 5.15s
python tools/stress_planner.py
worst 136.0 ms
```

The randomized tests independently check slot use, released targets, windows,
freezes, uniqueness and short plans under rule 4. The stress figures cover
planner execution alone on seven fleet shapes. The slowest had 155681 open exposures.

## Historical measurements at f15f20e

The following results and commands refer to the original stage 2 planner. Reproduce
them using the earlier revision and its integration setup.

The default policy cut mean loss by **60.7%** across three new quarters served over HTTP.
This is a local result using generated quarters. It does not predict a particular held score.
All losses below use §11 and lower is better. Run the commands from `stage-2/` with
the harness Python. To use another checkout, pass `--sim /path/to/challenges/exposure/test`
to the quarter tools and set `EXPOSURE_SIM` for pytest.

### HTTP service on independent seeds

The first run combined core `81154c9` and planner `b875c7c`. Both processes used their own
temporary data directories and loopback ports. The command requires the integrated service.
Each seed uses the same generated quarter twice, first with `PLANNER_POLICY=starting` and
then with the default policy. Both runs passed the simulator audit for all three seeds.

```console
python tools/measure_loss.py --local --seeds 101-103
 seed   start loss    mine loss  vs start  score  audit (start | mine)
  101     53325461     22880929    -57.1%   57.1  clean, slowest 0.010s | clean, slowest 0.012s
  102     53676761     21326920    -60.3%   60.3  clean, slowest 0.038s | clean, slowest 0.009s
  103     53979363     19132319    -64.6%   64.6  clean, slowest 0.013s | clean, slowest 0.005s
 mean     53660528     21113389    -60.7%   60.7
```

The independent reference in `tests/planner/reference_planner.py` enumerates releases directly.
It agrees with the optimized implementations at every plan in both policies, and the model
produces the same loss as the service.

```console
python tools/compare_reference.py --seeds 101-103
seed 101: identical plans; loss starting 53325461, improved 22880929
seed 102: identical plans; loss starting 53676761, improved 21326920
seed 103: identical plans; loss starting 53979363, improved 19132319
540 plans identical; planner time 0.58 s, reference 0.73 s
```

### Policy selection

The first measurement used only the stage 2 starting policy. It walks the complete list of
exposures in descending weight order. When slots run out, later candidates can still use
a target that already occupies a shared slot.

```console
python tools/model_loss.py --policies starting --seeds 1-5
python tools/sweep.py --seeds 1-5 --jobs 3 --audit --variants SUM=0 SUM=1 H=1 H=14 LIK=1 GAP=1
```

For each deployment and package the default chooses the newer eligible release with the
largest seven-day risk reduction, accounting for exposures the upgrade opens and the
days after each deadline. It breaks ties toward newer releases. The planner then groups
matching non-plain targets and ranks each slot by the sum of the gains across deployments
(`SUM=1`). Using only the largest single gain in a slot (`SUM=0`) gave higher loss on
all five seeds. Changing the horizon (`H`), adding expected exploitation (`LIK`) or weighting
by the wait for the next window (`GAP`) each raised mean loss, so the default retains seven
days without those adjustments. This is a heuristic. It does not optimize all combinations
of alternate versions within a slot.

| Variant | Seed 1 | Seed 2 | Seed 3 | Seed 4 | Seed 5 | Mean | vs starting |
|---|---:|---:|---:|---:|---:|---:|---:|
| starting | 86292676 | 33545621 | 54541659 | 59667185 | 59748301 | 58759088 | +0.0% |
| SUM=0 | 44405821 | 17218095 | 24114406 | 18986587 | 27360366 | 26417055 | -55.0% |
| SUM=1 | 39567377 | 14956187 | 19772950 | 16960763 | 22211897 | 22693835 | -61.4% |
| H=1 | 46015581 | 15234516 | 20183072 | 16830368 | 22188654 | 24090438 | -59.0% |
| H=14 | 37999356 | 15545427 | 19931150 | 17292412 | 22814829 | 22716635 | -61.3% |
| LIK=1 | 38788510 | 15572305 | 19924765 | 17248757 | 22938394 | 22894546 | -61.0% |
| GAP=1 | 42489738 | 15876014 | 20910697 | 17592066 | 24454121 | 24264527 | -58.7% |
| S=50 | 40038350 | 15586389 | 20718726 | 17177001 | 23490642 | 23402222 | -60.2% |
| S=75 | 39840006 | 15179772 | 19912720 | 17022964 | 22311583 | 22853409 | -61.1% |
| S=150 | 41285313 | 15078007 | 20211894 | 16783281 | 22294460 | 23130591 | -60.6% |
| S=200 | 41270998 | 15335566 | 20416068 | 16914234 | 22754324 | 23338238 | -60.3% |
| S=400 | 45669378 | 16543342 | 21472906 | 18362065 | 24054851 | 25220508 | -57.1% |

A separate sensitivity run scaled the value of each shared slot by `S` percent. The unscaled
default (`S=100`, equivalent to `SUM=1`) had the lowest mean.

```console
python tools/sweep.py --seeds 1-5 --jobs 3 --audit --variants S=50 S=75 S=100 S=150 S=200 S=400
```

### Timing and invariants

`python -m pytest -q tests/planner` passed 972 tests in 5.79 s. They cover frozen deployments,
yanks, ecosystem comparison keys, charging plain upgrades separately, continuing to the end
of the ranked list after capacity is reached, and randomized checks of rules 3 and 4.

`python tools/stress_planner.py` took at most **152.8 ms per planner call** on this host,
excluding service overhead. The slowest shape had 155681 open exposures across 300
deployments, 3000 releases and 600 advisories. The two policies took 131.6 and 152.8 ms
respectively. The separate single-package case with 3000 releases and 10 ranges per
advisory took 135.3 and 137.7 ms. Timings vary with load.
