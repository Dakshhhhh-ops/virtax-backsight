# Ops left hanging by a storage restart: the other two cells

Written and committed after row storehang's trials and before any trial of this row ran; the git history of this file
is the record of that order. Not preregistered and never counted in Stage 1
([prereg/exploratory.yaml](../prereg/exploratory.yaml), row `storehang2`).

## Why this row

Row storehang held ([storehang.md](storehang.md), "Results"). On 0.1.29, E's hibernate timed out in 30 of 30 trials
and L's in 0 of 30. But E and L differ in two things at once. E's machine was paused at its restart and asked about
1 s after it. L's was running at its restart and asked about 40 s after it. So "paused across the restart" is not
isolated: the short delay could matter instead, or as well. Pz (paused, a capture 15 s after) timed out in 30 of 30,
which points at the pause, but Pz is a capture, not a hibernate. This row runs the two hibernate cells storehang left
out:

| machine at its restart | asked ~1 s after | asked ~40 s after |
|---|---|---|
| paused since before it | storehang E: 30 of 30 | **P40 (this row)** |
| running | **R1 (this row)** | storehang L: 0 of 30 |

## Plan

`driver/workloads/rstorehang2.py`, the same schedule for every seed. Two probe machines on the one worker are made back
to back by the same create as storehang's (no data disk: eth0 and the probe's disk log). Each has a `systemctl restart`
of virtax-storage of its own. In order:

1. create R1 (m0) and P40 (m1).
2. **R1**: hibernate R1 is sent 10 s after create P40 was answered. Restart R_R1 fires just before it is sent, and
   `systemctl restart` returns once the unit is back, so R1 is asked about 1 s after R_R1 (storehang's E: 0.72 to
   1.64 s). Both machines were running at R_R1.
3. **P40**: pause P40 is sent 5 s after hibernate R1 was answered or given up. Restart R_P40 fires on a timer 5 s after
   the pause is sent (pauses were answered in 0.02 to 0.08 s in walkf), so P40 has been paused for about 5 s when it
   fires. Hibernate P40 is sent 45 s after the pause was answered, so about 40 s after R_P40 (storehang's L: 40.01 to
   40.38 s).
4. cleanup as in every row, with one more restart of virtax-storage just before its first op (c0).

Why this order: R1 is answered, or given up at B, before P40 is paused and before R_P40 fires. So a stuck P40 cannot
hold up R1, and R_P40 cannot end a hang of R1 (walkf saw a stuck machine come back at the next storage restart). In
storehang, L was hibernated normally in every trial while E and Pz were stuck on the same worker. P40 comes last, so
its hang holds up nothing but the cleanup. Every restart is keyed to an op sent before the wait, never after it, for
the reason given in [storehang.md](storehang.md).

The row runs as arm `CAL` on 0.1.29, over seed lines 0-29 of `prereg/seeds.txt`, in three blocks of 10 with one
runner install each: `scripts/run-row.sh storehang2 CAL 0.1.29 10` with `FIRST=0`, `10`, `20`. Checker, thresholds
and harness are as for every other row. A trial is valid when its verdict has no `harness_error`.
`python -m report.storehang` writes [storehang2.md](../results/tables/storehang2.md).

## What the data says so far

The walkf subsets, counted as in [storehang.md](storehang.md) (the last storage fault before the ask, the machine's
phase at that fault and at the ask, cleanup ops and machines already stuck left out), and storehang's results:

| evidence | timed out | cell |
|---|---|---|
| walkf: hibernate under 5 s after a fault, machine running at the fault and at the ask | 1 of 11 | R1 |
| walkf: hibernate under 5 s after a fault, machine running at the fault (some paused before the ask) | 4 of 14 | near R1 |
| walkf: any op under 5 s after a fault, machine running at the fault and at the ask | 3 of 75 | near R1 |
| walkf: any op 5 s or more after a fault, machine paused at the fault and at the ask | 7 of 10 | P40 |
| walkf: of those, 30 s or more after | 2 of 3 | P40 |
| storehang Pz: capture 15 s after a restart, machine paused across it | 30 of 30 | near P40 |
| storehang E: hibernate ~1 s after, paused across | 30 of 30 | paused, early |
| storehang L: hibernate ~40 s after, running at it | 0 of 30 | running, late |

