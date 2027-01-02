"""Backsight checker: offline invariant checks over one recorded history.

    check(history, env, params) -> list[Violation]
    Violation = {"clause": "I1a", "record_ids": [...], "detail": str}

Pure: no I/O, no clock, no randomness. One function per clause, in
i1_clocks .. i6_settle; each module docstring gives the formal statement.
Clause ids: I1a-d, I2a-d, I3a-d, I4a-c, I5, I6a, I6a', I6b, I6c; exploratory: I6d, I6e, I6f, I6g.
Params (seconds unless noted) come from prereg/prereg.yaml.

    check_exploratory(history, env, params, xparams) -> list[Violation]
runs the exploratory clauses (I6d checker/i6d_frozen.py, I6e checker/i6e_hibernated.py, I6f
checker/i6f_addresses.py, I6g checker/i6g_memory.py), added after Stage 1 and never part of check(): their own thresholds come from
prereg/exploratory.yaml (xparams), and a verdict keeps their violations under its own
`exploratory` field, so no Stage 1 verdict depends on them.

Reading of the schema (docs/history-schema.md), where it leaves a choice open:
- Records are ordered by recorder receive time `rt`; events are deduplicated on
  (at, event_id), keeping the first one received.
- A copy is (machine, lineage). A driver op's `machine` is the machine it acts
  on; for fork and start_from_point it is the new machine, and `args.lineage`
  is the new lineage (`args.parent` the parent machine for fork).
- The driver serialises ops per machine. A waited op's terminal event may reach
  the recorder up to epsilon_ev after its ack, even after the next op was asked
  (the SDK decides arrival from its reads, not from the events stream); see
  checker/i6_settle.py for the window of an op not waited for.
- Event `state` uses the recorder's vocabulary: running, paused, hibernated,
  stopped (virtax phases), removed, failed (a called-off op).
- Optional fields, judged only when present: probe `clock.rtt` (ns, I1b) and
  `host_rt` (I1b reads it in place of `rt` when present),
  probe `echo` / `echo_req` (I6b; only rows that give the probe an echo peer)
  and driver `args.disk_bytes` (I6b; an ok create and a grow of the probe disk),
  harness `pool_used` with env `pool_baseline` (I6c).
  `clock.tsc` is raw cycles and is not read.
"""
from ._history import Index
from . import i1_clocks, i2_memory, i3_disk, i4_one_running, i5_entropy, i6_settle
from . import i6d_frozen, i6e_hibernated, i6f_addresses, i6g_memory

CLAUSES = (i1_clocks.CLAUSES + i2_memory.CLAUSES + i3_disk.CLAUSES
           + i4_one_running.CLAUSES + i5_entropy.CLAUSES + i6_settle.CLAUSES)
# Clauses with no predicate of their own: I2d is covered by I2a-I2c over every lineage (docs/limits.md section 2).
EMPTY = ("I2d",)
EXPLORATORY = i6d_frozen.CLAUSES + i6e_hibernated.CLAUSES + i6f_addresses.CLAUSES + i6g_memory.CLAUSES


def check(history, env, params):
    ix = Index(history, env, params)
    out = []
    for clause in CLAUSES:
        out.extend(clause(ix))
    return out


def check_exploratory(history, env, params, xparams):
    ix = Index(history, env, {**params, **xparams})
    out = []
    for clause in EXPLORATORY:
        out.extend(clause(ix))
    return out
