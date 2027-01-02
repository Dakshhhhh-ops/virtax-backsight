# The revised checker

`checker/revised.py` exposes `check_revised(history, env, params)`: `checker.check` with five deviations written
after the blind walk on 0.1.29 ([walk.md](walk.md), "Results"). It returns a verdict-like dict
(`{"revised": true, "deviations": [...], "harness_error": null, "violations": [...]}`).

It is not preregistered. It never reads a Stage 1, held-out or exploratory verdict: those are read with
`checker.check` and `checker.check_exploratory`, which are unchanged. Each deviation is a keyword argument of the
existing clause function, and its default is checker.check's reading. `check_revised` passes the argument. No module
is copied. `python -m store.history verify` gives every committed verdict again, before and after the change (611 of
611 local histories: results/exploratory 275, results/samples 26, results/heldout 100, results/raw 210).

The evidence below is from the two triage reads of the walk's 26 valid trials (seed lines 0-29 of
`prereg/seeds.txt`, runs 53279255199, 53279262991 and 53279271025). Every hit was read in its history. The deviations
were written with those histories in view, so only a fresh walk (seed lines 30-59) can test them.
`python -m report.walk_revised` judges that walk and writes [results/tables/walk_revised.md](../results/tables/walk_revised.md).

## D1. I1b: not judged after a cold boot

**Change.** `i1_clocks.i1b(skip_cold_boot=True)`. A clock sample is not judged when the latest ok op asked by then
that let its machine's guest run (create, start, start from a point, fork, wake, resume) was a `create` or a `start`.
A machine with no such op recorded is still judged.

**Why.** I1b fired in 14 of 26 trials, on about 7,000 samples on 14 machines. Every hit is on a machine whose guest
last did a cold boot:

- 6 on created machines the schedule never stopped (seeds 14502255285767560638, 18077818665282452066,
  9970033189291836885, 8951486411584636539, 1228872065020003088, 9642302775301118979);
- 4 on created machines after a stop and a start;
- 4 on copies after a stop and a start.

In all, 14 of the 23 cold-booted machines were over the bound. None of the 15 machines that last came back by a start
from a point, a fork, a wake or a resume was over it (worst -39 ms). Each boot sets one fixed offset, 8 to 67 ms
behind, and it holds within 0.3 ms until cleanup. virtax promises a set clock only where the guest resumes from saved
state. The points docs say "the kernel reseeds its random pool and sets the clock", and the machines docs say "Its
wall clock is set at the resume". They promise nothing for a fresh boot.

