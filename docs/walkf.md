# Blind random walk with storage faults

Written and committed before any trial of it ran; the git history of this file is the record of that order. Not
preregistered and never counted in Stage 1 ([prereg/exploratory.yaml](../prereg/exploratory.yaml), row `walkf`).

## Plan

The blind walk ([walk.md](walk.md)) ran random legal ops with no faults. This row runs the same kind of walk while
the storage server is ended under it. `driver/workloads/rwalkf.py` draws, per seed:

- 40 ops from the phase model's legal (op, machine) pairs, exactly as `driver/generator.py` `random_walk` does for
  row `walk` (at most 4 machines, no resize). It uses this row's own seed stream, so seed s of `walkf` is not seed s
  of `walk` plus faults; the two rows are compared as rates, not pair by pair.
- then, from the same rng, 2 to 4 faults on `virtax-storage`, each fired just before a drawn walk op (o1 to o39,
  never two before one op). A fault is a SIGKILL of the unit's main process (as #2821's row ran it; the unit's
  `Restart=on-failure` brings it back after its 2 s `RestartSec`) or a `systemctl restart` (as #2726's and #1992's rows
  ran it), chosen uniformly, except that a kill is never drawn right after a kill: `systemctl kill --kill-whom=main`
  fails while the unit is between its end and its restart, with no main process.
- one more `restart` of virtax-storage just before the cleanup's first op (c0), as in #2726's row, so cleanup always
  runs on a fresh storage server and the next trial does not start on a dirty pool. It comes after the settle and
  observe windows, so no settled instant is judged after it.

Left out: faults on the vmm and the worker (a SIGKILL of either ends every guest's run, so the walk would go on
against machines that are all gone, and no earlier row ran them), and every fault that needs a second worker, a
network device or a filled pool (`reset`, `netem`, `pool_fill`).

