# Method

This document states what Backsight checks, how it decides that a virtax release has a bug, and how the checker itself is tested. The code is the authority: every clause below is copied from the docstring of its module in `checker/`, and every number is produced by code in this repository (the command is given next to it).

## 1. Threat model

The system under test is virtax: its control plane, workers, storage servers and the vmm. Backsight assumes virtax can be wrong in any way a lifecycle bug can make it wrong: lose flushed writes, restore a point whose memory and disk come from different instants, run two copies of one machine, hand two forks the same kernel randomness, report a state the machine is not in, or leave an operation hanging.

What Backsight trusts, and why:

| Component | Trusted for | Why that is reasonable |
|---|---|---|
| Recorder (`store/recorder.py`) | Its own receive time `rt`, one clock for every record in a trial | It runs on the runner host, outside virtax, and stamps every record on arrival. Ordering claims use only `rt`, never guest time against host time, except in I1b, which is exactly the check that they agree and compares the guest with the host service's stamp instead (next row). |
| Driver (`driver/driver.py`) | What it asked for and what virtax answered (`t_req`, `t_ack`, `status`) | It is the client; these are its own observations. |
| Probe (`probe/`) | Honest reporting of what the guest sees, except in liar modes | It is our code running inside the guest. Liar modes exist to show that the rest of the pipeline notices when this trust is broken (section 8). |
| Host service (`hostsvc/`) | Which machine and worker sent a probe line, and when the line reached it (`host_rt`) | The attribution is virtax's own answer to `virtax.cluster.Hosted/WhoIs` for the peer IPv4 address. A probe's claim about its worker is ignored unless the host service is started with `trust_worker_claim` (liar self-test clusters only). |
| GitHub runner | A fresh, single-node virtax install per block | virtax has no uninstall, so every block starts on a new runner (`matrix/install.sh`). |

Out of scope: a hostile guest, security of the virtax API, performance, and anything that needs more than one worker (section 4 of [limits.md](limits.md)).

## 2. What a history is

One trial produces one history: a JSONL file `results/raw/<row>/<arm>/<release>/<seed>.jsonl` plus `env.json` (format in [history-schema.md](history-schema.md)). Each record has `src`, `rt` (recorder receive time) and a unique `id`. Six sources are merged on the recorder's clock:

- `driver`: each SDK operation with `t_req`, `t_ack`, `status`, the machine and point it names;
- `event`: the virtax Cluster events stream, deduplicated on (`at`, `event_id`) because a resumed stream resends events;
- `moving`: Machine.Moving steps of a move (PREPARING, COPYING_MEMORY, SWITCHING_OVER, DONE, FAILED);
- `nemesis`: each fault with its send time and a pid to machine map taken just before it fired;
- `probe`: what the guest saw: clock samples, timer lateness, canary counter reports and page reads, disk log flushes and readbacks, heartbeats, entropy samples, disk size;
- `harness`: trial start and end, the `settled` marker, void markers.

A copy is a pair (machine, lineage). The driver assigns a lineage `L` at create, fork and start from point; `env.json` carries the parent map `lineage_parent`. A machine started from a point inherits its parent's guest environment and guest-service config, so it reports the parent's lineage until the driver hands its guest service its own (right after it arrived; the probe re-reads the lineage the guest service writes on every hook and every 64 canary batches, and tags from then on); `store/history.py:fix_lineage` rewrites every probe record's `lineage` field from the driver's record for that machine id before the checker runs. Canary page tags are not rewritten: they are what I2a reads.

The checker is a pure function, `checker.check(history, env, params) -> [Violation]`, with no I/O, no clock and no randomness. Running it twice on the same file gives the same answer, so any verdict can be recomputed from the committed history.

### Notation

