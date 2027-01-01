"""store/history.py: gzip histories read like plain ones, and canary_g compaction leaves every verdict as it was
(model histories, every mutant, the real probe's liar runs), plus the committed samples' budget and verdicts."""
import gzip
import json
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from checker import check  # noqa: E402
from mutants import EQUIVALENT, KILLING  # noqa: E402
from reference_model import full_history, load_params  # noqa: E402
from store import history as H  # noqa: E402

PARAMS = load_params()
SAMPLES = os.path.join(ROOT, "results", "samples")
SAMPLE_BUDGET = 20 * 1024 * 1024


def verdict(h, env, params=PARAMS):
    return check(H.fix_lineage(h), env, params)


def assert_compaction_exact(h, env, params=PARAMS):
    c = H.compact(h)
    assert verdict(c, env, params) == verdict(h, env, params)
    assert H.compact(c) == c  # idempotent: a finalized history is already compact
    spans = [r for r in c if r.get("kind") == "canary_g_span"]
    dropped = sum(r.get("kind") == "canary_g" for r in h) - sum(r.get("kind") == "canary_g" for r in c)
    assert sum(s["n"] for s in spans) == dropped  # every report dropped is counted in a span
    kept = {id(r) for r in c}
    assert [r for r in c if r.get("kind") != "canary_g_span"] == [r for r in h if id(r) in kept]  # order kept
    return c


def test_gzip_and_plain_read_the_same(tmp_path):
    recs = [{"src": "harness", "kind": "trial_start", "rt": 1.0, "id": "r0"},
            {"src": "harness", "kind": "trial_end", "rt": 2.0, "id": "r1"}]
    plain = str(tmp_path / "7.jsonl")
    H.write_history(plain, recs)
    H.write_env(plain, {"lineage_parent": {}})
    gz = H.finalize(plain)
    assert gz == H.stem(plain) + ".jsonl.gz" and not os.path.exists(plain)
    with gzip.open(gz, "rt", encoding="utf-8") as f:
        assert [json.loads(x) for x in f] == recs
    assert H.read_history(plain) == H.read_history(gz) == recs  # either name reads the stored file
    assert H.finished(plain) and H.read_env(gz) == {"lineage_parent": {}}
    assert H.finalize(gz) == gz and H.read_history(gz) == recs
    with open(gz, "rb") as f:
        first = f.read()
    other = str(tmp_path / "other.jsonl.gz")
    H.write_history(other, recs)
    with open(other, "rb") as f:
        assert f.read() == first  # same records, same bytes: no name and no time in the gzip header


def test_torn_last_line_is_dropped_only_in_a_plain_history(tmp_path):
    p = str(tmp_path / "1.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        f.write('{"src":"harness","rt":1}\n{"src":"har')
    assert H.read_history(p) == [{"src": "harness", "rt": 1}]
    with open(p, "w", encoding="utf-8") as f:
        f.write('{"src":"har\n{"src":"harness","rt":1}\n')
    with pytest.raises(json.JSONDecodeError):
        H.read_history(p)
    assert not H.finished(str(tmp_path / "2.jsonl")) and H.stored(str(tmp_path / "2.jsonl")) is None


def test_compaction_keeps_the_answer_at_every_driver_time():
    """Hand-made series: reports every 256 writes, two ops; only the reports that answer g_before / g_after at
    the op times stay, the rest are one span per run."""
    h = [{"src": "driver", "op": "create", "machine": "m", "args": {"lineage": "L0"}, "t_req": 0.0, "t_ack": 0.5,
          "status": "ok", "id": "d0", "rt": 0.5}]
    h += [{"src": "probe", "kind": "canary_g", "machine": "m", "lineage": "L0", "boot": "b", "seq": k,
           "g": 256 * k, "rt": 1.0 + k / 100, "id": f"p{k}"} for k in range(1, 101)]
    h += [{"src": "driver", "op": "capture", "machine": "m", "args": {}, "t_req": 1.305, "t_ack": 1.505,
           "status": "ok", "id": "d1", "rt": 1.505, "point": "P1"}]
    c = H.compact(h)
    kept = [r["g"] // 256 for r in c if r.get("kind") == "canary_g"]
    assert kept == [1, 30, 31, 50, 51]  # first after 0.5; around 1.305; around 1.505
    spans = [(s["g_from"] // 256, s["g_to"] // 256, s["n"]) for s in c if s.get("kind") == "canary_g_span"]
    assert spans == [(2, 29, 28), (32, 49, 18), (52, 100, 49)]
    assert_compaction_exact(h, {"lineage_parent": {}})


def test_compaction_leaves_every_model_history_and_mutant_verdict_unchanged():
    for seed in range(20):
        h, env = full_history(seed, PARAMS)
        assert_compaction_exact(h, env)
        rng = random.Random(seed * 7919 + 1)
        for fn in [f for f, _ in KILLING.values()] + list(EQUIVALENT.values()):
            m = fn(h, env, PARAMS, rng)
            if m is not None:
                assert_compaction_exact(*m)


def _liar_cases():
    try:
        import test_liars_e2e as L
    except Exception:  # noqa: BLE001 - its module-level probe lookup; the skip below names the reason
        return []
    cases = [(t.__name__, t, "") for t in (L.wake_trial, L.sfp_trial, L.twins_trial)]
    return cases + [(lie, t, lie) for lie, (t, _) in sorted(L.LIES.items())]


@pytest.mark.parametrize("name,trial,lie", _liar_cases(), ids=lambda x: x if isinstance(x, str) else "")
def test_compaction_leaves_real_probe_liar_verdicts_unchanged(tmp_path, name, trial, lie):
    import test_liars_e2e as L

    if not (sys.platform.startswith("linux") and L.BIN and os.path.exists(L.BIN)):
        pytest.skip("needs Linux and a built probe (cargo build in probe/, or BACKSIGHT_PROBE_BIN)")
    trial(tmp_path, lie) if lie else trial(tmp_path)
    raw = H.read_history(str(tmp_path / "h.jsonl"))
    assert_compaction_exact(raw, H.read_env(str(tmp_path / "h.jsonl")), L.params())


def _index():
    with open(os.path.join(SAMPLES, "index.json"), encoding="utf-8") as f:
        return json.load(f)


def test_samples_fit_the_budget_and_are_listed():
    files = [f for f in os.listdir(SAMPLES) if os.path.isfile(os.path.join(SAMPLES, f))]
    total = sum(os.path.getsize(os.path.join(SAMPLES, f)) for f in files)
    assert total < SAMPLE_BUDGET, f"results/samples/ is {total} bytes, budget {SAMPLE_BUDGET}"
    idx = _index()
    listed = {"index.json"} | {s[k] for s in idx["samples"] for k in ("history", "env", "verdict")}
    assert set(files) == listed, set(files) ^ listed
    assert any(s["kind"] in ("campaign", "smoke") and not s["clauses"] for s in idx["samples"]), "no clean real trial"


@pytest.mark.parametrize("s", _index()["samples"] if os.path.exists(os.path.join(SAMPLES, "index.json")) else [],
                         ids=lambda s: s["id"])
def test_sample_is_compact_and_gives_its_verdict(s):
    p = os.path.join(SAMPLES, s["history"])
    h = H.read_history(p)
    assert H.compact(h) == h and len(h) == s["records"]
    assert H.verify(p) is None
    with open(os.path.join(SAMPLES, s["verdict"]), encoding="utf-8") as f:
        v = json.load(f)["violations"]
    assert sorted({x["clause"] for x in v}) == s["clauses"]
