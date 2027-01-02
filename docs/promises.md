# Documented promises and what Backsight checks

This page lists what virtax's documentation promises about a machine's lifecycle, and for each promise which Backsight clause judges it, how far, and what is missing where nothing does. It is a coverage map, not a result: a clause that judges a promise can still miss a violation for the reason given, and a promise marked checked has been judged only on the rows and releases that run it ([method.md](method.md) section 4, [results/tables/](../results/tables/)).

## Sources

- The promises are quoted from [docs.virtax.dev](https://docs.virtax.dev), the same source [method.md](method.md) and [limits.md](limits.md) cite. The site is not versioned and describes 0.1.30. A promise the docs mark "From 0.1.2x" is kept. The promises marked "From 0.1.30" are left out of the table and the count: the capture-hold call wait, nested KVM state, `/run` and `/tmp`, the 1,024-call cap and the 4 MiB log cap. No clause judges any of them.
- Three statements are left out because no behaviour of virtax can break them: "Virtax doesn't touch `/etc/machine-id`, so every fork of one point shares it" ([concepts/points](https://docs.virtax.dev/concepts/points.md)), "A random generator inside a program goes on from the copied state" ([build/fork](https://docs.virtax.dev/build/fork.md)), and "Several events can share one position" ([reference/api](https://docs.virtax.dev/reference/api.md)), which the recorder's dedupe and `checker/lin.py` allow for but nothing can fail.
- The Backsight side is the code: the Stage 1 clauses in `checker.CLAUSES` (I1a to I6c), the exploratory clauses in `checker.EXPLORATORY` (I6d `checker/i6d_frozen.py`, I6e `checker/i6e_hibernated.py`, I6f `checker/i6f_addresses.py`, I6g `checker/i6g_memory.py`; [prereg/exploratory.yaml](../prereg/exploratory.yaml)), and the separate linearizability analysis `checker/lin.py` ([method.md](method.md) section 10), which is not a clause.

## How to read the table

- **Clause**: the clause whose predicate judges the promise. "lin" is `checker/lin.py`. Exploratory clauses are marked (expl.): they are never counted in Stage 1.
- **How far**:
  - *full*: the predicate judges what the promise says that a guest, the driver or the event stream can see. The reason given is the clause's main known limit from [limits.md](limits.md).
  - *partial*: the predicate judges one part of the promise, or judges it only in some runs. The reason names what it leaves out.
  - *not checked*: no predicate judges it. A clause can exist and still not judge a promise: the move predicates in I1c, I2c and I4b never see a move, because no move runs on one worker ([limits.md](limits.md) section 5).
- **Needed**, for a promise not checked:
  - *probe report*: a new record from the guest.
  - *driver op*: an op the driver does not make, often a negative one that expects a refusal.
  - *predicate only*: the records already exist and a new predicate would judge them.
  - *two-worker rig*: the promise needs a second worker ([limits.md](limits.md) section 5).
  - *outside what a guest can see*: host memory, worker internals or the client library.

Page links are shortened to the docs path; every one is under `https://docs.virtax.dev/` with `.md` appended.

## Points and capture

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 1 | "its memory, processors and devices, and what each of its disks held, all from the same moment, and it never changes" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I2b, I3c | partial: memory and disk only, not processors or devices; I2b's window is wide for a capture not waited for | - |
| 2 | "the machine you had keeps running until you remove it" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I6a', I6d (expl.) | partial: I6d's `tau_frozen` was set after seeing data, and I6a' over-attributes faults | - |
| 3 | "Capturing copies nothing. The machine is paused briefly while its memory and all its disks are marked at the same moment." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I2b, I3c, I6d (expl.) | partial: I6d excuses a capture's hold for up to `B`, so "briefly" is bounded only at `B + tau_frozen` | - |
| 4 | "You can capture a running, paused or hibernated machine. Capturing a hibernated machine doesn't wake it." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I6e (expl.), I6a | partial: I6e excuses every fault's `B`-long window; a refused capture is not flagged | - |
| 5 | "Everything the machine did before the call is in the point. Nothing it does once the point is ready is in it." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I2b, I3a | partial: memory both ways, disk only the first half (I3a is a lower bound) | - |
| 6 | "A capture asked before a change of the machine's devices ... is taken before the worker makes that change ... So a ready point always starts a machine." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I6a | partial: I6a sees the start from the point hang or fail, not which devices the point holds | - |
| 7 | "A point fails when, before all of it is in the pool, its machine stops, hibernates or is removed, or the worker that has it leaves the cluster." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | predicate only: a point failure needs one of those causes between the capture's request and the failure |
| 8 | "From 0.1.24, ... a capture asked of the run that ended is never taken of the new run." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I2b | partial: the predicate judges it, but no workload kills the vmm between a capture and its readiness | - |
| 9 | "A machine that is still starting is refused a point" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | driver op: a capture during a start, expecting the refusal |
| 10 | "A ready point can be used by any worker, and it outlives the worker it was captured on." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | two-worker rig |
| 11 | "Removing a point removes its frozen disks too. Machines and disks made from it keep everything they share with it." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I6c | partial: I6c judges the pool only after every machine is removed; no predicate judges a copy's memory after its point is removed | - |
| 12 | "A point keeps its machine's labels and tags, and so does a fork ... A fork never takes the original machine's name." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | driver op: a read of labels, tags and name |
| 13 | "From 0.1.27, a capture or a hibernation asked while a disk of the machine waits for room in the pool waits too, with the machine running" ([setup/monitoring](https://docs.virtax.dev/setup/monitoring.md)) | I6d (expl.) | partial: a freeze shorter than `B + tau_frozen` under one capture is not seen, and the hibernation half is not run | - |

## Start from a point and forks

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 14 | "It has the same memory, the same programs running and the same open files. It has the point's kind and size" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I2a, I2b | partial: memory only, not open files, kind or size | - |
| 15 | "A fork has its source's log up to the capture." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | driver op: a logs read of the copy |
| 16 | "It has the point's variables, secret files and guest services ... the fork works even after you remove the machine the point was captured from." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | predicate only, on the driver's `args.lineage_config` outcome, plus a workload that removes the parent first |
| 17 | "From 0.1.22, any other disk is refused with `the devices do not line up with the point`" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | driver op: a start from a point with a wrong disk |
| 18 | "Each net device gets a new address unless you give one" ([concepts/points](https://docs.virtax.dev/concepts/points.md)); "A machine started from a point gets new addresses unless you give the old ones." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | I6f (expl.) | partial: I6f reads the API's address, not the guest's | - |
| 19 | "An `oci` machine changes its addresses in place." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | predicate only: the address in each echo token against `args.addr` |
| 20 | "A fork gets new addresses and hardware addresses, and a new generation id" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I6f (expl.) | partial: addresses only; the probe reports no MAC address or generation id | - |
| 21 | "In an `oci` machine, init also sets a new host name (its own name)" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | probe report: the host name |
| 22 | "Init also tells each guest service that asked to know that the machine started from a point" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | - | not checked | predicate only: a hook record for every copy (a missing hook today only leaves I5 and I2b silent) |
| 23 | "Init then sets each net device's new address and host name, and tells the guest services that asked for the `after-start-from-point` hook." ([internals/machines-and-points](https://docs.virtax.dev/internals/machines-and-points.md)) | - | not checked | probe report: addresses and host name seen in the guest; predicate only for the hook |
| 24 | "a server listening in the source is also listening in the copy, at the copy's own address" ([build/fork](https://docs.virtax.dev/build/fork.md)) | - | not checked | probe report and driver op: a listener and a peer connect |
| 25 | "You can roll back to the same point any number of times." ([build/rollback](https://docs.virtax.dev/build/rollback.md)) | I2b, I6a | partial: I2b's window is wide for a capture not waited for | - |
| 26 | "The replacement has nothing written after the point." ([build/rollback](https://docs.virtax.dev/build/rollback.md)) | I2b, I3c | partial: memory has an upper bound, disk does not (I3a is a lower bound) | - |
| 27 | "A fork can take up to twice its memory on its worker." ([build/fork](https://docs.virtax.dev/build/fork.md)) | - | not checked | outside what a guest can see (host memory) |

## Hibernate and wake

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 28 | "`vx machine hibernate` ... Its memory goes to the pool and it frees its worker" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I2c | partial: memory kept, judged at the wake; freeing the worker needs a sample of the node's memory in use | - |
| 29 | "`vx machine wake` ... It resumes from where it was" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)); "Wake resumes it from where it left off, with the same programs running" ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | I2c, I3a, I3d | full: I2c reads only the first read after the wake, and skips the wake if that read is missing | - |
| 30 | "A hibernated machine holds no processors or memory on any worker." ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | - | not checked | outside what a guest can see (a harness sample of the node's memory in use) |
| 31 | "You can hibernate a running or a paused machine." ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | I6a, lin | partial: I6a judges ok ops only, and lin treats every error as indeterminate, so a refused legal hibernate is not flagged | - |
| 32 | "Capture a point of it. The point is ready at once, and the machine stays hibernated." ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | I6e (expl.) | partial: "stays hibernated" only; "ready at once" has no bound | - |
| 33 | "A hibernated machine can be removed without waking it first." ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | I6e (expl.), I6a | partial: a refused remove is not flagged, and I6e excuses every fault's `B`-long window | - |
| 34 | "A host made with `--wakes` wakes its machine when a connection arrives ... 120 seconds at most" ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | - | not checked | driver op: a host op and an ingress client |
| 35 | "A public port, a host without `--wakes`, an SSH gateway and traffic from another machine on its network don't wake the machine." ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | - | not checked | driver op: the same ops, with I6e judging the target |
| 36 | "A hibernation waits for a change of devices that is still under way" ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | I6a | partial: I6a sees a hang, not the order of the two changes | - |
| 37 | "A hibernation that can't finish is called off, and the machine keeps running." ([build/hibernate](https://docs.virtax.dev/build/hibernate.md)) | - | not checked | predicate only (the phase does not change after a called-off `failed`); no trigger known on one node |
| 38 | "The machine doesn't run again on that worker, even for an instant, so nothing it did after the capture can go missing when it wakes." ([internals/machines-and-points](https://docs.virtax.dev/internals/machines-and-points.md)) | I6e (expl.), I2c | partial: a run shorter than one heartbeat period sends no heartbeat, the same limit as I4 | - |
| 39 | "Guest services with the `after-wake` hook are told." ([internals/machines-and-points](https://docs.virtax.dev/internals/machines-and-points.md)) | - | not checked | predicate only: a hook record after every wake |
| 40 | "It stays the same machine, with its id, name, devices, disks and addresses." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I3d | partial: disks only; the probe reports no name, devices or addresses | - |
| 41 | "A hibernated machine that you stop loses the memory it kept in the pool, and boots again on the next `start`." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | predicate only: no record after the start carries a boot seen before the stop |

## Pause and resume

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 42 | "`vx machine pause` ... Its processors stop. Its memory stays on its worker" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6b, I1c | partial: I6b judges a paused machine's heartbeats only in the settled window at the end of a trial (about `observe_s`, 10 s); I2c does not judge a resume | - |
| 43 | "`vx machine resume` ... It continues on the same worker" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I4b, I6a | partial: on one worker there is no other worker to continue on, so I4b cannot fail | - |
| 44 | "From 0.1.24, an `exec` ... open when you paused the machine goes on when you resume it" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: an exec that spans the pause |
| 45 | "A new one asked of a paused machine is refused with `the machine cannot do this in the phase it is in`" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: an exec on a paused machine, expecting the refusal |
| 46 | "An `exec`'s `timeout` is counted inside the machine ... from 0.1.25 a pause is left out of it" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: a timed exec across a pause |
| 47 | "Virtax pauses and hibernates a machine only when you ask it to." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6a' | partial: I6a' over-attributes faults, and a suspension with no phase event is seen only by I6d (expl.) | - |

## Move

No move runs on one worker, so each of these is unjudged even where a predicate exists (I1c, I2c, I4a, I4b, and I4b's `failed_move_stays` for row 52).

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 48 | "`vx machine move` ... moves to another worker without stopping" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | two-worker rig |
| 49 | "the old worker keeps the machine paused and whole until the new worker says it runs there" ([internals/machines-and-points](https://docs.virtax.dev/internals/machines-and-points.md)) | - | not checked | two-worker rig |
| 50 | "Its open TCP connections ... None is reset, and no byte is lost or repeated." ([build/move](https://docs.virtax.dev/build/move.md)) | - | not checked | two-worker rig |
| 51 | "Its phase. A paused machine lands paused." ([build/move](https://docs.virtax.dev/build/move.md)) | - | not checked | two-worker rig |
| 52 | "If the switch can't be done in time, the move is called off and the machine keeps running where it was." ([build/move](https://docs.virtax.dev/build/move.md)) | - | not checked | two-worker rig |

## Disks, plug and grow

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 53 | "You can plug and unplug both while the machine runs" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6a | partial: plug and unplug have no terminal state in `TERMINAL`, so only the ack deadline is judged | - |
| 54 | "the system inside finds the block `data` at `/dev/disk/by-id/virtio-data`" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | predicate only: every boot of a machine given the probe disk emits one `disk_format` (a missing disk today only leaves I3 silent) |
| 55 | "init writes out a disk's cache and unmounts it before it is unplugged. If a program ... still has files open on it, init remounts the disk read-only" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | probe report (a log on a data disk) and driver ops (unplug, re-plug, read back) |
| 56 | "A disk is a block of one machine at a time." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: a plug into a second machine, expecting the refusal |
| 57 | "When the machine is removed, its disks stay, including the boot disk." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)); remove: "Its disks stay, unless you add `--disks`" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: plug the disk into a new machine and read it back |
| 58 | "A copy of a disk that a running machine writes to holds what was on it at that instant, as after a power cut." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | driver op: a disk copy, read back in another machine |
| 59 | "Everything written to the disk before the call is in the copy. Nothing written once the copy is ready is in it." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | driver op: the same, judged in I3a's form |
| 60 | "A disk goes to another machine only once its worker has let it go." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | driver op: a plug into a second machine right after a stop |
| 61 | "A disk can grow but never shrink. A running machine sees the new size immediately." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | I6b | partial: the size after a grow is judged only at settled instants; "immediately" and "never shrink" are not judged | - |
| 62 | "In an `oci` machine, init grows the ext4 file system to fill the disk." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | probe report: a mounted data disk's file system size |
| 63 | "The disks of a point are frozen: they never change. You can copy a frozen disk, but no machine can use it as a block." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | I3a, I3d | partial: I3a is a lower bound, so records added to a frozen disk are not seen; the block refusal needs a driver op | - |
| 64 | "You can remove a disk that no machine uses and no point holds. Its copies keep everything they share with it." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | driver op: disk copy and disk remove |
| 65 | "Each disk can have at most 2 GiB not yet in the pool. Past that, its writes wait ... A write that waits is not refused." ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | probe report: write errors (today they go to the probe's stderr only) |
| 66 | "A worker that fails without warning loses what it hadn't pushed, at most 2 GiB per disk." ([internals/storage](https://docs.virtax.dev/internals/storage.md)) | - | not checked | outside what a guest can see: power loss is not faulted, and I3a accepts the loss of unflushed data |
| 67 | "the worker then says each such disk is lost" ([concepts/disks](https://docs.virtax.dev/concepts/disks.md)) | - | not checked | driver op: a store wipe fault, then a read of the disk's state |
| 68 | "the pool always holds the start of a layer and never a gap" ([internals/storage](https://docs.virtax.dev/internals/storage.md)) | I3a | full: I3a requires only flushed records | - |
| 69 | "A storage server that ends under running machines loses none of their disk requests and does none twice." ([internals/storage](https://docs.virtax.dev/internals/storage.md)) | I3a | partial: "none lost" under restart and kill; "none twice" cannot be seen, since the log's writes are idempotent | - |
| 70 | "Data that is not in the pool yet is never dropped." ([internals/storage](https://docs.virtax.dev/internals/storage.md)) | I3a | partial: only data the guest flushed | - |
| 71 | "its worker makes the live layer whole in the pool, then lets the disk go" ([internals/storage](https://docs.virtax.dev/internals/storage.md)) | - | not checked | two-worker rig: on one node the local copy hides it |
| 72 | "A machine whose disk writes wait for room in the pool says so ... on the `Waiting for` line" ([setup/monitoring](https://docs.virtax.dev/setup/monitoring.md)) | - | not checked | driver op: a read of the machine during `pool_fill` |

## Memory resize

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 73 | "Without them, a machine can't be grown past what it starts with." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: a resize up without `most`, expecting the refusal |
| 74 | "A machine never has less memory than it had when it last started." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | predicate only: within one boot, `size.mem_bytes` never drops below the boot's first value |
| 75 | "A machine keeps the topology it started with for life, through a wake, a move and a resize." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | probe report: CPU topology |
| 76 | "Memory that a resize added is taken back ... whatever it can't free, the machine keeps." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6g (expl.) | partial: I6g sees a record that is too small, never one too large, judged only on row #2869 (28/28 against 0/29) | - |

## Network

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 77 | "A net device plugged into a running `oci` machine is set up once its device appears inside the machine." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | probe report: interfaces and addresses |
| 78 | "Machines on the same network reach each other on every port and protocol, and nothing on another network reaches them." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | driver op: machines on two networks sending echo tokens to each other's addresses |
| 79 | "Every net device gets an address that no other net device in the cluster has." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | I6f (expl.) | partial: I6f reads the API's address and misses a clash that ends before an ack or starts after a remove was asked | - |
| 80 | "So two callers who ask for the same address at the same moment can't both get it." ([internals/cluster-state](https://docs.virtax.dev/internals/cluster-state.md)) | I6f (expl.) | partial: the same reason as row 79 | - |
| 81 | "A net device keeps its address for as long as the machine has it, through stops, pauses, hibernation and moves." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report: the guest's addresses (the echo token covers a stop and start only) |
| 82 | "Every net device has a single address (a /32) and an MTU of 1450 bytes. Its gateway is the second address of the cluster's block" ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report: net configuration |
| 83 | "An `oci` machine with several net devices sends through its first ... When the first is unplugged, the next one is first." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report and driver op: two nets, an unplug, and the echo source address |
| 84 | "Only net devices of running or paused machines answer." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report: name lookups around a peer's hibernate or stop |
| 85 | "Rules are tried in order. The first match decides, and unmatched traffic is allowed out." ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | driver op and probe report: egress rules and echo |
| 86 | "A net device with egress `none` still resolves the names of its own network. Every other name gets `NXDOMAIN`" ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report: name lookups |
| 87 | "Broadcast and multicast reach no machine" ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report: a broadcast sender and a listener |
| 88 | "A machine can't open a connection to a worker, an ingress node or a control node, whatever its rules say. It reaches a host service at its address" ([concepts/networks](https://docs.virtax.dev/concepts/networks.md)) | - | not checked | probe report: connect attempts (every record arrives through the host service, but no clause fails when none does) |
| 89 | "A net's egress comes from the point from 0.1.22." ([build/fork](https://docs.virtax.dev/build/fork.md)) | - | not checked | driver op: a read of the copy's egress |

## Clocks

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 90 | "From 0.1.25, a paused machine's monotonic clock stands still through the pause, as a hibernated machine's does" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I1c | partial: I1c forgives what a woken guest could have run, about 0.4 s after a wake | - |
| 91 | "Its wall clock is set at the resume." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I1b | partial: judged only in the settled window at the end of a trial (about `observe_s`, 10 s) | - |
| 92 | "and sets the clock" (start from a point, [concepts/points](https://docs.virtax.dev/concepts/points.md)) | I1b | partial: the same reason as row 91 | - |

## Randomness

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 93 | "and the kernel reseeds its random pool" ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I5 | partial: I5 compares the hook sample and the first draw only | - |
| 94 | "Before 0.1.27, the first random number a machine's kernel gave after a start from a point could be the same in its copies." ([concepts/points](https://docs.virtax.dev/concepts/points.md)) | I5 | partial: on #2980 I5 fires on the fixed release too (45 of 50 against 47 of 50), so the row does not separate | - |

## API events and answers

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 95 | "Each command but `remove` returns immediately, and the phase follows when the worker is done." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6a, lin | partial: "immediately" has no bound; I6a trusts acks within `epsilon_ev` | - |
| 96 | "a response from the API means the change is agreed, not that the work is done" ([internals/cluster-state](https://docs.virtax.dev/internals/cluster-state.md)) | lin | partial: lin is not a clause and is weak on purpose: every error is indeterminate and events have no lower bound | - |
| 97 | "`Cluster/Events` streams what happens in the cluster: machines made, removed, moved and changing phase, disks and points made and ready" ([reference/api](https://docs.virtax.dev/reference/api.md)) | I6a | partial: machine phase events only; disk and point events are not required, and no move runs | - |
| 98 | "Once a stream has given one event, following again is exact." ([reference/api](https://docs.virtax.dev/reference/api.md)) | - | not checked | predicate only: per machine, each phase event's `from` equals the previous event's `to` |
| 99 | "Past it, the call raises `TimeoutError`, and what was asked goes on" ([reference/python-sdk](https://docs.virtax.dev/reference/python-sdk.md)) | - | not checked | outside what a guest can see: client library behaviour; I6a judges the op itself |

## Other phases: start, stop, remove, exec, logs, placement

| # | Promise | Clause | How far | Needed |
|---|---|---|---|---|
| 100 | "`vx machine stop` ... It shuts down and loses its memory." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | predicate only: after the next start, no record carries a boot seen before the stop |
| 101 | "... Its disks stay" (stop, [concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I3a, I3d | full: I3a requires only flushed records | - |
| 102 | "`vx machine start` ... It boots again on any worker with free capacity" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6a | partial: I6a judges that it reaches `running`, not that it is a new boot | - |
| 103 | "`vx machine remove` ... A stopped or hibernated machine is gone." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I6a | full: I6a trusts acks within `epsilon_ev` | - |
| 104 | "From 0.1.24, a machine whose `virtax-vmm` is still there 10 seconds after its worker killed it is not said stopped" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | I4c, I6b | partial: I4c counts heartbeats only after `stopped` and cannot see an overlap shorter than `pi` (#3140 is out of its reach) | - |
| 105 | "A start, a hibernation or a move that can't be done is called off. The machine stays as it was" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | predicate only: after a called-off `failed`, the phase does not change and heartbeats go on |
| 106 | "A machine whose worker can't start it ... is started again: after 6 seconds, then twice as long each time" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | outside what a guest can see: needs a vmm that fails at start |
| 107 | "When an `oci` machine's command ends, the machine stops." ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: end the probe's command, then expect `stopped` within `B` |
| 108 | "`vx machine logs` ... A machine keeps its last 10,000 lines" ([concepts/machines](https://docs.virtax.dev/concepts/machines.md)) | - | not checked | driver op: a logs read |
| 109 | "A worker's starts ... that program reports nothing more" ([internals/cluster-state](https://docs.virtax.dev/internals/cluster-state.md)) | - | not checked | outside what a guest can see (worker internals) |
| 110 | "room within its overcommit ratio ... machines created at the same moment spread out" ([internals/placement-and-memory](https://docs.virtax.dev/internals/placement-and-memory.md)) | - | not checked | outside what a guest can see: each worker's memory and overcommit, and a second worker |
| 111 | "From 0.1.24, a worker without `put_away` makes a machine only where its host can hold it." ([internals/placement-and-memory](https://docs.virtax.dev/internals/placement-and-memory.md)) | - | not checked | outside what a guest can see (host memory) |
| 112 | "A pin is where a machine is put when it can be, never a reason it isn't placed" ([concepts/pins](https://docs.virtax.dev/concepts/pins.md)) | - | not checked | two-worker rig, and pin ops the driver lacks |

## Summary

**Count method.** One row is one promise. Where two pages state the same promise, they share a row (rows 18, 29 and 57). Rows are not weighted, and a row with several parts is counted by how much of it a predicate judges: *full* only when every part that a guest, the driver or the event stream can see is judged, *partial* when any part is judged, *not checked* when none is. Rows judged only by an exploratory clause or by `checker/lin.py` are counted as checked and listed apart, because neither enters a Stage 1 verdict.

**Counts, over 112 promises:**

- Checked fully: **4** (rows 29, 68, 101, 103).
- Checked partially: **42**.
  - 13 of them use an exploratory clause: rows 2, 3, 4, 13, 18, 20, 32, 33, 38, 47, 76, 79 and 80. In 7 of these (rows 13, 18, 20, 32, 76, 79, 80) the exploratory clause is the only one.
  - One is judged only by lin: row 96.
- Not checked: **66**, by what would be needed:
  - 12 need only a new predicate over records that already exist: rows 7, 16, 19, 22, 37, 39, 41, 54, 74, 98, 100 and 105.
  - 22 need a driver op.
  - 13 need a probe report.
  - 3 need both a probe report and a driver op: rows 24, 83 and 85.
  - 8 need a two-worker rig: rows 10, 48 to 52, 71 and 112.
  - 8 are outside what a guest can see: rows 27, 30, 66, 99, 106, 109, 110 and 111.

The totals are 4 + 42 + 66 = 112, and 12 + 22 + 13 + 3 + 8 + 8 = 66. They were counted from the table's "How far" and "Needed" columns.

**What this shows.** Backsight's clauses are strongest where its probe looks: memory lineage (I2), the disk log (I3), one running copy (I4), clock behaviour (I1), kernel randomness (I5) and whether each op settles (I6a). Almost every one of those promises is judged only in part. The usual reasons are the same few limits: settled instants only (I1b, I6b), a lower bound on the disk and no upper one (I3a), the first read or draw only (I2c, I5), and arrival-time reading with fault windows excused (I6d, I6e). The promises nothing checks fall into four kinds:

- Network configuration and isolation. The probe reports no addresses, MAC addresses, host name or name lookups.
- Disk operations the driver never makes: disk copy, disk remove, re-plug, and negative plugs.
- Refusals the driver never asks for.
- Moves, which need a second worker.

Twelve of the unchecked promises need no new record, only a predicate.

Three Backsight expectations have no documented promise behind them: I1a (a monotonic clock never goes back), I1d (timers fire on time outside holds) and I6c (the pool is given back). I1b after a wake is also stricter than the docs, which promise a set clock only after a start from a point and at a resume ([method.md](method.md) I1b).
