"""The revised checker: checker.check with five post-hoc deviations, written after the blind walk (docs/walk.md).

    check_revised(history, env=None, params=None) -> {"revised": True, "deviations": [...], "harness_error": None,
                                                      "violations": [Violation, ...]}

Not preregistered, and never used to read a Stage 1, held-out or exploratory verdict: those stay with checker.check
and checker.check_exploratory, whose behaviour the keyword arguments below leave exactly as it was (each defaults to
checker.check's reading). Every deviation, its walk evidence and its cost: docs/revised-checker.md.

  D1 I1b  judge only machines whose guest last ran from a point, a fork, a resume or a wake, not from a cold boot
          (create, or start after a stop).                                    i1_clocks.i1b(skip_cold_boot=True)
  D2 I2b, I2c  canary reports keyed by (lineage, boot), the boot of the read; I2b judges only a copy's first own read,
          not another machine's resent line.                  i2_memory.i2b(by_boot, first_own_read), i2c(by_boot)
  D3 I3d  excuse a fresh first record whose boot is an ancestor's when the next record is existing on the same disk id.
                                                                             i3_disk.i3d(excuse_early_cut=True)
  D4 I1d  a pause or hibernate holds across a capture or grow until the next op that lets the guest run (or ends it).
                                                                             i1_clocks.i1d(hold_until_release=True)
  D5 I6a  excuse the ack half for a capture or fork of a paused machine with a plug or unplug made while it was paused
          and no resume within B.                                  i6_settle.i6a(excuse_paused_device_wait=True)

Every other clause is checker.check's, run in the same order, so a history no deviation touches gives the same list.
"""
import os
from functools import partial

from . import CLAUSES
from ._history import Index
from .i1_clocks import i1b, i1d
from .i2_memory import i2b, i2c
from .i3_disk import i3d
from .i6_settle import i6a

DEVIATIONS = {
    "D1": "I1b not judged after a cold boot",
    "D2": "I2b/I2c canary reports per (lineage, boot); I2b on a copy's first own read only",
    "D3": "I3d excuses a cut taken before the parent's first disk open finished",
    "D4": "I1d pause/hibernate hold lasts until the op that lets the guest run",
    "D5": "I6a excuses a capture/fork of a paused machine waiting for a device change",
}
_REPLACE = {
    i1b: partial(i1b, skip_cold_boot=True),
    i1d: partial(i1d, hold_until_release=True),
    i2b: partial(i2b, by_boot=True, first_own_read=True),
    i2c: partial(i2c, by_boot=True),
    i3d: partial(i3d, excuse_early_cut=True),
    i6a: partial(i6a, excuse_paused_device_wait=True),
}
REVISED_CLAUSES = [_REPLACE.get(c, c) for c in CLAUSES]
assert len(_REPLACE) == sum(c in _REPLACE for c in CLAUSES)  # every replaced clause is one checker.check runs


def _prereg_params():
    import yaml

    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prereg", "prereg.yaml"),
              encoding="utf-8") as f:
        return yaml.safe_load(f)


def check_revised(history, env=None, params=None):
    """Verdict-like dict for one history (pass it through store.history.fix_lineage first, as verify does). Thresholds:
    the env stamp's `params`, else `params`, else prereg/prereg.yaml, as store.history.verify reads them."""
    env = env or {}
    params = env.get("params") or params or _prereg_params()
    ix = Index(history, env, params)
    out = []
    for clause in REVISED_CLAUSES:
        out.extend(clause(ix))
    return {"revised": True, "deviations": sorted(DEVIATIONS), "harness_error": None, "violations": out}
