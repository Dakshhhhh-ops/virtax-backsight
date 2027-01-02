"""Every number the film shows or says, read from the repo. Writes video/data/facts.json.

python video/facts.py            (from the repo root)

Stage 1 numbers come from results/tables/s1.md at build time; while a row still reads "running" the
film shows a labelled placeholder for it. The scene-1 replay and the I5 visual read the local, gitignored
calibration histories of run 53165732850 (results/raw/3073/CAL/0.1.27/).
"""
import gzip, json, re, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUN = "53165732850"
CAL = ROOT / "results/raw/3073/CAL/0.1.27"
OUT = ROOT / "video/data/facts.json"


def load(p):
    return [json.loads(l) for l in gzip.open(p, "rt")]


def mutation():
    m = json.loads((ROOT / "results/tables/mutation_score.json").read_text())
    k, e = m["killing"], m["equivalent"]
    return {"killing_caught": k["caught_right_clause"], "killing_applied": k["applied"],
            "killing_classes": len(k["per_mutant"]), "equiv_flagged": e["flagged"],
            "equiv_applied": e["applied"], "equiv_classes": len(e["per_mutant"])}


def s1():
    rows = []
    for line in (ROOT / "results/tables/headline.md").read_text().splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) == 6 and c[0].startswith("[#"):
            rows.append({"bug": re.match(r"\[(#[\d/#]+)\]", c[0]).group(1), "title": c[0].split(") ", 1)[-1],
                         "clause": c[1], "p": c[2], "f": c[3], "holm_p": c[4], "verdict": c[5]})
    return {"rows": rows, "final": all(r["verdict"] not in ("running", "not built") for r in rows)}


def worst_clock_trial():
    """The calibration trial with the largest I1b offset, its copies and its shared draws."""
    best = None
    for vp in CAL.glob("*.verdict.json"):
        v = json.loads(vp.read_text())["violations"]
        for x in v:
            if x["clause"] == "I1b":
                off = float(re.search(r"off by ([\d.]+) s", x["detail"]).group(1))
                if not best or off > best[0]:
                    best = (off, vp.name.split(".")[0], x["record_ids"][0], v)
    off, seed, rid, v = best
    recs = load(CAL / f"{seed}.jsonl.gz")
    env = json.loads((CAL / f"{seed}.env.json").read_text())
    assert RUN in json.dumps(env["command"]), "trial is not from run " + RUN
    byid = {r["id"]: r for r in recs}
    bad = byid[rid]
    ops = [r for r in recs if r["src"] == "driver" and r["op"] in ("create", "capture", "start_from_point")]
    # clock samples of the worst copy after the harness's settled mark: guest real minus host receive time
    settled = next(r["rt"] for r in recs if r.get("kind") == "settled")
    clock = [(r["host_rt"], r["real"] / 1e9 - r["host_rt"]) for r in recs
             if r.get("kind") == "clock" and r["machine"] == bad["machine"] and r["rt"] >= settled]
    i5 = [x for x in v if x["clause"] == "I5"]
    # random draws that more than one machine produced: per machine, in its own seq order
    draws = [r for r in recs if r.get("kind") == "entropy_draw"]
    owners = {}
    for r in draws:
        owners.setdefault(r["sample"], set()).add(r["machine"])
    shared = [s for s, m in owners.items() if len(m) > 1]
    src = next(r["machine"] for r in ops if r["op"] == "capture")
    lanes = [{"machine": m, "source": m == src,
              "draws": [{"seq": r["seq"], "sample": r["sample"], "mono": r["mono"]}
                        for r in draws if r["machine"] == m and r["sample"] in shared]}
             for m in [src] + sorted({r["machine"] for r in draws} - {src})]
    # a real stretch of the history for the record stream (S2): from the first copy's start ack on
    i0 = next(i for i, r in enumerate(recs) if r["src"] == "driver" and r["op"] == "start_from_point")
    keep = ("src", "kind", "op", "machine", "lineage", "seq", "state", "status", "point", "mono", "real", "sample")
    stream = [json.dumps({k: r[k] for k in keep if k in r and r[k] is not None}, separators=(",", ":"))
              for r in recs[i0 - 20:i0 + 60]]
    return {"i5_lanes": lanes, "stream": stream, "i5_shared_samples": shared,
            "seed": seed, "run": RUN, "release": "0.1.27", "row": "3073",
            "point": next(r["point"] for r in ops if r["op"] == "capture"),
            "worst_offset_s": off, "worst_record": rid, "machine": bad["machine"], "lineage": bad["lineage"],
            "clock_after_settle": [[round(t - settled, 3), round(d, 6)] for t, d in clock[::50]],
            "ops": [{"op": r["op"], "machine": r["machine"], "lineage": r["args"].get("lineage"),
                     "point": r["point"], "t_req": r["t_req"], "t_ack": r["t_ack"]} for r in ops],
            "i5_violations": len(i5), "i5_example": i5[0]["detail"] if i5 else None,
            "copies": sum(r["op"] == "start_from_point" for r in ops)}


