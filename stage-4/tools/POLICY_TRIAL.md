# Stage 4 policy experiments

The default at `3fb5c59` includes the Stage 4 acceptance rules. It uses a
seven-day horizon, discounts the reported likelihood to 25% on future
days, and credits shared versions at 50% of aggregate gain when allocating
dependency sets. A plain upgrade needs its own slot on every deployment.
Shared fixes can use the same slot across deployments later.

## Development runs

Each trial changes one parameter in `app/planner.py` from the default.
The 14-day horizon lets a forecast span another opportunity after a failed
upgrade. The shared-credit variants give extra weight to work that could
need retries. The variable version uses the fraction `n / (n + 2)` for
a group of `n` deployments. The likelihood trials test the effect of
exploitation flags sometimes arriving late.

### standard

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 74712129 | 123953981 | 132248679 | 110304929.7 | — |
| 14-day horizon | 72179948 | 124829216 | 132095238 | 109701467.3 | -0.55% |
| 75% shared credit | 72896942 | 120692228 | 129330125 | 107639765.0 | -2.42% |
| Variable shared credit | 73972586 | 121116495 | 132809642 | 109299574.3 | -0.91% |
| 50% likelihood | 75426958 | 127973667 | 133996318 | 112465647.7 | +1.96% |
| 10% likelihood | 75442505 | 132642070 | 131708361 | 113264312.0 | +2.68% |

### shared

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 67115545 | 112546625 | 146639581 | 108767250.3 | — |
| 14-day horizon | 67158320 | 114397607 | 145378807 | 108978244.7 | +0.19% |
| 75% shared credit | 66067401 | 116068008 | 147644116 | 109926508.3 | +1.07% |
| Variable shared credit | 66658669 | 117383205 | 148943948 | 110995274.0 | +2.05% |
| 50% likelihood | 67712099 | 114124999 | 147564498 | 109800532.0 | +0.95% |
| 10% likelihood | 67162734 | 112006982 | 146707313 | 108625676.3 | -0.13% |

### staggered

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 69799265 | 120913146 | 144312367 | 111674926.0 | — |
| 14-day horizon | 70460215 | 121266149 | 142538019 | 111421461.0 | -0.23% |
| 75% shared credit | 70192175 | 119914591 | 135924332 | 108677032.7 | -2.68% |
| Variable shared credit | 70514558 | 123336731 | 136071953 | 109974414.0 | -1.52% |
| 50% likelihood | 70206428 | 117000582 | 142071235 | 109759415.0 | -1.72% |
| 10% likelihood | 69280006 | 123056767 | 142404804 | 111580525.7 | -0.08% |

### interrupted

| Variant | 501 | 502 | 503 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 83223214 | 139827112 | 164394385 | 129148237.0 | — |
| 14-day horizon | 82265424 | 150221750 | 165405112 | 132630762.0 | +2.70% |
| 75% shared credit | 81202220 | 147823819 | 161950881 | 130325640.0 | +0.91% |
| Variable shared credit | 79850117 | 144287962 | 164412942 | 129517007.0 | +0.29% |
| 50% likelihood | 82016789 | 141869831 | 165418599 | 129768406.3 | +0.48% |
| 10% likelihood | 82875492 | 142321806 | 164182358 | 129793218.7 | +0.50% |

Only 75% shared credit won a majority of cases and reduced pooled mean
loss. It won 8 of 12, with mean loss down 0.72%. The shared and interrupted
profiles both regressed on average, so a separate comparison on new seeds
was needed before changing the default.

## Fresh seeds

The 75% shared-credit variant improved 11 of 24 cases. Pooled mean loss
**rose 0.98%** from 101,107,936.1 to 102,095,043.3. Only interrupted improved
on average. Retain the 50% credit and the other original estimates.

### standard

| Variant | 521 | 522 | 523 | 524 | 525 | 526 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 54552033 | 113864859 | 87520721 | 95642957 | 68360997 | 137753513 | 92949180.0 | — |
| 75% shared credit | 53923055 | 119963806 | 88994252 | 99965910 | 70388572 | 137107009 | 95057100.7 | +2.27% |

### shared

| Variant | 521 | 522 | 523 | 524 | 525 | 526 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 47097667 | 119415835 | 105508605 | 93604579 | 70316878 | 147974148 | 97319618.7 | — |
| 75% shared credit | 46625299 | 122789103 | 107363170 | 92774826 | 71828288 | 150271587 | 98608712.2 | +1.32% |

### staggered

| Variant | 521 | 522 | 523 | 524 | 525 | 526 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 50949873 | 121193335 | 93607486 | 98274777 | 68903951 | 137221941 | 95025227.2 | — |
| 75% shared credit | 51557104 | 122069685 | 93602254 | 100600369 | 70073534 | 137083275 | 95831036.8 | +0.85% |

### interrupted

| Variant | 521 | 522 | 523 | 524 | 525 | 526 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Default at `3fb5c59` | 58836262 | 146493245 | 125115302 | 112250099 | 87310636 | 184820768 | 119137718.7 | — |
| 75% shared credit | 57837626 | 145655515 | 124151548 | 112041944 | 86491505 | 187121803 | 118883323.5 | -0.21% |

## Reproducing the trials

Use the harness Python from `stage-4/` in a Git checkout. The trial tool
loads the reference planner from Git, compares it with the checked-out
planner, and runs the simulator's plan checks and loss calculation. It
caches version coverage until a publication, amendment or withdrawal and
skips display checks and historical snapshots. See [the separate checks](MEASUREMENTS.md)
for the original simulator.

The variant switch applies one experimental change to the reference in
memory. The default invocation compares that reference to the checkout.
Use only trusted Git revisions as the reference, since their code runs locally.

```sh
for variant in horizon14 shared75 group likelihood50 likelihood10
do
    python tools/policy_trial.py --ref 3fb5c59 --variant "$variant" --seeds 501-503
done
python tools/policy_trial.py --ref 3fb5c59 --variant shared75 --seeds 521-526
```
