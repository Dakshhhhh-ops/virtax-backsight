# Ops left hanging by a storage restart

Written and committed before any trial of it ran; the git history of this file is the record of that order. Not
preregistered and never counted in Stage 1 ([prereg/exploratory.yaml](../prereg/exploratory.yaml), row `storehang`).

## Why this row

Row walkf's prediction failed ([walkf.md](walkf.md), "Results"). Reading its I6a hits afterwards showed ops on 0.1.29
that were never answered within B (30 s) and never completed after a kill or restart of virtax-storage
([virtax-notes.md](virtax-notes.md), note 20). That reading came after the failure, from a walk whose ops were drawn at
random, so it is not a tested claim. This row tests it on a fixed schedule with the prediction below written first.

The subsets of walkf this row matches, over its 30 histories. Each op is placed by the last storage fault (kill or
restart) before it was asked and by its machine's phase, as the driver's answered ops left it, at that fault and at
the ask. The cleanup's ops are left out, and so is every op on a machine that already had a timed-out op:

| subset | timed out | probe it matches |
|---|---|---|
| hibernate asked under 5 s after a fault, machine paused at the fault and at the ask | 4 of 4 | E |
| capture asked 5 to 30 s after a fault, machine paused at the fault and at the ask | 4 of 4 | Pz |
| any op asked 5 s or more after a fault, machine paused at the fault and at the ask | 7 of 10 | Pz |
| any op asked 30 s or more after a fault, machine running at the fault | 0 of 49 | L |
| of those, a pause or a hibernate | 0 of 12 | L |
| hibernate asked under 5 s after a fault, machine running at the fault | 4 of 14 | (not E) |
| capture in the plain walk, no faults | 9 of 246 | (baseline) |

## Plan

