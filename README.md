# virtax-backsight

Backsight checks whether virtax keeps its lifecycle promises, judged from inside the guest. On four real, since-fixed virtax bugs, each run 50 times on the buggy release and 50 times on its fix under a test committed in `prereg/` first, it told the releases apart for three: #2051 and #2447 at 50/50 against 0/50, #1987 at 31/50 against 0/50. In 80 of those 131 flagged trials every virtax API call had returned ok, so only the guest's own view showed the bug, and on fixed releases no checker change was tuned on, the rows' own clauses fired in 0 of 97 trials.

How: a driver runs real lifecycle operations through the SDK (capture, start from a point, fork, hibernate, wake, pause, plug, grow, resize, stop) on nested-KVM GitHub runners, a Rust probe inside each guest reports what the guest saw, and a pure Python checker judges every recording. Detection claims are for workloads written from known bugs: on random legal schedules the same checker raises many false alarms ([walk](docs/walk.md)). Beyond the rows: on 0.1.29, the newest public release, a machine paused across a restart of virtax-storage can no longer be hibernated or captured, and the op never ends. This was found by reading a failed prediction's hits, then tested in two rows with the counts committed first ([storehang](docs/storehang.md), [storehang2](docs/storehang2.md); reported as [boxd-sh/virtax#3383](https://github.com/boxd-sh/virtax/issues/3383)): machines paused across the restart hung in 60 of 60 tries (asked 1 s or 40 s after it), running machines in 4 of 60. Not confirmed upstream: copies started from one point also share their first random draw on 0.1.27, the release that fixed #2980 (45 of 50 trials), and on 0.1.29 (12 of 56 walk trials).

