# Blind random walk

Written and committed before any trial of it ran; the git history of this file is the record of that order. Not
preregistered and never counted in Stage 1 ([prereg/exploratory.yaml](../prereg/exploratory.yaml), row `walk`).

Every Stage 1 and exploratory row runs a trigger taken from its issue, so the checker has only been pointed at bugs
already known to be there. This run points it at virtax with no issue in mind: `driver/workloads/rwalk.py` draws 40
ops a seed uniformly over the phase model's legal (op, machine) pairs (`driver/generator.py` `random_walk`: create,
capture, fork, start from a point, pause, resume, hibernate, wake, stop, start, remove, plug, unplug, grow; at most 4
machines), with no faults (arm A0), on 0.1.29, the newest release the gate passed before this was written. Seed lines
0-29 of `prereg/seeds.txt`, three blocks of 10, one runner install each. Checker, thresholds and harness are exactly
as for every other row.

**Prediction.** No clause fires except I1b, and I1b only on copies (machines started from a point or forked) after a
stop and a start, as on the held-out #1987 runs ([heldout.md](heldout.md)).

**What is reported.** Every clause that fires in any valid trial, with the records it names, read from the history
and put in one of three kinds: a virtax behaviour against its documented promise, a harness fault, or a checker
false alarm (a clause too tight for legal behaviour). A clause that fires is not a bug until its history says which.
The table is [results/tables/exploratory.md](../results/tables/exploratory.md) (row `walk`).

Results: below, once the runs finish.