The faults fire only in an arm that runs the row's fault plan: `generator.nemesis_plan` gives arm A0 none. So the
row runs as arm `CAL` (the row's faults, as P and F run them, on the release given), on 0.1.29, the release of the
walk, seed lines 0-29 of `prereg/seeds.txt`, three blocks of 10, one runner install each:
`scripts/run-row.sh walkf CAL 0.1.29 10` with `FIRST=0`, `10`, `20`. Checker, thresholds and harness are exactly as
for every other row. Each trial is judged by `checker.check` (the stored verdict) and by
`checker.revised.check_revised` ([revised-checker.md](revised-checker.md)); `python -m report.walkf` writes both to
`results/tables/walkf.md`, and `python -m report.exploratory` gives the row's line in
[exploratory.md](../results/tables/exploratory.md).

## What virtax promises across these faults

From [internals/storage](https://docs.virtax.dev/internals/storage.md), "When a worker stops":

- "A storage server that ends under running machines loses none of their disk requests and does none twice."
- "Each machine's vmm keeps which requests the server had taken and not answered" and "does exactly those again when
  the server is back."
- "A storage server that is told to stop pushes what the pool lacked at that moment" and "serves the machines' disks
  meanwhile, so a machine that writes on goes on through the push" (the `restart` fault: systemd's SIGTERM is that
  stop).

No new clause judges these. They are the existing ones ([promises.md](promises.md), line 69): I3a (a flushed record
of the probe's disk log is never lost, across every op and fault), I6b (a grow's size is what the running guest
sees once settled, the clause #2821 broke when the grow landed while the link was down), I6a (every op reaches a
terminal state within B, 30 s, which a server back in about 2 s must not stretch) and I6a' (no machine exits with no
op or fault on it; a storage fault's pid map names every machine, so an exit after one is counted as caused).

## Prediction

Over the valid trials of seed lines 0-29:

> **check_revised's hits of every clause but I5 total at most 26. I3a, I6a' and I6b fire in no trial.** I5 (copies
> sharing their first draw, the walk's one virtax finding) is not bounded.

Why 26: the fresh walk on seed lines 30-59 gave 18 such hits on 30 valid trials under check_revised (I2b 11, I6a 4,
I1d 2, I3d 1; [walk_revised.md](../results/tables/walk_revised.md)), from schedules of the same kind. The faults
(about 90 over 30 trials) should add none of their own if virtax keeps the promises above: a request the server had
taken is done again when it is back, and the server is back within about 2 s, far inside B. The bound leaves room
for 8 hits more than the walk's count: the walk's own spread (11 other hits on 26 trials in seed lines 0-29, 18 on
30 in 30-59), and the clauses a short disk stall may touch in legal behaviour, I1d (a timer late while the probe
waits on its disk log) and I6a (an op whose answer waits on the server coming back, near B only if something
hangs). More than 26 would mean the faults add hits beyond the walk's; each would then be read in its history and
sorted, as in [walk.md](walk.md), into a virtax behaviour against its promise, a harness fault, or a checker false
alarm. Any hit of I3a, I6b or I6a' would be read first as a possible broken storage promise.

Under checker.check the walk's false alarms (I1b, I3d, I2b, I6a, I1d, I2c) are expected again, at about the walk's
rates; they are reported, not predicted.

## Results

30 trials on 0.1.29, seed lines 0-29, all valid; every verdict reproduces from its history (`python3 -m store.history
verify results/exploratory/walkf`). Histories: release `exploratory`, walkf-CAL.tar. Table:
[walkf.md](../results/tables/walkf.md).

**The prediction failed.** check_revised gave 552 hits of clauses other than I5, against a bound of 26: I1b 501 (one
trial), I6a 35 (17 trials), I2b 14 (9 trials), I1d 1, I3d 1. The second part held: I3a, I6a' and I6b fired in no
trial. As the prediction said, each hit was then read in its history. What follows was found after the failure, so it
is a reading, not a tested claim.

**I6a, 35 hits: ops that never end after a storage fault.** Every hit is an op not answered within B whose event never
came either. It comes in three kinds:
- 16 were asked under 5 s after a kill or restart of virtax-storage;
- 6 were on a machine paused since before the last fault, asked 6 to 35 s after it;
- 13 were later ops on a machine that already had one stuck.

Timeouts by op, with the plain walk (no faults, same op mix) beside them. Ops on an already-stuck machine are left out:

| op | asked under 5 s after a fault | 5-30 s after | later | plain walk |
|---|---|---|---|---|
| hibernate | 8/21 | 0/38 | 0/36 | 0/182 |
| fork | 5/13 | 0/12 | 3/35 | 2/88 |
| capture | 3/26 | 5/61 | 1/63 | 9/246 |
| stop, start, start_from_point, pause, resume, wake | 0/60 | 1/117 | 0/147 | 0/661 |

Asked 5 s or more after a fault by a machine not already stuck, the ops timed out:
- on a machine paused since before the fault: 7 of 8;
- on a running machine: 0 of 42.

The stuck op does not finish late, it never finishes:
- a capture's point is captured and never ready, and fails when the machine is finally stopped;
- no hung hibernate reaches hibernated;
- no fork's child is made.

Meanwhile ops on the other machines run normally: a fork of another machine was answered in 3.39 s right after one
such timeout. The machine comes back only when it is stopped (30 to 138 s after the hung op), or at the next storage
restart. Two of the 35 were answered on their own, late (36 and 43 s). Three also fit the documented wait for a device
the point does not name (the neighbour case in [revised-checker.md](revised-checker.md)); they are counted as unclear.

virtax's storage page says each vmm "does exactly those [requests] again when the server is back", and it says nothing
about machine ops blocking. Reading: a virtax fault on 0.1.29, not the cost of a 2 s outage. The server was back and
serving other machines while these ops stayed stuck, most often on machines that were paused across the fault. Reported since as [boxd-sh/virtax#3383](https://github.com/boxd-sh/virtax/issues/3383). Before that, no open
or closed issue described it; the nearest, [#2448](https://github.com/boxd-sh/virtax/issues/2448) and
[#2164](https://github.com/boxd-sh/virtax/issues/2164), were fixed in 0.1.24 and 0.1.22. Its cause inside virtax cannot
be seen from the probe; a worker or storage log from a runner would settle it. See
[virtax-notes.md](virtax-notes.md) note 20.

**I1b, 501 hits, one trial:** a fork made 0.79 s after a storage restart whose guest clock kept a steady offset of
about -56 ms until cleanup. It shows no jump and no backward step. The storage fault is not the cause: 24 of the
row's 77 copies lag more than 50 ms, and copies made near a fault lag less (median -26.8 ms against -37.8 ms). This is
the known class of a copy's clock left behind ([virtax-notes.md](virtax-notes.md) note 1). This copy is simply the
only one that lived through a settled window.

**I2b, 14 hits:** the #246 class as in triage C (parent paused in 10, hibernated in 4); in 5 the window's top comes
from lines tagged to a parent already removed (the host-service tagging limit in [limits.md](limits.md)).
**I1d, 1:** a timer 6.6 ms late during an unplug 0.6 s into a cold boot; unclear, most likely legal. **I3d, 1:** the
D3 early-cut class, its record never arriving because the copy was stuck by the I6a hang above.

Without the I6a hang the other non-I5 hits are 517, 501 of them from one copy's steady clock offset; with that trial
set aside, 16, inside the bound. That count is after the fact and is not offered as the prediction holding.