See it: the [results](https://dakshhhhh-ops.github.io/virtax-backsight/results.html), a [flagged trial at its violation](https://dakshhhhh-ops.github.io/virtax-backsight/viewer.html#s=real-2447-P-0.1.24-17088781229182145466&x=0), and the checker and its tests [running in your browser](https://dakshhhhh-ops.github.io/virtax-backsight/run.html); what was seen, bug by bug, is in [docs/findings.md](docs/findings.md).

### How it works

Backsight records what happens while a virtax cluster runs lifecycle operations (create, capture, start from a point, fork, hibernate, wake, pause, stop, plug, grow, resize, remove; moves need a second worker and have not run, see [docs/limits.md](docs/limits.md)) under faults, and checks that recording offline against six families of invariants a virtax user relies on (I1 to I6): clocks behave (I1), memory (I2) and disk (I3) come back from a point as they were, one copy of a machine runs at a time (I4), copies get fresh randomness (I5), and what the API says agrees with what the guest sees (I6). The checker is tested before it is trusted: it must flag 20 classes of injected history corruption under the right clause and stay silent on 12 classes of legal but unusual behaviour (four more of each for the exploratory I6d, I6e, I6f and I6g, added after Stage 1). The probe inside the guest can also be told to lie, in 16 ways. Each lie goes through the recorder, and the checker must flag it under the clause it breaks. CI runs 15 of them on every push; the 16th, `fake-exit`, needs a real cluster ([docs/limits.md](docs/limits.md)). The claim Backsight is built to make is narrow and can fail: on a release P that still has a known, since-fixed virtax bug, the checker flags that bug's clause significantly more often than on the fixing release F, with the rows, thresholds, seeds and test fixed in `prereg/` before any trial runs.

## What Backsight found

<!-- headline:begin -->
Stage 1: each row is a real virtax bug, run 50 times on the release that has it (P) and 50 times on the release that fixed it (F), fresh runner per block of 10. The bug's own clause must fire significantly more often on P (one-sided Fisher exact, Holm over the rows, alpha 0.05, all fixed in `prereg/` before the first trial).

| virtax bug | clause | flagged on P | flagged on F | Holm p | verdict | API already erred on P |
|---|---|---|---|---|---|---|
| [#2051](https://github.com/boxd-sh/virtax/issues/2051) A machine hibernated right after a disk in use was unplugged never wakes, and what it had in memory is lost | I6a 0.1.20 vs 0.1.22 | 50/50 | 0/50 | 4e-29 | **detected** | 50/50 |
| [#2980](https://github.com/boxd-sh/virtax/issues/2980) The first random number after a wake can be the same in two machines woken from one point | I5 0.1.26 vs 0.1.27 | 47/50 | 45/50 | 0.36 | fires on the fixed release too | 0/50 |
| [#2447](https://github.com/boxd-sh/virtax/issues/2447) The guest's monotonic clock goes on during a pause, but not during a hibernation | I1c 0.1.24 vs 0.1.25 | 50/50 | 0/50 | 4e-29 | **detected** | 0/50 |
| [#1987](https://github.com/boxd-sh/virtax/issues/1987) A capture can become ready with memory newer than its disk, and committed writes are lost | I3c 0.1.19 vs 0.1.20 | 31/50 | 0/50 | 9.2e-13 | **detected** | 17/50 |

Last column: P trials in which some virtax answer was already an error or a timeout, so a client checking only the API would have seen trouble; in the others only Backsight saw the bug ([API baseline](results/tables/baseline.md)).

Calibration (10 trials per bug on its P release): 7 of 10 candidate bugs flagged at least once ([table](results/tables/calibration.md)).
<!-- headline:end -->

Open one flagged Stage 1 trial of each detected bug in the viewer, at the violation: [#2051 I6a](https://dakshhhhh-ops.github.io/virtax-backsight/viewer.html#s=real-2051-P-0.1.20-8951486411584636539&x=0), [#2447 I1c](https://dakshhhhh-ops.github.io/virtax-backsight/viewer.html#s=real-2447-P-0.1.24-17088781229182145466&x=0), [#1987 I3c](https://dakshhhhh-ops.github.io/virtax-backsight/viewer.html#s=real-1987-P-0.1.19-12106734324640482451&x=502). #2980 was picked by the preregistered rule although calibration had already shown I5 firing on 0.1.27 (the I5 review in [prereg/CHANGELOG.md](prereg/CHANGELOG.md)); it is reported as it came out.

Against the API's own word ([results/tables/baseline.md](results/tables/baseline.md)): of the 131 Stage 1 trials that detected a bug, 80 had every virtax answer ok, so only the guest showed the bug (#2447 50 of 50, #1987 30 of 31, #2051 0 of 50). Counting calibration and the rows that did not separate as well, 167 of 244 flagged trials on the bug's releases were silent (110 of 187 without #2980, whose fixed release fires too). #2447 was flagged in 50 of 50 Stage 1 trials and the API reported an error in none; #1987 in 31, 30 of them silent. A harness that checks only API answers would also separate #2051: there is an error in every buggy-release trial and none on the fix. For #1987 it would see 17 errors on the buggy release, but they all come from two trials that filled the disk pool and the trials after them in the same block (13 failed creates, 4 capture timeouts; [results/tables/blocks.md](results/tables/blocks.md)). Whether the capture timeouts are part of the bug is not settled.

Smallest schedules that still show the bug, each replayed as real virtax trials by `shrink.yml` and firing in 10 of 10 fresh ones ([results/shrink/](results/shrink)): **#2051**: create with a data disk, unplug it while a file on it is open, hibernate, wake (4 ops, already minimal); **#2447**: create, pause 14.5 s, resume (9 ops cut to 3). #1987's 120-capture schedule did not shrink inside the shrink job's 330-minute step limit ([method.md](docs/method.md)).

Read as a group-sequential design after the fact ([results/tables/sequential.md](results/tables/sequential.md); O'Brien-Fleming-type alpha spending at each block of 10, union-bound valid), the same three rows are detected and none is added, with 160 of the 400 Stage 1 trials not needed: #2051 and #2447 would stop at 20 per arm, #1987 at 30. That reading treats trials as independent, which they are not inside a block (next paragraph), so a Stage 2 would spend alpha over blocks, with at least 3 per arm before any stop.

With the block as the unit ([results/tables/blocks.md](results/tables/blocks.md)): trials of one block of 10 run one after another on one runner install, and state one trial leaves can decide the rest (on #1987 P, two trials left the pool full; in the 15 later trials of their blocks, 13 creates and 2 captures timed out). An exact permutation test over blocks, Holm over rows, still detects the same 3 of 4 rows, at far weaker p: 0.016 for #2051 and #2447, 0.048 for #1987 (trial-level, Holm: 4e-29 and 9.2e-13). The preregistered trial-level test stays the result; this is what holds without assuming independent trials.

Held out ([docs/heldout.md](docs/heldout.md), [results/tables/heldout.md](results/tables/heldout.md)): the checker's false-alarm fixes were tuned on the Stage 1 fixed releases, so their clean F arms are partly by construction. With the prediction committed first, the same F-arm schedules ran on fixed releases no fix was tuned on (#2051 and #1987 on 0.1.23 and 0.1.29, #2447 on 0.1.29, 20 seeds each): the rows' own clauses fired in 0 of 97 valid trials (rate below 0.031 pooled, one-sided 95%). Other clauses did fire: I6c once, from a harness disk left over by a timed-out trial (since fixed in the driver), and I1b (9 trials on #1987's restarted copies, 1 on a woken #2447 machine), as it does on #1987 in Stage 1. The blind walk later showed the restart hits are a checker false alarm: a restart is a cold boot, and virtax does not promise to set the clock there ([walk](docs/walk.md)). Histories: release [heldout](https://github.com/Dakshhhhh-ops/virtax-backsight/releases/tag/heldout).

Exploratory rows, after Stage 1 and never counted in it, three blocks of 10 per arm ([results/tables/exploratory.md](results/tables/exploratory.md), details in [findings](docs/findings.md)). With three blocks per arm, the block-level p cannot go below 0.05. #3052 and #2869 are silent: every virtax answer was ok in all their flagged trials; the I6a rows below are hangs the API shows as timeouts ([API baseline](results/tables/baseline.md)):

- #3052, a capture during a wait for pool room holds the machine still for 30 s: a new clause, I6d "the API says running but the guest is frozen" (5 s threshold chosen from the committed samples and committed before any #3052 trial), flags 29/29 on 0.1.26 and 0/28 on 0.1.27. No preregistered clause sees it. The number of blocks was committed after the first block.
- #2869, a shrink recorded at the size asked while the guest keeps its memory: I6g flags 28/28 on 0.1.25 and 0/29 on 0.1.26.
- #2099, a hibernation after pause and plug hangs: I6a, 20/20 on 0.1.21 and 0/21 on 0.1.22.
- #1935, the 64th capture of a machine keeping only its newest point hangs: 29/29 against 0/24, but 20 of the 0.1.19 hits are creates that never came up. The 9 trials that reached the captures all hung at exactly the 64th.
- #2398, a line of copies each started from a point of the one before sticks: I6a, 29/29 on 0.1.22, where every trial's 64th capture hung, and 0/28 on 0.1.23.
- #1992 does not separate: the forced stop of a machine whose write waits for pool room hangs in 25/25 on 0.1.19 and 26/26 on 0.1.20, the release whose notes say it ends. #2726 later reported the same; the fix that holds is in 0.1.26.
- #2088, a start from a point over an earlier point's disk: I3c, 30/30 on 0.1.21, where every such start is answered ok and the guest's committed writes are gone, and 0/30 on 0.1.22, which refuses the start; 0.1.22 raised no clause at all.
- #2847 and #2027 do not separate, both for a fault of the workload, reported as run: #2847's grow asked less than the trial image makes (a fixed row, #2847b, committed after it, also gave 0/30 and 0/30: on a cluster 0.1.25 kept the grown size, so only the API's refusal on 0.1.26 differs), and #2027's memory fill killed the guest in 56 of 60 trials, leaving I6g nothing to judge ([findings](docs/findings.md)).
- A blind walk of random legal ops on 0.1.29, prediction committed first ([walk](docs/walk.md)): the checker is too tight off its rows, with false alarms in 24 of 26 trials from six clauses, each traced to legal behaviour or a harness fault. Its one virtax finding: copies sharing their first random draw, still there on 0.1.29. A revised checker written from those hits, with the original left as preregistered, was then judged on a fresh walk of 30 new seeds with its bound committed first: 18 hits of other clauses against a bound of 20 (about 11 expected), each then read: none a virtax fault, most the #246 class of suspended parents, 2 from the harness tagging a copy as the removed machine whose address it reused (the original checker: I2b in 20 of 30 trials, I3d in 16), and one neighbouring case it misses ([revised checker](docs/revised-checker.md)).
- The same walk with 2 to 4 kills or restarts of virtax-storage per trial, 30 trials on 0.1.29, prediction committed first ([walkf](docs/walkf.md)). The prediction failed: 552 hits of other clauses than I5 against a bound of 26. Reading the hits after the fact turned up one likely virtax fault, not confirmed upstream: a hibernate, fork or capture asked within 5 s of a storage restart, or later by a machine paused across it, can hang for good (hibernate 8 of 21 against 0 of 182 with no faults). Each later op on that machine hangs too, until it is stopped. Of the rest, 501 hits come from one copy's steady clock offset (a known class) and 16 are the classes seen in the walk.
- That storage hang, tested with its prediction committed first ([storehang](docs/storehang.md)), 30 trials on 0.1.29. A machine paused across a restart of virtax-storage could not be hibernated 1 s after it (30 of 30 timed out) or captured 15 s after (30 of 30), and none of those ops ever completed; a machine running at its restart hibernated normally 40 s after it (0 of 30). Fisher p 8.5e-18 is trial-level; with three blocks the block-level p cannot go below 0.05. A second row, storehang2, also committed first, filled in the other two cases ([storehang2](docs/storehang2.md)). A paused machine asked 40 s after its restart timed out in 30 of 30, and a running one asked about 1 s after in 4 of 30 (p 3.9e-13 trial-level). So being paused across the restart is the main factor (one release, one node, a fixed order of ops in each trial). A standalone script with only the SDK and systemctl, `scripts/repro-storehang.py`, reproduced it on a fresh 0.1.29 install: 10 of 10 paused hibernates hung, 0 of 10 running ones. Reported upstream as [boxd-sh/virtax#3383](https://github.com/boxd-sh/virtax/issues/3383), with the script as its reproduction.

Beyond the rows: calibration showed two documented promises still broken on 0.1.27. Copies started from one point shared their first random draws (I5), which 0.1.27 was meant to fix (#2980), and a machine started from a point kept a wall clock up to 0.3 s slow (I1b). The offset stayed the same for the last 10 s of every trial, although virtax's docs say a start from a point sets the clock. The shared draws were seen again on 0.1.29 in the blind walk; the slow clock was not. Evidence and numbers: [prereg/CHANGELOG.md](prereg/CHANGELOG.md), histories in release [campaign-cal](https://github.com/Dakshhhhh-ops/virtax-backsight/releases/tag/campaign-cal).

## Verify in a few minutes

```sh
pip install -r requirements.txt
python -m pytest -q        # about 2.5 minutes; probe tests skip off Linux
python -m stats.power      # the preregistered power numbers
```

The same checker and its tests also run in your browser on the [site](https://dakshhhhh-ops.github.io/virtax-backsight/run.html). Running virtax itself needs KVM, so trials run on GitHub runners: [docs/reproduce.md](docs/reproduce.md). To recheck every published history without downloading anything, fork and run the `recheck` workflow: it verifies all of them against their committed verdicts and recomputes the [API baseline](results/tables/baseline.md).

## How it fits together

```mermaid
flowchart LR
  subgraph guest["virtax machine (guest)"]
    probe["probe<br/>probe/ (Rust)<br/>clock, canary pages, O_DIRECT disk log,<br/>heartbeats, getrandom, size"]
  end
  subgraph worker["virtax worker (host)"]
    hostsvc["host service<br/>hostsvc/ (Rust)<br/>WhoIs: peer IP to machine, worker"]
  end
  driver["driver<br/>driver/<br/>seeded op schedule"] -->|SDK ops| api[("virtax API")]
  nemesis["nemesis<br/>nemesis/<br/>kill, restart, netem, pool_fill"] -->|faults| worker
  probe -->|JSON lines over TCP| hostsvc
  hostsvc -->|tagged lines| recorder
  api -->|Cluster events, Machine.Moving| recorder
  driver -->|op records| recorder
  nemesis -->|fault records| recorder
  recorder["recorder<br/>store/recorder.py<br/>one clock: rt"] --> history[("history<br/>results/raw/.../seed.jsonl<br/>+ env.json")]
  history --> checker["checker<br/>checker/ (pure Python)<br/>I1 to I6"]
  checker -->|verdict per trial| stats["stats<br/>stats/<br/>Fisher exact + Holm"]
  stats --> tables["results/tables/"]
```

The record format every component writes and reads is [docs/history-schema.md](docs/history-schema.md).

## What is new compared with earlier virtax testing

| Project | What it does | How Backsight differs |
|---|---|---|
| [maziazi-labs/virtax-restore-drill](https://github.com/maziazi-labs/virtax-restore-drill) | Runs every valid sequence of up to four operations (`write`, `capture`, `plug`, `unplug`, `hibernate`, `pause`) on virtax 0.1.20 in CI, forks from every point, and records the sequences after which a `ready` point does not start. Each sequence is judged once; findings are replayed five times on another runner. Its confirmed findings map to #2058 and #2051. | restore-drill judges one outcome (does the point start). Backsight checks the whole recorded history against formal invariants, compares a buggy release with its fix under a preregistered test instead of reporting raw failures, and tests its own checker by mutation. `matrix/install.sh` takes its host checks, SSH and network setup and one-server cluster file from restore-drill's `scripts/virtax-up.sh`, `matrix/smoke.py` follows its smoke script, and row #2058 uses the `capture capture plug` sequence restore-drill reported. |
| [swiftbotlabs/blackout](https://github.com/swiftbotlabs/blackout) | Freezes a database cluster running in virtax machines at one instant, cuts power to every combination of its servers, counts lost confirmed writes and names the file whose flush was missing. It reported seven virtax faults (among them #2009, #2017, #1992 and #2726), all fixed upstream. | blackout asks what a power cut costs a database. Backsight asks whether virtax kept its own lifecycle promises, with a purpose-built guest probe instead of a database, and covers clocks, memory lineage, one-running and entropy as well as disk. Rows #2726, #2009 and #2017/#2057 in `prereg/ground_truth.yaml` are bugs blackout reported. |
| [devprashant19/TwinCut](https://github.com/devprashant19/TwinCut) | Live TCP failover for virtax machines: when a machine dies, a copy started from its last point is brought up to date from a request log behind a gate, so clients keep their connections. It measures writes lost, doubled and connections broken under kills. | TwinCut builds a recovery mechanism on virtax and measures it. Backsight adds nothing on top of virtax; it is a test oracle for virtax itself. Backsight's release gate (`.github/workflows/gate.yml`) copies its runner label, action versions, disk cleanup and log steps from TwinCut's and restore-drill's workflows, and `matrix/install.sh` is also adapted from TwinCut's `live/install.sh`, which runs 0.1.27. TwinCut also tests its own gate by mutation: about 190 patches under `gate/tests/broken/`, each breaking one rule, must each be caught. |

None of the three compares a buggy release against its fixing release with a preregistered statistical test.

## Documents

- [docs/method.md](docs/method.md): threat model, what a history is, the invariants I1 to I6 with their formal statements, the P/F design, statistics and power, preregistration, mutation testing, liar modes, shrinking.
- [docs/limits.md](docs/limits.md): every known weakness of the checker, the harness and the single-node setup.
- [docs/reproduce.md](docs/reproduce.md): exact commands. Everything runs on GitHub Actions runners with nested KVM; nothing needs a local install.
- [docs/history-schema.md](docs/history-schema.md): the record format, and where histories live (git holds verdicts; each campaign stage's full histories are assets of the GitHub Release `campaign-<stage>`; `results/samples/` holds a few for the viewer).

## Layout

| Path | What it is |
|---|---|
| `probe/` | In-guest probe (Rust, static musl): emits the `src=probe` records, answers the capture, start-from-point and wake hooks, has liar modes (`probe/src/lie.rs`). |
| `hostsvc/` | virtax host service (Rust): tags each probe line with the machine and worker virtax says sent it, forwards it to the recorder. |
| `driver/` | Seeded schedule generator, lifecycle phase model, per-row trigger workloads (`driver/workloads/r<issue>.py`), SDK driver. |
| `nemesis/` | Faults on virtax's own processes, step-keyed triggers, pid to machine map. |
| `store/` | Recorder and history files. |
| `checker/` | The pure checker, one module per invariant; each module docstring is the formal statement. |
| `stats/` | Fisher exact, Holm, Wilson and Clopper-Pearson intervals, power (`python -m stats.power`). |
| `shrink/` | ddmin over a violating schedule, the replay keep rule, and `shrink/real.py`, which replays each candidate as a real virtax trial (`.github/workflows/shrink.yml`; cores in `results/shrink/` for #2447 (9 ops to 3) and #2051 (already minimal at 4), each firing in 10 of 10 fresh trials; #2058 went from 6 ops to 5 in run 53172452146, its core not committed; #1987 did not finish in the 330-minute step limit, [method.md](docs/method.md)). |
| `prereg/` | Ground-truth rows, fix map, selection rule, thresholds, seeds, fixed before the first trial. |
| `tests/` | Unit, property and mutation tests of the checker; a reference model of documented virtax behaviour. |
| `matrix/` | Install, smoke, release gate, campaign runner. |
| `report/` | Regenerates `results/tables/` and the Results section below (`report/report.sh`). |

## Results

<!-- results:begin -->
_Generated by `python -m report.tables` from `results/`; do not edit by hand._

Release gate (`results/gate/gate.json`): 17 of 20 releases usable; not usable: 0.1.11, 0.1.12, 0.1.13.

Campaign trials recorded (valid, all arms): 500.

### S1

m = 4, n = 50 per arm, alpha = 0.05

| row | clause | P | F | x_P/n | x_F/n | p | Holm p | q (Wilson 95%) | result |
|---|---|---|---|---|---|---|---|---|---|
| #2051 | I6a | 0.1.20 | 0.1.22 | 50/50 | 0/50 | 9.912e-30 | 3.965e-29 | 1.000 [0.929, 1.000] | detected |
| #2980 | I5 | 0.1.26 | 0.1.27 | 47/50 | 45/50 | 0.3575 | 0.3575 | 0.940 [0.838, 0.979] | inconclusive at n=50 |
| #2447 | I1c | 0.1.24 | 0.1.25 | 50/50 | 0/50 | 9.912e-30 | 3.965e-29 | 1.000 [0.929, 1.000] | detected |
| #1987 | I3c | 0.1.19 | 0.1.20 | 31/50 | 0/50 | 4.584e-13 | 9.169e-13 | 0.620 [0.482, 0.741] | detected |

Headline: 3 of 4 selected rows detected; 45 of 200 F-arm trials of completed rows flagged their row's clause: 45 on #2980, 0 on the other 3 rows.

#### Release-level row (own column, never counted in k)

#2017/#2057: not run: no workload built (docs/limits.md)

### Calibration

| row | clause | P | hits / trials | note |
|---|---|---|---|---|
| #2058 | I6a | 0.1.20 | 6/10 | eligible |
| #2051 | I6a | 0.1.20 | 10/10 | eligible |
| #2980 | I5 | 0.1.26 | 10/10 | eligible |
| #2447 | I1c | 0.1.24 | 10/10 | eligible |
| #1987 | I3c | 0.1.19 | 10/10 | eligible |
| #2726 | I6a | 0.1.24 | 10/10 | eligible |
| #2821 | I6b | 0.1.25 | 10/10 | eligible |
| #2979 | I6b | 0.1.26 | 0/10 | not eligible (0 hits) |
| #3073 | I6a' | 0.1.27 | 0/10 | not eligible (0 hits) |
| #3140 | I4c | 0.1.28 | 0/10 | not eligible (0 hits) |
| #2017/#2057 | I3a | 0.1.19 | 0/0 | not run: release-level row, no workload built (docs/limits.md); never counted |

Rule applied to these counts: #2051, #2980, #2447, #1987 (top 4 by hits; 6 tied at 10/10, and the fixed candidate order in prereg/s1_selection.yaml left out #2726, #2821)

Checker self-test, not a campaign result: 1440/1440 killing-mutant histories flagged under the mutant's own clause (24 classes), 0/927 equivalent-mutant histories flagged (16 classes). Source: histories from tests/reference_model.py full_history (model histories, not recordings of virtax). See `results/tables/mutation_score.json`.

The same mutators on real virtax recordings: clean Stage 1 F-arm histories (release campaign-s1): 1245/1347 killing-mutant histories caught under their own clause, 0/921 equivalent ones flagged. See [`results/tables/mutation_real.md`](results/tables/mutation_real.md).

Every ground-truth row and why it has or has not run: [`results/tables/rows.md`](results/tables/rows.md).
<!-- results:end -->
What was seen, bug by bug, with a violation quoted from each verdict: [`docs/findings.md`](docs/findings.md). Which of virtax's documented promises a clause checks, and which it cannot: [`docs/promises.md`](docs/promises.md). What we saw of virtax while building this, for its maintainers: [`docs/virtax-notes.md`](docs/virtax-notes.md).
