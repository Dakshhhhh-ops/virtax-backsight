"""matrix/plan.py: blocks from the top-up rule, resume, voiding and merge, on a temporary results tree."""
import json
import os

import pytest
import yaml

from matrix import plan, runner

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREREG = os.path.join(ROOT, "prereg", "prereg.yaml")
RUN = os.path.join(ROOT, "matrix", "run.yaml")
ROWS = ["2058", "2051"]


def cfg_for(step, seeds=None):
    cfg = plan.load(step, seeds, PREREG, RUN)
    if step == "S1":  # prereg/s1.yaml is committed after calibration; two candidate rows stand in for it here
        cfg["queue"]["S1"] = {**cfg["queue"]["S1"], "rows": ROWS}
    return cfg


def gate_for(cfg):
    rows = cfg["queue"]["CAL"]["rows"]
    return {"usable": sorted({v for r in rows for v in runner.releases_of(cfg, r).values()})}


def setup(step, seeds=None):
    cfg = cfg_for(step, seeds)
    return cfg, gate_for(cfg), runner.seeds_of(cfg)


def run_block(root, row, arm, release, seeds, errors=(), missing=(), flagged=(), clause="I6a"):
    """What one runner leaves: history, env stamp (its command names the block's seeds) and verdict per seed."""
    d = os.path.join(str(root), "results", "raw", row, arm, release)
    os.makedirs(d, exist_ok=True)
    cmd = ["matrix/runner.py", "trial", "--row", row, "--arm", arm, "--seeds", ",".join(map(str, seeds))]
    for s in seeds:
        if s in missing:
            continue
        open(os.path.join(d, f"{s}.jsonl"), "w").write("{}\n")
        json.dump({"seed": s, "command": cmd}, open(os.path.join(d, f"{s}.env.json"), "w"))
        json.dump({"harness_error": "boom" if s in errors else None,
                   "violations": [{"clause": clause}] if s in flagged else []},
                  open(os.path.join(d, f"{s}.verdict.json"), "w"))


def jobs(cfg, step, root, gate):
    return plan.job_matrix(cfg, step, plan.status(cfg, step, str(root), gate)["arms"])


def test_cal_plan_is_one_block_per_candidate_on_the_first_seeds(tmp_path):
    cfg, gate, _ = setup("CAL")
    j = jobs(cfg, "CAL", tmp_path, gate)
    assert [b["row"] for b in j] == cfg["queue"]["CAL"]["rows"]
    assert all((b["arm"], b["first"], b["seeds"]) == ("CAL", "0", "10") for b in j)
    assert all(b["release"] == runner.release_for(cfg, b["row"], "P") for b in j)  # calibration on P


