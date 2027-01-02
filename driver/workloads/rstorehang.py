"""Ops left hanging by a storage restart (EXPLORATORY, prereg/exploratory.yaml row "storehang", never counted in Stage 1;
plan and prediction in docs/storehang.md, committed before any trial). Not a bug row: no issue, no P or F, no clause of
its own. It tests, with the prediction written first, what row walkf's hits showed only after the fact (docs/walkf.md
"Results", docs/virtax-notes.md note 20): on 0.1.29 an op asked just after virtax-storage is restarted, or by a machine
paused across a restart, can go unanswered for good.

Three probe machines on the one worker, made back to back by the same create (no data disk), each with a restart of
virtax-storage of its own:
  L (m1, control): running across restart R_L, paused about 35 s after it and hibernated about 40 s after it, so never
      paused across a fault and asked late. R_L fires on a timer 10 s after create m2 is sent (the creates took 1.1 to
      2.5 s in walkf), while the driver waits out pause L's after_s.
  Pz (m2): paused 5 s before restart R_P, then captured about 15 s after it. R_P fires on a timer 5 s after pause Pz
      is sent (pauses were answered in 0.02 to 0.08 s in walkf), while the driver waits out capture Pz's after_s.
  E (m0): running across R_L and R_P, paused 5 s before restart R_E and hibernated about 1 s after it: R_E fires just
      before hibernate E is sent, and systemctl restart returns once the unit is back (0.03 to 1.7 s in walkf, median
      1.06 s), as walkf's restarts fired before a walk op.
The order is L, Pz, E. Each probe's op is answered, or given up at B, before the next restart fires, so no restart
can end an earlier probe's hang and none of them lands while a probe's op is in flight. E comes last, so its hang
holds up nothing but the cleanup. Every restart is keyed to an op that is sent before the wait, never to one sent
after it, because a wait (after_s) is slept before its op is sent.

The faults fire only in an arm that runs the row's fault plan, so the row runs as arm CAL (generator.nemesis_plan: A0
has no faults). As in rwalkf.py, virtax-storage is restarted once more just before the cleanup's first op, so cleanup
stops a machine a hang left stuck and the next trial does not start on a dirty pool. No op depends on the seed: every
trial runs one schedule."""

from driver.workloads.r2726 import CLEANUP_FIRST_OP

ROW, CLAUSE, P, F = "storehang", None, None, None
TARGET = "virtax-storage"
E, L, PZ = "m0", "m1", "m2"
L_RESTART_S, L_PAUSE_S = 10, 44   # R_L 10 s after create m2 is sent; pause L 44 s after its answer: ~35 s after R_L
PZ_RESTART_S, PZ_AFTER_S = 5, 20   # R_P 5 s after pause Pz is sent; capture Pz 20 s after its answer: ~15 s after R_P
GAP_S = 5                          # between a probe's pause and its next op, and between probes


def _restart(op_id, delay_s):
    return {"fault": "restart", "target": TARGET, "trigger": {"on": "op_start", "op_id": op_id, "delay_s": delay_s}}


def build(rng, pm):
    for _ in (E, L, PZ):
        last_create = pm.apply("create")
    pm.apply("pause", L, after_s=L_PAUSE_S)
    pm.apply("hibernate", L, after_s=GAP_S)
    pause = pm.apply("pause", PZ, after_s=GAP_S)
    pm.apply("capture", PZ, after_s=PZ_AFTER_S)
    pm.apply("pause", E, after_s=GAP_S)
    hib_e = pm.apply("hibernate", E, after_s=GAP_S)
    return [_restart(last_create["op_id"], L_RESTART_S), _restart(pause["op_id"], PZ_RESTART_S),
            _restart(hib_e["op_id"], 0), _restart(CLEANUP_FIRST_OP, 0)]
