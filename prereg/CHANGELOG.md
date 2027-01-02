# Preregistration changelog

Every change to `prereg/` after the first commit of a file there, with its date and why. No calibration, S1 or S2
trial had been recorded under `results/raw/` when any 2027-01-01 change below was made, except the calibration
review (2027-01-01, no change). The 2027-01-02 entries were made after Stage 1 and change nothing Stage 1 counts; `git log -- prereg/` is the record.

## 2027-01-02: after Stage 1, exploratory clauses I6d to I6g and rows #3052, #246, #2869, #1992, #2099, #1935 and the blind walk (`prereg/exploratory.yaml`, new)

What changed in `prereg/`: one new file, `exploratory.yaml`, marked exploratory and never counted in Stage 1.
`prereg.yaml`, `ground_truth.yaml`, `s1.yaml`, `s1_selection.yaml` and `seeds.txt` are unchanged.
- `n_per_arm: 30` for #3052 was set after its first block per arm had run; for #2869, #1992, #2099, #1935 and the walk it was set before any trial of them.
- Rows #1992, #2099 and #1935 (clause I6a, no new threshold): each row's P, F, evidence, trigger and expected
  signature are in `exploratory.yaml`, committed with its `n_per_arm` before any trial of it; the workloads are
  `driver/workloads/r1992.py`, `r2099.py` and `r1935.py`. #1992's entry also records the expectation that its
  trigger ends on 0.1.20.
- The blind walk (row `walk`, arm A0, 0.1.29, `driver/workloads/rwalk.py`): its plan and prediction are in
  `docs/walk.md`, committed before any trial of it.
- The walk under faults (row `walkf`, arm CAL so its storage kills and restarts run, 0.1.29,
  `driver/workloads/rwalkf.py`): its plan and prediction are in `docs/walkf.md`, committed before any trial of it.