def test_s1_plan_alternates_arms_on_the_same_seed_lines(tmp_path):
    cfg, gate, _ = setup("S1")
    j = jobs(cfg, "S1", tmp_path, gate)
    assert len(j) == len(ROWS) * 2 * 5 and [b["block"] for b in j] == list(range(len(j)))
    assert [b["arm"] for b in j] == ["P", "F"] * (len(j) // 2)  # ABAB in matrix order, so in start order
    assert [b["first"] for b in j[:10]] == ["0", "0", "10", "10", "20", "20", "30", "30", "40", "40"]
    assert [b["row"] for b in j] == ["2058"] * 10 + ["2051"] * 10


def test_rows_not_passing_the_gate_are_not_planned_but_reported(tmp_path):
    cfg, gate, _ = setup("CAL")
    gate["usable"].remove(runner.release_for(cfg, "2058", "P"))
    st = plan.status(cfg, "CAL", str(tmp_path), gate)
    assert "2058" in {r["row"] for r in st["not_runnable"]} and all(a["row"] != "2058" for a in st["arms"])
    assert "Row #2058 not run" in plan.markdown(st)


def test_resume_plans_only_what_is_missing(tmp_path):
    cfg, gate, S = setup("S1")
    rel = runner.release_for(cfg, "2058", "P")
    run_block(tmp_path, "2058", "P", rel, S[0:10])
    run_block(tmp_path, "2058", "P", rel, S[10:20], errors=[S[14]])  # 1 of 10: kept, and its seed is replaced
    p = [b for b in jobs(cfg, "S1", tmp_path, gate) if (b["row"], b["arm"]) == ("2058", "P")]
    assert [(b["first"], b["seeds"]) for b in p] == [("20", "10"), ("30", "10"), ("40", "10"), ("50", "1")]
    a = plan.status(cfg, "S1", str(tmp_path), gate)["arms"][0]
    assert (a["valid"], a["not_valid"], a["state"]) == (19, 1, "running")


def test_a_block_over_void_fraction_is_voided_and_its_seeds_replaced(tmp_path):
    cfg, gate, S = setup("CAL")
    rel = runner.release_for(cfg, "2058", "P")
    run_block(tmp_path, "2058", "CAL", rel, S[:10], errors=[S[1]], missing=[S[9]])  # 2 of 10 not valid
    st = plan.status(cfg, "CAL", str(tmp_path), gate)
    assert [(v["row"], v["seeds"]) for v in st["void_due"]] == [("2058", S[:10])]
    with pytest.raises(SystemExit, match="not voided yet"):  # the plan never schedules over an unvoided block
        plan.main(["plan", "cal", "--root", str(tmp_path), "--gate", write_gate(tmp_path, gate)])
    voided = plan.void_pass(cfg, str(tmp_path), plan.arms_of(cfg, gate, "CAL")[0])
    assert [v["moved_to"].split("/")[1].startswith("2058-CAL-") for v in voided] == [True]
    a = plan.status(cfg, "CAL", str(tmp_path), gate)["arms"][0]
    # the 9 that ran are used up for good; S[9] never ran, so it is still the first unused seed
    assert (a["valid"], a["not_valid"], a["next"]) == (0, 9, S[9:19])
    assert [(b["first"], b["seeds"]) for b in jobs(cfg, "CAL", tmp_path, gate) if b["row"] == "2058"] == [("9", "10")]


def test_an_arm_short_after_all_extra_seeds_is_incomplete(tmp_path):
    cfg, gate, S = setup("CAL")
    rel = runner.release_for(cfg, "2051", "P")
    run_block(tmp_path, "2051", "CAL", rel, S[:10], errors=[S[0]])
    run_block(tmp_path, "2051", "CAL", rel, S[10:11], errors=S[10:11])
    for i in range(11, 20):  # every replacement fails, one block per seed
        run_block(tmp_path, "2051", "CAL", rel, [S[i]], errors=[S[i]])
    a = next(x for x in plan.status(cfg, "CAL", str(tmp_path), gate)["arms"] if x["row"] == "2051")
    assert a["state"] == "incomplete" and a["next"] == [] and a["extra_used"] == 10 and "incomplete" in a["reason"]
    assert "2051" not in {b["row"] for b in jobs(cfg, "CAL", tmp_path, gate)}


def test_a_seed_outside_the_window_is_refused(tmp_path):
    cfg, gate, S = setup("CAL")
    run_block(tmp_path, "2058", "CAL", runner.release_for(cfg, "2058", "P"), [S[25]])
    with pytest.raises(SystemExit, match="outside"):
        plan.status(cfg, "CAL", str(tmp_path), gate)


def test_smoke_seeds_shrink_every_arm_and_stay_out_of_results_raw():
    cfg, _, _ = setup("CAL", seeds=2)
    assert (cfg["queue"]["CAL"]["n"], cfg["queue"]["CAL"]["block"], cfg["extra"]) == (2, 2, 2)
    with pytest.raises(SystemExit, match="block size"):
        plan.load("CAL", 11, PREREG, RUN)
    assert os.path.commonpath([plan.QUICK_ROOT, runner.RAW]) != runner.RAW
    assert not plan.QUICK_ROOT.startswith(runner.RAW)


def test_merge_never_overwrites_and_unions_schedule_hashes(tmp_path):
    raw, a, b = (str(tmp_path / x) for x in ("raw", "a", "b"))
    for d, h in ((a, {"1": "x"}), (b, {"2": "y"})):
        os.makedirs(os.path.join(d, "2058", "P", "0.1.20"))
        runner.dump_json(os.path.join(d, "2058", "hashes.json"), h)
        for ext in (".jsonl", ".verdict.json"):
            open(os.path.join(d, "2058", "P", "0.1.20", f"{list(h)[0]}{ext}"), "w").write("{}\n")
    assert plan.merge(a, raw) == 2 and plan.merge(b, raw) == 2 and plan.merge(a, raw) == 0  # identical: no-op
    assert runner.load_json(os.path.join(raw, "2058", "hashes.json")) == {"1": "x", "2": "y"}
    open(os.path.join(a, "2058", "P", "0.1.20", "1.jsonl"), "w").write("other\n")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        plan.merge(a, raw)
    runner.dump_json(os.path.join(b, "2058", "hashes.json"), {"1": "z"})
    with pytest.raises(SystemExit, match="schedule hash differs"):
        plan.merge(b, raw)


def test_merge_skips_unfinished_attempts_and_never_pairs_plain_with_gz(tmp_path):
    # run 53175600801 left an unfinished 1987 P history (no verdict); the top-up reran the seed; merged, finalize
    # gzipped the stale one over the finished history and its verdict no longer reproduced
    raw, old, new, bad = (str(tmp_path / x) for x in ("raw", "old", "new", "bad"))
    t = os.path.join("1987", "P", "0.1.19")
    for d in (old, new, bad):
        os.makedirs(os.path.join(d, t))
    open(os.path.join(old, t, "7.jsonl"), "w").write("stale\n")
    for f in ("7.jsonl.gz", "7.verdict.json", "7.env.json"):
        open(os.path.join(new, t, f), "w").write("done\n")
    assert plan.merge(old, raw) == 0 and plan.merge(new, raw) == 3
    assert sorted(os.listdir(os.path.join(raw, t))) == ["7.env.json", "7.jsonl.gz", "7.verdict.json"]
    for f, text in (("7.jsonl", "other\n"), ("7.verdict.json", "done\n")):  # a plain copy of a seed held gzipped
        open(os.path.join(bad, t, f), "w").write(text)
    with pytest.raises(SystemExit, match="holds this seed already"):
        plan.merge(bad, raw)


def write_gate(tmp_path, gate):
    p = tmp_path / "gate.json"
    p.write_text(json.dumps(gate))
    return str(p)


def test_collect_end_to_end(tmp_path):
    cfg, gate, S = setup("CAL")
    root, args = tmp_path / "root", ["--gate", write_gate(tmp_path, gate)]
    arts = []
    for i, (row, errs) in enumerate((("2058", ()), ("2051", S[:2]))):  # 2051 comes back with 2 harness errors
        art = tmp_path / f"trial-{i}"
        run_block(art / "x", row, "CAL", runner.release_for(cfg, row, "P"), S[:10], errors=errs)
        os.replace(art / "x" / "results" / "raw", art / "raw")  # a block artifact's root is results/
        arts.append(str(art))
    (tmp_path / "empty").mkdir()  # a block that stopped before any trial uploads no raw/
    assert plan.main(["collect", "cal", *arts, str(tmp_path / "empty"), "--root", str(root), *args]) == 0
    summary = json.loads((root / "results" / "raw" / "CAL-campaign.json").read_text())
    assert summary["totals"]["complete"] == 1 and [v["row"] for v in summary["voided_now"]] == ["2051"]
    out = tmp_path / "out"
    assert plan.main(["plan", "cal", "--root", str(root), "--github-output", str(out), *args]) == 0
    lines = dict(line.split("=", 1) for line in out.read_text().splitlines())
    inc = json.loads(lines["matrix"])["include"]
    assert lines["count"] == "9" and "2058" not in {b["row"] for b in inc}
    assert next(b for b in inc if b["row"] == "2051")["first"] == "10"


def test_quick_stage_reads_in_plain_words(tmp_path):
    cfg, gate, S = setup("QUICK")
    assert [(b["row"], b["arm"], b["seeds"]) for b in jobs(cfg, "QUICK", tmp_path, gate)] == [
        ("2058", "P", "2"), ("2058", "F", "2")]
    run_block(tmp_path, "2058", "P", runner.release_for(cfg, "2058", "P"), S[:2], flagged=[S[1]],
              clause=sorted(plan.clauses("2058"))[0])
    md = plan.markdown(plan.status(cfg, "QUICK", str(tmp_path), gate))
    assert md.startswith("## Quick check") and "2 of 2 valid trials, 1 flagged by" in md


def test_campaign_blocks_call_trial_with_inputs_it_declares():
    wf = lambda n: yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", n), encoding="utf-8"))
    trial, campaign = wf("trial.yml"), wf("campaign.yml")
    on = trial[True]  # YAML 1.1 reads the key `on` as True
    declared = on["workflow_call"]["inputs"]
    block = campaign["jobs"]["block"]
    assert block["uses"] == "./.github/workflows/trial.yml"
    required = {k for k, v in declared.items() if v.get("required")}
    assert required <= set(block["with"]) <= set(declared) and set(on["workflow_dispatch"]["inputs"]) <= set(declared)
    assert all("default" in declared[k] for k in set(declared) - set(block["with"]))  # e.g. repro: campaigns never set it
    assert all(f"matrix.{k}" in v for k, v in block["with"].items())
    trials = next(s for s in trial["jobs"]["trial"]["steps"] if s.get("name") == "Trials")
    assert "FIRST" in trials["env"] and "scripts/run-row.sh" in trials["run"]
    assert "push" not in campaign[True] and campaign["permissions"] == {"contents": "read"}
    assert campaign[True]["workflow_dispatch"]["inputs"]["stage"]["options"] == ["quick", "cal", "s1"]


def test_select_applies_the_preregistered_rule_once_calibration_is_finished(tmp_path):
    import shutil
    shutil.copytree(os.path.join(ROOT, "prereg"), tmp_path / "prereg")  # the tables read the rule from the root
    cfg, gate, seeds = setup("CAL")
    gt = {r["row"].lstrip("#"): r for r in yaml.safe_load(open(os.path.join(ROOT, "prereg", "ground_truth.yaml")))["rows"]}
    hits = {"2058": 9, "2051": 9, "2980": 0, "2447": 0, "1987": 3, "2726": 5, "2821": 1, "2979": 0, "3073": 0, "3140": 0}
    out = str(tmp_path / "s1.yaml")
    for row, h in hits.items():
        clause = sorted(plan.clauses(row))[0]
        run_block(tmp_path, row, "CAL", gt[row]["P"], seeds[:10], flagged=seeds[:h], clause=clause)
        if row == "2058":  # unfinished calibration is refused
            with pytest.raises(SystemExit, match="not finished"):
                plan.select(str(tmp_path), out)
    plan.select(str(tmp_path), out)
    s1 = yaml.safe_load(open(out))
    assert s1 == {"rows": ["#2058", "#2051", "#2726", "#1987"], "n": 50}  # ties by the fixed order
    with pytest.raises(SystemExit, match="exists"):
        plan.select(str(tmp_path), out)
