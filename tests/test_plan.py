"""matrix/plan.py: the campaign's block plan, resume, voiding and merge, on a temporary results/raw."""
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


def blocks_of(step, seeds=None):
    cfg = cfg_for(step, seeds)
    return cfg, plan.blocks(cfg, gate_for(cfg), step)


def write_block(raw, blk, errors=(), missing=()):
    d = os.path.join(raw, blk["row"], blk["arm"], blk["release"])
    os.makedirs(d, exist_ok=True)
    for i, s in enumerate(blk["seeds"]):
        if i in missing:
            continue
        open(os.path.join(d, f"{s}.jsonl"), "w").write("{}\n")
        json.dump({"harness_error": "boom" if i in errors else None, "violations": []},
                  open(os.path.join(d, f"{s}.verdict.json"), "w"))


def test_cal_plan_is_one_block_per_candidate_on_the_first_seeds():
    cfg, p = blocks_of("CAL")
    seeds = runner.seeds_of(cfg)
    assert [b["row"] for b in p["blocks"]] == cfg["queue"]["CAL"]["rows"] and not p["not_runnable"]
    assert all(b["arm"] == "CAL" and b["first"] == 0 and b["seeds"] == seeds[:10] for b in p["blocks"])
    assert all(b["release"] == runner.release_for(cfg, b["row"], "P") for b in p["blocks"])  # calibration on P