- `R(r)`: recorder receive time of record `r`.
- `B`, `pi`, `epsilon_rt`, `epsilon_t`, `k_inflight`, `epsilon_ev`, `delta_pool`, `M`: the thresholds in `prereg/prereg.yaml` (seconds unless noted; `pi = 0.02`, `B = 30.0`, `epsilon_ev = 2.0`, `M = 256`).
- `bound(o)`: `B`, plus the stop grace (`args.grace_s`, virtax's default 10 s) for a stop that is not forced, since virtax gives a running machine that long to shut down before ending it.
- `W(o) = [t_req(o), end(o)]`: the window in which op `o`'s terminal event must reach the recorder. For an op the driver waited for, `end(o) = t_ack(o) + epsilon_ev`: the SDK decides arrival from its own reads of the machine, and the events stream can deliver the same phase change a little later, even after the next op on the machine was asked. For an op not waited for (`args.wait` false), `end(o) = min(t_req(o) + bound(o), t_ack(next op on the same machine) + epsilon_ev)`: once the next op was answered, what happens to the machine can be its doing. The driver serialises operations per machine.
- `settled(t)`: a harness `settled` marker precedes `t` and no op `t_req` or fault `t_send` lies between the marker and `t`. The runner emits the marker `settle_s` (5 s) after the schedule and faults end, then holds `observe_s` (10 s, `matrix/run.yaml`) with no op before cleanup, so every machine still running gives about `observe_s / pi` clock samples and heartbeats inside the settled window.
- `ancestors(L)`: the chain of parents of lineage `L` in `lineage_parent`.

## 3. The invariants

Six invariants, split into 20 clauses, of which 19 are checked: I2d has no predicate of its own ([limits.md](limits.md) section 2, `checker.EMPTY`). Each clause is a predicate over one history; a violation names the clause and the record ids that break it.

### I1 Clocks (`checker/i1_clocks.py`)

Let `S_c` be the `clock` samples of copy `c`, ordered by probe `seq`.

- **I1a** For every copy `c` and consecutive `s_i, s_{i+1}` in `S_c`: `mono(s_{i+1}) >= mono(s_i)`.
  A guest whose `CLOCK_MONOTONIC` goes backwards breaks every timeout, lease and rate limiter inside it.
- **I1b** For every clock sample `r` with `settled(H(r))`: `|real(r)/1e9 - H(r)| <= epsilon_rt + rtt(r)/2` (`rtt = 0` when not recorded), where `H(r)` is the host service's receive time `host_rt`, stamped on the host the guest runs on as the line arrives, or `R(r)` for a record without it. `rtt` is the round trip of exactly the probe to host service leg that `H` closes. The recorder's `R` is not used when `host_rt` is there: the host service to recorder leg queues, and on a #2058 smoke run (0.1.20, run 53141895848) a backlog draining there put `R` 0.144 s behind `host_rt` while the guest clock held 0.015 s from `host_rt`, which read against `R` was a 0.159 s error (prereg/CHANGELOG.md, 1 Jan 2027).
  - *What virtax promises, and what is Backsight's own expectation.* For a machine started from a point, virtax documents that in an `oci` machine "the kernel reseeds its random pool and sets the clock" ([points.md](https://docs.virtax.dev/concepts/points.md), "Start a machine from a point"); the probe runs as an `oci` machine, so I1b after a start from a point, and the calibration finding of a wall clock left up to 0.3 s behind on 0.1.27, check a documented promise. For wake, virtax documents only that it "resumes it from where it left off" ([hibernate.md](https://docs.virtax.dev/build/hibernate.md)), with no clock promise, so I1b on a woken machine is Backsight's stronger expectation (a guest wall clock that stays behind after a wake), not a documented guarantee. No Stage 1 detection rests on I1b.
  After things settle, a restored or woken machine's wall clock must be right, or TLS, logs and token expiry go wrong.
- **I1c** For consecutive `s_i, s_{i+1}` of a copy on machine `m` that straddle a suspension instant `u` of `m`, that is `R(s_i) <= u <= R(s_{i+1})`: `mono(s_{i+1}) - mono(s_i) <= pi + epsilon_t + max(0, H(s_{i+1}) - w(u))`. A suspension instant is a moment virtax has reported `m` suspended: for an ok pause or hibernate, its `t_ack` when the driver waited for it, otherwise the `R` of its terminal event if that came before the next op on `m`; for a move or back, the `R` of a SWITCHING_OVER step. `w(u)` is the earliest the guest can run again: the `t_req` of the next op on `m` (the resume or wake), or of the move or back for a switch-over; `H` is as in I1b. The probe samples the clock every `pi` on fixed deadlines, so across a suspension the guest clock may advance by what the guest could have run: up to one period (`pi + epsilon_t`) before it froze, and no more after it than the host time from `w(u)` to the next sample.
  virtax 0.1.25 and later promise the guest clock stands still while the machine is suspended; a jump means timers fire early after every pause or move. A clock that runs on advances by the whole suspension (5 to 25 s in #2447's workload), far beyond the allowance.
  Until 1 Jan 2027 the instant was the op's `t_req`, the allowance `pi + epsilon_t` alone, and the probe sampled every 100 ms. virtax runs the guest on after the request (for 12 to 14 s before a hibernation on the #2051 runs), so the pair around `t_req` could be two samples of a running guest and the suspended pair went unjudged; a 100 ms period is five times the allowance, so every suspension of #2447 F tripped the clause with a clock that had stood still (run 53148413090: 0.100 to 0.102 s of advance across 10 to 25 s suspensions); and at 20 ms a woken guest took 16 to 24 ms past its next deadline to sample (#2051 F, run 53154424659), running time the host saw, since the sample reached the host service 0.39 to 0.41 s after the wake was asked. prereg/CHANGELOG.md has the three changes.
- **I1d** For every `timer` record `r` of machine `m`: `0 <= late(r)` and `late(r) - held(r) <= epsilon_t`, with `late(r) = t1 - (t0 + d)` and `held(r)` the part of the timer's wait, placed on the host clock as `[H(r) - (t1 - t0), H(r)]` (`H` as in I1b), that overlaps a time virtax may hold `m`'s guest still by design: from a capture's `t_req` to its point's readiness (`t_ready` of I2b, at most `B`), a fork's `t_req` to its ack (on the parent), a move's or back's `t_req` to its ack, the `t_req` to the ack of the start from a point or fork that made `m` (a timer armed in the parent before the cut fires in the copy), and a pause's or hibernate's `t_req` to the ack of the next op on `m`.
  A timer must never fire before its deadline, and not much after it while the guest can run. A guest frozen for a capture's cut cannot run its timers, and where its clock runs on through the freeze (virtax before 0.1.25) a timer that came due meanwhile fires late by up to the freeze: on #1987 F (0.1.20, run 53148837222) 1 to 4 timers per trial fired 6 to 90 ms late, each inside a capture and across a 60 to 120 ms gap in the 20 ms heartbeats (prereg/CHANGELOG.md, 1 Jan 2027).

### I2 Memory lineage and snapshot consistency (`checker/i2_memory.py`)

The probe keeps a canary region of `M = 256` pages. Each copy's writer runs a counter `g = 1, 2, ...` that lives in guest memory (so forks and points inherit it), writes page `g mod M` with the tag `(L, g)`, and reports `g` every 256 writes. For a page read, `G(read)` is the set of counters `g*` such that every page `i` read holds the last write `g' <= g*` with `g' = i (mod M)`. `G` is an interval `[lo, hi]` or empty (`checker/_history.py:cut_interval`). Empty means no single instant explains the pages: a torn cut.

- **I2a** For every `canary_read` `r` of lineage `L` and every page `(i, l, g)` in `r`: `l ∈ {L} ∪ ancestors(L)` (an unwritten page has `l = None` and `g = 0`).
  A machine must never see memory written by a sibling or a stranger; that would be one customer's memory in another's machine.
  What the probe can show: a copy tags the pages it writes with its own lineage only once the driver has handed its guest service its lineage config, right after the op that made it was acknowledged (a machine from a point starts with the point's config, so the parent's lineage). A sibling's page that leaks into a copy is therefore seen only if the sibling wrote it after that hand-over; pages a sibling wrote before it carry the common parent's lineage and pass. A stranger's page (a lineage outside the copy's ancestry) is always seen. Mutant M2 puts a sibling's tag only in reads that arrive after that sibling's hand-over.
- **I2b** For every `canary_read` `r` with `before_first_write`, of a lineage `C` whose origin is a capture or fork `k` of parent `P`: `G(r) ≠ ∅` and `G(r) ∩ [g_before(P, t_req(k)), g_after(P, t_ready(k)) + 256] ≠ ∅`, where `g_before` is the largest `g` that `P` reported with `R < t_req` (0 if none), `g_after` the first `g` `P` reported with `R > t_ready` (`+∞` if none), and `t_ready(k)` is when the point was reported ready, the instant by which its cut has been taken: `t_ack(k)` for a capture the driver waited for and for a fork; for a capture not waited for (`args.wait` false), `max(t_ack(k), r_k)` with `r_k` the earliest of the `R` of the point's `point_ready` event and the `t_ack` of an ok start from the point (the driver reads the point ready before it starts a machine from it), `+∞` if neither is recorded (`checker/_history.py:Index.ready_t`).
  A point must be one instant of the parent's memory, taken between the request and the moment it was ready, not a mix of pages from different moments. A capture not waited for is acked within milliseconds and cut later: on a #2058 smoke run the copies started from two such captures first reported `g` 475,904 and 478,464, past the windows' ends at the acks (475,136 and 475,648) and inside the ~3.8 s before the points were ready (run 53147306268), which a window ending at the ack reported on every F trial (prereg/CHANGELOG.md, 1 Jan 2027).
- **I2c** For every ok move, back or wake `o` on machine `m`, with `r` the first `canary_read` of `m` after `o` finished and before the next op on `m`: `G(r) ≠ ∅` and `max G(r) >= g_before(lineage(r), t_req(o))`.
  A machine that moves or wakes must keep every memory write it made before, or applications silently lose state.
- **I2d** I2a to I2c for every node of a fork tree of depth 3 or more. This is not a separate predicate: I2a to I2c quantify over every lineage in the history, so every node is already covered, and `i2d` returns nothing. It is listed so the coverage claim is explicit ([limits.md](limits.md)).

### I3 Disk (`checker/i3_disk.py`)

The probe appends `O_DIRECT` records `(L, seq, sha256(payload))` to a disk log and reports `flushed(s)` after `fsync` returns for `seq = s`. A child's log continues its parent's seq space.

The log lives on a dedicated raw block device named `backsight` that every machine gets at create and every copy carries under the same name. virtax's `disk create` formats ext4, so the log cannot assume a blank disk: block 0 holds a header (magic, format version, a random disk id, the lineage and boot that formatted it, `zeroed_to`, sha256), and record `seq = s` sits in block `s`. On first open, a disk with no header and no log record gets blocks `[1, zeroed_to)` zeroed and then the header written; what `disk create` left there is never read as the log's. Only blocks the log zeroed itself, and extents a grow added, are held to "fresh reads zero". The probe never formats over a log: a damaged header, or log records with no header, is reported as `header_lost` and the log stops. Each open in a boot, and each new copy, emits one `disk_format` record: `fresh`, `existing` (with the header fields) or `header_lost`.

- **I3a** For every `disk_read` `r` of lineage `L`, with `b` the latest op `t_req` or fault `t_send` before `R(r)`: `valid(r)` and `prefix_end(r) >= F(L, b)`, where `F(L, t) = max{s : flushed(s) by L with R < t}`, joined with `F(parent(L), min(t, t_req(capture of L)))` for a lineage started from a point. Unflushed records may be missing.
  A write the guest was told is durable (fsync returned) must survive every lifecycle operation and every fault virtax claims to handle.
- **I3b** For every `disk_read` `r`: `fresh_nonzero(r) = ∅`.
  A new, grown or recycled extent must read as zero or as this lineage's own data, never as someone else's old blocks.
- **I3c** For every `disk_read` `r` carrying `m_s` (the last flushed seq read from the memory canary header of the same machine): `prefix_end(r) >= m_s(r)`.
  A point's disk must not be older than its memory; otherwise a restored machine remembers writes its disk no longer has (issue #1987).
- **I3d** Over the `disk_format` records: none is `header_lost`; per machine only the first may be `fresh` (a later `fresh` is a cold restart that found its disk blank, so its log was lost); a copy started from a point is never `fresh` and carries one of its parent's disk ids.
  A disk the log was written on must stay that disk: losing or swapping it is data loss even when every remaining block reads back consistently.

### I4 Exactly one running (`checker/i4_one_running.py`)

Heartbeats carry a strictly increasing `seq` kept in guest memory.

- **I4a** No `seq` value of machine `m` is received from two different workers.
  Two workers sending the same heartbeat means two copies of one machine ran at once: split brain.
- **I4b** Ordered by `R`, `m`'s heartbeat stream changes worker at most once per completed (ok) move or back on `m`, and each change comes after a distinct SWITCHING_OVER of such an op (matched greedily, earliest first, which is optimal for this one-sided matching).
  A machine may change worker only through a move that virtax reported.
- **I4c** For each ok stop or hibernate `o` on `m` whose stopped or hibernated event `e` arrived, with `t_settle = max(t_ack(o), R(e))`, over heartbeats `h` of `m` with `t_settle < R(h) < t_req(next op on m)`: `count <= k_inflight` and every `R(h) <= t_settle + 2·pi`.
  When virtax says a machine is stopped, it must be stopped, apart from a few heartbeats already in flight.

Detection floor: a double-running window shorter than `pi` (20 ms) is not seen.

Row #3140 is preregistered under I4c but I4c cannot detect it: the bug is placement counting a stopping machine's memory as free, so a second machine is placed beside one that is still running inside its stop grace. The stopping machine is allowed to run until its grace ends, and virtax reports its phase correctly on both P and F, so no heartbeat follows a `stopped` event on either arm. The row stays a candidate so the selection rule runs as written, and is expected to calibrate at 0 of 10 (`prereg/ground_truth.yaml` `known_limit`). Detecting it would need a placement-capacity clause, with each worker's memory and overcommit recorded in the history.

### I5 Fork entropy (`checker/i5_entropy.py`)

For a probe record `r` of machine `m`, `origin(r)` is the latest ok fork, start from point or wake on `m` with `t_req <= R(r)`; origins with no point are skipped. Two samples count per `(m, origin)`: `hook(m)`, the first `entropy` record (32 bytes of `getrandom()` in the after-start or after-wake hook), and `draw(m)`, the first of `m`'s own `entropy_draw` records by probe `seq`. The probe's drawer takes 32 bytes of `getrandom()` at start and every `pi` after, with the guest's `CLOCK_MONOTONIC` at the draw; a copy carries the drawer asleep in its memory, so its first own draw comes within `pi` of the copy running again, before its hook and before anything in the guest reseeds. A record of `m` whose (`boot`, `seq`, `mono`) another machine also holds is one draw sent twice (a copy resends its parent's unacked lines under its own machine) and is not `m`'s own.

