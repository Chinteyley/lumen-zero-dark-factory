# Stage 4 HTTP fidelity and forecasts

## HTTP against the model

The same seed and policy produced **identical integer loss** on the service
and in the model for all eight quarters. All HTTP runs completed
`world_4.audit`, including known-day and historical reads. The model used
the original `world_4.World.play` with current-read checks. Both runs
checked 720 plans each. The largest model planner time was 31.8 ms.

| Profile | Seed | Starting loss, both | Default loss, both | Change | HTTP peak starting | HTTP peak default |
|---|---:|---:|---:|---:|---:|---:|
| standard | 601 | 166671615 | 94083329 | −43.55% | 41 ms | 24 ms |
| shared | 601 | 269300347 | 97065951 | −63.96% | 49 ms | 25 ms |
| staggered | 601 | 266150521 | 90613004 | −65.95% | 41 ms | 27 ms |
| interrupted | 601 | 274117913 | 112707851 | −58.88% | 40 ms | 19 ms |

Run the first command from `stage-4/` in a scratch merge of planner
`0facc31` with core `e7f8f10` (tested as `c12b1d2`). Run the second
in the planner checkout at `0facc31`, before the retry policy. These are local HTTP times. The Docker resource
limits require separate verification.

```sh
for profile in standard shared staggered interrupted
do
    python tools/measure_loss.py --local --profile "$profile" --seeds 601
done
python tools/check_plan_rules.py --model --quarters 1 --seed 601 --jobs 3
```

## Four fixed forecasts

The experiment code was frozen at `76476db` before playing seeds 611–613.
Each variant uses only requests received by the model, with the same
dependency search and slot allocation as the default. The control scores
every newer release and checks every plan against the optimized default.
The trial tool retains the simulator's plan checks and loss calculation,
caches advisory coverage until it changes, and skips read audits.
The decision rule requires lower mean loss in every profile, no rule
violations and a peak planner time below one second.

| Variant | Forecast tested |
|---|---|
| expiry | Give an accepted pair credit only for days after its inclusive expiry within the seven-day horizon. Allow a positive, optional upgrade on a package with only accepted exposures. |
| since | For unflagged advisories, estimate hidden exploitation using likelihood and observed mean reporting lag capped by advisory age. Once a flag arrives the full factor already applies. |
| severity | For each unamended advisory, allow a 5% chance the next severity band shortens its deadline. Actual amendments already update severity and due dates in all variants. |
| retry | Halve the gain for an unchanged package attempted within two days with no newer scan. When at least two deployments in one team were targeted yesterday and none changed targeted versions, credit that team at 10% instead. |

The fractions above are estimates for ranking. The simulator always
computes actual loss using its own rules. No variant receives future
events, true deployment state, interruption schedules or the play key.

```sh
python tools/stage4_trial.py --seeds 611-613 --jobs 3
```

The four variants and control passed 5,400 daily checks. The slowest call
took 168.1 ms including the control's second scorer. Only retry reduced
all four means. It improved 12 of 12 quarters, cutting aggregate loss by
2.387%. The expiry and severity estimates increased aggregate loss by
0.254% and 0.532%. The reporting lag estimate reduced aggregate loss
by 0.027% but raised staggered loss by 2.213%.

### standard

| Variant | 611 | 612 | 613 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| control | 101737033 | 97408218 | 141552341 | 113565864.0 | — |
| expiry | 101734322 | 97429492 | 141783716 | 113649176.7 | +0.07% |
| since | 102080597 | 98337414 | 138454203 | 112957404.7 | -0.54% |
| severity | 102460408 | 98256639 | 147136419 | 115951155.3 | +2.10% |
| retry | 97898420 | 96306530 | 133953006 | 109385985.3 | -3.68% |

### shared

| Variant | 611 | 612 | 613 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| control | 110653532 | 95710724 | 134888200 | 113750818.7 | — |
| expiry | 110653532 | 96762381 | 136424378 | 114613430.3 | +0.76% |
| since | 106979167 | 97464232 | 135482440 | 113308613.0 | -0.39% |
| severity | 112198423 | 95584959 | 127112318 | 111631900.0 | -1.86% |
| retry | 110292819 | 95206556 | 134314459 | 113271278.0 | -0.42% |

### staggered