def changelog():
    """The two incomplete fixes, as the calibration review states them (numbers only)."""
    t = (ROOT / "prereg/CHANGELOG.md").read_text()
    secs = t.split("\n## ")
    top = " ".join(next(x for x in secs if "calibration review of I5" in x.splitlines()[0]).split())  # unwrap lines
    g = lambda pat: re.search(pat, top).group(1)
    return {"i5_copies_shared": g(r"On 0\.1\.27, (\d+) of \d+ copies"),
            "i5_copies_total": g(r"On 0\.1\.27, \d+ of (\d+) copies"),
            "i5_trials": g(r"\((\d+ of \d+) trials\)"),
            "i5_run_len": g(r"drew (\d+ to \d+) consecutive draws"),
            "i5_span_ms": g(r"spanning up to (\d+) ms"),
            "i5_after_ack": g(r"(\d+ of the \d+) shared draws reached"),
            "i1b_restored_ms": g(r"started from a point (\d+ to \d+) ms"),
            "i1b_created_ms": g(r"created machines lag (\d+ to \d+) ms"),
            "i1b_jitter_ms": g(r"more than ([\d.]+) ms from"),
            "i1b_corr": g(r"correlation ([\d.]+) over (?:\d+) copies"),
            "verdicts_reproduce": g(r"all (\d+) calibration\s+verdicts reproduce"),
            "recheck_histories": re.search(r"verified all (\d+) published histories", " ".join(t.split())).group(1),
            "recheck_run": re.search(r"recheck workflow \(run (\d+)\) verified", " ".join(t.split())).group(1)}


def baseline():
    """results/tables/baseline.md: virtax's own API answers beside Backsight's verdict, per trial."""
    t = (ROOT / "results/tables/baseline.md").read_text()
    rows = []
    for line in t.splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) == 8 and c[0].startswith("#"):
            rows.append({"row": c[0], "clause": c[1], "arm": c[2], "release": c[3], "valid": int(c[4]),
                         "api_error": int(c[5]), "flagged": int(c[6]), "silent": int(c[7])})
    flat = " ".join(t.split())
    m = re.search(r"(\d+) trials flagged, (\d+) of them while every API answer was ok; for (\d+) of the (\d+) bugs flagged", flat)
    total, silent, bugs_silent, bugs = map(int, m.groups())
    flagged = [r for r in rows if r["flagged"] and r["arm"] != "F"]  # the releases that have the bug
    assert sum(r["flagged"] for r in flagged) == total and sum(r["silent"] for r in flagged) == silent
    m2 = re.search(r"Without (#\d+), whose fixed release fires too: (\d+) of (\d+) flagged trials silent", flat)
    # the bug the baseline names: the detected Stage 1 row where the API reported no error at all
    hero = next(r for r in rows if r["arm"] == "P" and r["flagged"] == r["valid"] and r["api_error"] == 0)
    return {"rows": flagged, "hero": hero, "flagged": total, "wo_row": m2.group(1), "wo_silent": int(m2.group(2)), "wo_flagged": int(m2.group(3)), "silent": silent, "bugs_all_silent": bugs_silent, "bugs_flagged": bugs}


def s1_sentence(s1t):
    """One narration sentence for the Stage 1 result, from results/tables/s1.md."""
    t = " ".join((ROOT / "results/tables/s1.md").read_text().split())
    m = re.search(r"Headline: (\d+) of (\d+) selected rows detected", t)
    k, n = map(int, m.groups())
    if not s1t["final"]:
        return {"final": False, "k": k, "n": n,
                "caption": "Stage 1 is still running on GitHub runners; this table fills in as each block lands."}
    return {"final": True, "k": k, "n": n, "caption": f"Stage 1: {k} of {n} bugs detected, after Holm."}


def viewer_samples():
    """The live viewer samples the captures open (shots.json): row, arm, release, seed, violation index."""
    out = {}
    for sh in json.loads((ROOT / "video/shots.json").read_text())["shots"]:
        for st in sh["steps"]:
            m = re.search(r"viewer\.html#s=real-(\d+)-(\w+)-([\d.]+)-(\d+)(?:&x=(\d+))?", st.get("goto", ""))
            if m:
                row, arm, rel, seed, x = m.groups()
                assert (ROOT / f"results/samples/{row}-{arm}-{rel}-{seed}.jsonl.gz").exists() or \
                    (ROOT / f"results/raw/{row}/{arm}/{rel}/{seed}.jsonl.gz").exists(), "no such sample " + m.group(0)
                v = json.loads((ROOT / f"results/samples/{row}-{arm}-{rel}-{seed}.verdict.json").read_text())["violations"]
                out[sh["id"]] = {"row": "#" + row, "arm": arm, "release": rel, "seed": seed, "x": int(x or 0),
                                 "clause": v[int(x or 0)]["clause"]}
    return out


if __name__ == "__main__":
    facts = {"mutation": mutation(), "s1": s1(), "changelog": changelog(), "replay": worst_clock_trial(),
             "baseline": baseline(), "viewer": viewer_samples()}
    facts["s1_sentence"] = s1_sentence(facts["s1"])
    # self-check: the film's two headline claims still match the repo
    assert facts["mutation"]["killing_caught"] == facts["mutation"]["killing_applied"]
    assert abs(facts["replay"]["worst_offset_s"] - 0.3) < 0.05
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(facts, indent=1))
    print(json.dumps({k: v for k, v in facts.items() if k != "replay"}, indent=1))
    print("replay:", {k: facts["replay"][k] for k in ("seed", "worst_offset_s", "machine", "copies", "i5_violations")})