No hibernate of a machine paused across a fault was asked 5 s or more after it in walkf, so no subset matches P40
exactly.

## Prediction

An op **times out** when the driver has no answer to it within B: its record's status is `error:timeout`. Over the
valid trials of seed lines 0-29:

> **P40's hibernate times out in at least 13 of the valid trials, R1's in at most 5, and the one-sided Fisher test of
> P40 against R1 gives p < 0.05.**

The prediction fails if any one part fails. An op that was never asked (status `not_sent`, or no record) counts as not
timed out. The thresholds are counts and do not change if some trials are void.

Why these numbers:

- **P40, at least 13.** The paused-across ops asked 5 s or more after a fault, walkf's 7 of 10 with storehang's Pz,
  come to 37 of 40. Their one-sided 90% Clopper-Pearson lower bound is 0.84, and at that rate 13 or more of 30 comes
  with probability above 0.9999. On walkf's 7 of 10 alone it is 0.9994. It is still a claim: at storehang L's rate, or
  walkf's 1 of 11, 13 of 30 is all but impossible.
- **R1, at most 5.** walkf's matching subset is 1 of 11 (9%). At that rate, 5 or fewer of 30 comes with probability
  0.95. At the subset's 90% upper bound, 0.31, it would come with 0.06 only: 11 hibernates are little to go on, and
  this is the part most likely to fail.
- **Fisher p < 0.05.** With 30 valid trials each, P40 at 13 and R1 at 5 give p = 0.024, so the two count bounds imply
  this part at n = 30. It is stated on its own because with fewer valid trials they do not imply it. P40 and R1 are
  in the same trials, so the test treats their outcomes as independent.

Not predicted: the block-level p of P40 against R1 (exact permutation, the blocks of 10 as units). With three blocks a
probe its smallest possible value is 0.05, so it cannot fall below 0.05 whatever happens. It is reported, as for
storehang.

**What each outcome would mean.**
- P40 holds and R1 holds: the pause is what matters. A machine paused when virtax-storage restarts cannot be hibernated
  afterwards, early or late, and a running machine can be, early or late. With storehang, all four cells are seen.
- R1 times out in 6 or more: an early ask matters on its own, for running machines too. The more R1 hangs, the more
  of storehang's E/L gap the delay explains rather than the pause.
- P40 times out in 12 or fewer: the paused machine's hang wears off with time. Storehang's Pz, 15 s after, suggests
  otherwise, so this would say the window closes between 15 and 40 s, or that a capture and a hibernate differ.
- Both fail: neither factor alone; the hang would need a paused machine asked early, as E was.

A failed part is reported as failed. It is then read in the histories, and the thresholds are not revised after the
fact.

Besides these counts, `checker.check` judges every trial as usual. A timed-out op shows up as I6a. Its line in
[exploratory.md](../results/tables/exploratory.md) is reported, not predicted.

## Results

30 trials on 0.1.29, seed lines 0-29, three blocks of 10, all valid. Every verdict reproduces from its history.
Histories: release `exploratory`, storehang2-CAL.tar. Table: [storehang2.md](../results/tables/storehang2.md).

**The prediction held**, every part of it:
- P40's hibernate timed out in 30 of 30, against at least 13 predicted. It was asked 40 s after a restart, on a machine paused since before it.
- R1's timed out in 4 of 30, against at most 5. It was asked 0.7 to 1.6 s after a restart, on a running machine.
- The one-sided Fisher test of P40 against R1 gives p = 3.9e-13, against below 0.05. That p is trial-level; the block-level p is 0.05, the smallest three blocks a probe can give.

None of the 34 stuck ops completed later; all 26 R1 hibernates that were answered reached hibernated.

With [storehang.md](storehang.md) the four cases are now all measured, each in 30 trials on 0.1.29:

| machine at the restart | asked ~1 s after | asked ~40 s after |
|---|---|---|
| paused | 30/30 time out (storehang E) | 30/30 (P40) |
| running | 4/30 (R1) | 0/30 (storehang L) |

So being paused across the restart is the main factor in the machine being left stuck, whether the op comes 1 s or 40 s later (on one release, one node, with the ops in a fixed order in each trial). A running
machine asked within about 1.5 s of the restart also sometimes hangs (4 of 30), a smaller effect of its own.

