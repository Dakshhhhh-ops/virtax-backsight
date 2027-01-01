# History schema (contract shared by every component)

One trial = one history file `results/raw/<row>/<arm>/<release>/<seed>.jsonl` (one JSON object per line) plus `env.json`.
Every record has: `src` (driver|event|moving|nemesis|probe|harness), `rt` (recorder receive time, float seconds, recorder clock), `id` (unique string).

- `src=driver`  : `op` (create|capture|start_from_point|fork|move|back|hibernate|wake|stop|start|remove|pause|resume|grow|plug|unplug), `op_id`, `args` (obj), `t_req`, `t_ack`, `status` (ok|error:<code>), `machine` (id or null), `point` (id or null).
- `src=event`   : virtax Cluster/Events record: `at`, `event_id`, `kind`, `machine`, `state`, `raw` (obj). Dedupe key (`at`,`event_id`).
- `src=moving`  : Machine.Moving progress: `machine`, `step` (PREPARING|COPYING_MEMORY|SWITCHING_OVER|DONE|FAILED), `raw`.
- `src=nemesis` : `fault` (kill|restart|stop|cont|reset|netem|pool_fill), `target`, `t_send`, `pid_map` (obj pid->[machine ids]), `trigger`.
- `src=probe`   : `machine` (from host-service WhoIs), `worker` (VIRTAX_NODE), `lineage` (L), `seq` (int, strictly increasing per copy), `kind`:
    - `clock`: `mono`, `mono_raw`, `real`, `tsc` (ns ints)
    - `timer`: `t0`, `d`, `t1` (guest mono ns)
    - `canary_g`: `g` (global write counter, reported every 256 writes)
    - `canary_read`: `pages` (list of [page_index, lineage, g]) , `before_first_write` (bool)
    - `disk_flushed`: `s` ; `disk_read`: `prefix_end`, `valid` (bool), `fresh_nonzero` (list of block idx)
    - `heartbeat`: (seq only)
    - `entropy`: `sample` (hex, 32 bytes from getrandom after start-from-point / wake)
    - `size`: `mem_bytes`, `disk_bytes`
- `src=harness` : `kind` (trial_start|trial_end|settled|void), `row`, `arm`, `release`, `seed`, `schedule_hash`.

Lineage: `L` is assigned by the driver at create/fork/start_from_point and passed to the guest as env `BACKSIGHT_LINEAGE`; `lineage_parent` map is written in `env.json` as {child: parent}.

Checker API (Python): `checker.check(history: list[dict], env: dict, params: dict) -> list[Violation]`,
`Violation = {"clause": "I1a", "record_ids": [...], "detail": str}`. Pure: no I/O, no clock, no randomness.
Params (epsilon_rt, epsilon_t, pi, k_inflight, B, delta_pool, M=256) come from `prereg/prereg.yaml`.

Lineage of forks: a machine started from a point inherits its parent's guest env, so the probe's `lineage` field is the PARENT's value. The recorder rewrites `lineage` for every probe record from the driver's `args.lineage` for that `machine` id (`store/recorder.py`); the checker only trusts the rewritten value. `event_id` is synthesised as `kind:subject` because virtax events carry no id.
