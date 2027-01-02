# Held-out fixed releases

Written and committed before any of these trials ran; the git history of this file is the record of that order.
This check is **not preregistered** and is never counted in Stage 1. It answers one criticism: the checker's
false-alarm fixes (I1b, I1c, I1d, I2b, I6a, all dated before calibration in [prereg/CHANGELOG.md](../prereg/CHANGELOG.md))
were driven by smoke runs on the F releases of #2058, #2051, #2447 and #1987, the same fixed releases three Stage 1
rows use ([limits.md](limits.md) section 1). So the Stage 1 F arms' 0 of 50 is partly by construction.

Here the same workloads run on fixed releases no trial had ever touched when the checker was frozen (no history of
0.1.23 or 0.1.29 existed under `results/` when this was written; both pass the release gate, `results/gate/gate.json`), with the checker,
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

## Results

Added after the runs finished; everything above this heading is as committed before them. Table:
[results/tables/heldout.md](../results/tables/heldout.md) (`python -m report.heldout`), verdicts and env stamps in
`results/heldout/`.

**The prediction held on all five runs.** The row's own clause fired in 0 of 20, 0 of 20, 0 of 18, 0 of 19 and 0 of
20 valid trials: 0 of 97 in all. Each run alone bounds its row's false-alarm rate on that release below 0.139 to
0.153; pooled over the five runs, below 0.031 (one-sided 95%, Clopper-Pearson, treating the 97 trials as
independent, which the block analysis in [results/tables/blocks.md](../results/tables/blocks.md) does not need but
this bound does).

**Invalid trials.** 3 of 100, all harness errors the driver records, none a clause: on #1987 0.1.23 the line-0
trial's preparation timed out, and seed line 17 (0.1.23) and line 14 (0.1.29) stopped at "preparing create took
longer than B". #1987 ran in two parts (seed lines 0-11, then 12-19 with `trial.yml`'s `first` input), because
its first runs reached the job's time limit after 12 trials; the seeds and their order are the plan's.

**Other clauses that fired.**

- *I6c, once (#1987, 0.1.23).* A harness fault, not virtax: the boot disk the line-0 trial asked for before its
  preparation timed out became ready during the next trial, which saw a disk it had not made. The driver now labels
  every disk it makes and its cleanup removes any labelled disk still there
  ([prereg/CHANGELOG.md](../prereg/CHANGELOG.md)); the verdict is kept as it was judged.
- *I1b (9 on #1987's restarted copies: 1 of 18 on 0.1.23, 8 of 19 on 0.1.29; 1 of 20 on a woken #2447 machine on
  0.1.29, stricter than virtax promises).* On #1987 the copies' wall clocks lag by 12 to 36 ms right after their start, as the created
  machines' do, and by 46 to 63 ms after a later stop and start. The created machines are never stopped and started
  in this workload, so these runs cannot say whether the lag after a restart is particular to copies (a virtax clock
  issue) or happens to any restarted machine (a bound I1b sets too tight for restarts). Either way the row's own
  clause is not involved, and it is not new: in Stage 1, I1b fired on #1987 in 13 of 50 F trials (0.1.20), 11 of 50
  P trials and 10 of 10 calibration trials. The blind walk later answered this: created machines lag 8 to 67 ms
  too after a cold boot, and a restart is a cold boot that virtax does not promise to set ([walk.md](walk.md)). So
  the restart hits are a checker false alarm.

Histories: release `heldout`. `recheck.yml` downloads and rechecks it with the Stage 1 and exploratory releases, but
no completed recheck run has covered it yet (the last one, 53205620762, predates it). The local copies were
checked instead: `python -m store.history verify results/heldout results/exploratory` reproduces all 435 committed
verdicts (100 held-out, 335 exploratory).
