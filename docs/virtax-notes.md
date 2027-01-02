# Notes for the virtax maintainers

Things about virtax that Backsight ran into while it was built and run on GitHub runners (nested KVM, one-server installs of 0.1.14 to 0.1.30). Each note says what was seen, on which release, where the evidence is in this repository, whether it reads as documented behaviour, a documentation gap or a possible bug, and one thing that would help. Most were first read by the checker as violations and then found to be legal; those are documentation gaps, not complaints. Everything was seen from outside, through the Python SDK, `vx`, the events stream and a probe in the guest.

One finding is left out on purpose: copies started from one point shared their first random draws on 0.1.27, after the fix for #2980, and still on 0.1.29. See the README and [findings.md](findings.md) ("Shared first draws on 0.1.27 and 0.1.29").

## 1. A machine started from a point keeps a wall clock that is behind

- Seen: after a start from a point, the guest's `CLOCK_REALTIME` stays behind the host by one constant offset for the whole settled window: 17 to 300 ms on 0.1.27 (#3073 calibration), up to 74 ms on 0.1.26 (#2980), 56 to 83 ms on 0.1.19 (#1987). The first and last quarters of each window agree within 0.1 ms, while the round trip to the host service is 1.2 to 1.6 ms. A copy's lag tracks how long its start took (correlation 0.63 over 83 copies). Created machines lag 7 to 45 ms. On 0.1.29 (blind walk) copies never restarted stayed within 39 ms, so this lag was seen on 0.1.19, 0.1.26 and 0.1.27 only.
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (calibration review, 2027-01-01), [findings.md](findings.md) ("Restored wall clock left behind"), [heldout.md](heldout.md) ("Other clauses that fired"); verdicts under `results/raw/3073/CAL/0.1.27/`.
- Legal, not promised ([walk.md](walk.md)): on 0.1.23 and 0.1.29, copies lagged 46 to 63 ms after a later stop and start. A restart is a cold boot, and virtax does not promise to set the clock there.
- Reading: looks like a bug. points.md says an `oci` machine started from a point "sets the clock" ([method.md](method.md), I1b); the offset is left after that.
- Would help: step the guest clock after the start is acked, or document the accuracy the clock is set to.

## 2. A point of a hibernated machine is ready at once, and the copy runs before its after-start hook