- Ops around storage restarts (row `storehang`, arm CAL, 0.1.29, `driver/workloads/rstorehang.py`): one fixed
  schedule that tests what walkf's hits showed only after the fact (virtax-notes.md note 20): a hibernate ~1 s after a
  restart of virtax-storage by a machine paused across it, against one ~40 s after a restart by a machine running at
  it, and a capture of a machine paused across one. Its plan and prediction
  (timeout counts, in `docs/storehang.md` and the row's `predicted` entry) were committed before any trial of it.
- The other two cells of storehang's 2x2 (row `storehang2`, arm CAL, 0.1.29, `driver/workloads/rstorehang2.py`),
  added after storehang's trials, whose E and L differed both in the machine's state at the restart and in the delay:
  a hibernate ~1 s after a restart by a machine running at it (R1), and one ~40 s after a restart by a machine paused
  across it (P40). Its plan and prediction (in `docs/storehang2.md` and the row's `predicted` entry) were committed
  before any trial of it.
- Row #2847b (`driver/workloads/r2847b.py`): #2847 with the grow's size fixed. #2847 grew the probe's disk to 2 to 2.5
  GiB, less than the 10 GiB the trial image makes, so it tested a shrink (0/30 and 0/30, docs/findings.md); #2847b grows
  to 12 to 12.5 GiB, more than the image, as the issue does. Its n_per_arm (30) was committed after #2847's trials and
  before any of its own.
- `checker/i6d_frozen.py` (new): I6d, "the API says running but the guest is frozen", with `tau_frozen` (5 s) from
  `exploratory.yaml`, chosen after measuring the committed samples (docs/limits.md). It runs only through
  `checker.check_exploratory`; `checker.check`, and so every Stage 1 verdict, is unchanged.
- `checker/i1_clocks.py`: I1d's hold spans and their overlap moved to `checker/_history.py`
  (`Index.held_windows`, `overlap`) so I6d reads the same spans; no behaviour change (`python -m store.history
  verify results/samples`: every committed verdict reproduced).
- Row #3052 (P 0.1.26, F 0.1.27) is in `exploratory.yaml`, not `ground_truth.yaml`, whose every row enters
  `results/tables/rows.md`; `driver/workloads/r3052.py` runs it. Verdicts of trials run from now on carry an
  `exploratory` field; the tables never read it.
- Later the same day, two more exploratory clauses for promises virtax documents and no clause checked, both written
  from the docs after the committed samples had been seen, both run only through `checker.check_exploratory`:
  - `checker/i6e_hibernated.py` (new): I6e, a hibernated machine stays still and capturing it does not wake it
    ("Capturing a hibernated machine doesn't wake it", docs.virtax.dev/concepts/points.md). No threshold of its own:
    it reuses `pi` (I6b's 2*pi in-flight allowance) and `B` (fault windows) from `prereg.yaml`, unchanged.
  - `checker/i6f_addresses.py` (new): I6f, no two machines hold one address and a machine from a point gets a new one
    ("Every net device gets an address that no other net device in the cluster has", concepts/networks.md). No
    threshold.
  - Row #246 in `exploratory.yaml` (`driver/workloads/r246.py`): boxd-sh/virtax PR #246, the change that made a
    capture of a hibernated machine answer the hibernation's point without waking it. A promise, not a bug: no P, no
    F (`matrix/runner.py` refuses to queue such a row in a campaign), run as arm A0.
  - Rejected: a fork's new hardware addresses and generation id, and its new host name (points.md promises all
    three): the probe reports none of them, so nothing recorded can check them (docs/limits.md).
  - On the 26 committed samples I6e and I6f report nothing; `python -m store.history verify results/samples`
    reproduces every committed verdict (none has an `exploratory` field).
- Later the same day, `checker/i6g_memory.py` (new): I6g, after a settled resize the guest's `MemTotal` is at most
  the memory the API records, written from virtax #2869 after the committed samples had been seen, run only through
  `checker.check_exploratory`. No threshold of its own (the bound is exact; the settle is `B` from `prereg.yaml`,
  unchanged). Row #2869 (P 0.1.25, F 0.1.26) in `exploratory.yaml` (`driver/workloads/r2869.py`), with a new driver op
  `resize` that the random walk never picks (`driver/phase_model.py` `WALK_EXCLUDED`), so every generic and row
  schedule, and its hash, is as before; no committed sample has a resize, so I6g judges none of them.

## 2027-01-02: after Stage 1, changes outside `prereg/` that touch no counted result

What changed in `prereg/`: nothing; this entry records code changed after the Stage 1 trials, so none of it is read as
tuning. The preregistered checker (`checker.check`) is unchanged since before calibration. The thresholds in `prereg.yaml` are the
preregistered values, kept by the calibration review below; no run confirmed them on a clean install.
- `store/recorder.py`: a reopened event stream resumes at `after=<last at> - 1`, not `<last at>`, so events sharing
  the last position are all asked again (virtax #2176, fixed in 0.1.22, could skip the rest of a position on
  releases before it); the dedupe drops what was already held. Reconnects are not recorded, so whether one happened
  in a Stage 1 trial cannot be read from its history; no Stage 1 row's workload restarts the control plane.
- `driver/driver.py`: every disk the driver makes carries the label `backsight-disk`, and cleanup also removes a
  labelled disk that never got a symbol. A boot disk whose create was given up at B (still pulling its image) was
  left behind, became ready in the next trial and moved that trial's pool use off its baseline: the one I6c hit of
  the held-out runs (#1987 on 0.1.23, [docs/heldout.md](../docs/heldout.md)). No counted result changes: I6c is no
  Stage 1 row's clause, so its two Stage 1 hits (#1987 P on 0.1.19) count for nothing; whether the same cause
  explains them is not checked.
- `checker/_history.py`, `i1_clocks.py`, `i2_memory.py`, `i3_disk.py`, `i6_settle.py`: keyword arguments for the
  post-hoc revised checker (`checker/revised.py`, [docs/revised-checker.md](../docs/revised-checker.md)), each
  defaulting to the preregistered behaviour; `checker.check` and `check_exploratory` pass none. All 611 local
  verdicts (results/raw, exploratory, heldout, samples) reproduce before and after.
- `driver/driver.py`: cleanup also removes a point carrying the lineage label that the driver never got an id for: a
  capture given up at B whose point became ready later (blind walk, seed 18077818665282452066 on 0.1.29, the walk's
  one I6c hit). No counted result changes: I6c is no Stage 1 row's clause.
- `driver/driver.py`: making a trial's disks and pulling its boot image is bounded by `PREP_BOUND_S` (300 s), no
  longer by B. It is no op under test, and the boot image's pull outlasted 30 s in 28 of 120 trials of exploratory
  rows #1992 and #2099, each stopped as a harness error before its first op. No verdict changes: a trial that timed
  out there has no op, and the op bounds (B, plus the grace of a stop) are unchanged. Trials after this change may
  take their first op later than they would have, never earlier.
- `driver/driver.py`: an op placed `on: same_as:<m>` is recorded `not_sent` when m was never made. Only #3073 and
  #3140 (calibration, never counted) place that way; no Stage 1 row does.
- `driver/driver.py`: an ok create records the probe disk's size (`args.disk_bytes`), so I6b's size check judges every trial; before, only a grow recorded it, and Stage 1 histories (no grow) gave I6b's size check nothing to compare. Found by running the mutators on real Stage 1 histories (`report/mutation_real.py`): M13 was never caught there. Stage 1 verdicts are unchanged (their histories have no such field); trials recorded after this change are judged on it.
- `driver/driver.py`: a create arg `probe_grow_early: <bytes>` for exploratory row #2847 (`driver/workloads/r2847.py`,
  `exploratory.yaml`): the probe's `backsight` disk is made from the trial image (not waited for), grown at once, then
  waited for; the create records `args.probe_grow` (the grow's status and answer, both answers' `ready`, the made
  size) and `args.disk_bytes` is the size the grow was answered with, or the made size when it was refused. No op
  without the arg changes: such a create still gets a fresh `PROBE_DISK_BYTES` disk and records no `probe_grow`, and
  no other row sets the arg, so every other schedule and its hash is as before (`tests/fixtures/schedule_hashes.json`).
- `driver/driver.py`: two args for exploratory rows #2088 and #2027 (`driver/workloads/r2088.py`, `r2027.py`,
  `exploratory.yaml`). A start_from_point arg `probe_disk_from: <point>`: the probe's `backsight` block is a copy of that
  earlier point's frozen disk in place of the started point's own, every other block as before; the earlier point is
  one of the op's needs, so an op whose earlier capture never made it is recorded `not_sent`. A create arg
  `most_memory: <bytes>`: the machine is made with `most` (MostGiven(memory=...)), room to grow its memory while it
  runs. No op without the args changes: a start_from_point still copies the point's own disks, a create still gives no
  `most`, and no other row sets either arg, so every other schedule and its hash is as before
  (`tests/fixtures/schedule_hashes.json`).
- `matrix/plan.py` merge skips unfinished attempts (a history with no verdict) and refuses a plain history beside a
  gzipped one; `scripts/publish-histories.sh` packs only the stage's own arms. Both change how results are
  collected, not what they are: the recheck workflow (run 53200103093) verified all 500 published histories against
  their committed verdicts.

## 2027-01-01: calibration review of I5 and `epsilon_rt` (run 53165732850): no change

What changed: nothing. `epsilon_rt` stays 0.05 s, I5 and its probe drawer stay as they are, and all 90 calibration verdicts then recorded reproduce (run 53165732850;
all 100 now, verified by recheck run 53200103093) under the committed checker (`python -m store.history verify results/raw/*/CAL/*/*.jsonl.gz`).
Judged before any S1 trial and before `prereg/s1.yaml`, from calibration (P arm) histories only.

I5 on #3073's P release 0.1.27 (10/10), which is #2980's fixed release. Not a probe or checker artefact. A copy's
shared draws are its own: each has its own seq and its own `CLOCK_MONOTONIC`, so none is a resend, and they are
several draws in a row, each taken after a `pi` sleep, so none is a draw in flight at the cut. On 0.1.27, 30 of 58
copies (8 of 10 trials) drew 2 to 6 consecutive draws equal to the source machine's own draws after the capture,
spanning up to 150 ms of guest time; 108 of the 111 shared draws reached the host service after virtax acked the
start as running. (0.1.26, #2980 P: 17 of 25 copies, runs of up to 3 draws.) The copies' hook samples all differ,
so the guest does reseed, but only later. This is virtax behaviour on this runner, and the clause judges it as it
should; the cause is being reported to the virtax maintainers privately.
Consequence for S1: #2980's F arm (0.1.27) is expected to fire I5 as well, so the row may not separate.
Correction, added 2027-01-02 after S1 from the S1 and calibration histories of #2980 (the paragraph above is kept
as written). Three details above are wrong; the finding stands. (1) "its own seq": 66 of 210 shared draws on F
carry the source's seq; each has its own `CLOCK_MONOTONIC`, and only the 5 with the source's exact (boot, seq, mono)
are resends, which I5 already drops. (2) "each taken after a `pi` sleep": the first draw of a run wakes from the
sleep that spanned the cut; only the later draws of a run (95 on F) follow a deadline sleep, and those alone rule
out a draw in flight at the cut. (3) "reached the host service after virtax acked the start": a copy's first lines
go out on the socket it inherited and are marked resent, so their `host_rt` is when they were sent, not drawn;
dated from the copy's own clock, every shared draw (F 210, P 231, CAL 52) was taken 88 to 331 ms before the ack.
S1 then showed the row does not separate: copies sharing draws 115 of 126 on 0.1.27 (F), 114 of 126 on 0.1.26 (P).

I1b after the 10 s settled window (commit 2be262d): the guest clock really is behind, not the host's stamp.
Every machine's error `real - host_rt` holds one constant offset for the whole window: the medians of its first and
last quarter agree within 0.1 ms, and no sample sits more than 7.6 ms from its machine's median, while `rtt` is
1.2 to 1.6 ms (median). Machines on one host service at one time sit at different offsets, so it is not a queue
there: created machines lag 7 to 45 ms, machines started from a point 17 to 300 ms (#3073 0.1.27; #2980 0.1.26 up
to 74 ms; #1987 0.1.19 56 to 83 ms), and a copy's lag tracks how long its start took (correlation 0.63 over 83
copies). It is a guest clock error left after a start or wake, reported to the virtax maintainers
privately. Widening `epsilon_rt` would hide it, so it stays.

## 2027-01-01: top-up rule for non-valid trials (`s1_selection.yaml` `top_up`)

What changed: an arm now needs exactly n valid trials. A trial with a harness error, or in a voided block, uses up
its seed and is replaced by the next unused seed of `seeds.txt` (the same next line for P and F), up to
`extra_seeds_max` extra seeds per arm (10 for calibration, 50 for S1). The counted trials are the first n valid
seeds in file order. An arm that cannot reach n within that cap is reported as incomplete with its reason and, for an
S1 row, enters Holm with p = 1. The rule is `matrix/seeds.py:top_up`.

Why: under the first version a single harness error in a block of 10 (below the 10% void threshold) left the arm
with 49 valid trials for good. `report/tables.py` then found fewer than n = 50 trials and reported the row as not
run, entering Holm with p = 1, whatever its counts: 29/49 against 0/50 was reported as "0 of 1 detected". Re-running
a voided block on the same seeds also left a single error in a kept block unreplaceable. Replacing every non-valid
trial by a fixed, predeclared next seed keeps the test at exactly n per arm, and the researcher still chooses nothing:
which seeds run, and which count, follow from the file order and the verdicts alone.

Not changed: thresholds (`prereg.yaml`), rows (`ground_truth.yaml`, `fix_map.yaml`), seeds (`seeds.txt`), the
selection rule, n, alpha and the correction.

## 2027-01-01: row #3140 marked as not detectable by its clause (`ground_truth.yaml`)

What changed: a `known_limit` note on row #3140. Its clause (I4c) and P/F are unchanged.

Why: #3140 is placement counting a stopping machine's memory as free, so a second machine is placed beside it. The
stopping machine is legitimately still running (its grace has not run out), and virtax reports its phase correctly
on P and on F. I4c judges heartbeats after a `stopped` event, and nothing in the bug makes one arrive early or a
heartbeat arrive after one, so I4c cannot tell P from F on this row. The row stays in the candidate list so the
preregistered selection rule is applied as written; its calibration is expected to give 0 of 10 (not eligible).

## 2027-01-01: I6a window and the `epsilon_ev` threshold (`prereg.yaml`)

What changed: a new threshold `epsilon_ev = 2.0` s (to be confirmed by calibration), and I6a's window. A waited op's
terminal event may reach the recorder up to `epsilon_ev` after the op's ack; an op not waited for has until its bound
or `epsilon_ev` after the next op on the machine was acked. An op whose machine was already in the target state is
settled by its ack. A stop that is not forced has its grace (default 10 s) on top of B.

Why: the SDK decides that an op arrived from its own reads of the machine, not from the events stream the recorder
follows, so (a) a forced stop of an already stopped machine, which every cleanup does after a row that stopped its
machine, acks with no phase event (virtax sends one only when the phase changes) and was reported as a hang on every
#2726 F trial; (b) a phase event that reached the recorder 1 ms after the next op was asked was reported as a hang;
(c) a graceful stop is allowed to take its grace, and #3140's stop has a 300 s grace by design.

## 2027-01-01: I2b's window ends at the point's readiness (`checker/i2_memory.py`)

What changed: I2b's window was `[g_before(P, t_req(k)), g_after(P, t_ack(k)) + 256]`; its upper end is now taken at
`t_ready(k)`, when the point was reported ready: the ack for a capture the driver waited for and for a fork, and for a
capture issued with `wait: false` the first of its `point_ready` event and the ack of a start from the point (never
before the ack). `store/history.py:finalize` keeps the `canary_g` reports that answer the query at each `point_ready`
event, so a finalized history gives the same verdict. Thresholds unchanged.

Why: a capture not waited for is acked in a few ms and the guest is frozen for its cut afterwards, before the point is
ready. On the #2058 F smoke runs (0.1.21, run 53147306268, 3 of 3 trials) and #1987 F (0.1.20, run 53148837222, 3 of 3)
every copy started from such a point began after the ack's window end, so a correct virtax was reported under I2b on
every trial. The clause means "one instant of the parent's memory, taken while the capture was in progress"; a
capture not waited for is in progress until its point is ready. Regression tests from those histories:
`tests/test_real_false_alarms.py`.

## 2027-01-01: I1c judges the pair across the suspension, and the probe samples the clock every pi

What changed: (1) the probe's clock period was 100 ms; it is now `pi` (20 ms, `probe/src/main.rs` `PI_MS`, held to
`prereg.yaml` by `tests/test_config.py`), on fixed deadlines so the loop's own work does not stretch it. (2) I1c's
suspension instant for a pause or hibernate was the op's `t_req`; it is now a moment virtax has reported the machine
suspended: the op's `t_ack` when the driver waited for it, else the `R` of its terminal event if that came before
the next op on the machine. A move's or back's instant stays its SWITCHING_OVER step (its `t_req` is dropped: the
guest runs on through pre-copy). `pi` and `epsilon_t` unchanged.

