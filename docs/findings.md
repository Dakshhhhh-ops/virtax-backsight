# Findings, bug by bug

This page covers each virtax bug Backsight ran: what it saw and why the checker flagged it. The design and clauses are in [README.md](../README.md) and [method.md](method.md), and the known weaknesses are in [limits.md](limits.md). Every count below comes from the file cited with it.

## Stage 1 rows

### #2051: a machine hibernated right after an in-use disk was unplugged never wakes

- Issue: [boxd-sh/virtax#2051](https://github.com/boxd-sh/virtax/issues/2051). P 0.1.20, F 0.1.22. The 0.1.21 notes say the issue stays open for waking (`prereg/ground_truth.yaml`).
- Workload: `driver/workloads/r2051.py`. Unplug a disk while a file on it is open, hibernate, then wake.
- Clause: I6a. Every operation must be answered within its bound and, once accepted, must reach its terminal state.
- Counts: 50/50 flagged on P and 0/50 on F, Holm p 3.965e-29 ([s1.md](../results/tables/s1.md)). The block-level Holm p is 0.016 ([blocks.md](../results/tables/blocks.md)).
- Detail (`results/raw/2051/P/0.1.20/11564172973757642915.verdict.json`): `wake not acked within its bound (30 s)`.
- API alone: the API reported an error in 50 of 50 P trials and 0 of 50 F trials ([baseline.md](../results/tables/baseline.md)), so an API-only harness would also tell these releases apart.
- Shrunk core: create with a data disk, unplug it while a file on it is open, hibernate, wake. Those 4 ops were already minimal, and the core fired in 10 of 10 fresh trials (`results/shrink/shrink-2051-P-0.1.20-11564172973757642915/report.json`).
- Caveats: the driver's own deadline is what detects this bug. The driver gives up at the wake's bound and records `error:timeout`, and I6a fails on that record ([method.md](method.md), I6a). The guest adds nothing here that the timeout does not already show. The clean F arm is partly by construction, because the checker's false-alarm fixes were tuned on this F release ([limits.md](limits.md), section 1). On held-out fixed releases, I6a fired 0 of 20 times on 0.1.23 and 0 of 20 on 0.1.29 ([heldout.md](../results/tables/heldout.md)).

### #2447: the guest's monotonic clock runs on during a pause, but not during a hibernation

- Issue: [boxd-sh/virtax#2447](https://github.com/boxd-sh/virtax/issues/2447). P 0.1.24, F 0.1.25. The 0.1.24 release notes list this bug under "Known limits", and 0.1.25 fixes it (`prereg/ground_truth.yaml`, `P_evidence`).
- Workload: `driver/workloads/r2447.py`. Pause and hibernate one probe machine, then compare how far its monotonic clock advanced.
- Clause: I1c. Across a suspension, the guest's monotonic clock may advance by at most one sample period plus `epsilon_t`. It may also advance by the time the guest could run after the resume or wake was asked.
- Counts: 50/50 on P and 0/50 on F, Holm p 3.965e-29 ([s1.md](../results/tables/s1.md)). The block-level Holm p is 0.016 ([blocks.md](../results/tables/blocks.md)).
- Detail (`results/raw/2447/P/0.1.24/10038783008301595578.verdict.json`): `guest clock ran 16.718131 s across a suspension (allowed 0.033182 s)`.
- API alone: no API errors in any of the 50 P trials, so every detection came from the guest alone ([baseline.md](../results/tables/baseline.md)).
- Shrunk core: create, pause (14.5 s), resume. The schedule shrank from 9 ops to 3, and the core fired in 10 of 10 fresh trials (`results/shrink/shrink-2447-P-0.1.24-13993297089882725878/`).
- Caveats: P's own release notes already name this bug, so the row shows that Backsight sees a documented fault, not an unknown one. On the #2051 wakes the allowance was about 0.4 s, so a clock that runs on through only part of a short suspension could hide under it ([limits.md](limits.md), I1c). The F-arm tuning caveat of #2051 applies here too. On held-out 0.1.29, I1c fired 0 of 20 times ([heldout.md](../results/tables/heldout.md)).

### #1987: a capture can become ready with memory newer than its disk

- Issue: [boxd-sh/virtax#1987](https://github.com/boxd-sh/virtax/issues/1987). P 0.1.19, F 0.1.20.
- Workload: `driver/workloads/r1987.py`. Capture a running writer with capture retry, force-stop it, then start a machine from the point.
- Clause: I3c. A point's disk must hold every write up to the last flushed sequence number recorded in its memory.
- Counts: 31/50 on P and 0/50 on F, Holm p 9.169e-13 ([s1.md](../results/tables/s1.md)). The five P blocks flagged 0/10, 10/10, 10/10, 1/10 and 10/10, and the block-level Holm p is 0.048 ([blocks.md](../results/tables/blocks.md)).
- Detail (`results/raw/1987/P/0.1.19/10038783008301595578.verdict.json`): `disk prefix 1925 older than memory m_s 1935`.
- API alone: the API reported errors in 17 P trials and 0 F trials, and 30 of the 31 detections had no API error ([baseline.md](../results/tables/baseline.md)). The 17 errors are 13 failed creates and 4 capture timeouts, all in the two blocks where a trial left the pool full (seed lines 3 and 30; `results/raw/1987/P/0.1.19/*.verdict.json`, I6a and I6c details); whether the capture timeouts are part of the bug is not settled.
- Shrunk core: none. The schedule has about 120 captures, and ddmin did not finish inside the shrink job's 330-minute step limit ([method.md](method.md), section 9).
- Other clauses: every one of the 31 flagged P trials also fires I3a (flushed records missing from the restored disk) and I3b (blocks past the log read non-zero), and none does on F; both follow from a disk older than its memory, and neither is this row's clause.
- Caveats: trials within a block are not independent. Leaving out the 15 P trials that started with the pool above `delta_pool` gives 31/35 on P against 0/50 on F ([blocks.md](../results/tables/blocks.md)). Because the workload captures back to back, I1d judges almost none of its timers ([limits.md](limits.md)). On held-out releases, I3c fired 0 of 18 times on 0.1.23 and 0 of 19 on 0.1.29, while I1b fired on restarted copies ([heldout.md](../results/tables/heldout.md)).

### #2980: the first random number after a wake can be the same in two machines woken from one point

- Issue: [boxd-sh/virtax#2980](https://github.com/boxd-sh/virtax/issues/2980). P 0.1.26, F 0.1.27.
- Workload: `driver/workloads/r2980.py`. Make one capture, then start two or three machines from that point at once.
- Clause: I5. No two machines started from one point may share their hook entropy sample or their first own `getrandom()` draw.
- Counts: 47/50 on P and 45/50 on F, Holm p 0.3575 ([s1.md](../results/tables/s1.md)). The row does not separate at trial level, and the block-level p is 0.22 ([blocks.md](../results/tables/blocks.md)).
- Detail, from the fixed release (`results/raw/2980/F/0.1.27/10038783008301595578.verdict.json`): `machines mch_41f5c1b7698506af9259 and mch_5bb849c5cee5ad6028ce from point pnt_0632bbe1dcb5f77e1204 share their first getrandom draw`.
- API alone: no API errors on either arm, so every detection on both arms came from the guest alone ([baseline.md](../results/tables/baseline.md)).
- Shrunk core: none.
- Caveats: calibration had already shown I5 firing on 0.1.27, and the preregistered rule picked the row anyway ([prereg/CHANGELOG.md](../prereg/CHANGELOG.md)). I5 sees only kernel randomness, and only each copy's first draw ([limits.md](limits.md)). The hits on the F arm are the finding under "Shared first draws on 0.1.27 and 0.1.29" below.

## Exploratory rows (after Stage 1, never counted)

### #3052: a capture asked while a disk waits for pool room holds the machine still for 30 s

- Issue: [boxd-sh/virtax#3052](https://github.com/boxd-sh/virtax/issues/3052). P 0.1.26, F 0.1.27 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r3052.py`. A guest `dd` fills a small pool until its disk waits for room. A capture is asked without waiting for it, and its point is removed after 60 s.
- Clause: I6d. A machine in phase `running` that is not held by design must not go more than `tau_frozen` (5 s) without a heartbeat.
- Counts: 29/29 valid trials on 0.1.26 and 0/28 on 0.1.27, three blocks of 10 per arm (9/9, 10/10, 10/10 against 0/9, 0/10, 0/9). Trial-level p 6.7e-17; block-level p 0.05, the smallest three blocks per arm allow. No Stage 1 clause fired ([exploratory.md](../results/tables/exploratory.md)). The number of blocks was committed after the first block had run.
- Detail (`results/exploratory/3052/CAL/0.1.26/11812570524597564807.verdict.json`): `mch_f6f9dccba17cc1b958ab silent 30.033 s of running, unheld time between two heartbeats 30.033 s apart`.
- API alone: every op was answered ok in all 29 flagged trials on 0.1.26 and in all 28 on 0.1.27, so only the guest's view shows it ([baseline.md](../results/tables/baseline.md), exploratory rows).
- Caveats: three blocks of 10 per arm, so the block-level p (0.05) is the smallest this design allows and the trial-level p assumes independent trials; the number of blocks was committed after the first block had run. The 0.1.26 trials are stored under arm `CAL`, the arm they first ran as; they are this row's bug-release arm. `tau_frozen` was chosen after seeing data. I6d reads arrival times, so a lost heartbeat or a dead probe looks like a frozen guest ([limits.md](limits.md)).

### #246: capturing a hibernated machine doesn't wake it (a documented promise)

- Source: [boxd-sh/virtax pull request #246](https://github.com/boxd-sh/virtax/pull/246) (merged 2026-12-01) and docs.virtax.dev points.md: "Capturing a hibernated machine doesn't wake it." No bug is known, so the row has no P or F and runs as arm A0 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r246.py`. Hibernate, capture, start from that point, capture again, and wake 20 s after the last capture.
- Clauses: I6e says a hibernated machine sends no heartbeat and no `running` event until its next op that is not a capture. I6f says no two machines hold one address.
- Counts: I6e fired 0 of 5 times on 0.1.29, for a rate of at most 0.451 ([exploratory.md](../results/tables/exploratory.md)). I6f was silent in all 5 ([limits.md](limits.md)). The Stage 1 clause I2b fired in all 5 (`results/exploratory/246/A0/0.1.29/`).
- Detail, I2b (`results/exploratory/246/A0/0.1.29/11812570524597564807.verdict.json`): `cut g* in (780800, 780800) outside window [772096, 772608]`.
- API alone: not measured.
- Caveats: the I2b hits are false violations. A point of a hibernated machine is ready at once, the copy takes its first-read hook 73 to 83 ms after it starts, and the parent's next report was sent before the hibernation. As a result the copy's read lands above the window even though the cut is the hibernated state. In 3 of the 5 trials, the woken parent reports the same value next to the copy's read ([limits.md](limits.md), I2b). No Stage 1 or held-out trial has an I2b hit.

### #2869: a shrink is recorded at the size asked while the guest keeps all its memory

- Issue: [boxd-sh/virtax#2869](https://github.com/boxd-sh/virtax/issues/2869). P 0.1.25, F 0.1.26, and the same 0.1.26 line also fixes #2849 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r2869.py`. Create 1,280 MiB with no `most`, fill `/dev/shm`, resize to 256 MiB, and read the record 35 s after the answer.
- Clause: I6g. After a settled resize, the guest's `MemTotal` must be at most the memory the API records.
- Counts: 28/28 valid trials on 0.1.25 and 0/29 on 0.1.26, three blocks of 10 per arm, the number committed before any trial. Trial-level p 6.7e-17; block-level p 0.05 ([exploratory.md](../results/tables/exploratory.md)). I1b also fired in one block on each arm (9 of 9 on P, 9 of 9 on F), which points at the runner's clock, not the row.
- Detail (`results/exploratory/2869/P/0.1.25/10038783008301595578.verdict.json`): `mch_b3b1146505cb7b0257e6 recorded at 256 MiB 35.0 s after a resize asked 256 MiB, while its guest has MemTotal 1213 MiB (8 size records over the record)`.
- API alone: every op on both arms was answered ok, so only the guest's view shows it ([baseline.md](../results/tables/baseline.md), exploratory rows).
- Caveats: the clause and the 35 s read were written with the issue's figures in view, and I6g can only see a record that is too small ([limits.md](limits.md)).

### #2099: pause, plug, hibernate leaves the hibernation hanging

- Issue: [boxd-sh/virtax#2099](https://github.com/boxd-sh/virtax/issues/2099). P 0.1.21, F 0.1.22 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r2099.py`. Create 1 CPU and 256 MiB, pause, plug a 1 GiB block device, hibernate, wake.
- Clause: I6a. Every op reaches a terminal state within B (30 s).
- Counts: 20/20 valid trials on 0.1.21 and 0/21 on 0.1.22, three blocks of 10 per arm, the number committed before any trial (7/7, 7/7, 6/6 against 0/7, 0/8, 0/6). Trial-level p 3.7e-12; block-level p 0.05 ([exploratory.md](../results/tables/exploratory.md)).
- Detail: on 0.1.21, in all 20 valid trials, the hibernate timed out and the wake after it was refused with `Conflict.WrongPhase`. On 0.1.22, in all 21, every op from create to remove was answered ok, so the wake was reached and judged.
- API alone: the hang shows as an op timeout, so a client that bounds its calls sees it too. Backsight adds the bound from the preregistration and the block design.
- Caveats: 19 of 60 trials stopped as harness errors before their first op: the boot image's pull outlasted the 30 s the driver then allowed for preparation. That bound is now separate from B (`PREP_BOUND_S`, 300 s, in `driver/driver.py`); these trials ran before the change.

### #1992: the forced stop still hangs on the release that fixed it

- Issue: [boxd-sh/virtax#1992](https://github.com/boxd-sh/virtax/issues/1992). P 0.1.19, F 0.1.20, whose notes say "--force always ends them" (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r1992.py`, the same build as Stage 1 row #2726. A 12 GiB data disk on a 14 GiB pool, a guest `dd` with `oflag=direct` until the disk waits for room, then `stop --force`.
- Clause: I6a.
- Counts: 25/25 valid trials on 0.1.19 and 26/26 on 0.1.20. The row does not separate (trial-level p 1). In every valid trial on both arms the disk was seen waiting for room before the stop, and the forced stop timed out.
- What it means: the prediction written before the trials ("on 0.1.20 the issue's trigger is expected to end") failed. #1996, the 0.1.20 fix, gives the waiting write up when the session ends, but the session does not end. [#2726](https://github.com/boxd-sh/virtax/issues/2726) reports this on 0.1.24 and says it also hangs on 0.1.20 to 0.1.23; the fix came in 0.1.26. This row measures that on 0.1.20 directly: on these runners the 0.1.20 fix does not end a forced stop under the issue's own trigger.
- Caveats: 9 of 60 trials were harness errors from the same preparation bound as #2099. #2726 says the stop does end when the worker's own disk has less than its 20 GiB reserve free, because the write then waits for that room instead. Here the driver saw the machine waiting for room in the pool before every stop.

### #1935: the 64th capture of a machine that keeps only its newest point hangs

- Issue: [boxd-sh/virtax#1935](https://github.com/boxd-sh/virtax/issues/1935). P 0.1.19, F 0.1.20 (`prereg/exploratory.yaml`; P rests on the tag's source, the reporter ran 0.1.18).
- Workload: `driver/workloads/r1935.py`. Create 1 CPU and 256 MiB, then 66 waited captures, each removing the point before it, 0.5 to 1.5 s apart.
- Clause: I6a.
- Counts: 29/29 valid trials on 0.1.19 and 0/24 on 0.1.20, three blocks of 10 per arm, the number committed before any trial. Trial-level p 1.3e-15; block-level p 0.05 ([exploratory.md](../results/tables/exploratory.md)).
- Read this with care: on 0.1.19, 20 of the 29 hits are the create, not a capture. The machine was made but its guest never reported, and the create was not answered within B, so the trial never reached the captures. On 0.1.20 every create was answered. Only the 9 trials that got past the create test #1935, and in all 9 the capture that timed out is exactly the 64th, the issue's number. On 0.1.20 all 66 captures went through in all 24 valid trials. The reachability predicate (`checker/reach.py` `r1935`) separates the two.
- The create hang is not explained. Stage 1 #1987 on 0.1.19 also had 13 failed creates, but all of them followed a trial that left the pool full, so they do not bear on this. The #1992 trials on 0.1.19, with 2 CPUs and 512 MiB, had none. It may be the small machine on 0.1.19; that was not tested.
- I6c, 6 of the 29 P trials: a harness fault. In each, the driver gave up the hung 64th capture at B, its point became ready later, and cleanup had no id for it, so the point's 2 disks stayed in the pool (read from the pool records and `disk_removed` events in the histories). These trials ran before the driver fix that removes such points ([prereg/CHANGELOG.md](../prereg/CHANGELOG.md)). The creates that never came up left nothing behind: every disk and machine of those trials was removed.
- Caveats: 7 of 60 trials were harness errors (the preparation bound, since fixed). The clean comparison is 9 of 9 against 0 of 24, smaller than the table's row.

### #2398: a line of copies, each started from a point of the one before, sticks at the 64th capture

- Issue: [boxd-sh/virtax#2398](https://github.com/boxd-sh/virtax/issues/2398). P 0.1.22, F 0.1.23 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r2398.py`, the issue's script: capture the newest machine (waited), start the next from that point, stop and remove the old machine, remove the point before; 65 generations.
- Clause: I6a.
- Counts: 29/29 valid trials on 0.1.22 and 0/28 on 0.1.23, three blocks of 10 per arm, the number committed before any trial (10/10, 9/9, 10/10 against 0/10, 0/10, 0/8). Trial-level p 6.7e-17; block-level p 0.05 ([exploratory.md](../results/tables/exploratory.md)).
- Detail: on 0.1.22, in every valid trial, 63 captures went through and the 64th timed out, the depth the issue names. On 0.1.23 all 65 went through in every trial.
- Not #1935 again: #1935's 64-capture hang (one machine keeping only its newest point) was fixed in 0.1.20, two releases before 0.1.22. #2398's line is of different machines, each started from the point before, and its issue names the same depth for its own reason. That #1935's workload passes on 0.1.22 is read from the fix's release, not measured here.
- Other clauses: I3d fired on almost every trial of both arms. That is the walk's false-alarm class, a point cut before the parent's probe first opened its disk ([walk.md](walk.md)); the revised checker ([revised-checker.md](revised-checker.md)) drops it and keeps I6a at 29/29 against 0/28. I1d fired in 4 trials on each arm, and I1b in 2 on 0.1.23.
- Caveats: 3 trials are missing, cut by the 45-minute limit on the trial step (raised since). One P trial finished but its history was left uncompressed by the timeout; it was compressed afterwards and gives its verdict again.

### #2847: a disk grown while it is still made from its image (the trigger was wrong)

- Issue: [boxd-sh/virtax#2847](https://github.com/boxd-sh/virtax/issues/2847). P 0.1.25, F 0.1.26 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r2847.py`. The probe's disk is made from the trial image and, before it is ready, grown to 2 to 2.5 GiB (driver arg probe_grow_early); then it is waited for and given to a new machine.
- Clause: I6b (size).
- Counts: 0/30 valid trials on 0.1.25 and 0/30 on 0.1.26, three blocks of 10 per arm, the number committed before any trial. It does not separate.
- Why: the workload was wrong, not the fix. The grow size came from the issue's test, where the image makes a 1 GiB disk. The trial image makes a 10 GiB disk (the made size on 0.1.26 in all 30 trials), so every "grow" asked for less than the image.
  - On 0.1.25 all 30 were asked of a disk not yet ready (the answer's `ready` false). virtax answered ok, and the disk then had the size asked for, smaller than the image.
  - The issue's bug, the image's size put back over the disk once it is made, did not appear.
  - On 0.1.26 all 30 were refused with `NotReady`, as the notes say.
- So the row reached its trigger but tested a shrink, which the issue does not cover. A row with the size fixed, #2847b, grows to more than the image, with its count committed before it ran.
- Side note, not tested further: on 0.1.25 a grow to less than the image's size, asked of a disk still being made, is answered ok and the disk is made at that smaller size.

### #2088: a start from a point over an earlier point's disk is accepted and loses the guest's writes

- Issue: [boxd-sh/virtax#2088](https://github.com/boxd-sh/virtax/issues/2088). P 0.1.21, F 0.1.22 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r2088.py`. Capture a machine twice, then start a machine from the later point with the probe's `backsight` block copied from the earlier point's disk (driver arg probe_disk_from), so the point's memory runs over an older log.
- Clause: I3c (committed records lost).
- Counts: 30/30 valid trials on 0.1.21 and 0/30 on 0.1.22, three blocks of 10 per arm, the number committed before any trial. Trial-level p 8.5e-18; block-level p 0.05 ([exploratory.md](../results/tables/exploratory.md)).
- Silent on P: on 0.1.21 all 30 starts over the earlier disk were answered ok, and the guest then found records it had committed missing. On 0.1.22 all 30 were refused with `Conflict.Mismatch` naming the block, as the 0.1.22 notes say. Virtax's API alone tells the two arms apart only in that 0.1.22 refuses; on 0.1.21 nothing in its answers or events shows the loss.
- Other clauses: on 0.1.21 I3a fired in 30 and I5 in 27 of the 30, from the same start over the older disk; 0.1.22 raised no clause at all.

### #2027: memory grown into `most` and then shrunk (the guest died, so it does not separate)

- Issue: [boxd-sh/virtax#2027](https://github.com/boxd-sh/virtax/issues/2027). P 0.1.21, F 0.1.22 (`prereg/exploratory.yaml`).
- Workload: `driver/workloads/r2027.py`. A machine of 256 MiB with `most` 2 GiB is grown to 2 GiB, 1300 MiB of random data is written to /dev/shm so the guest cannot give it back, and the machine is shrunk to 256 MiB; the record is read 35 s later.
- Clause: I6g.
- Counts: 1/30 valid trials on 0.1.21 and 0/30 on 0.1.22, the number committed before any trial. It does not separate.
- Why: the trigger killed the guest. On both releases the shrink was answered ok, and in 29 of 30 trials on 0.1.21 and 27 of 30 on 0.1.22 the probe's last record came at the shrink and the machine went to `stopped` by itself about 10 s later. With no size records after the shrink, I6g had nothing to judge. The cause of the stop (most likely the guest running out of memory with 1300 MiB pinned in /dev/shm) was not read from a guest log.
- The few trials where the guest lived agree with the issue, but are too few to count: on 0.1.21 the record said 256 MiB while the guest held 1489 MiB (I6g fired); on 0.1.22 the record was amended to 1536 MiB (clean).
- A fixed trigger would hold less than the guest can keep at 256 MiB plus what it cannot give back; not run.

### #2847b: #2847 with the grow past the image's size (0.1.25 keeps the grown size on a cluster)

- Issue: [boxd-sh/virtax#2847](https://github.com/boxd-sh/virtax/issues/2847). P 0.1.25, F 0.1.26. Workload `driver/workloads/r2847b.py`: #2847's, with the grow asking 12 to 12.5 GiB, more than the 10 GiB the trial image makes. n_per_arm 30 was committed after #2847's trials and before any of this row's.
- Clause: I6b (size).
- Counts: 0/30 valid trials on 0.1.25 and 0/30 on 0.1.26. It does not separate.
- What happened:
  - On 0.1.25 all 30 grows were asked of a disk not yet ready and answered ok. Once ready, the disk had the grown size, and the guest's block size was the grown size too.
  - The issue's bug, the image's size put back over the disk, did not occur in any trial. The reporter found it with a state test and never ran it on a cluster (the row's P_caveat).
  - On 0.1.26 all 30 grows were refused with `NotReady`, as its notes say.
- So on a one-node cluster, 0.1.25 and 0.1.26 differ in what the API answers (ok against refused), not in what the guest sees. Backsight's clause has nothing to catch here. The row is reported as run.

## Beyond the rows: behaviour left after the fixes

### Shared first draws on 0.1.27 and 0.1.29 (I5)

- Context: #2980's fix shipped in 0.1.27. The evidence comes from #3073 calibration on 0.1.27 (`driver/workloads/r3073.py`) and from the #2980 Stage 1 F arm.
- Counts: I5 fired in 10 of 10 #3073 calibration trials ([prereg/CHANGELOG.md](../prereg/CHANGELOG.md); verdicts under `results/raw/3073/CAL/0.1.27/`) and in 45 of 50 #2980 F trials ([s1.md](../results/tables/s1.md)). 115 of 126 copies shared draws on 0.1.27, against 114 of 126 on 0.1.26. Dated from the copy's own clock, every shared draw was taken 88 to 331 ms before the start was acked ([CHANGELOG.md](../prereg/CHANGELOG.md)).
- Counts on 0.1.29: in the blind walk, I5 fired in 8 of 26 valid trials, and 46 of the 69 copies shared a first draw with another machine ([walk.md](walk.md); verdicts under `results/exploratory/walk/A0/0.1.29/`).
- Detail (`results/raw/3073/CAL/0.1.27/11812570524597564807.verdict.json`): `machines mch_7ff83f468bd41519c755 and mch_bcad3d9b619ef71a140f from point pnt_acf3b091dde9b9e7bf0f share their first getrandom draw`.
- API alone: no API errors in any of those 10 calibration trials or in the 50 F trials ([baseline.md](../results/tables/baseline.md)).
- Caveats: the copies' hook samples all differ, so the guest does reseed, only after the shared draws. A new copy re-sends some lines its parent had queued. I5 ignores a draw only when it is such a re-send (same boot, sequence number and monotonic time as the parent's), so every shared draw it reports was taken by the copy itself. The CHANGELOG corrects three details of its first write-up. This was seen only on GitHub runners; other hardware was not measured.

### Restored wall clock left behind (I1b)

- Context: virtax documents that an `oci` machine started from a point "sets the clock" (docs.virtax.dev points.md, quoted in [method.md](method.md), I1b).
- Clause: I1b. After things settle, the guest's `CLOCK_REALTIME` must be within `epsilon_rt` (0.05 s) of the host service's receive time, plus half the round trip.
- Counts: I1b fired in 10 of 10 #3073 calibration trials on 0.1.27 (counted from the verdicts under `results/raw/3073/CAL/0.1.27/`). In calibration, machines started from a point lagged by 17 to 300 ms, up to 74 ms on 0.1.26 and 56 to 83 ms on 0.1.19. Created machines lagged by 7 to 45 ms. Each machine kept one constant offset for the whole settled window, while `rtt` was 1.2 to 1.6 ms ([CHANGELOG.md](../prereg/CHANGELOG.md)). Nine of the ten held-out I1b hits are on #1987's restarted copies, the cold-boot class the walk found to be a checker false alarm ([walk.md](walk.md)); the tenth is on a woken #2447 machine, where I1b is stricter than virtax promises ([heldout.md](heldout.md)). On 0.1.29, copies never restarted stayed within the bound.
- Detail (`results/raw/3073/CAL/0.1.27/17599992050975176093.verdict.json`): `realtime off by 0.302748 s from the host service's receive time`.
- API alone: no API errors in those 10 trials ([baseline.md](../results/tables/baseline.md)).
- Caveats: I1b assumes a single clock domain and judges only a few ms of each trial after the settle ([limits.md](limits.md)). On a woken machine, I1b holds virtax to more than its docs promise ([method.md](method.md)). No virtax issue for this behaviour is recorded in the repo.
