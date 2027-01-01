"""Property: no legal history from the reference model is ever flagged."""
import os
import sys

from hypothesis import HealthCheck, given, settings, strategies as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from checker import check  # noqa: E402
from reference_model import full_history, load_params, random_history  # noqa: E402

PARAMS = load_params()
N_CASES = 10_000
SEEN = set()
FEATURES = {"lost_unflushed": 0, "dup_events": 0, "same_at": 0, "late_heartbeats": 0, "equal_prng": 0}


def _features(h, env):
    ev = [r for r in h if r["src"] == "event"]
    keys = [(e["at"], e["event_id"]) for e in ev]
    if len(keys) != len(set(keys)):
        FEATURES["dup_events"] += 1
    ats = {}
    for e in ev:
        ats.setdefault(e["at"], set()).add(e["event_id"])
    if any(len(v) > 1 for v in ats.values()):
        FEATURES["same_at"] += 1
    if any(r.get("kind") == "disk_read" and r.get("m_s") is not None and r["prefix_end"] > r["m_s"]
           and r["lineage"] in env["lineage_parent"] for r in h):
        FEATURES["lost_unflushed"] += 1  # point kept only part of its unflushed tail
    stops = [o for o in h if o["src"] == "driver" and o["op"] in ("stop", "hibernate")]
    if any(r.get("kind") == "heartbeat" and r["machine"] == o["machine"] and r["rt"] > o["t_ack"]
           and r["rt"] < o["t_ack"] + 2 * PARAMS["pi"] for o in stops for r in h):
        FEATURES["late_heartbeats"] += 1
    prng = [r["prng"] for r in h if r.get("kind") == "entropy"]
    if len(prng) != len(set(prng)):
        FEATURES["equal_prng"] += 1


@settings(max_examples=N_CASES, deadline=None, derandomize=True, database=None,
          suppress_health_check=list(HealthCheck))
@given(seed=st.integers(min_value=0, max_value=2**62), full=st.integers(0, 9))
def test_reference_histories_are_never_flagged(seed, full):
    h, env = (full_history if full == 0 else random_history)(seed, PARAMS)
    v = check(h, env, PARAMS)
    assert v == [], v[:3]
    SEEN.add((seed, full))
    _features(h, env)


def test_enough_cases_and_features_ran():
    assert len(SEEN) >= N_CASES, len(SEEN)
    print("property cases:", len(SEEN), FEATURES)
    assert all(n > 0 for n in FEATURES.values()), FEATURES