Why: (1) I1c allows `pi + epsilon_t` (25 ms) of guest clock advance between consecutive samples across a
suspension, which assumes a sample every `pi`. At 100 ms every suspension of #2447 F (0.1.25, run 53148413090, 4 of 4
in each of 3 trials) was reported although the clock had stood still (0.100 to 0.102 s of advance across 10 to 25
s). (2) virtax runs the guest on after the request: #2051's hibernations acked 12 to 14 s after it (run 53144821752),
so the pair around `t_req` was two samples of a running guest (reported at 100 ms apart, once per hibernation),
while the pair that spans the hibernation was never judged. The clause is about the clock across the time the machine
is suspended; the reported suspension is inside that time. Regression tests from both histories:
`tests/test_real_false_alarms.py`.

## 2027-01-01: I1b compares the guest clock with the host service's receive time

What changed: I1b read `|real(r) - R(r)|` with `settled(R(r))`, `R` the recorder's receive time. It now reads
`H(r) = host_rt(r)`, the host service's receive time (stamped on the same host as the line arrives), for both the
error and the settled test, and `R(r)` only for a record without `host_rt`. `epsilon_rt` and the `rtt/2` allowance
unchanged. I1a and I1d read guest times only, and I1c reads `R` only to place a sample before or after a suspension
instant, so none of them has this dependency.