def test_s1_plan_alternates_arms_and_shares_seeds_as_preregistered():
    cfg, p = blocks_of("S1")
    seeds = runner.seeds_of(cfg)
    bl = p["blocks"]
    assert len(bl) == len(ROWS) * 2 * 5
    assert [b["arm"] for b in bl] == ["P", "F"] * (len(bl) // 2)  # ABAB in matrix order, so in start order
    assert [b["first"] for b in bl[:10]] == [0, 0, 10, 10, 20, 20, 30, 30, 40, 40]
    for row in ROWS:
        for arm in ("P", "F"):
            mine = [s for b in bl if (b["row"], b["arm"]) == (row, arm) for s in b["seeds"]]
            assert mine == seeds[:50]  # each (row, arm) runs seeds 0..49 once: no reuse within an arm
    assert {b["release"] for b in bl if b["row"] == "2058" and b["arm"] == "F"} == {runner.release_for(cfg, "2058", "F")}


def test_rows_not_passing_the_gate_are_not_planned_but_reported():
    cfg = cfg_for("CAL")
    gate = gate_for(cfg)
    gate["usable"].remove(runner.release_for(cfg, "2058", "P"))
    p = plan.blocks(cfg, gate, "CAL")
    assert "2058" in {r["row"] for r in p["not_runnable"]}
    assert all(b["row"] != "2058" for b in p["blocks"])
    assert "2058 not run" in plan.markdown(plan.status(cfg, p, "/nonexistent")).replace("#", "")


def test_resume_skips_done_blocks(tmp_path):
    cfg, p = blocks_of("S1")
    raw = str(tmp_path)
    write_block(raw, p["blocks"][0])
    write_block(raw, p["blocks"][3], errors=[4])  # 1 of 10 = void_fraction, not over it: accepted
    st = plan.status(cfg, p, raw)
    jobs = plan.job_matrix(p, st)
    assert {j["block"] for j in jobs} == set(range(len(p["blocks"]))) - {0, 3}
    assert st["totals"]["done"] == 2 and st["blocks"][3]["harness_errors"] == 1
    assert jobs[0] == {"block": 1, "row": "2058", "arm": "F", "release": p["blocks"][1]["release"],
                       "first": "0", "seeds": "10"}


@pytest.mark.parametrize("errors,missing", [((1, 2), ()), ((), (8, 9)), ((0,), (9,))])
def test_a_block_over_void_fraction_is_voided_and_rerun(tmp_path, errors, missing):
    cfg, p = blocks_of("S1")
    raw, blk = str(tmp_path), p["blocks"][2]
    write_block(raw, blk, errors=errors, missing=missing)
    st = plan.status(cfg, p, raw)
    assert st["blocks"][2]["state"] == "void_due"
    with pytest.raises(SystemExit, match="not voided yet"):
        plan.check_clean(st)  # the plan never schedules over results that still sit in the trial dir
    voided = plan.void_pass(cfg, p, raw)
    assert [v["block"] for v in voided] == [2] and voided[0]["moved_to"].startswith("void/2058-P-")
    st = plan.status(cfg, p, raw)
    assert st["blocks"][2]["state"] == "pending" and st["blocks"][2]["voids"] == 1
    assert st["totals"]["voided_blocks"] == 1 and 2 in {j["block"] for j in plan.job_matrix(p, st)}
    assert not os.listdir(os.path.join(raw, "2058", "P", blk["release"]))


def test_a_block_voided_past_the_rerun_cap_is_not_run(tmp_path, monkeypatch):
    cfg, p = blocks_of("CAL")
    raw, blk = str(tmp_path), p["blocks"][0]
    clock = iter(range(10))
    monkeypatch.setattr(runner.time, "time", lambda: next(clock))  # distinct void dirs without waiting
    for _ in range(runner.MAX_RERUNS + 1):
        write_block(raw, blk, errors=range(10))
        assert len(plan.void_pass(cfg, p, raw)) == 1
    st = plan.status(cfg, p, raw)
    assert st["blocks"][0]["state"] == "not_run" and st["blocks"][0]["voids"] == runner.MAX_RERUNS + 1
    assert 0 not in {j["block"] for j in plan.job_matrix(p, st)}
    assert st["totals"]["not_run"] == 1


def test_stray_trials_are_refused(tmp_path):
    cfg, p = blocks_of("CAL", seeds=2)
    raw = str(tmp_path)
    write_block(raw, {**p["blocks"][0], "seeds": runner.seeds_of(cfg)[:3]})  # seed 2 is outside the 2-seed plan
    st = plan.status(cfg, p, raw)
    assert [os.path.basename(s) for s in st["strays"]] == [f"{runner.seeds_of(cfg)[2]}{x}" for x in (".jsonl", ".verdict.json")]
    with pytest.raises(SystemExit, match="outside every planned block"):
        plan.check_clean(st)


def test_smoke_seeds_shrink_every_block():
    cfg, p = blocks_of("CAL", seeds=2)
    assert all(len(b["seeds"]) == 2 and b["first"] == 0 for b in p["blocks"])
    with pytest.raises(SystemExit, match="block size"):
        plan.load("CAL", 11, PREREG, RUN)


def test_merge_never_overwrites_and_unions_schedule_hashes(tmp_path):
    raw, a, b = (str(tmp_path / x) for x in ("raw", "a", "b"))
    for d, h in ((a, {"1": "x"}), (b, {"2": "y"})):
        os.makedirs(os.path.join(d, "2058", "P", "0.1.20"))
        runner.dump_json(os.path.join(d, "2058", "hashes.json"), h)
        open(os.path.join(d, "2058", "P", "0.1.20", f"{list(h)[0]}.jsonl"), "w").write("{}\n")
    assert plan.merge(a, raw) == 1 and plan.merge(b, raw) == 1 and plan.merge(a, raw) == 0  # identical: no-op
    assert runner.load_json(os.path.join(raw, "2058", "hashes.json")) == {"1": "x", "2": "y"}
    open(os.path.join(a, "2058", "P", "0.1.20", "1.jsonl"), "w").write("other\n")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        plan.merge(a, raw)
    runner.dump_json(os.path.join(b, "2058", "hashes.json"), {"1": "z"})
    with pytest.raises(SystemExit, match="schedule hash differs"):
        plan.merge(b, raw)


def test_collect_end_to_end(tmp_path):
    cfg, p = blocks_of("CAL")
    gate = tmp_path / "gate.json"
    gate.write_text(json.dumps(gate_for(cfg)))
    raw = tmp_path / "raw"
    arts = []
    for i, errs in ((0, ()), (1, (0, 1))):  # block 1 comes back with 2 harness errors
        art = tmp_path / f"trial-{i}"
        write_block(str(art / "raw"), p["blocks"][i], errors=errs)
        (art / "trial").mkdir()
        arts.append(str(art))
    (tmp_path / "empty").mkdir()  # a block that stopped before any trial uploads no raw/
    args = ["--raw", str(raw), "--gate", str(gate)]
    assert plan.main(["collect", "cal", *arts, str(tmp_path / "empty"), *args]) == 0
    summary = json.loads((raw / "CAL-campaign.json").read_text())
    assert summary["totals"] == {"done": 1, "pending": 9, "not_run": 0, "void_due": 0, "voided_blocks": 1}
    assert [v["block"] for v in summary["voided_now"]] == [1]
    out = tmp_path / "out"
    assert plan.main(["plan", "cal", "--github-output", str(out), *args]) == 0
    lines = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert lines["count"] == "9" and [j["block"] for j in json.loads(lines["matrix"])["include"]] == list(range(1, 10))


def test_campaign_blocks_call_trial_with_inputs_it_declares():
    wf = lambda n: yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", n), encoding="utf-8"))
    trial, campaign = wf("trial.yml"), wf("campaign.yml")
    on = trial[True]  # YAML 1.1 reads the key `on` as True
    declared = on["workflow_call"]["inputs"]
    block = campaign["jobs"]["block"]
    assert block["uses"] == "./.github/workflows/trial.yml"
    assert set(block["with"]) == set(declared) and set(on["workflow_dispatch"]["inputs"]) <= set(declared)
    assert all(f"matrix.{k}" in v for k, v in block["with"].items())
    trials = next(s for s in trial["jobs"]["trial"]["steps"] if s.get("name") == "Trials")
    assert "FIRST" in trials["env"] and "scripts/run-row.sh" in trials["run"]
    assert "push" not in campaign[True] and campaign["permissions"] == {"contents": "read"}


def test_quick_stage_is_one_row_two_seeds_per_arm_outside_results_raw(tmp_path):
    cfg, p = blocks_of("QUICK")
    assert [(b["row"], b["arm"], len(b["seeds"])) for b in p["blocks"]] == [("2058", "P", 2), ("2058", "F", 2)]
    assert plan.QUICK_RAW != runner.RAW and os.path.commonpath([plan.QUICK_RAW, runner.RAW]) != runner.RAW
    d = os.path.join(str(tmp_path), "2058", "P", p["blocks"][0]["release"])
    write_block(str(tmp_path), p["blocks"][0])
    json.dump({"harness_error": None, "violations": [{"clause": "I6a"}]},
              open(os.path.join(d, f"{p['blocks'][0]['seeds'][1]}.verdict.json"), "w"))
    st = plan.status(cfg, p, str(tmp_path))
    assert (st["blocks"][0]["flagged"], st["blocks"][0]["clauses"]) == (1, ["I6a"])
    md = plan.markdown(st)
    assert md.startswith("## Quick check") and "1 of 2 valid trials flagged (I6a)" in md