`driver/workloads/rstorehang.py`, the same schedule for every seed. Three probe machines on the one worker are made
back to back by the same create (no data disk, as every machine the driver makes: eth0 and the probe's disk log), so
each has run for at least 7 s before the first fault. Each probe has a `systemctl restart` of virtax-storage of its
own (the fault rows #2726, #1992 and walkf ran). In order:

1. create E (m0), L (m1), Pz (m2).
2. **L**, the control: restart R_L fires on a timer 10 s after create Pz is sent, while the driver waits. Pause L is
   sent 44 s after create Pz was answered, so about 35 s after R_L (the creates took 1.1 to 2.5 s in walkf), and
   hibernate L 5 s after the pause was answered, so about 40 s after R_L. L was running at R_L: it is never paused
   across a fault, and both its ops are asked late.
3. **Pz**: pause Pz is sent 5 s after hibernate L was answered or given up. Restart R_P fires on a timer 5 s after
   the pause is sent (pauses were answered in 0.02 to 0.08 s in walkf), so Pz has been paused for about 5 s when it
   fires. Capture Pz is sent 20 s after the pause was answered, so about 15 s after R_P.
4. **E**: pause E is sent 5 s after capture Pz was answered or given up, and hibernate E 5 s after the pause was
   answered. Restart R_E fires just before hibernate E is sent, and `systemctl restart` returns once the unit is
   back, so E is asked about 1 s after R_E (0.03 to 1.7 s, median 1.06 s, after walkf's restarts). E was running at
   R_L and R_P, and paused for about 5 s at R_E.
5. cleanup as in every row, with one more restart of virtax-storage just before its first op (c0), as in walkf and
   #2726, so cleanup can stop a machine a hang left stuck and the next trial starts on a clean pool.

Why this order: each probe's op is answered, or given up at B, before the next restart fires. No restart can end an
earlier probe's hang (walkf saw a stuck machine come back at the next storage restart), and none lands while a probe's
op is in flight. L comes first, before any op on E. E comes last, so its hang holds up nothing but the cleanup. In
walkf, ops on other machines ran normally while one machine was stuck, so a stuck L or Pz should not change E's
outcome. Every restart is keyed to an op sent before the wait, never after it: the driver sleeps an op's `after_s`
before it sends the op, so a restart keyed to the op after a wait would land just before that op.

The gaps are set by the driver's waits and the timers, so they shift with how long the creates and the pauses take.
`python -m report.storehang` reports each probe's measured gap range; the prediction counts every valid trial
whatever its gap.

The row runs as arm `CAL`, because `generator.nemesis_plan` gives arm A0 no faults. It runs on 0.1.29, the release of
walkf, over seed lines 0-29 of `prereg/seeds.txt`, in three blocks of 10 with one runner install each:
`scripts/run-row.sh storehang CAL 0.1.29 10` with `FIRST=0`, `10`, `20`. Checker, thresholds and harness are as for
every other row. A trial is valid when its verdict has no `harness_error`.

## Prediction

An op **times out** when the driver has no answer to it within B: its record's status is `error:timeout`. Over the
valid trials of seed lines 0-29:

> **E's hibernate times out in at least 13 of the valid trials, L's in at most 1, and the one-sided Fisher test of E
> against L gives p < 0.05. Pz's capture times out in at least 13 of the valid trials.**

An op that was never asked (status `not_sent`, or no record) counts as not timed out. The thresholds are counts and do
not change if some trials are void.

Why these numbers. Each threshold should hold with probability about 0.9 or more at the rate walkf's matching subset
shows, and still be a claim the other subsets would fail. E's and Pz's subsets are small (4 of 4 each), so their
observed rate of 1 would make any count hold. So the rate used is the one-sided 90% Clopper-Pearson lower bound for
4 of 4, 0.56:

- **E, at least 13.** At 0.56, 13 or more of 30 comes with probability 0.95. At the rate for a machine running at the
  fault, 4 of 14 (29%), it comes with probability 0.06, and at the plain walk's capture rate (3.7%) with 2e-11. So
  this part says that being paused across the restart is what hangs the early hibernate.
- **L, at most 1.** walkf: 0 of 49 ops asked 30 s or more after a fault by a machine running at it (0 of 12 pauses and
  hibernates). At a true rate of 2%, at most 1 of 30 comes with probability 0.88. One is allowed for a hang with
  another cause.
- **Fisher p < 0.05.** With 30 valid trials each, E at 13 and L at 1 give p = 0.0002. The two count bounds imply this
  part at n = 30. It is stated on its own because with fewer valid trials they do not imply it. E and L are in the
  same trials, so the test treats their outcomes as independent.
- **Pz, at least 13.** At 0.56, 13 or more of 30 comes with probability 0.95, and at the wider paused-across rate, 7 of
  10 (70%), with probability 0.999. At the plain walk's capture rate (3.7%) it comes with 2e-11.

**What counts as the claim failing.** The prediction fails if any one part fails: E times out in 12 or fewer valid
trials, L in 2 or more, Fisher p is 0.05 or more, or Pz times out in 12 or fewer. `python -m report.storehang` gives
each part as held or failed. If E's part fails and Pz's holds, the early window is not what walkf's reading says: a
machine paused across a restart hangs when asked 15 s later, but not 1 s later. If Pz's part fails, the
paused-across reading, which rests on 10 ops, is wrong. If L's part fails, late ops on 0.1.29 hang after a restart
even on a machine that was running at it. A failed part is reported as failed. It is then read in the histories, as
[walkf.md](walkf.md) did, and the thresholds are not revised after the fact.

Besides these counts, `checker.check` judges every trial as usual. The timed-out ops show up as I6a, so I6a is expected
in most trials. Its line in [exploratory.md](../results/tables/exploratory.md) is reported, not predicted.

## Results

30 trials on 0.1.29, seed lines 0-29, three blocks of 10, all valid. Every verdict reproduces from its history.
Histories: release `exploratory`, storehang-CAL.tar. Table: [storehang.md](../results/tables/storehang.md).

**The prediction held**, every part of it:
- E's hibernate timed out in 30 of 30, against at least 13 predicted. It was asked 0.72 to 1.64 s after its restart, on a machine paused since before it.
- L's timed out in 0 of 30, against at most 1. It was asked about 40 s after its restart, on a machine running at it.
- The one-sided Fisher test of E against L gives p = 8.5e-18, against below 0.05.
  That p treats E and L of one trial, and the trials of one block, as independent draws. E and L ran in the same
  trials on the same worker, and a block's trials ran one after another on one runner install, so it is not a fair
  measure of how sure the result is. Not predicted, the block-level p (an exact permutation with the three blocks of
  10 a probe as units, as [exploratory.md](../results/tables/exploratory.md) gives for the bug rows) is 0.05: E 10/10
  in every block, L 0/10 in every block. That is the smallest value the test can give with three blocks a probe.
- Pz's capture timed out in 30 of 30, against at least 13. It was asked 15 s after the restart, on a machine paused since before it.

None of the 60 stuck ops finished late. No hibernated event for E came, and no point_ready for Pz, in any trial before
cleanup stopped the machines. L, in the same trials and on the same worker, was hibernated normally each time.

So the reading of walkf's hits ([walkf.md](walkf.md), [virtax-notes.md](virtax-notes.md) note 20) is now a tested
claim on 0.1.29: a machine that is paused when virtax-storage restarts cannot be hibernated or captured afterwards. The
op gets no answer and never completes, even though the server is back and serves other machines. A machine running at
the restart is unaffected. In walkf the rate was lower for running machines asked within about 5 s of a fault; that
case is not tested here. E and L differ both in the machine's state at the restart and in the delay, so the pause
is not isolated from the delay by this row; row storehang2 ([storehang2.md](storehang2.md)) runs the two other cells. The cause inside virtax (most likely a paused vmm not reconnecting to the restarted server)
cannot be seen from the probe.

The control L differed from E in two ways, its state at the restart and the delay. Row storehang2 measured the two
missing cases ([storehang2.md](storehang2.md)): paused and asked 40 s after, 30 of 30 time out; running and asked
about 1 s after, 4 of 30. Being paused across the restart is the main factor.

## Standalone reproduction

Reported upstream as [boxd-sh/virtax#3383](https://github.com/boxd-sh/virtax/issues/3383), with this script.

`scripts/repro-storehang.py` does the same with nothing but the virtax SDK and `systemctl`, for anyone with a
one-host install. Each round makes a paused and a running machine, restarts virtax-storage, and asks both to
hibernate 1 s later. Run on a fresh 0.1.29 install on a GitHub runner (trial.yml with `repro=storehang`, run
53318728151): the paused machine's hibernate got no answer within 30 s in 10 of 10 rounds, and the running
machine's was answered in 10 of 10.

## Across releases (plan, committed before any of its trials)

Which release the hang first appears in. The same schedule (`driver/workloads/rstorehang.py`, unchanged) runs on
0.1.25, 0.1.26, 0.1.27 and 0.1.28, arm CAL, two blocks of 10 (seed lines 0-19) each. This is descriptive: no bound is
predicted. Its readout per release is E's and Pz's timeouts against L's, in the same table as on 0.1.29. A release where
E and Pz time out in most trials has the hang; one where they do not has not. Older releases had other storage bugs
fixed (#2448 and #2421 in 0.1.24), so a trial that ends for another reason is read from its history, not counted as
either. Results go under this heading; `results/tables/storehang.md` keeps the 0.1.29 row as the tested claim.