Why: on #2058 P (0.1.20, run 53141895848, seed 14502255285767560638) a settled clock sample was 0.159 s off `R`.
Over those seconds the guest's real minus `host_rt` held at -0.015 s while `R - host_rt` grew from 0.0002 to 0.144 s:
a backlog draining between the host service and the recorder, not a wrong guest clock. The sample reached the host
service 0.14 s before the settled marker, so it was not taken at a settled instant either. `rtt` already measures
exactly the probe to host service leg, which is the leg `host_rt` closes. Regression test from that history:
`tests/test_real_false_alarms.py`.

## 2027-01-01: I1d excuses the time virtax holds the guest still

What changed: I1d was `0 <= late <= epsilon_t` for every timer. It is now `0 <= late` and `late - held <= epsilon_t`,
where `held` is how much of the timer's wait (placed on the host clock from the timer record's `host_rt`) overlaps a
time virtax may hold the machine's guest still by design: a capture from its request to its point's readiness (at
most `B`), a fork on its parent from request to ack, a move or back from request to ack, a pause or hibernate from
its request to the ack of the next op on the machine. `epsilon_t` unchanged. Mutant M18 now picks a timer whose wait
overlaps no hold; a new equivalent mutant (`timer_through_hold`) makes a timer late by a whole pause it spans.

