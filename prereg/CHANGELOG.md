# Preregistration changelog

Every change to `prereg/` after the first commit of a file there, with its date and why. No calibration, S1 or S2
trial had been recorded under `results/raw/` when any change below was made; `git log -- prereg/` is the record.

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