- Seen: on 0.1.29 (exploratory row #246, 5 of 5 trials), a capture of a hibernated machine gives a point that is ready at once, as PR #246 intends. A copy started from it took its `after-start-from-point` hook 73 to 83 ms after its start, and its guest had run and written memory in that time. Where the woken parent reports the same counter next to the copy's first read (3 of 5 trials), the values match, so the cut is the hibernated state.
- Evidence: [limits.md](limits.md) (section 2, "I2b's first read includes the copy's own first writes"), [findings.md](findings.md) (#246), `results/exploratory/246/A0/0.1.29/`.
- Reading: documentation gap. Nothing says how long a copy runs before its after-start hook.
- Would help: a sentence in the services docs on when `after-start-from-point` runs relative to the guest resuming.

## 3. A capture not waited for is acked at once; the cut happens later at an unreported moment

- Seen: `machine.capture(m, wait=False)` is answered in a few ms, the guest is frozen for its cut afterwards, and the point is ready seconds later. On #2058 F (0.1.21, run 53147306268) and #1987 F (0.1.20, run 53148837222), every copy from such a point began after the ack, on every trial.
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (2027-01-01, "I2b's window ends at the point's readiness"), `tests/test_real_false_alarms.py`.
- Reading: documented behaviour (the capture is in progress until the point is ready); the moment of the cut is not reported.
- Would help: the time of the cut, or the guest's monotonic time at it, on the point or its `point_ready` event.

## 4. A capture freezes the guest while its clock runs on

- Seen: on #1987 F (0.1.20, run 53148837222), 1 to 4 timers per trial fired 6 to 90 ms late. Each waited across a capture of its machine and across a 60 to 120 ms gap in the machine's 20 ms heartbeats: the guest was frozen for the cut and its clock ran on through it.
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (2027-01-01, "I1d excuses the time virtax holds the guest still").
- Reading: documentation gap. The freeze is expected; how long it lasts, and that the guest clock advances over it, is not documented.
- Would help: the freeze's length on the point, or a line in the docs saying the clock runs on through it.

## 5. A pause or hibernate lets the guest run on after the request

- Seen: on a #2051 run (run 53144821752) hibernations were acked 12 to 14 s after the request, and the guest was still running, and sending clock samples, after the request. After a wake on 0.1.22 (#2051 F, run 53154424659), the guest's next clock sample reached the host service 0.39 to 0.41 s after the wake was asked.
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (2027-01-01, the two I1c entries).
- Reading: documented behaviour in effect (a suspension is not instant); the instant the guest stopped or resumed is not reported.
- Would help: the time the guest was suspended, and resumed, on the phase event.

## 6. An op on a machine already in the target state sends no event

- Seen: a forced stop of an already stopped machine, which every cleanup does after a row that stopped its machine, is acked with no phase event; the checker first reported it as a hang on every #2726 F trial (0.1.26). virtax sends a phase event only when the phase changes (`control/bin/src/cluster.rs` at v0.1.20).
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (2027-01-01, "I6a window and the `epsilon_ev` threshold"), [limits.md](limits.md) (section 2, "I6a trusts acks within `epsilon_ev`").
- Reading: documentation gap. The behaviour is sensible, but it is in the code, not the docs.
- Would help: a line in the events docs that an op with nothing to change is settled by its answer alone.

## 7. The SDK's answer and the events stream are not ordered

- Seen: the SDK decides an op has arrived from its own reads of the machine, not from the events stream, so the terminal phase event can reach a follower after the answer; once it arrived 1 ms after the next op was asked.
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (2027-01-01, "I6a window"); `driver/driver.py` module docstring (SDK calls as the 0.1.20 wheel defines them).
- Reading: documentation gap.
- Would help: the event position (`at`) of the terminal event on the SDK's `Arrival`.

## 8. Events have no id, and several share one position

- Seen: events carry no id of their own, and several can share one `at`. Before 0.1.22 (#2176), reopening the stream with `after=<last at>` could skip the rest of that position. Backsight builds an id from kind and subject and reopens at `<last at> - 1`, dropping what it already holds; two distinct events of one kind and subject at one `at` would still merge.
- Evidence: `store/recorder.py` (module docstring and `resume_after`), [limits.md](limits.md) (section 2, "Schema reading choices").
- Reading: #2176 was a bug, fixed in 0.1.22; the missing id is a documentation and API gap.
- Would help: a unique id per event, or a position that is unique per event.

## 9. A resize answers the size asked, and the record is amended later

- Seen: `machine.resize` answers a `Placed` whose `shape.memory` is the size asked, on 0.1.25 and 0.1.26 alike. On 0.1.26 the worker amends the record to what the machine keeps only after its vmm answers, so Backsight reads the record again 35 s later. On 0.1.25 the record stayed at 256 MiB while the guest kept `MemTotal` 1213 MiB (#2869).
- Evidence: `driver/driver.py` module docstring, [findings.md](findings.md) (#2869), `results/exploratory/2869/P/0.1.25/10038783008301595578.verdict.json`.
- Reading: #2869 was a bug, fixed in 0.1.26; that the answer is a proposal, not the outcome, is a documentation gap.
- Would help: a `wait` option on resize, or a doc line saying the answer is what was proposed.

## 10. After a grow with storage killed, the guest keeps the old size for 86 s on both sides of the #2821 fix

- Seen: after a grow with virtax-storage SIGKILLed, the guest saw the old size for 86 s on 0.1.25 (run 53146247895) and on 0.1.26 (run 53147992919). Without the fault, the new size is seen in under 2 s (run 53149499182).
- Evidence: [limits.md](limits.md) (section 5, "#2821 is not separable").
- Reading: may be a bug still present on 0.1.26; smoke runs only, not claimed.
- Would help: a note on how long a grow may take to reach the guest after a storage restart.

## 11. SDK calls take no timeout

- Seen: no call of the blocking Python SDK (0.1.20 wheel and later) takes a timeout. Backsight runs each call on its own thread and, at its deadline, closes the client to end the gRPC calls in flight, then makes a new client.
- Evidence: `driver/driver.py` (`Driver._bounded`, `_renew`).
- Reading: API gap.
- Would help: a `timeout` argument on SDK calls, or on the client.

## 12. A create given up at its deadline leaves its boot disk, which becomes ready later

- Seen: on held-out #1987 (0.1.23), a trial's preparation timed out while its boot disk was still pulling its image. The disk was left, became ready during the next trial, and moved that trial's pool use off its baseline.
- Evidence: [heldout.md](heldout.md) ("I6c, once"), [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (2027-01-02, changes outside `prereg/`), `driver/driver.py` (`DISK_LABEL`, `cleanup`).
- Reading: documentation gap: closing the client does not cancel a `disk.from_image` in progress.
- Would help: a doc line on what happens to an image pull when its caller goes away, or a way to cancel it.

## 13. A copy's first lines go out on the connection it inherited

- Seen: a copy starts with its parent's open TCP connection to the host service in memory, and its first lines go out on it. Their receive time at the host service is when they were sent, not when they were made; dated by the copy's own clock they were made before the start was acked.
- Evidence: [prereg/CHANGELOG.md](../prereg/CHANGELOG.md) (calibration review, correction (3)), `probe/src/report.rs` (module comment).
- Reading: documented behaviour (a point holds the machine's memory); what a copy's inherited connections do is not documented.
- Would help: a doc line on whether a copy's inherited TCP connections are reset, and when.

## 14. A vmm's socket is named by the wall clock

- Seen: a vmm's socket name comes from the wall clock (#3073), so from outside a vmm's pid cannot be tied to one machine. Backsight maps every pid in the unit's cgroup to every machine on that worker.
- Evidence: `nemesis/pidmap.py` (module docstring), [limits.md](limits.md) (section 2, "I6a' over-attributes faults").
- Reading: #3073 is a known bug (two vmms started in one nanosecond collide); the naming is also a gap for tooling.
- Would help: the machine id in the vmm's socket name or in its cgroup.

## 15. The worker refuses images from a registry on the same host

- Seen: a worker fetches an image only from a public address or from a registry the cluster holds a credential for (`worker/images/reach.go` at v0.1.20), so a registry on the runner itself is refused. Backsight pushes its probe and host service images to ttl.sh, a public anonymous registry, for every run.
- Evidence: `.github/workflows/trial.yml` (header comment), [limits.md](limits.md) (section 4, "Images go through ttl.sh").
- Reading: documented in code; a gap for one-server installs and tests.
- Would help: an opt-in allow for a local registry on a one-server install.

## 16. Install details: no one-host run before 0.1.14, no `vx --version`, no uninstall

- Seen: 0.1.11 to 0.1.13 accept a one-server `cluster.toml` but cannot run control and worker on one host, since both bind telemetry port 7402 on the same address (gate runs [53133080867](https://github.com/Dakshhhhh-ops/virtax-backsight/actions/runs/53133080867) and [53133831911](https://github.com/Dakshhhhh-ops/virtax-backsight/actions/runs/53133831911)); 0.1.14 to 0.1.30 install and pass the gate (`results/gate/gate.json`). `vx` has no `--version` flag (run 53131698216), so the control build is read from `vx node list`. `virtax-install` has no command that removes virtax, so every block needs a fresh runner.
- Evidence: `matrix/install.sh` (comments), [limits.md](limits.md) (section 5).
- Reading: documented behaviour (one-host support arrived in 0.1.14, `installer/src/one_host.rs`); the other two are gaps.
- Would help: `vx --version`, and `virtax-install down`.

## 17. The 0.1.20 fix for #1992 does not end a forced stop under the issue's own trigger

- Seen: with a 12 GiB data disk on a 14 GiB pool and a guest write waiting for room in the pool, `stop --force` timed out in 26 of 26 valid trials on 0.1.20, as in 25 of 25 on 0.1.19. The 0.1.20 notes say "--force always ends them".
- Evidence: [findings.md](findings.md) (#1992), `results/exploratory/1992/`, release `exploratory` (1992-P.tar, 1992-F.tar).
- Reading: a bug, already reported as [#2726](https://github.com/boxd-sh/virtax/issues/2726) (0.1.20 to 0.1.24) and fixed in 0.1.26. The 0.1.20 note claimed more than the release did.
- Would help: a note on 0.1.20 to 0.1.25 that the forced stop can still hang, with the storage restart as the workaround.

## 18. A boot image's pull from the registry often takes more than 30 s on a fresh one-host install

- Seen: on GitHub runners, `image.oci` for the probe image took over 30 s in 28 of 120 trials of rows #1992 and #2099, at any position in a block, not only the first trial of an install.
- Evidence: the `harness_error` of those verdicts in `results/exploratory/{1992,2099}/`; `PREP_BOUND_S` in `driver/driver.py`.
- Reading: probably the registry and the runner's network, not virtax; not measured further.
- Would help: a doc line on whether a worker caches image layers between `disk.from_image` calls.

## 19. On 0.1.19 a small machine's create often never comes up

- Seen: a create of 1 CPU and 256 MiB on 0.1.19 was made (`machine_created`) but its guest never reported and the create was not answered within 30 s, in 20 of 29 valid trials of row #1935; on 0.1.20 the same create was answered in every trial.
- Evidence: `results/exploratory/1935/P/0.1.19/`, release `exploratory` (1935-P.tar), [findings.md](findings.md) (#1935).
- Reading: possibly a bug of 0.1.19 fixed by 0.1.20; not matched to an issue, and the cause (memory size or something else) was not tested.
- Would help: a note on which 0.1.20 change made small creates reliable, if one did.

## 20. On 0.1.29 a machine paused across a storage restart cannot be hibernated or captured: the op never ends

- Seen: in row `walkf` (30 trials on 0.1.29), the ops below were never answered and their events never came:
  - hibernate asked under 5 s after a kill or restart of virtax-storage: 8 of 21, against 0 of 182 in the walk without faults;
  - fork and capture asked in that window: 5 of 13 and 3 of 26;
  - any of these asked later by a machine paused since before the fault: 7 of 8.
  After a hang, every later op on that machine hangs too, until a stop or the next storage restart. Other machines run normally meanwhile.
- Evidence: [walkf.md](walkf.md) (Results), `results/exploratory/walkf/CAL/0.1.29/`, release `exploratory` (walkf-CAL.tar).
- Tested since, with the prediction committed first ([storehang.md](storehang.md)), in 30 trials:
  - a hibernate of a machine paused across a restart, asked about 1 s after it, timed out in 30 of 30;
  - a capture of such a machine 15 s after, in 30 of 30;
  - a hibernate of a machine running at a restart, asked 40 s after it, in 0 of 30.
  None of the 60 stuck ops ever completed. Row storehang2 ([storehang2.md](storehang2.md)) added the other two cases: paused and asked 40 s after, 30 of 30; running and asked about 1 s after, 4 of 30.
- Reading: found after the fact in walkf, then confirmed by row storehang. It looks like a bug: the storage page says a vmm's requests are done again "when the server is back", and the server was back. The nearest closed issues (#2448, #2164) were fixed in 0.1.24 and 0.1.22. The cause is not visible from the probe.
- Reported as [boxd-sh/virtax#3383](https://github.com/boxd-sh/virtax/issues/3383) (2 January 2027), with `scripts/repro-storehang.py`.
- Would help: a fail-fast error, or a documented wait, for ops asked while a worker's storage server restarts, and a vmm that reconnects while paused.
