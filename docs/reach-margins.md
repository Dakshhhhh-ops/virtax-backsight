# Reachability and margins

Two read-only analyses of the same histories the checker reads. Both are **exploratory**: written on 2027-01-02, after calibration and Stage 1 had been seen, never part of `checker.check` or `checker.check_exploratory`, and no verdict or table in `report/tables.py` reads them. They change no result; they explain results.

## 1. Reachability (`checker/reach.py`, `report/reach.py` -> `results/tables/reach.md`)

A clause that fires 0 of 10 says one of two things, and the verdict cannot tell which:

- **not reached**: the trial never made the situation the bug needs, so the clause had nothing to see. That is a harness finding: the workload has to change.
- **reached, clause silent**: the situation was there and the clause stayed quiet. Either the bug is not in that release, or the clause does not see it.

For each row with a workload (and #2017/#2057, whose predicate is ready but which has no workload), `checker/reach.py` has one predicate: a pure function of the history that counts how many times the row's precondition held. Each predicate is defined in its docstring from the row's `trigger` and `signature` in `prereg/ground_truth.yaml` or `prereg/exploratory.yaml`. Where the history cannot show everything the bug needs, the docstring says what is counted instead and which way that errs:

| row | precondition counted |
|---|---|
| #1987 (I3c) | readbacks with `m_s > 0` of a copy whose capture was asked while its machine held at least 63 live points (the 64th layer, refused and then tried again) |
| #2058 (I6a) | a plug or unplug asked while a capture of the machine still waited for its point to be ready, with a start asked from that point |
| #2051 (I6a) | an unplug whose next op is an ok hibernate, followed next by a wake (whether the disk was still in use is not recorded) |
| #2980 (I5) | pairs of machines from one point that each have a first own draw (the pairs I5 compares) |
| #2447 (I1c) | the clock-sample pairs I1c judges that straddle a pause |
| #2726 (I6a) | forced stops asked after the driver saw the machine's `waiting` say "room in the pool" (`args.until_met`) |
| #2821 (I6b) | ok grows of the probe's disk during which virtax-storage was down (killed within 2 s before the request, or before the ack) |
| #2979 (I6b) | (old, new) pairs: the old machine's own echo flow got a reply, the new one got its address after the old one's remove was asked, and the new one heartbeat; each stage is also counted on its own |
| #3073 (I6a') | pairs of ok starts from points that overlap in time, on one worker (an upper bound: the same-nanosecond read the bug needs is not recorded) |
| #3140 (I4c) | a machine created while another on its worker was asked to stop but had not yet stopped, with both heartbeating in that time |
| #2017/#2057 (I3a) | a kill or restart of virtax-storage between a capture's request and its point being ready |
| #3052 (I6d) | captures asked after the driver saw "room in the pool" |
| #246 (I6e) | captures asked while the machine was hibernated (I6e's own span) |
| #2869 (I6g) | settled resizes (read at least B after the answer) where the guest then reported more memory than the shrink asked |

The rig rows need a second worker and never have a history on one node, so they have no predicate.

A second set of predicates (`reach.JUDGED`) counts the instants a partial clause actually judges: clock samples in a settled window (I1b), settled size records with an API size (I6b), the same after a grow (I6b, #2821's part), and settled heartbeats after a leave state (I6b).

`report/reach.py` lists, for each row, arm and release, over valid trials: how many reached the precondition at least once, how many of those the row's clause flagged (from the committed verdict, the Stage 1 `violations` or the `exploratory` field), and how many were flagged without reaching it. Each predicate reuses the clause modules' own helpers (`i1c_margins`, `i5_entropy.by_origin`, `i6b_sizes`, `i6e_hibernated._span`, `Index.ready_t`, ...), so it counts what the clause would judge.

## 2. Margins (`checker/margins.py`, `report/margins.py` -> `results/tables/margins.md`)

A verdict is a yes or no. The margin is the number behind it: for each instant a clause judges, the value it compares (observed) and the bound it fires above (allowed):

| metric | observed | allowed |
|---|---|---|
| I1b clock error | \|real(r) - H(r)\| of each settled clock sample | `epsilon_rt` + rtt/2 |
| I1c advance | guest clock advance across a suspension | `pi` + `epsilon_t` + host time since the guest could run again |
| I1d late - held | a timer's lateness less the time virtax held the guest | `epsilon_t` |
| I3c records lost | `m_s` - `prefix_end` of a readback | 0 |
| I5 draws shared | leading own draws two copies of one point share | 0 |
| I5 time to divergence | seconds from the copies' first own draws to the first that differ | none |
| I6a time to ack | `t_ack` - `t_req` (inf when never acked) | the op's bound |
| I6a time to terminal event | R(terminal record) - `t_req` (inf when none in the window) | end of W(o) - `t_req` |
| I6d running silence | running, unheld time between two heartbeats | `tau_frozen` |

No formula is written twice. Each clause module exposes a small pure helper that yields these values (`i1b_margins`, `i1c_margins`, `i1d_margins`, `i3c_margins`, `i6a_margins`, `i6d_margins`; I5's `by_origin` and `own_draws`; I6b's `i6b_sizes` and `i6b_beats`), and the clause itself now decides from that helper. `python -m store.history verify results/samples` gives every committed verdict again, and `tests/test_margins.py` checks, on model histories and their killing mutants, that a bounded metric is over its bound exactly when its clause fires. I1d's margin covers only the lateness bound (a timer that fires early is a violation with no margin), and its `held` is measured only for timers late by more than `epsilon_t`, as the clause measures it.

Per trial and metric, `report/margins.py` takes the worst instance (largest observed - allowed). Per Stage 1 row and arm it gives min, median and max of that excess, how many trials came within 10% of the allowance without crossing it, how many crossed it, and an exact one-sided Mann-Whitney p that P's excesses are larger than F's (`stats/mannwhitney.py`: exact permutation distribution with ties kept, pure Python, checked against enumeration and scipy in `tests/test_mannwhitney.py`).

**Forking paths.** The metric list and the 10% line were chosen after Stage 1's data had been seen, and the p-values are not adjusted for the number of metrics. A P/F difference here is a lead for a new preregistered row, not a detection. Before any new campaign is read through these metrics, commit the list first.

## Running them

Both read the full histories, which git does not hold: extract the release assets into `results/raw` and `results/exploratory` first, as `.github/workflows/recheck.yml` does. Without `--allow-missing`, each refuses to write while any counted trial's history is missing. With `--allow-missing`, each judges what is there and prints the table without writing anything. `--samples results/samples` runs either one on the committed samples (grouped by `index.json`) and prints the table without writing anything.

    python -m report.reach [--allow-missing | --samples DIR]
    python -m report.margins [--allow-missing | --samples DIR]
