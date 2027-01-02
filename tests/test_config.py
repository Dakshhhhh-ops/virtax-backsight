"""The committed config files against what matrix/runner.py and checker/ read (prereg/prereg.yaml, matrix/run.yaml)."""
import glob
import os
import re
import sys

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from matrix import runner  # noqa: E402

PREREG = os.path.join(ROOT, "prereg", "prereg.yaml")
RUN = os.path.join(ROOT, "matrix", "run.yaml")


def _src(*paths):
    return "".join(open(p, encoding="utf-8").read() for p in paths)


THRESHOLD_READ = r'(?:ix\.p|params|self\.p)(?:\[|\.get\()"(\w+)"'
EXPLORATORY_MODULES = ("i6d_frozen.py", "i6e_hibernated.py", "i6f_addresses.py", "i6g_memory.py")  # checker.EXPLORATORY: thresholds from prereg/exploratory.yaml only


def test_every_threshold_the_checker_reads_is_preregistered():
    cfg = runner.load_config(PREREG, RUN)
    src = _src(*[p for p in glob.glob(os.path.join(ROOT, "checker", "*.py"))
                 if os.path.basename(p) not in EXPLORATORY_MODULES])
    read = set(re.findall(THRESHOLD_READ, src))
    assert read, "no threshold reads found: the pattern is stale"
    assert read <= set(cfg["params"]), read - set(cfg["params"])
    assert set(cfg["params"]) == set(runner.PARAMS)


def test_exploratory_thresholds_are_apart_from_the_preregistered_ones():
    """I6d reads its threshold from prereg/exploratory.yaml, never from prereg/prereg.yaml, and no preregistered
    clause reads it: a Stage 1 verdict cannot depend on it."""
    from store import history

    cfg = runner.load_config(PREREG, RUN)
    read = set(re.findall(THRESHOLD_READ, _src(*[os.path.join(ROOT, "checker", m) for m in EXPLORATORY_MODULES])))
    assert read - set(runner.PARAMS) == set(history.EXPLORATORY_KEYS) == set(cfg["xparams"])
    assert not set(history.EXPLORATORY_KEYS) & set(yaml.safe_load(open(PREREG, encoding="utf-8")))


def test_every_run_key_the_runner_reads_is_in_the_run_file():
    cfg = runner.load_config(PREREG, RUN)
    src = _src(os.path.join(ROOT, "matrix", "runner.py"))
    read = set(re.findall(r'cfg(?:\[|\.get\()"(\w+)"', src)) - {"params", "xparams"}
    assert read, "no cfg reads found: the pattern is stale"
    assert read <= set(runner.RUN_KEYS), read - set(runner.RUN_KEYS)
    assert read <= set(cfg), read - set(cfg)  # present in run.yaml: no silent default in the runner is ever used


def test_queue_matches_the_preregistered_selection():
    cfg = runner.load_config(PREREG, RUN, image="img")
    sel = yaml.safe_load(open(os.path.join(ROOT, "prereg", "s1_selection.yaml"), encoding="utf-8"))
    cal = cfg["queue"]["CAL"]
    assert ["#" + r for r in cal["rows"]] == sel["candidates_in_tie_break_order"]
    assert (cal["arms"], cal["n"]) == (["CAL"], sel["calibration"]["trials_per_row"])
    assert sel["calibration"]["arm"] == "P" and runner.release_for(cfg, "2058", "CAL") == runner.release_for(cfg, "2058", "P")
    s1 = cfg["queue"]["S1"]
    assert (s1["arms"], s1["n"], s1["block"]) == (sel["S1"]["arms"], sel["S1"]["n_per_arm"], 10)
    assert cfg["image"] == "img"
    gate = {"usable": sorted({v for r in cal["rows"] for v in runner.releases_of(cfg, r).values()})}
    p = runner.plan(cfg, gate, "CAL")
    assert len(p["blocks"]) == len(cal["rows"]) and not p["not_runnable"]
    assert {b["arm"] for b in p["blocks"]} == {"CAL"}
    with open(os.path.join(ROOT, cfg["seeds"]), encoding="utf-8"):
        pass


@pytest.mark.parametrize("prereg,run,msg", [
    ({"params": {"B": 1}}, {}, "flat"),
    ({k: 1 for k in runner.PARAMS if k != "B"}, {}, "missing"),
    ({**{k: 1 for k in runner.PARAMS}, "image": "x"}, {}, "not a checker threshold"),
    ({k: 1 for k in runner.PARAMS}, {"imgae": "x"}, "unknown keys"),
])
def test_bad_config_is_refused(tmp_path, prereg, run, msg):
    a, b = tmp_path / "p.yaml", tmp_path / "r.yaml"
    a.write_text(yaml.safe_dump(prereg))
    b.write_text(yaml.safe_dump(run))
    with pytest.raises(SystemExit, match=msg):
        runner.load_config(str(a), str(b))


def test_trial_without_image_stops_before_the_cluster(tmp_path):
    cfg = runner.load_config(PREREG, RUN)
    with pytest.raises(SystemExit, match="no probe image"):
        runner.run_trial(cfg, "2058", "P", "0.1.20", 1, root=str(tmp_path))
    assert not os.listdir(tmp_path)


def test_probe_periods_are_the_preregistered_pi():
    """I1c allows pi + epsilon_t between consecutive clock samples across a suspension, and I4 reads heartbeats at pi:
    the probe's default periods must be pi itself (a 100 ms clock period tripped I1c on every suspension of #2447 F,
    run 53148413090)."""
    src = _src(os.path.join(ROOT, "probe", "src", "main.rs"))
    pi = yaml.safe_load(open(PREREG, encoding="utf-8"))["pi"]
    assert int(re.search(r"const PI_MS: u64 = (\d+);", src).group(1)) == round(pi * 1000)
    assert re.search(r"pi_ms: PI_MS,\s*clock_ms: None,", src), "the default clock period is not pi"
