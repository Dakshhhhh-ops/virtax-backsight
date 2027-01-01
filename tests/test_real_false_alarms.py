"""False alarms seen on real F arms (smoke runs on GitHub runners, results/quick, never counted), each kept as a
regression test built from the recorded history.

The fixtures in tests/fixtures/real/ are those histories cut down to the records the clause under test reads (every
driver, event, moving, nemesis and harness record, plus the probe kinds named in the file name's suffix), taken from
the run's artifact (`gh run download <run> -R Dakshhhhh-ops/virtax-backsight`). Names are
<row>-<arm>-<release>-<seed>-<clause>.jsonl.gz with the run id in FIXTURES below.
"""
import copy
import os
import sys

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checker  # noqa: E402
from store import history  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "real")
PARAMS = yaml.safe_load(open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8"))

# fixture -> the Actions run it was recorded in
FIXTURES = {
    "2058-F-0.1.21-13275012211763023420-i2b": 53147306268,
    "1987-F-0.1.20-13275012211763023420-i2b": 53148837222,
}


def load(name):
    path = os.path.join(FIX, name + ".jsonl.gz")
    return history.fix_lineage(history.read_history(path)), history.read_env(path)


def clauses(h, env, params=PARAMS):
    return [v["clause"] for v in checker.check(h, env, params)]


def test_every_fixture_is_listed():
    names = {f[: -len(".jsonl.gz")] for f in os.listdir(FIX) if f.endswith(".jsonl.gz")}
    assert names == set(FIXTURES)


# --- I2b: a capture not waited for is cut after its ack -----------------------------------------------------------
# #2058 issues two captures with wait=False: each is acked in ~5 ms and its point is ready ~3.8 s later. The copies
# started from them begin at g* ~ 475,904 and 478,464 (their first canary_g), after the ack's window end (475,136 and
# 475,648): the guest is frozen for the cut after the ack, inside [t_ack, point_ready]. Ending the window at t_ack
# flagged both copies on every F trial; it ends at the point's readiness now.

@pytest.mark.parametrize("name", [n for n in FIXTURES if n.endswith("-i2b")])
def test_unwaited_capture_cut_before_readiness_is_legal(name):
    h, env = load(name)
    caps = [r for r in h if r["src"] == "driver" and r["op"] == "capture" and (r["args"] or {}).get("wait") is False]
    assert caps, "the fixture has no capture issued without waiting"
    assert "I2b" not in clauses(h, env)


@pytest.mark.parametrize("name", [n for n in FIXTURES if n.endswith("-i2b")])
def test_same_cut_after_a_waited_ack_is_still_flagged(name):
    """The same records with the captures marked waited (ready at the ack): the cut lies past the window, as it did
    under the old reading, so the clause still sees a cut later than the point's readiness."""
    h, env = load(name)
    h2 = []
    for r in h:
        if r["src"] == "driver" and r["op"] == "capture":
            r = copy.deepcopy(r)
            r["args"]["wait"] = True
        h2.append(r)
    assert "I2b" in clauses(h2, env)


@pytest.mark.parametrize("name", [n for n in FIXTURES if n.endswith("-i2b")])
def test_start_from_the_point_reports_readiness_without_its_event(name):
    """With no point_ready event in the history, the ack of the start from the point (the driver read the point
    ready first) ends the window."""
    h, env = load(name)
    h2 = [r for r in h if not (r["src"] == "event" and r.get("kind") == "point_ready")]
    assert len(h2) < len(h)
    assert "I2b" not in clauses(h2, env)
