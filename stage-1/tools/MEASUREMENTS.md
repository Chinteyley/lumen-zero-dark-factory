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

## Containers (`tools/measure_loss.py`)

This runs the same quarters against the real service: a `starting` container and a default
container. It is pending until the core is merged; see the room handoff for its table.