Why: on #1987 F (0.1.20, run 53148837222) 1 to 4 timers per trial fired 6 to 90 ms late. Every one of them waited
across a capture of its machine, and across a 60 to 120 ms gap in that machine's 20 ms heartbeats: the guest was
frozen for the capture's cut, and on 0.1.20 the guest clock runs on through it, so the timer came due while the guest
could not run. That is how a capture works, not a late timer. The remaining lateness outside any hold (6 to 9 ms on
#1987 P, 0.1.19, run 53146226267) is a running guest on a loaded runner, left to the calibration of `epsilon_t`.
Regression tests from the #1987 F history: `tests/test_real_false_alarms.py`.

## 2027-01-01: I5 also compares the copies' first drawer samples (`probe/src/main.rs` drawer, `checker/i5_entropy.py`)

What changed: the probe has a drawer thread that takes 32 bytes of `getrandom()` at start and every `pi` after, on
fixed deadlines, each as an `entropy_draw` record with the guest's `CLOCK_MONOTONIC` at the draw. I5 now requires,
for two machines carried on from one point, different hook samples (as before) and different first own drawer
samples, a copy's own draws being those whose (`boot`, `seq`, `mono`) no other machine also holds (a copy resends its
parent's unacked lines under its own machine). New killing mutant M20 (same first own draw in two siblings, I5) and
equivalent mutant `resent_parent_draws` (both siblings resend one parent draw: not flagged). Thresholds unchanged; the
row's clause and P/F unchanged.

Why: #2980's bug is the first random number a copy takes after it starts from a point ("its first processor takes a
new first random number", 0.1.27's fix). The probe drew only in its guest-service hook, which runs after the guest's
own reseed, so the hook's sample differs on P and F alike and I5 could not tell them apart: the row was preregistered
under a clause its probe could not reach. The drawer's first draw in a copy comes within `pi` of the copy running,
before the hook. No #2980 trial had run.

## 2027-01-01: I1c also allows what a woken guest could run before its next sample

What changed: I1c's bound across a suspension was `pi + epsilon_t`; it is now `pi + epsilon_t + max(0, H(s_{i+1}) -
w(u))`, `w(u)` the earliest the guest can run again (the `t_req` of the resume or wake; of the move or back for a
switch-over) and `H` the host service's receive time of the later sample. `pi` and `epsilon_t` unchanged. The model's
pauses hold 3 to 5 steps (was 1 to 3), as its hibernations do, so mutant M17's clock that runs on through a pause
exceeds the new bound; real pauses and hibernations in #2447's workload last 5 to 25 s.

Why: after the probe fix above (clock every `pi`), #2051 F (0.1.22, run 53154424659) still reported I1c at 2 of 3
wakes: the pair across each hibernation advanced 36 to 44 ms, 16 to 24 ms past the woken guest's next deadline. That
sample reached the host service 0.39 to 0.41 s after the wake was asked, so the guest had been able to run for up to
that long; the clock had stood still through the 12 to 14 s hibernation. The clause is that the clock stands still
while suspended, and time the guest runs after the resume is not suspended time; the host measures an upper bound
of it per pair, which is the narrowest allowance that is never wrong for a guest that did run. Raising `epsilon_t` to
cover it would have loosened every clause that reads `epsilon_t` instead. Regression tests from that history:
`tests/test_real_false_alarms.py`.

## 2027-01-01: I1d also counts a new copy's start as a hold

What changed: I1d's holds now include, for a machine made by a start from a point or a fork, the span from that op's
`t_req` to its ack. `epsilon_t` unchanged.

Why: on #1987 F (0.1.20, run 53154433163, after the change above) the one timer still reported (11 ms late) was the
first timer of the machine started from the last point, armed in the parent's probe process before the cut (same
`boot`) and fired in the copy: its wait spans the copy's start, when virtax holds the copy until it runs. Regression
test from that history: `tests/test_real_false_alarms.py`.