| Variant | 611 | 612 | 613 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| control | 95546221 | 99382019 | 134981738 | 109969992.7 | — |
| expiry | 95441433 | 100799448 | 135600627 | 110613836.0 | +0.59% |
| since | 97924155 | 100542449 | 138745793 | 112404132.3 | +2.21% |
| severity | 94702193 | 100444879 | 140069659 | 111738910.3 | +1.61% |
| retry | 95106174 | 99249675 | 133974208 | 109443352.3 | -0.48% |

### interrupted

| Variant | 611 | 612 | 613 | Mean | Change |
|---|---:|---:|---:|---:|---:|
| control | 135184487 | 120493481 | 169197666 | 141625211.3 | — |
| expiry | 135103792 | 120249103 | 168404602 | 141252499.0 | -0.26% |
| since | 130848725 | 119125641 | 170365230 | 140113198.7 | -1.07% |
| severity | 136231876 | 119780127 | 170403071 | 142138358.0 | +0.36% |
| retry | 125183026 | 114970398 | 165984812 | 135379412.0 | -4.41% |

## Confirmation on five new seeds

The unchanged retry estimate reduced aggregate loss by **2.984%**,
from 1,773,232,203 to 1,720,311,905. It beat the control on 18 of 20
quarters. Shared seeds 621 and 625 regressed. All profile means improved.
The first confirmation run at `76476db` checked 3,600 daily plans with a
40.4 ms peak. The production planner at `4570e9f` then matched every
control and retry plan and all 40 loss totals. The peak with both
scorers running in each call was 54.6 ms.

### standard

| Variant | 621 | 622 | 623 | 624 | 625 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|
| control | 114122644 | 50630253 | 58496018 | 97315983 | 97857546 | 83684488.8 | — |
| retry | 110343031 | 48591986 | 57645712 | 90349674 | 92287237 | 79843528.0 | -4.59% |

### shared

| Variant | 621 | 622 | 623 | 624 | 625 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|
| control | 107662476 | 50678665 | 59133101 | 105156812 | 96269440 | 83780098.8 | — |
| retry | 107797061 | 50419397 | 57730383 | 103447321 | 97419259 | 83362684.2 | -0.50% |

### staggered

| Variant | 621 | 622 | 623 | 624 | 625 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|
| control | 102923587 | 52853158 | 59071274 | 90164914 | 95261854 | 80054957.4 | — |
| retry | 102346965 | 52648090 | 57988538 | 89926647 | 93957988 | 79373645.6 | -0.85% |

### interrupted

| Variant | 621 | 622 | 623 | 624 | 625 | Mean | Change |
|---|---:|---:|---:|---:|---:|---:|---:|
| control | 144314511 | 65186639 | 76079581 | 132409970 | 117643777 | 107126895.6 | — |
| retry | 141122792 | 60886368 | 71152346 | 124824794 | 109426316 | 101482523.2 | -5.27% |

## Production checks

The default at `4570e9f` reads the three optional deployment fields
specified by D50. It applies the retry discount only to candidate ranking.
The same constraints, complete search for required fixes and slot rules
apply. A later scan can disprove the estimate. The planner always uses
the packages currently reported. It never marks a planned upgrade as
successful. Starting ignores the additional fields.

The regression test loads the exact previous planner from Git and compares
300 plans over 150 generated inputs with and without dependencies, for both
policies, without the optional inputs. It also checks acceptance of an actual
version change, one- and two-day retries, capacity fill and team effects.
Run the following in `stage-4/` with the harness Python.

```sh
python tools/stage4_trial.py --seeds 621-625 --variants retry --jobs 3
python tools/test_retry_planner.py
python tools/test_acceptance_planner.py
python tools/check_plan_rules.py --model --quarters 1 --seed 601 --jobs 3
```

With D50 enabled in the model, the original simulator checked eight
quarters, 720 plans and current reads on seed 601. The slowest planner
call took 51.3 ms. The HTTP results at the start of this document
cover the earlier policy. The following are the new **model** results.

```text
standard 601 166671615 91957923 -44.83% 33.9ms
shared 601 269300347 96542860 -64.15% 29.8ms
staggered 601 266150521 90041144 -66.17% 51.3ms
interrupted 601 274117913 109004792 -60.23% 45.2ms
```
