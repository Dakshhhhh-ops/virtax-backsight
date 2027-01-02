# Held-out fixed releases

Written and committed before any of these trials ran; the git history of this file is the record of that order.
This check is **not preregistered** and is never counted in Stage 1. It answers one criticism: the checker's
false-alarm fixes (I1b, I1c, I1d, I2b, I6a, all dated before calibration in [prereg/CHANGELOG.md](../prereg/CHANGELOG.md))
were driven by smoke runs on the F releases of #2058, #2051, #2447 and #1987, the same fixed releases three Stage 1
rows use ([limits.md](limits.md) section 1). So the Stage 1 F arms' 0 of 50 is partly by construction.

Here the same workloads run on fixed releases no trial had ever touched when the checker was frozen (no history of
0.1.23 or 0.1.29 exists under `results/`; both pass the release gate, `results/gate/gate.json`), with the checker,
thresholds and schedules exactly as in Stage 1.

| row | bug's clause | fixed in | held-out releases | seeds |
|---|---|---|---|---|
| #2051 | I6a | 0.1.22 | 0.1.23, 0.1.29 | first 20 of `prereg/seeds.txt` |
| #1987 | I3c | 0.1.20 | 0.1.23, 0.1.29 | first 20 |
| #2447 | I1c | 0.1.25 | 0.1.29 (0.1.23 is before the fix) | first 20 |

Each run is `trial.yml` with arm F and the release overridden, so the schedule is the row's F-arm schedule.

**Prediction.** On every held-out release, the row's own clause fires in 0 of 20 valid trials. Any trial where it
fires is reported with its history, as is any other clause that fires.

**What it would mean.** 0 of 20 on a release no fix was tuned on bounds that row's false-alarm rate there below
0.139 (one-sided 95%, Clopper-Pearson); a hit is either a checker false alarm that tuning hid on the Stage 1 F
release, or the bug back in a later release, and the history says which.

Results: `results/heldout/` (verdicts and env stamps) and the histories on release `heldout`, once the runs finish.
