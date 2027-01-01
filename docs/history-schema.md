# History schema (contract shared by every component)

One trial = one history file `results/raw/<row>/<arm>/<release>/<seed>.jsonl` (one JSON object per line) plus `<seed>.env.json`.
The recorder writes `<seed>.jsonl` live; `store/history.py:finalize` turns it into `<seed>.jsonl.gz` (the same records with the canary_g reports no clause reads folded into `canary_g_span` records, see below; gzip). Every reader in `store/history.py` takes either name and reads whichever file exists.
Every record has: `src` (driver|event|moving|nemesis|probe|harness), `rt` (recorder receive time, float seconds, recorder clock; stamped by `store/recorder.py` and by nothing else), `id` (unique string, recorder-assigned; a producer's own id is kept as `src_id`).
Guest times and durations are integer ns; `rt`, `t_req`, `t_ack`, `t_send` are float seconds on the recorder clock.

- `src=driver`  : `op` (create|capture|start_from_point|fork|move|back|hibernate|wake|stop|start|remove|pause|resume|grow|plug|unplug), `op_id`, `args` (obj), `t_req`, `t_ack`, `status` (ok|error:<code>), `machine` (id or null), `point` (id or null).
    - `machine` is the machine the op acts on. For create, start_from_point and fork it is the NEW machine (null if none arrived); `args.lineage` is its lineage; for fork `args.parent` is the captured machine and `point` the point taken.
    - create / start_from_point / fork carry `args.addr` (first net address virtax gave the new machine) when it has one.
    - create with `args.echo: true` gives the machine `BACKSIGHT_ECHO` (the driver's echo peer, `driver/echo_peer.py`).
    - `remove` with `machine` null is a point remove (synchronous; judged on its ack).
    - `args.disk_bytes` is emitted only on an ok `grow` of a machine's probe disk (row #2821), as the size asked for; see "Weakened clauses".
- `src=event`   : virtax Cluster/Events record: `at`, `event_id`, `kind` (the SDK's `wire` name), `machine`, `state`, `raw` (obj). Dedupe key (`at`,`event_id`), first receipt kept.
    - `state`: `machine_phase` -> its `to` phase: `running` | `paused` | `hibernated` | `stopped` (the SDK's Phase; a phase the SDK does not know comes as its number in text); `machine_removed` -> `removed`; `machine_called_off` -> `failed` (what was called off stays in `raw.doing`); every other kind -> null. These are the only states the checker uses. A guest that exits or crashes shows up as `stopped`.
    - `machine` is the event's machine, or the `of` machine for point events.
- `src=moving`  : Machine.Moving progress: `machine`, `step` (PREPARING|COPYING_MEMORY|SWITCHING_OVER|DONE|FAILED), `raw`.
- `src=nemesis` : `fault` (kill|restart|stop|cont|reset|netem|pool_fill), `target`, `t_send`, `pid_map` (obj pid->[machine ids]), `trigger`.
- `src=probe`   : as `probe/src/report.rs` emits (`src`, `boot`, `lineage`, `seq`, `kind`, kind fields, `resent` when true), plus what the host service adds: `machine` (from worker WhoIs on the peer address), `worker` (VIRTAX_NODE), `host_rt` (host service receive time, float s, its own clock; informational, no clause reads it), and its `id` (kept as `src_id`).
    - `boot`: id of the probe process. `seq` is strictly increasing within one boot and restarts at 1 when the machine boots again (stop + start). A fork/start_from_point child shares its parent's `boot` and continues its `seq` (memory is copied). Record identity is (`machine`, `lineage`, `boot`, `seq`).
    - `resent: true`: a line sent again after a reconnect (move, new copy, host-service restart). The recorder drops a resent record whose identity it already holds (first receipt kept). Caveat: after a fork, unacked lines the parent had queued are resent by the child too and arrive under the child's `machine`; they are kept (the recorder cannot tell them from the child's own).
    - `worker_claim` (probe input only): replaces `worker` only when the host service runs with `trust_worker_claim: true` (liar self-test clusters, used by the dup-heartbeat lie); otherwise it is stripped. Never present in a history.
    - kinds:
        - `clock`: `mono`, `mono_raw`, `real` (ns), `tsc` (raw rdtsc CYCLES, not ns: the guest has no trusted TSC frequency; no clause reads it), `rtt` (ns, optional: last measured probe -> host-service round trip, line write to its ack; absent until measured on the current connection)
        - `timer`: `t0`, `d`, `t1` (guest mono ns)
        - `canary_g`: `g` (global write counter, reported every 256 writes)
        - `canary_g_span` (written by `finalize`, never by the probe): `n` canary_g reports of one copy (`machine`, `lineage`, `boot`, `worker` as on them) that were dropped, covering `g_from`..`g_to`, `seq_from`..`seq_to`, `rt_from`..`rt_to` (first and last dropped report); `rt` = `rt_to`, `id` = `<first id>..<last id>`. No clause reads it. Why dropping is exact: the checker reads canary_g only as `g_before(L, t)` (largest g with R < t) and `g_after(L, t)` (smallest g with R > t) at a driver op's `t_req` or `t_ack` (I2b, I2c); `finalize` keeps, per lineage (as `fix_lineage` assigns it) and per driver `t_req`/`t_ack`, one report attaining each answer, so every answer and every verdict is unchanged (`tests/test_history_store.py`: model histories, every mutant, every liar run of the real probe). On run 53140491808 (row #2058, 0.1.20) a trial went from 243,336 records (223,064 canary_g) and 68.4 MB to 20,337 records (42 canary_g, 23 spans) and 0.9 MB.
        - `canary_read`: `pages` (list of [page_index, lineage, g]), `before_first_write` (bool)
        - `disk_format`: `result` (`fresh` | `existing` | `header_lost`); with fresh/existing also the header: `version` (1), `disk_id` (32 hex, the same on every copy of the disk), `created_lineage`, `created_boot` (the probe that formatted it), `zeroed_to` (blocks [1, zeroed_to) were zeroed by the log). One per copy: at the probe's first open in a boot (which formats a disk holding no header and no log record: `fresh`), and for each new copy after a start from a point or a wake (reads the header only). `header_lost`: a damaged header, or log records with no header; the probe never formats over them, emits one `disk_read` with `valid: false` and stops its log. Disk layout: block 0 the header, record seq s in block s; content from before the header (virtax `disk create` makes ext4) is never read as the log's.
        - `disk_flushed`: `s` (seq whose fsync returned)
        - `disk_read`: `prefix_end`, `valid` (bool), `fresh_nonzero` (list of block idx, judged only below the header's `zeroed_to` and in an extent added by a grow), `m_s` (last flushed seq this copy's memory held at the readback; 0 on a cold boot)
        - `heartbeat`: (seq only)
        - `entropy`: `sample` (hex, 32 bytes from getrandom in the after-start-from-point / after-wake hook)
        - `size`: `mem_bytes`, `disk_bytes` (BLKGETSIZE64 of the probe's disk, 0 without one)
        - `echo_req`: `token` (the echo client's current request token, once per new token; only when the machine has `BACKSIGHT_ECHO`, i.e. its create had `args.echo`). A token is `<16 hex nonce>-<address the copy sends from>`; the nonce is fresh per probe process and per new copy.
        - `echo`: `token` (carried by a datagram received on the echo port, from anyone; at most 96 bytes of `[0-9a-fA-F.:-]`). I6b: the receiving `machine` must be one that sent an `echo_req` with that token.
- `src=harness` : `kind` (trial_start|settled|pool|trial_end|void), `row`, `arm`, `release`, `seed`, `schedule_hash`.
    - `trial_start` and `pool` carry `pool_used` (virtax `Totals.pool_used`, bytes) when the API gives it. `pool` records are sampled once a second after cleanup, for up to B or until usage is within `delta_pool` of the baseline.

Where histories live: git holds each trial's `<seed>.verdict.json` and `<seed>.env.json` (the tables read only verdicts) and `results/tables/`; the finalized histories of a campaign stage are assets of the GitHub Release `campaign-<stage>` (`<row>-<arm>.tar` of `<row>/<arm>/<release>/<seed>.{jsonl.gz,env.json,verdict.json}`, plus `void.tar`), made by `scripts/publish-histories.sh`, which publishes nothing unless every history gives its committed verdict again (`python -m store.history verify`). `results/samples/` holds a few finalized histories for the site's viewer (`index.json` lists them; `scripts/make-samples.py`), under a 20 MB budget that `tests/test_history_store.py` enforces.

env.json: `lineage_parent` {child lineage: parent lineage}; `pool_baseline` (the trial_start `pool_used`, or null); the environment stamp.

Lineage: `L` is assigned by the generator at create/fork/start_from_point. At create it goes to the guest as env `BACKSIGHT_LINEAGE` and as the config `{"lineage": L}` of the guest service `backsight`. A machine started from a point inherits its parent's env and service config, so its probe reports (and tags canary pages and disk records with) the PARENT's lineage until the driver hands its guest service the child's own config right after the child arrived (driver record `args.lineage_config`: ok or error:<code>); from then on the probe's `lineage` is the child's. `store.history.fix_lineage` rewrites `lineage` for every probe record from the driver's `args.lineage` for that `machine` (records of machines the driver never named get `lineage_unverified: true`); the checker only trusts the rewritten value. The recorder's resend dedupe uses the probe's own value, before the rewrite. `event_id` is synthesised as `kind:subject` (+ `:from>to` for phases) because virtax events carry no id.

Checker API (Python): `checker.check(history: list[dict], env: dict, params: dict) -> list[Violation]`,
`Violation = {"clause": "I1a", "record_ids": [...], "detail": str}`. Pure: no I/O, no clock, no randomness. Input is `fix_lineage(read_history(path))`.
Params (epsilon_rt, epsilon_t, pi, k_inflight, B, epsilon_ev, delta_pool, M=256) come from `prereg/prereg.yaml`.
A copy is (`machine`, `lineage`, `boot`) for the per-copy clock clauses (I1a, I1c); I4a keys heartbeats by (`boot`, `seq`).

## Weakened clauses (a producer cannot give the value today)

- I6b size: the driver gives every machine the probe's disk (an unmounted block named `backsight`, 256 MiB, copied under the same name into a machine from a point), and emits `args.disk_bytes` only on an ok grow of that disk (row #2821 grows the probe's disk, the only one whose size the probe reports). So the sub-clause judges only size records after such a grow, and only those inside a settled window; create, fork and start from a point carry no `disk_bytes` (the 0.1.20 smoke histories show BLKGETSIZE64 equal to the created 256 MiB in every size record, but that is not yet a calibrated claim).
- I1b: `rtt` covers only the probe -> host-service leg; the host-service -> recorder leg must fit in `epsilon_rt`. Without a measured `rtt` the allowance is 0.
- I6c: judges nothing when the API gives no `pool_used` (no baseline, or no `pool` record).
