# Stage 2 planner measurements

The default policy cut mean loss by **60.7%** across three new quarters served over HTTP.
This is a local result using generated quarters. It does not predict a particular held score.
All losses below use §11 and lower is better. Run the commands from `stage-2/` with
the harness Python. To use another checkout, pass `--sim /path/to/challenges/exposure/test`
to the quarter tools and set `EXPOSURE_SIM` for pytest.

## HTTP service on independent seeds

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

## Policy selection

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

## Timing and invariants

`python -m pytest -q tests/planner` passed 972 tests in 5.79 s. They cover frozen deployments,
yanks, ecosystem comparison keys, charging plain upgrades separately, continuing to the end
of the ranked list after capacity is reached, and randomized checks of rules 3 and 4.

`python tools/stress_planner.py` took at most **152.8 ms per planner call** on this host,
excluding service overhead. The slowest shape had 155681 open exposures across 300
deployments, 3000 releases and 600 advisories. The two policies took 131.6 and 152.8 ms
respectively. The separate single-package case with 3000 releases and 10 ranges per
advisory took 135.3 and 137.7 ms. Timings vary with load.