- **I5** For distinct machines `m1 ≠ m2` whose origins name the same point `P`: `hook(m1) ≠ hook(m2)` and `draw(m1) ≠ draw(m2)`. The false-positive probability is `2^-256` per pair and sample.
  Two machines cloned from one point that draw the same kernel random bytes generate the same keys, nonces and UUIDs. In-process PRNG state is out of scope: the virtax docs say it is not reseeded. The hook's sample alone cannot see #2980: the hook runs after the guest's own reseed, and the bug is the first random number the copy takes before it (0.1.27: "its first processor takes a new first random number").

### I6 Settles and agrees (`checker/i6_settle.py`)

- **I6a** (liveness) Every op has `t_ack(o) <= t_req(o) + bound(o)`; the driver gives up at that deadline and records `error:timeout`, so a hang fails here. Every ok op with a terminal state in `checker/_history.py:TERMINAL` also has a deduplicated event of its machine in that state, or `failed`, or for move and back a Moving DONE or FAILED, with `R` in `W(o)`, unless the machine was already in that state when the op was asked (its latest phase event before `t_req(o)` names it). virtax sends a phase event only when the phase changes (`control/bin/src/cluster.rs`, `differences_since`, at v0.1.20), so a forced stop of a stopped machine has no event of its own and is settled by its ack. For a waited op, an event that a later op on the machine (already asked when the event arrived) could have caused is credited to that later op, so a lost change is not covered by the next op's; an op not waited for may be ended by the op that overtakes it.
  An operation virtax accepted must finish or fail within `B`; a hang is a bug (issues #2058, #2051, #2726).
- **I6a'** (no exit without cause) For every event `e` of machine `m` in a leave state (`paused, hibernated, stopped, removed, exited, error, failed`): some op on `m` has `t_req ∈ [R(e) - B, R(e)]`, or some fault `f` with `t_send ∈ [R(e) - B, R(e)]` has a `pid_map` that names `m`.
  A machine must not stop, pause or die on its own (issue #3073).
- **I6b** (record agrees with guest, at settled instants) A `size` record's `disk_bytes` equals the size from the latest ok op on `m` whose record carries `args.disk_bytes` (the driver records it on create, from 2027-01-02, and on a grow of the probe disk; a fork or start from point copies the point's disk and records none, so a copy is judged only after a grow); no heartbeat of `m` arrives later than `t_settle(e) + 2·pi` when `m`'s latest event is a leave state; an `echo` record carrying token `T` is received by a machine that sent an `echo_req` with token `T` (at any instant, settled or not). The echo client (`probe/src/echo.rs`) sends its token to an echo peer outside the cluster (`driver/echo_peer.py`), which answers each flow until 30 s after its last request; the host service, not the probe, says which machine sent each `echo_req` and received each `echo`. Keying on the request rather than on who holds the address is what catches #2979: after the address is re-used, the new machine does hold it, but the replies it receives answer the old machine's token.
  What the API reports (size, state, address) must match what the guest experiences (issues #2821, #2979). Only these three directions are checked; see [limits.md](limits.md).
- **I6c** (hygiene) If every created machine has an ok remove, with `t_rm` the last remove ack: some harness record carrying `pool_used` with `R ∈ [t_rm, t_rm + B]` has `|pool_used - pool_baseline| <= delta_pool`. With no `pool_used` record there is nothing to judge.
  Removing everything must give the storage pool back, or a long-running cluster fills up.

### I6d The API says running but the guest is frozen (`checker/i6d_frozen.py`; exploratory)

Added on 2027-01-02, after Stage 1; not preregistered and never counted in Stage 1. It is not in `checker.check`: `checker.check_exploratory` runs it with the thresholds of `prereg/prereg.yaml` plus `tau_frozen` from `prereg/exploratory.yaml`, and a verdict keeps its violations in a separate `exploratory` field that `report/tables.py` never reads. No Stage 1 verdict has that field, and `python -m store.history verify` recomputes the field only where it exists, so every committed Stage 1 verdict is judged exactly as it was checked (the alternative, judging Stage 1 histories with a clause written after them, would mix a post-hoc clause into preregistered verdicts). `python -m store.history explore PATH` prints what the exploratory clauses (I6d, I6e, I6f, I6g) say on any history without writing anything: on the 26 committed samples they report nothing.

- **I6d** For a machine `m`, `running(m)` is the time its phase is `running` (the latest of its phase events and of the acks of its waited ok ops with a terminal state, as in I6a); `excused(m)` is the union of the holds by design I1d uses (`Index.held_windows`: capture to its point's readiness, at most `B`; move, back, fork, start from a point to the ack; pause or hibernate to the next op's ack; the parent of a fork), `m`'s stop and remove from request to the end of `W(o)`, and `[t_send, t_send + B]` of every fault except `pool_fill`. For consecutive heartbeats `a, b` of `m` in one boot, ordered by `H`, the running, unexcused time between them is at most `tau_frozen` (5 s), and so is the time from `m`'s last heartbeat to the end of the history. The time from a boot's start to its first heartbeat is not judged.
  A guest virtax reports running and is not holding sends a heartbeat every `pi`; seconds of silence mean it is not running (issue #3052: a capture asked while the disk waits for room in the pool holds the machine 30 s at each try, in phase `running`). The row is in `prereg/exploratory.yaml`, not in `prereg/ground_truth.yaml`, so it enters no candidate list or table.

### I6e A hibernated machine stays still; capturing it does not wake it (`checker/i6e_hibernated.py`; exploratory)

Added on 2027-01-02, after Stage 1, exactly as I6d is (run only by `checker.check_exploratory`, kept in a verdict's `exploratory` field, never counted). It rests on virtax's docs: "You can capture a running, paused or hibernated machine. Capturing a hibernated machine doesn't wake it" ([points.md](https://docs.virtax.dev/concepts/points.md)), "The point is ready at once, and the machine stays hibernated" ([hibernate.md](https://docs.virtax.dev/build/hibernate.md)), and "The machine doesn't run again on that worker, even for an instant" ([How capture, hibernate and move work](https://docs.virtax.dev/internals/machines-and-points.md)); boxd-sh/virtax PR #246 (merged 2026-12-01, before every release Backsight runs) made it so.

- **I6e** For an ok hibernate `h` of `m`, `next(h)` is the request of the first op on `m` after `h` that is not a capture (or the history's end), and `t0(h)` is `max(t_ack(h), R(e))` for the first `hibernated` event `e` of `m` before `next(h)`, or `t_ack(h)` when the driver waited for `h` and no event came (otherwise `h` is not judged). No heartbeat of `m` arrives (`H`, as in I6d) in `(t0 + 2·pi, next(h))` outside `[t_send, t_send + B]` of any fault, and no `running` event of `m` arrives in `(t0, next(h))`. Captures of `m` in the span do not end it.
  `2·pi` is the in-flight allowance I6b gives after every leave state; the fault windows excuse lines a fault held back. I6b judges heartbeats after a leave state only at settled instants, which any op (a capture too) ends, so a capture that woke a hibernated machine was seen by no clause. No new threshold. Row #246 (`driver/workloads/r246.py`, `prereg/exploratory.yaml`) is a promise, not a bug: it has no P and no F, and is run as arm A0.

### I6f No two machines hold one address; a machine from a point gets a new one (`checker/i6f_addresses.py`; exploratory)

Added on 2027-01-02 like I6e. It rests on "Every net device gets an address that no other net device in the cluster has" and "A net device keeps its address for as long as the machine has it, through stops, pauses, hibernation and moves. A machine started from a point ... gets new addresses unless you give the old ones" ([networks.md](https://docs.virtax.dev/concepts/networks.md)), and "Each net device gets a new address unless you give one, because the point's machine may still have the old one" ([points.md](https://docs.virtax.dev/concepts/points.md)).

- **I6f** For an ok create, fork or start from a point `o` of `m` with `args.addr` (the first address the API gave `m`), `held(m) = [t_ack(o), end(m))`, `end(m)` the earliest request of a remove of `m` or `removed` event of `m`. No two machines with one address have overlapping `held` spans. A copy given its point's machine's address while that machine exists (hibernated included) is the case the docs name; a freed address given again (#2979) is legal. No threshold.
  Not checked: the fork's new hardware (MAC) addresses and generation id, which the same sentence of points.md promises: the probe reports neither (docs/limits.md).

### I6g After a settled resize, the guest has no more memory than the API records (`checker/i6g_memory.py`; exploratory)

Added on 2027-01-02 like I6e, after Stage 1 and from virtax #2869 and its fix: "A shrink a machine did not wholly make is recorded at what the machine keeps, each time it is asked, with or without `most`" (0.1.26 release notes). It is I6b's idea (the API's size agrees with the guest's, at settled instants) for memory. The resize's own answer is not judged: on both 0.1.25 and 0.1.26 it is the record as the change left it, the size asked (`control/bin/src/machine.rs` `resized`), and the worker amends the record only once the machine's vmm has answered. So the driver's `resize` op reads the record again with `machine.get`, `args.read_after_s` after the answer (`args.read_memory` at `args.t_read`; docs/history-schema.md).

- **I6g** For an ok `resize` `r` of `m` with `args.read_memory`, read at `t_read >= t_ack(r) + B`: every `size` record `s` of `m` with `H(s)` (as in I6d) in `[t_read, next(r))`, `next(r)` the request of the next op on `m` (or the history's end), and outside `[t_send, t_send + B]` of every fault, has `mem_bytes(s) <= read_memory`. `mem_bytes` is the guest's `MemTotal` (`probe/src/sys.rs`), the RAM its kernel manages: always below the RAM the machine was given, by what the kernel keeps for itself (1,213 MiB of 1,280 in the issue), so the bound is exact and there is no threshold; the settle is `B`.
  On 0.1.25 a machine made without `most` (every machine the driver makes) and asked to shrink below what its guest can give up is recorded at the size asked (256 MiB) while its guest keeps 1,213 MiB of `MemTotal` for at least 87 s; on 0.1.26 it is recorded at what it keeps, 1,280 MiB. Only this direction is judged: a guest with less `MemTotal` than the record is every guest. Row #2869 (`driver/workloads/r2869.py`, `prereg/exploratory.yaml`, P 0.1.25, F 0.1.26).

## 4. The P/F design

The question is never "does the checker fire on virtax", which would say nothing: a checker that always fires would pass it. The question is whether it fires on a release that has a known bug and stays silent on the release that fixed it.

`prereg/ground_truth.yaml` lists 21 rows, each a closed virtax issue (or a merged group) with:

- `P`, the release the row tests, with `P_evidence` saying why the bug is taken to be present there;
- `F`, the first release whose notes list the full fix (`prereg/fix_map.yaml` quotes the release-note lines verbatim);
- the clause the bug violates, and a trigger workload (`driver/workloads/r<issue>.py`);
- `where`: `single_node` (10 rows), `release_level` (1 row, #2017/#2057, reported in its own column and never counted), or `rig` (10 rows that need two workers and are not run; [limits.md](limits.md)).

A row is bug-level only if exactly one fix between P and F matches its clause and signature (`fix_map.yaml` rule, taken from K2.3 of the design). Otherwise its hits are attributed to the release, not the bug. `fix_map.yaml` states that the other issues listed in each F are not yet classified clause by clause, so every bug-level attribution is provisional.

For a row, P and F run the same schedules: trial `j` of every arm uses line `j` of `prereg/seeds.txt`, the schedule depends only on (row, seed, workers), never on the arm, and the runner asserts one `schedule_hash` per seed across the whole campaign (`matrix/runner.py:check_hash`). The only difference between arms is the virtax release. Arms alternate in blocks of 10 trials (P, F, P, F, ...) in job order, each block on a fresh runner install. A block is one arm on one runner, and blocks run in parallel, so this is not a time-balanced crossover: a broken runner spoils one block of one arm, and trials within a block run one after another and can carry state (a trial that leaves the pool full makes later trials of its block fail; `results/tables/blocks.md` tests with blocks as units). Calibration used seed lines 0 to 9, the same lines as the first P block of Stage 1, so that block replays the schedules that won selection; F runs them too, so the test is unaffected, but the P rate estimate can be biased upward. A block with more than 10% harness errors is voided and moved to `results/raw/void/`; void trials never count.

Each arm needs exactly `n` valid trials (10 in calibration, 50 in S1). A trial is valid when it has a verdict without a harness error and its block was not voided; a virtax answer (an op error, a timeout of the liveness bound) is an outcome, never a harness error (`driver/driver.py:error_status`). The top-up rule (`matrix/seeds.py:top_up`, preregistered in `prereg/s1_selection.yaml` `top_up`, amended 2027-01-01 before any trial, `prereg/CHANGELOG.md`) fills the arm:

- the arm's seeds are the first `n + extra_seeds_max` lines of `seeds.txt` (`extra_seeds_max` is 10 for calibration, 50 for S1);
- every seed that ran, valid or not, is used up and never runs again for that arm;
- while fewer than `n` are valid, the next seeds to run are the first `n - valid` unused lines in file order, so P and F replace a failed trial with the same next line;
- the trials counted are the first `n` valid seeds in file order; a valid trial past `n` is ignored by that order;
- an arm that cannot reach `n` inside its window is reported as incomplete with the reason, and no test is run on it.

So the test always runs on `x_P/n` against `x_F/n`, and which trials count follows from the file order and the verdicts alone. `report/tables.py` applies the same function to what `results/raw/` holds, and refuses a trial whose seed lies outside the window. The rule assumes a harness error is independent of the outcome; a virtax bug that crashed the harness itself (rather than answering an op) would be replaced away, which is why the driver records every virtax answer as an outcome.

The verdict of a trial for a row is: the checker reported the row's own clause. Violations of other clauses are kept in the verdict file but do not count for that row.

## 5. Statistics

Stage 1 (S1) tests `m` rows, at most 4, chosen by the rule in section 6. Each row is a one-sided Fisher exact test of `x_P/50` against `x_F/50` (H1: the P rate is greater), computed exactly with integer arithmetic (`stats/fisher.py`, checked against `scipy.stats.fisher_exact` in `tests/test_stats.py` when scipy is installed; the test is skipped otherwise). The family-wise error rate is held at `alpha = 0.05` with Holm's step-down over exactly the `m` committed rows (`stats/holm.py`). A committed row that cannot finish for a reason other than its outcome (gate, budget, or an arm left incomplete by the top-up cap) is reported with that reason, enters Holm with `p = 1`, and `m` stays as committed, which can only make the other rows harder to reject.

Numbers from `python -m stats.power` and the functions it uses, with `x_F = 0`:

| Holm step | threshold | smallest `x_P` of 50 with Fisher `p` below it | `p` at that `x_P` |
|---|---|---|---|
| 1 | 0.05/4 = 0.0125 | 7 | 0.00624 |
| 2 | 0.05/3 = 0.0167 | 6 | 0.01333 |
| 3 | 0.05/2 = 0.025 | 6 | 0.01333 |
| 4 | 0.05 | 5 | 0.02814 |

So at `m = 4` the bars are 7, 6, 6, 5 of 50. (6 of 50 gives `p = 0.01333`, just above 0.0125, which is why the first bar is 7.) With smaller families: `m = 3` gives 6, 6, 5; `m = 2` gives 6, 5; `m = 1` gives 5. If the F arm has one hit, the first bar rises to 9 of 50; with two hits, to 11.

Power is `P(Bin(50, q) >= bar)`: the chance that a row whose true per-trial detection rate on P is `q` clears its bar, assuming no F-arm hits (`stats/power.py:min_q`):

| bar | `q` for 80% power | `q` for 95% power |
|---|---|---|
| 7 (first Holm step) | 0.176 | 0.223 |
| 6 | 0.154 | 0.199 |
| 5 | 0.131 | 0.174 |

The headline power figures, 80% at `q ≈ 0.176` and 95% at `q ≈ 0.223`, are for the strictest bar, so they are conservative for later steps. A row whose bug triggers in fewer than about one trial in six will often be inconclusive at `n = 50`; the tables then say "inconclusive at n=50", not "not present".

For the F arm, 0 hits in 50 trials bounds the per-trial false-alarm rate at 0.058 (one-sided 95% Clopper-Pearson upper limit, `stats/intervals.py`, the level `results/tables/heldout.md` uses; the rule of three gives 0.06). That assumes independent trials; with blocks as units (`results/tables/blocks.md`) it is weaker. Per-row detection rates are reported with Wilson 95% intervals.

The headline is always "k of m selected rows detected", never a recall figure, because the rows were selected, not sampled.

## 6. Preregistration

Everything that could be tuned after seeing data is fixed in `prereg/` before the first trial that counts:

- `prereg/ground_truth.yaml` and `prereg/fix_map.yaml`: the rows, P, F, clauses, and the attribution rule;
- `prereg/prereg.yaml`: the thresholds `epsilon_rt`, `epsilon_t`, `pi`, `k_inflight`, `B`, `delta_pool`, `M`;
- `prereg/seeds.txt`: 1000 seeds, `seed_i` = first 8 bytes (big-endian) of `sha256('backsight-seed-' + i)`, so nobody chose them;
- `prereg/s1_selection.yaml`: the S1 selection rule, verbatim. On gated P releases, run 10 P-arm calibration trials per single-node candidate. S1 rows are the 4 candidates with the most calibration hits; ties break by a fixed order (#2058, #2051, #2980, #2447, #1987, #2726, #2821, #2979, #3073, #3140); 0 of 10 is not eligible; `m` is the number eligible if fewer than 4. `m` and the rows are committed to `prereg/s1.yaml` before the first S1 trial. Calibration trials never enter S1 or S2 counts.

Why this prevents p-hacking: the freedoms that usually inflate a false-positive rate are which rows to test, how many trials to run, which threshold counts as a violation, which seeds to keep, and which correction to apply. Each is fixed in a committed file whose git history shows it predates the data. Selection uses separate calibration trials, so the rows chosen are biased towards bugs that trigger, but the test itself runs on fresh trials only and its error rate is untouched. Holm runs over the committed rows, never over the rows that happened to finish. `report/tables.py` recomputes the selection from the calibration counts and prints a warning if `prereg/s1.yaml` does not match the rule's pick, and `report/report.sh` fails CI if the committed tables differ from what the raw results regenerate.

## 7. Mutation testing of the checker

A checker that reports nothing passes every F arm. To show it can see each kind of bug, `tests/test_mutation.py` generates 60 legal histories from `tests/reference_model.py` (a model of documented virtax behaviour: clocks that stand still while suspended, the canary and disk log, moves, in-flight heartbeats, duplicated events, kills), asserts the checker reports nothing on each, and then applies two kinds of mutants (`tests/mutants.py`):

Killing mutants, each a specific lie that must be reported under its own clause:

| Mutant | Change | Must report |
|---|---|---|
| M1 | one clock sample 1 ns below the one before | I1a |
| M2 | one canary page tagged with a sibling lineage | I2a |
| M3 | one page of a fork's first read rolled back one sweep | I2b |
| M4 | one page of the first read after a move, back or wake, written no later than the copy's last report before the op, rolled back | I2c |
| M5 | disk prefix after a move ends one below the last flushed seq | I3a |
| M6 | a child's disk prefix ends below its memory's `m_s` | I3c |
| M7 | a non-zero fresh block | I3b |
| M8 | a heartbeat repeated from another worker | I4a |
| M9 | a heartbeat `3·pi` after a stop or hibernate settled | I4c |
| M10 | two machines from one point given the same entropy sample | I5 |
| M11 | an op's terminal events removed | I6a |
| M12 | a `stopped` event, inside the history, for a machine no op touched in the `B` before it | I6a' |
| M13 | guest disk size 4096 bytes off the API size | I6b |
| M14 | a reply to one copy's echo request received by another machine | I6b |
| M15 | pool usage above baseline + `delta_pool` after remove-all | I6c |
| M16 | guest realtime not stepped on wake: later samples lag by the hibernated time | I1b |
| M17 | guest monotonic clock runs on through a pause or hibernate (pre-0.1.25 policy) | I1c |
| M18 | a timer of a running guest (its wait overlaps no hold) fires more than `epsilon_t` past its deadline | I1d |
| M19 | a move reported failed after switch-over: heartbeats come from the destination | I4b |
| M20 | two machines from one point given the same first own drawer sample | I5 |
| M21 | every guest stands still for `tau_frozen` + 1 s at a quiet instant (no op in flight, before any fault) while virtax says running | I6d (exploratory) |
| M22 | a capture asked mid-hibernation, and the hibernated guest heartbeats from then until the next op on it | I6e (exploratory) |
| M23 | a fork or start from a point given the address its point's machine still has | I6f (exploratory) |
| M24 | a machine of 1,280 MiB shrunk to 256 MiB, the record read `B` + 1 s later saying 256 MiB while its guest's `MemTotal` stays 1,213 MiB | I6g (exploratory) |

Equivalent mutants, legal behaviour that must not be flagged at all: a point losing more of its unflushed disk tail (`drop_unflushed`), events sharing one `at` arriving in another order (`reorder_same_at`), resent duplicate events (`duplicate_events`), up to `k_inflight` extra heartbeats within `2·pi` of a stop (`add_k_inflight_heartbeats`), clock records delayed within `epsilon_rt/2` (`delay_within_epsilon`), a settled realtime error just under `epsilon_rt + rtt/2` (`realtime_within_rtt`), a clock advance just under `pi + epsilon_t` across a suspension (`suspend_slack`), timers late by exactly 0 or exactly `epsilon_t` (`timer_edges`), a timer whose wait spans a pause or hibernate firing late by the whole hold (`timer_through_hold`), a move rolled back before switch-over with the stream staying on its worker (`failed_move_stays`), both copies from one point resending a draw their parent had queued (`resent_parent_draws`), more replies to a copy's own echo token arriving later and unsettled (`echo_replies_later`), a capture or fork of the only machine holding it still for `tau_frozen` + 1 s before its ack (`frozen_in_hold`, I6d's hold excuse), a hibernated machine captured twice and staying still (`capture_hibernated`, I6e), a machine created right after another's remove given its freed address (`address_after_remove`, I6f), the same shrink as M24 recorded at what the machine keeps, 1,280 MiB, with a guest reading above the size asked before the settled read (`shrink_recorded_kept`, I6g). Every mutated history is judged by `checker.check` and by `checker.check_exploratory`.

Result, from `results/tables/mutation_score.json` (written by the test): 2367 mutated histories; 1440 of 1440 killing-mutant histories reported under the expected clause (score 1.0); 0 of 927 equivalent-mutant histories flagged (M21 to M24, `frozen_in_hold`, `capture_hibernated`, `address_after_remove` and `shrink_recorded_kept`, 60 each, are the exploratory clauses'; M24 and `shrink_recorded_kept` add their machine after a model history's last record, since no model history has a `B`-long quiet span on one machine; without them 1200 of 1200 and 0 of 687). Some killing mutants also trip a related clause, which the file records: M5 and M6 each trip both I3a and I3c (60 of 60), M8 trips I4b (60), M9 trips I6b (60), M11 trips I6b (8).

These are model histories, not recordings of virtax, and some clauses have no dedicated killing mutant; [limits.md](limits.md) says which. Every clause also has hand-written positive and negative cases in `tests/test_checker_unit.py`, and `tests/test_property.py` checks with Hypothesis that legal model histories stay clean.

## 8. Liar modes

Mutants test the checker on edited files. Liar modes test the pipeline from the guest: `backsight-probe run --lie NAME` makes the real probe binary report a false observation aimed at one clause, armed by the first hook it handles (before capture, after start from point, after wake), so a shrunk schedule ends at the op that set it off (`probe/src/lie.rs`):

| Lie | Effect | Clause |
|---|---|---|
| `clock-back` | one monotonic sample 1 ns below the previous | I1a |
| `real-skew` | `CLOCK_REALTIME` reported 5 s ahead from arming on | I1b |
| `clock-fast` | the monotonic clock reported running 10x fast from arming on, as if it ran through a suspension | I1c |
| `late-timer` | one timer reported firing 1 s after its deadline | I1d |
| `foreign-tag` | the newest canary page gets a lineage no ancestor has, same `g` | I2a |
| `torn-cut` | one mid-window page of the copy's first read rolled back one sweep of `M` writes | I2b |
| `torn-region` | the same tear in the first periodic read after a wake | I2c |
| `drop-flushed` | the last two flushed disk records zeroed after `flushed(s)` went out | I3a (+ I3c) |
| `dirty-fresh` | another lineage's valid record planted in the zeroed window past the log | I3b |
| `memory-ahead` | the readback reports memory one seq ahead of what fsync confirmed | I3c |
| `dup-heartbeat` | a second heartbeat stream claiming a forged worker, repeating real seqs | I4a (+ I4b) |
| `claim-worker` | every heartbeat claims a forged worker from arming on (one stream, no seq repeated) | I4b |
| `fixed-entropy` | every entropy sample (hook and drawer) is 32 bytes of `0x42` | I5 |
| `fake-exit` | the probe exits at the hook | I6a' |
| `fake-size` | the guest reports 1 MiB more disk than `BLKGETSIZE64` | I6b |
| `echo-stale` | the new copy claims a reply to the echo request its parent copy made | I6b |

`tests/test_liars_e2e.py` runs the real binary once per lie on loopback, with a file-backed `O_DIRECT` disk, its hooks written by its own `hook` subcommand, a real echo peer, and a stand-in for the host service that tags lines by the same rules as `hostsvc/src/main.rs` (WhoIs replaced by the test knowing which machine a connection is). The lines go through the live `store/recorder.py` Recorder; the ops, events and settled markers around them record what the test did to the probe (create, hibernate and wake, capture and start from a point, pause and resume). `checker.check` must then report exactly the lie's clauses, and the honest probe under the same three schedules must give no violation. Two lies imply a second clause by construction, shown in brackets: zeroing flushed records leaves the copy's memory ahead of its disk (I3c), and a second stream from another worker is also a worker change with no move (I4b). A fourth run gives two copies one address while the peer keeps answering the first copy's flow, which is #2979 in miniature: only I6b fires, on the second copy's `echo` of the first copy's token. The thresholds are `prereg/prereg.yaml` with `epsilon_rt` and `epsilon_t` loosened to 0.25 s and 0.05 s, because a CI runner is not a calibrated guest; every lie is at least four times its loosened threshold. The test runs in the `liars` job of `.github/workflows/ci.yml` on every push.

Clauses no probe lie can reach: I4c and I6b's heartbeat part need heartbeats after virtax has settled a stop or hibernate, that is a guest running while virtax says it is not; lines held back by the probe go out only after a wake, which is the next op and closes the window, so only virtax (or a network queue longer than `2·pi`) can produce them. I6a, I6c and I2d read no probe record. I6a' reads virtax events: `fake-exit` makes the probe exit at the hook (`probe/tests/e2e_linux.rs` checks that it does), and only virtax can turn that into an event, so that lie is judged only on a real cluster. The forged worker of `dup-heartbeat` and `claim-worker` reaches a history only if the host service runs with `trust_worker_claim`, so the normal attribution path cannot be spoofed by a guest.

## 9. Shrinking

When a trial violates its row's clause, `shrink/` reduces the schedule to a core. `shrink/ddmin.py` is Zeller's ddmin over an ordered list of steps; the result is 1-minimal: removing any single step makes it stop reproducing. `shrink/replay.py` holds the keep rule and the score, with an injected replay; `shrink/real.py` (run by `.github/workflows/shrink.yml`) connects them to virtax.

On virtax the steps are the ops of the violating seed's schedule, each with its recorded args (timing offsets `after_s` included) and symbols. Faults are not steps: a fault triggered by an op's `op_start` is kept exactly while that op is, and every other fault of the seed stays as planned. A candidate that breaks the phase model's rules (`shrink/real.py:legal`: an op on a machine, point or disk no kept op made, or from a phase `driver/phase_model.py` does not allow) counts as not reproducing and runs no trial. A legal candidate runs as a real trial through `matrix/runner.py:run_trial(..., schedule=candidate)` on the same release and install, with the run settings and thresholds of a campaign trial; only the one-hash-per-seed check is skipped, since a candidate has its own hash.

**Keep rule on virtax.** A candidate reproduces if the clause fires, in a trial without a harness error, in at least `need = r // 2 + 1` of `r` trials (`repeats`, default 3, so 2 of 3); trials stop as soon as the outcome is decided (`reproduces(..., need=)`). A violation of another clause, a harness error or a crashed trial counts as not firing. The final core is then run in `score` fresh trials (default 10), never reusing a shrinking trial, and reported as `k/score` with a Wilson 95% interval. Why a majority and not the synthetic rule's 1 of 20: each replay is a full trial (about 2 min: `wall_s` 90, settle 5, observe 10, cleanup), so 20 per candidate is out of reach of one runner's 6 hours, and 1 of 3 would keep candidates on one chance firing. The cost: a candidate whose per-trial firing rate is p is kept with probability 3p^2 - 2p^3 at r = 3 (0.90 at p = 0.8, 0.50 at p = 0.5, 0.10 at p = 0.2), so a core that fires rarely can be lost and the shrink then stops at a larger schedule, never a wrong one: every kept step set was seen to fire twice. Each legal candidate costs 2 or 3 trials.

**First real shrink.** Run [53172452146](https://github.com/Dakshhhhh-ops/virtax-backsight/actions/runs/53172452146) (`shrink.yml`, #2058 P on 0.1.20, seed 14502255285767560638, I6a, repeats 3): 6 ops to 5. The core is create, capture, capture, plug, start from the second point (o0 to o4); only the start from the first point, the issue's control, went. It fired I6a in 10 of 10 fresh trials (Wilson 95% 0.72 to 1.00). It took 18 shrinking trials (9 legal candidates, 11 illegal ones skipped) and 10 scoring trials, 56 minutes of job time. Without the first capture (o0, o2, o3, o4) I6a did not fire in 2 of 2 trials, so on this seed a capture in an earlier worker pass than the plug is part of the core; those two trials fired I3d instead, which is not this row's clause and is not claimed here.

**Stage 1 shrinks** (`shrink.yml`, repeats 3, core scored in 10 fresh trials; `results/shrink/<row>-P-<release>-<seed>/` holds each `core.json` and `report.json`):
- #2051 P on 0.1.20, seed 11564172973757642915, I6a, run [53199988298](https://github.com/Dakshhhhh-ops/virtax-backsight/actions/runs/53199988298): the 4-op schedule is already 1-minimal: create with a data disk, unplug that disk while a process holds a file open on it, hibernate, wake. Every smaller candidate was either illegal or did not fire. I6a in 10 of 10 (Wilson 95% [0.72, 1.00]).
- #2447 P on 0.1.24, seed 13993297089882725878, I1c, run [53199993386](https://github.com/Dakshhhhh-ops/virtax-backsight/actions/runs/53199993386): 9 ops to 3: create, pause (14.5 s), resume; the guest's monotonic clock ran on through the pause. I1c in 10 of 10 (Wilson 95% [0.72, 1.00]).
- #1987 P on 0.1.19, seed 11564172973757642915, I3c, run [53199999198](https://github.com/Dakshhhhh-ops/virtax-backsight/actions/runs/53199999198): not shrunk. Its schedule is about 120 captures and each candidate is 2 to 3 real trials of about 2 minutes, so ddmin did not finish inside the shrink job's 330-minute step limit; the step timed out with no core. Shrinking it needs the candidates spread over several jobs (not built).

The synthetic tests (`tests/test_shrink.py`) still use the default rule, at least 1 of up to 20 replays, and `score` of 20.

Shrinking is never a detection test. Detection is decided only by the pure checker on the recorded campaign histories; a shrunk core explains a detection, it does not make one. Replays write under `results/raw/replay/` and never mix into campaign counts.

## 10. Linearizability of the control plane (a separate analysis)

`checker/lin.py` asks a question no clause asks: is there one sequential order of what the driver asked and what virtax reported that the phase model allows? It is a Wing-Gong-Lowe search, as Knossos and Porcupine run it, memoized on (set of placed steps, model state). It is not in `checker.CLAUSES`, so no Stage 1 verdict changes; `python -m report.lin_report` writes `results/tables/linearizability.md`, and the recheck workflow runs it.

**Objects.** Every machine and every point is an object; an op that names two (a fork, a capture, a start from a point, a point remove) joins them into one group, and each group is searched on its own (P-compositionality). Only machines some sent op names are judged.

**Spec.** `driver/phase_model.py`: `LEGAL_FROM` says which phases an op may be asked in, `AFTER` the phase it leads to. A create, start from a point or fork makes its machine in two steps inside the op, absent to stopped to running (virtax's first phase event of every machine is `stopped>running`); a fork needs its parent running or paused, a start from a point needs its point made and not removed. Two widenings, each of which can hide a violation but never make one: a stop is legal on a stopped machine (virtax acks a forced stop of one, see I6a), and a remove on a running or paused one (the reference model does it and no history shows virtax refusing). Back needs a machine whose last move was a move. Grow and devices are not modelled.

**Ops.** An ok op the driver waited for takes effect once between `t_req` and `t_ack`. An ok op not waited for is accepted (its precondition holds) in that interval and takes effect at any later time, or never, since another op can overtake it. Every error status, the timeout included, may have taken effect once at any time after `t_req`, or never, as Knossos treats an indeterminate op: the driver's codes do not say whether virtax acted. A `not_sent` op is ignored. A fault whose `pid_map` names a machine may set it, once, to any phase after `t_send`.

**Observations.** A phase event says its machine was in that phase at some instant before it reached the recorder; there is no lower bound, so an event arriving late never makes a violation. Events are deduplicated on (`at`, `event_id`) as the checker does, which is the stated rule for duplicates: a resend carries the same `at`, and any other event is a new observation. One machine's events were sent in virtax's order, taken as `at` order (receipt order if some `at` is not a number); events sharing one `at` are unordered. States that are not phases (`failed`, a phase number the SDK does not know) are not read. The k-th Moving DONE of a machine, counted only when another Moving step came after the previous counted one, says at least k moves or backs of it had taken effect.

**Verdict.** Per group: linearizable with a witness order; not linearizable with a window, a 1-minimal set of records that admits no order (found by `shrink/ddmin.py`; inside it a machine whose making op was dropped starts in an unknown phase); or undecided when the search explores more than 100,000 states, never a guess.

**What it catches, tested** (`tests/test_lin.py`): an op answered before another was asked, put after it; an event no order explains; events that go back in virtax's order. Of the mutants, exactly M12 (a `stopped` event for a machine before any op made it) breaks linearizability, in every history it applies to; M19 does not, since a move reported failed may still have happened, and M8 and M11 change guest records or remove observations, which constrain nothing. No equivalent mutant is flagged, and the reference model's histories are linearizable.

**Limits.** Events carry no id of their own, so the analysis trusts the recorder's dedupe and virtax's `at` order: a resend under a new `at` would be read as a second observation and could make a false window (each window lists its records, so a reader can check). With no lower bound on events and every error indeterminate, the analysis is weak on purpose: it sees an answer or event that contradicts every order, not a lost event (I6a's business) or an op that errored yet acted. Legality is the phase model's, from the SDK docstrings, not observed refusals: an ok op outside `LEGAL_FROM` would be reported, and if virtax accepts it, that is a spec finding, not a bug. Fault effects are not specified, so a fault that changed a machine twice would be a false window. On the histories here (calibration, and the F arms of #2051 and #2447: 200 trials) every group is linearizable, at a median of 17 ms and at most 0.17 s of search per history.
