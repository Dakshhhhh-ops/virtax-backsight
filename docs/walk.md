# Blind random walk

Written and committed before any trial of it ran; the git history of this file is the record of that order. Not
preregistered and never counted in Stage 1 ([prereg/exploratory.yaml](../prereg/exploratory.yaml), row `walk`).

Every Stage 1 and exploratory row runs a trigger taken from its issue, so the checker has only been pointed at bugs
already known to be there. This run points it at virtax with no issue in mind: `driver/workloads/rwalk.py` draws 40
ops a seed uniformly over the phase model's legal (op, machine) pairs (`driver/generator.py` `random_walk`: create,
capture, fork, start from a point, pause, resume, hibernate, wake, stop, start, remove, plug, unplug, grow; at most 4
machines), with no faults (arm A0), on 0.1.29, the newest release with held-out runs. Seed lines
0-29 of `prereg/seeds.txt`, three blocks of 10, one runner install each. Checker, thresholds and harness are exactly
as for every other row.

**Prediction.** No clause fires except I1b, and I1b only on copies (machines started from a point or forked) after a
stop and a start, as on the held-out #1987 runs ([heldout.md](heldout.md)).

**What is reported.** Every clause that fires in any valid trial, with the records it names, read from the history
and put in one of three kinds: a virtax behaviour against its documented promise, a harness fault, or a checker
false alarm (a clause too tight for legal behaviour). A clause that fires is not a bug until its history says which.
The table is [results/tables/exploratory.md](../results/tables/exploratory.md) (row `walk`).

## Results

30 trials on 0.1.29 (runs 53279255199, 53279262991, 53279271025); 4 stopped as harness errors before their first op
(the boot image's pull outlasted the 30 s the driver then allowed, since fixed: `PREP_BOUND_S` in `driver/driver.py`).
Histories: release [exploratory](https://github.com/Dakshhhhh-ops/virtax-backsight/releases/tag/exploratory)
(walk-A0.tar); verdicts in `results/exploratory/walk/A0/0.1.29/`.

**The prediction failed.** Eight clauses fired, and 24 of the 26 valid trials carry at least one checker false
alarm. Every hit was read in its history and sorted. One cause is a virtax behaviour against its promise; one is a
harness fault; the rest are the checker judging legal behaviour that the known-bug triggers never produced.

| clause | trials | cause | kind |
|---|---|---|---|
| I5 | 8 | copies started from one point share their first random draw (46 of the 69 copies shared a first draw with another machine; 10 of the 11 sharing pairs involve a fork): the behaviour seen on 0.1.27 after #2980's fix, still on 0.1.29 | virtax, against its promise |
| I6c | 1 | a point whose capture the driver gave up at B became ready later; cleanup did not know its id and left its 6 frozen disks in the pool | harness (fixed: cleanup now removes labelled points it has no id for) |
| I1b | 14 | after a cold boot (a create, or a start after a stop) the guest's wall clock is a fixed 8 to 67 ms behind; virtax promises a set clock only after a start from a point or a resume. Copies never restarted stayed inside the bound (at most 39 ms) | checker false alarm |
| I3d | 14 | a copy whose point was cut before its parent's probe finished its first disk open reports `fresh` then `existing` on the same disk, read as a blank disk; a capture marks memory and disks at one moment, so this is legal | checker false alarm |
| I2b | 14 | the window mixes canary reports across boots of one lineage (a stop and start restarts the counter), judges reads after a wake as the copy's cut, or counts a resent line of another machine; plus 7 hits from paused or hibernated parents, the #246 class | checker false alarm |
| I6a | 6 | a capture or fork of a paused machine after a plug made while it was paused waits until the machine leaves pause, as the points docs say; the walk never resumed it within B | checker false alarm |
| I1d | 4 | a capture or grow of a hibernated machine ends the hold before the wake (2); a copy reusing a removed machine's address tagged as the old machine by the host service (1, harness); a timer 10 ms late during a graceful stop (1, unresolved) | mostly checker false alarm |
| I2c | 1 | `g_before` reads the canary counter of an earlier boot of the same lineage | checker false alarm |

**What this says about Backsight.** On the situations its rows were written for, each row's own clause fired in 0
of 97 held-out trials on fixed releases (other clauses fired in 11: I1b 10, I6c 1, [heldout.md](heldout.md)).
Outside them the preregistered checker is too tight: under random legal schedules it is not usable as a bug finder
without the changes below. It stays unchanged, because the Stage 1 verdicts are read with it. The changes, each
measured on a patched copy against these 26 histories, the 26 samples and the 275 exploratory histories committed
at the time (the walk's 30 among them; #1935's came later), with the unit and mutation tests passing:

- I1b: judge only machines whose guest last started from a point or resumed (`checker/i1_clocks.py`).
- I2b, I2c: key the canary reports by (lineage, boot), and judge only a copy's first read (`checker/_history.py`).
- I3d: excuse a `fresh` first record whose boot is an ancestor's when the next record is `existing` on the same disk.
- I1d: keep a suspension's hold across a capture or grow until the next op that lets the guest run.
- I6a: excuse a capture or fork of a paused machine with a device change made while paused.

With them, the walk's hits fall to I5 in 8 trials, I1d in 2, and the harness I6c hit in 1 (fixed in the driver,
not the checker). Their cost: reads after a wake go unjudged, and a cut of a suspended parent loses its upper bound. They were written after seeing these histories, so any use of them
needs a fresh walk, not this one.
They are built, outside checker.check, as `checker/revised.py` ([revised-checker.md](revised-checker.md)), with
its prediction for the fresh walk on seed lines 30-59 (`python -m report.walk_revised`). It leaves out the
suspended-parent bound, so I2b still fires on those cuts (8 hits in 5 of these trials).
