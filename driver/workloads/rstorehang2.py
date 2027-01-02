"""The other two cells of storehang's 2x2 (EXPLORATORY, prereg/exploratory.yaml row "storehang2", never counted in Stage
1; plan and prediction in docs/storehang2.md, committed before any trial). Not a bug row: no issue, no P or F, no clause
of its own. storehang (rstorehang.py) hibernated a machine paused across a storage restart ~1 s after it (E, 30/30 timed
out) and one running at a restart ~40 s after it (L, 0/30): E and L differ both in the machine's state at the restart
and in the delay. This row runs the two cells left, so each factor is seen on its own:

  R1 (m0): running at restart R_R1, hibernated about 1 s after it: R_R1 fires just before hibernate R1 is sent, and
      systemctl restart returns once the unit is back (storehang's E was asked 0.72 to 1.64 s after its restart).
  P40 (m1): paused 5 s before restart R_P40, hibernated about 40 s after it. R_P40 fires on a timer 5 s after pause
      P40 is sent (pauses are answered in well under 0.1 s), while the driver waits out hibernate P40's after_s.

Both are made back to back by the same create as storehang's probes (no data disk), and run 10 s before the first
fault. The order is R1, then P40: R1 is answered, or given up at B, before P40 is paused and before R_P40 fires, so a
stuck P40 cannot hold up R1, and R_P40 cannot end a hang of R1 (walkf saw a stuck machine come back at the next storage
restart). P40 was running at R_R1 and is paused only after R1's op has ended. As in rstorehang.py, every restart is
keyed to an op sent before the wait, never after it, the row runs as arm CAL, virtax-storage is restarted once more
just before the cleanup's first op, and no op depends on the seed."""

from driver.workloads.r2726 import CLEANUP_FIRST_OP
from driver.workloads.rstorehang import TARGET, _restart  # noqa: F401 - the same fault as storehang's

ROW, CLAUSE, P, F = "storehang2", None, None, None
R1, P40 = "m0", "m1"
WARM_S = 10                          # both machines run this long after create m1 is answered before R_R1
P40_RESTART_S, P40_AFTER_S = 5, 45   # R_P40 5 s after pause P40 is sent; hibernate P40 45 s after its answer: ~40 s
GAP_S = 5                            # between R1's op and pause P40


def build(rng, pm):
    for _ in (R1, P40):
        pm.apply("create")
    hib_r1 = pm.apply("hibernate", R1, after_s=WARM_S)
    pause = pm.apply("pause", P40, after_s=GAP_S)
    pm.apply("hibernate", P40, after_s=P40_AFTER_S)
    return [_restart(hib_r1["op_id"], 0), _restart(pause["op_id"], P40_RESTART_S), _restart(CLEANUP_FIRST_OP, 0)]
