# What Backsight found

Stage 1: each row is a real virtax bug, run 50 times on the release that has it (P) and 50 times on the release that fixed it (F), fresh runner per block of 10. The bug's own clause must fire significantly more often on P (one-sided Fisher exact, Holm over the rows, alpha 0.05, all fixed in `prereg/` before the first trial).

| virtax bug | clause | flagged on P | flagged on F | Holm p | verdict | API already erred on P |
|---|---|---|---|---|---|---|
| [#2051](https://github.com/boxd-sh/virtax/issues/2051) A machine hibernated right after a disk in use was unplugged never wakes, and what it had in memory is lost | I6a 0.1.20 vs 0.1.22 | 50/50 | 0/50 | 4e-29 | **detected** | 50/50 |
| [#2980](https://github.com/boxd-sh/virtax/issues/2980) The first random number after a wake can be the same in two machines woken from one point | I5 0.1.26 vs 0.1.27 | 47/50 | 45/50 | 0.36 | fires on the fixed release too | 0/50 |
| [#2447](https://github.com/boxd-sh/virtax/issues/2447) The guest's monotonic clock goes on during a pause, but not during a hibernation | I1c 0.1.24 vs 0.1.25 | 50/50 | 0/50 | 4e-29 | **detected** | 0/50 |
| [#1987](https://github.com/boxd-sh/virtax/issues/1987) A capture can become ready with memory newer than its disk, and committed writes are lost | I3c 0.1.19 vs 0.1.20 | 31/50 | 0/50 | 9.2e-13 | **detected** | 17/50 |

Last column: P trials in which some virtax answer was already an error or a timeout, so a client checking only the API would have seen trouble; in the others only Backsight saw the bug ([API baseline](/results/tables/baseline.md)).

Calibration (10 trials per bug on its P release): 7 of 10 candidate bugs flagged at least once ([table](/results/tables/calibration.md)).
