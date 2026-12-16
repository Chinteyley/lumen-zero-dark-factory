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