**Cost.** A created or restarted machine's wall clock is not judged at all, however far off it is. This includes the
18 I1b trials of exploratory #2869, where every flagged machine is a created one. check_revised also drops I1b from
9 held-out trials, from 10 Stage 1 trials (#1987 CAL on 0.1.19; no Stage 1 detection rests on I1b), and from the
sample `1987-P-0.1.19-12106734324640482451`, a copy after a stop and a start. Under check_revised no other clause
changes on any local history outside the walk, and no clause is gained anywhere. Those
verdicts are still read with checker.check.

## D2. I2b and I2c: canary reports per (lineage, boot), and I2b on a copy's first own read

**Change.** `i2_memory.i2b(by_boot=True, first_own_read=True)` and `i2_memory.i2c(by_boot=True)`. `g_before` and
`g_after` read only the reports of the read's own boot (`Index.g_before(L, t, boot=...)`):

- For I2b, that is the boot of the parent's probe, which the copy carries over from the cut.
- For I2c, a move, back or wake keeps the boot.

The per-boot series holds the `canary_g` reports plus both ends of each `canary_g_span` that `finalize` folded (these
are real reports). The inner reports of a span are lost. That can only widen a window, never narrow one.

I2b judges only each copy's first `before_first_write` read. A read is skipped as a resend when another machine's
record with the same (boot, seq, pages) reached the recorder first. Then the copy's next read is its first own one.

**Why.**

- **I2b mixed boots: 23 of its 36 hits, in 11 trials.** A stop and a start restart the counter at 256, so the window
  takes its upper bound from the new boot and its lower bound from the old one. For example, seed
  11757491291394700139 gave `cut g* in (58112, 58112) outside window [49664, 512]`. Under D2 the window is
  [49664, 549120], built from the cut's own boot, and the cut fits.
- **I2b judged reads after a wake as the copy's cut: 5 hits in 4 trials** (seed 16001355513281127803, r112163).
- **I2b counted resent lines of another machine: 1 hit, and 3 more that overlap** (seed 14414906982627935080, r18833).
  Re-read after the change, r18833 holds its own `(boot, seq)` and other pages than the parent's line of that seq. It
  is the copy's own read, and it is now judged as class 4.
- **I2c read an earlier boot: 1 hit** (seed 4358175234334727763, `region after wake is older (188160) than reported g
  246272`; the 246272 was reported before a forced stop).

**Cost.**

- Reads after a wake are judged by neither I2b nor I2c.
- A copy's later reads are not judged.
- A read that exactly repeats (boot, seq, pages) of an earlier read of another machine is not judged.
- In a finalized history, a window bound that sat inside a folded span is looser than the true one.

**Not changed: class 4.** The parent was paused or hibernated at the cut: 7 hits in 4 trials, the #246 class
([limits.md](limits.md) section 2). The triage draft removed the upper bound there. That is not one of these
deviations, so I2b still fires on it. Under check_revised it is all 8 of I2b's hits on seed lines 0-29: 7 on forks of
paused parents and 1 on a capture of a hibernated one.

## D3. I3d: a cut taken before the parent's first disk open finished

**Change.** `i3_disk.i3d(excuse_early_cut=True)`. A copy's `fresh` first `disk_format` is excused when all of these
hold:

- its `boot` is not None and is a boot that some ancestor lineage's probe records carry;
- the copy's next `disk_format` is `existing`;
- that next record has the same `disk_id`.

**Why.** There were 24 hits in 14 trials, all `started from a point on a blank disk`. In 24 of 24:

- the fresh record's boot is an ancestor's;
- no ancestor had reported a `disk_format` before the cut;
- the next record is `existing` on the same disk id.

The cuts fell in the probe's first second (its first own seq is 19 to 95). The probe draws the disk id, zeroes and
writes the header, and only then reports. So a copy cut during that work finishes the open on its own disk (example:
seed 11812570524597564807, r11735). A blank point disk under memory that had already opened the log reads
`header_lost`, and that is still caught.

**Cost.** A copy that carries its parent's boot, reports `fresh`, and then finds its own header again is not checked
for whether its point's disk was blank. Such a copy started its log on the disk it has. `header_lost`, a second
`fresh`, a foreign `existing`, and a fresh disk under a new boot all still fire.

## D4. I1d: a suspension holds until the op that lets the guest run

**Change.** `i1_clocks.i1d(hold_until_release=True)`, through `Index.held_windows(m, hold_until_release=True)`. The
hold of a pause or hibernate lasts until the ack of the next resume, wake, stop, remove, start, move or back on the
machine, not until the ack of the next op of any kind. With no such op, it lasts to the end of the history.

**Why.** There were 2 hits, in 2 trials:

- seed 8951486411584636539, r38880: hibernate, grow, wake;
- seed 14308859698746935875, r64: hibernate, capture, wake.

In both, the timer waited inside the wake. The hold had ended at the grow's or the capture's ack, yet both of those
leave the machine hibernated ("Capturing a hibernated machine doesn't wake it").

**Cost.** A timer that is late while a capture, grow, plug or unplug of a suspended machine is under way, or during
the wake, is excused by up to that whole span. The other 2 I1d hits are not of this class, and they still fire:

- seed 1777058263770017631, r10415: a copy's lines were tagged as the removed machine whose address it reused. This is
  a harness attribution fault.
- seed 5453916417506916005, r3163: a timer 10 ms late during a graceful stop. This is unresolved.

## D5. I6a: a capture or fork of a paused machine waiting for a device change

**Change.** `i6_settle.i6a(excuse_paused_device_wait=True)`. This changes the ack half only. A capture or fork that is
not acked within B is excused when all of these hold:

- its machine (the fork's `args.parent`) was paused at `t_req`, judged by its latest phase event;
- an ok plug or unplug on that machine was asked after that event;
- no resume on it was asked within B of `t_req`.

**Why.** There were 8 hits in 6 trials (6 captures and 2 forks), for example seed 8951486411584636539, r37545 and
r37575. Of the 159 captures and forks in the walk:

- 8 of 8 on a paused machine with a plug since the pause timed out;
- 27 of 27 other captures and forks of paused machines were acked in time.

The points docs say: "While the machine has a device the point doesn't name, the capture waits". The driver
serialises ops per machine, so the resume that would end the wait is never asked.

**Cost.** In this situation a capture or fork that never ends is not reported, even if something else hangs it. The
triage's stronger condition was not adopted. It would have required the point to be ready or failed within B of the
machine's next phase event.

## Everything else

I1a, I1c, I2a, I2d, I3a-c, I4a-c, I5, I6a's event half, I6a', I6b and I6c are checker.check's. They run in the same
order, so a history no deviation touches gives the same violation list (`tests/test_revised.py`).

All 24 killing mutants of `tests/mutants.py` are still caught under their own clause by check_revised, with
check_exploratory for the exploratory mutants M21 to M24:

- 1,440 mutated histories over the 60 base histories of `tests/test_mutation.py`;
- `tests/test_revised.py` re-runs the check on 20 of them.

No equivalent mutant is flagged. The model histories carry no `boot`, so under D2 they use one series per lineage,
as before.

## Seed lines 0-29 under check_revised (seen before the revision)

26 valid trials:

| clause | trials fired / valid | hits | cause |
|---|---|---|---|
| I5 | 8/26 | 11 | copies from one point share their first random draw (virtax, against its promise) |
| I2b | 5/26 | 8 | cut of a paused or hibernated parent (#246 class, not a deviation) |
| I1d | 2/26 | 2 | address-reuse attribution (harness), and 10 ms late in a graceful stop (unresolved) |
| I6c | 1/26 | 1 | point leaked by the driver's cleanup (driver fixed since) |

Under checker.check the same trials have I1b 14, I3d 14, I2b 14, I6a 6 and I1d 4 ([walk.md](walk.md)).

## Prediction for seed lines 30-59

Written on 2027-01-02, before any trial of seed lines 30-59 existed:

> **Over the valid trials of seed lines 30-59, check_revised's hits of every clause but I5 total at most 20.** I5 (copies sharing first draws, the one virtax finding of seed lines 0-29) is not bounded.

Of the measured 11 other hits on 26 trials, the I6c one came from a driver fault that has since been fixed. What
remains is the I2b suspended-parent class (8) and I1d (2). That rate, over up to 30 trials, gives about 11 expected
hits. The number 20 leaves room for the clustering seen (one trial gave 3 I2b hits). The other hits are expected to
be I2b on paused or hibernated parents and I1d. A hit from I1b, I3d, I6a or I2c of a kind the deviations cover would
mean a deviation is wrong. `report/walk_revised.py` prints the count against this bound.

## Result on seed lines 30-59

Run after the prediction above was committed (runs 53286471655, 53286476520, 53286481660; all 30 trials valid;
histories in release `exploratory`, walk-A0-30-59.tar). Table: [walk_revised.md](../results/tables/walk_revised.md).

- **The bound held: 18 hits of clauses other than I5, against at most 20.** The same 30 trials under
  `checker.check` carry I2b in 20, I3d in 16, I1b in 6, I6a in 4, I1d in 3, I2c in 1 and I5 in 4.
- **The sentence after the bound did not hold in full.** It said a hit of I3d or I6a of a kind the deviations cover
  would mean a deviation is wrong. I6a fired 4 times in 2 trials (4964482603928186180, 13532472891047644653). None is
  the case D5 excuses; that case did occur in these trials and was excused. All 4 are one neighbouring case D5 does
  not cover: a plug asked while the machine runs, a pause within 10 ms of it, then a capture or fork of the paused
  machine that waits. It is most likely the same documented wait, with the plug not yet made when the pause landed,
  but D5 was not widened: that would be tuning on the trials that test it. I3d fired once (17567801631903900460,
  "started from a point on a blank disk"): the copy's first disk record came from its own cold boot after a
  hibernation and a forced stop, on a disk that was blank at the cut, which D3 does not excuse (it excuses only an
  ancestor's boot). Most likely legal; that the first boot wrote a header which was then lost was not ruled out.
- Every I2b and I1d hit was then read in its history. I2b, 11 hits in 8 trials: all the #246 class, the parent paused
  (6) or hibernated (5) at the cut, so the copy's first read sits above a window whose top comes from the parent's
  report after it resumed or woke. In 4 of them that top came from lines tagged as a parent already removed, most
  likely a copy that took over its address and connection (below). I1d, 2 hits: both a copy's timer tagged as its
  removed parent; under the copy's own name each falls inside its start hold.
- So of the 18: none is a virtax fault; 11 are the #246 class, 4 the neighbouring I6a case, 1 I3d most likely legal,
  and 2 (plus the tops of 4 I2b windows) come from the host service tagging a copy's lines as the removed machine
  whose address it reused. That tagging fault is the harness's: the host service asked virtax who owns an address
  once per connection, fixed since for new trials ([limits.md](limits.md)).
- I5 fired in 5 of 30 trials: copies sharing their first random draw, as on seed lines 0-29.

## Third walk: seed lines 60-89, after the host service fix (plan and prediction, committed before its trials)

The host service now asks virtax who owns an address again before a line that follows a silence of 50 ms or more
(commit "host service: ask WhoIs again ..."), so a copy that takes a removed machine's address and carries on its
connection should be tagged as itself. The measure is read from the histories, with no checker in between: a probe
record tagged with a machine whose `machine_removed` event came more than 0.5 s before the record's `host_rt`. In the
60 walk trials run before the fix (seed lines 0-59) there are 138 such records, in 5 trials.

Row `walk`, arm A0, 0.1.29, seed lines 60-89 (three blocks of 10), run with the fixed host service. Prediction:

> **Records tagged with a machine removed more than 0.5 s earlier occur in at most 1 valid trial. check_revised's hits
> of every clause but I5 total at most 20.**

Why at most 1 and not 0: a hand-over faster than the 50 ms silence is still missed ([limits.md](limits.md)). The
second bound is the one seed lines 30-59 met (18 hits); with the mis-tag gone, fewer I2b tops and I1d hits are
expected, but the #246 class and the neighbouring I6a case remain. Results go under this heading.
