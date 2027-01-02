"""The mutation test again, on real virtax recordings instead of reference-model histories.

tests/test_mutation.py scores the checker on histories from tests/reference_model.py. Here the same mutators
(tests/mutants.py: 20 killing, 12 equivalent) are applied to real campaign histories that the checker judged clean:
Stage 1 fixed-release (F) trials with no violation of any clause. Each base gets every mutator once per draw; a killing
mutant must be reported under its own clause, an equivalent one must not be reported at all. A mutator with no target
in a base (it returns None) is not applied; a mutator that raises on real data is counted as such, never hidden.

    python -m report.mutation_real [--per-arm K] [--draws D] [--rows ROW...]    writes results/tables/mutation_real.{json,md}

Needs the histories (release campaign-s1 extracted into results/raw, as .github/workflows/recheck.yml does). Thresholds
are each base's env stamp `params` (what its verdict was computed with). Deterministic: bases sorted by seed, the rng
seeded from (seed, draw).
"""
import argparse
import glob
import json
import os
import random
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import checker  # noqa: E402
from mutants import EQUIVALENT, KILLING  # noqa: E402
from report import tables as T  # noqa: E402
from store import history as H  # noqa: E402

XPARAMS = H.exploratory_params()


def judge(h, env, p):
    """Stage 1 clauses and the exploratory ones (I6d), as tests/test_mutation.py judges reference-model histories."""
    return checker.check(h, env, p) + checker.check_exploratory(h, env, p, XPARAMS)

OUT = os.path.join(ROOT, "results", "tables", "mutation_real")


def bases(root: str, per_arm: int, only=None) -> list[tuple[str, str]]:
    """(row, path) of the first `per_arm` clean F-arm histories of every Stage 1 row, by seed."""
    gt = {r["row"]: r for r in T._yaml(os.path.join(root, "prereg", "ground_truth.yaml"))["rows"]}
    rows = (T._yaml(os.path.join(root, "prereg", "s1.yaml")) or {}).get("rows", [])
    out = []
    for row in rows:
        if only and row not in only:
            continue
        d = os.path.join(root, "results", "raw", row.lstrip("#"), "F", str(gt[row]["F"]))
        picked = 0
        for v in sorted(glob.glob(os.path.join(d, "*.verdict.json")), key=lambda p: int(os.path.basename(p).split(".")[0])):
            with open(v, encoding="utf-8") as f:
                verdict = json.load(f)
            if verdict.get("harness_error") or verdict.get("violations"):
                continue
            h = H.stored(v[: -len(".verdict.json")] + H.PLAIN)
            if h is None:
                raise SystemExit(f"{v}: no history beside it; extract release campaign-s1 first")
            out.append((row, h))
            picked += 1
            if picked == per_arm:
                break
    return out


def run(root: str, per_arm: int, draws: int, only=None) -> dict:
    kill = {n: {"clause": c, "applied": 0, "caught": 0, "raised": 0, "other": {}} for n, (_, c) in KILLING.items()}
    equiv = {n: {"applied": 0, "flagged": 0, "raised": 0, "clauses": {}} for n in EQUIVALENT}
    misses, raised, used, flagged = [], [], [], []
    for row, path in bases(root, per_arm, only):
        h, env = H.fix_lineage(H.read_history(path)), H.read_env(path)
        p = env["params"]
        if checker.check(h, env, p):
            raise SystemExit(f"{path}: its committed verdict is clean but the checker flags it now")
        seed = int(os.path.basename(H.stem(path)))
        x = checker.check_exploratory(h, env, p, XPARAMS)
        if x:  # a real exploratory hit is a finding to report, not a base to mutate
            flagged.append({"row": row, "seed": seed, "clauses": sorted({v["clause"] for v in x})})
            continue
        used.append({"row": row, "seed": seed, "records": len(h)})
        for d in range(draws):
            rng = random.Random(seed * 7919 + d)
            for name, fn in list(KILLING.items()) + list(EQUIVALENT.items()):
                want = fn[1] if isinstance(fn, tuple) else None
                f = fn[0] if isinstance(fn, tuple) else fn
                slot = kill[name] if want else equiv[name]
                try:
                    m = f(h, env, p, rng)
                except Exception:  # a mutator that cannot handle real data is reported, not skipped silently
                    slot["raised"] += 1
                    raised.append({"mutator": name, "row": row, "seed": seed, "error": traceback.format_exc(limit=1).strip().splitlines()[-1]})
                    continue
                if m is None:
                    continue
                got = {v["clause"] for v in judge(m[0], m[1], p)}
                slot["applied"] += 1
                if want:
                    if want in got:
                        slot["caught"] += 1
                    else:
                        misses.append({"mutator": name, "clause": want, "row": row, "seed": seed, "draw": d, "got": sorted(got)})
                    for c in got - {want}:
                        slot["other"][c] = slot["other"].get(c, 0) + 1
                elif got:
                    slot["flagged"] += 1
                    misses.append({"mutator": name, "clause": None, "row": row, "seed": seed, "draw": d, "got": sorted(got)})
                    for c in got:
                        slot["clauses"][c] = slot["clauses"].get(c, 0) + 1
    return {"source": "real virtax recordings: clean Stage 1 F-arm histories (release campaign-s1)",
            "per_arm": per_arm, "draws": draws, "bases": used, "killing": kill, "equivalent": equiv,
            "misses": misses, "raised": raised, "exploratory_hits_on_bases": flagged}


# why a mutator misses on these bases, where that is known; a miss not named here is unexplained
MISS_REASON = {
    "M13": "the Stage 1 recordings carry no API size for the probe disk, which I6b's size check compares the guest's "
           "against: the driver records it at create only since 2 January (driver/driver.py, `disk_bytes`)",
}


def markdown(r: dict) -> str:
    k_app = sum(x["applied"] for x in r["killing"].values())
    k_hit = sum(x["caught"] for x in r["killing"].values())
    e_app = sum(x["applied"] for x in r["equivalent"].values())
    e_flag = sum(x["flagged"] for x in r["equivalent"].values())
    rows = sorted({b["row"] for b in r["bases"]})
    lines = ["# Mutation score on real virtax recordings", "",
             f"Base histories: {len(r['bases'])} clean Stage 1 F-arm trials ({', '.join(rows)}; up to {r['per_arm']} per row, "
             f"{min(b['records'] for b in r['bases'])} to {max(b['records'] for b in r['bases'])} records each), "
             f"{r['draws']} draws of every mutator per base. The mutators are tests/mutants.py's; "
             "[mutation_score.json](mutation_score.json) is the same test on reference-model histories. "
             "Judged by the Stage 1 clauses and the exploratory ones (I6d, prereg/exploratory.yaml). Generated by `python -m report.mutation_real`.", "",
             f"Killing mutants caught under their own clause: **{k_hit}/{k_app}**. Equivalent mutants flagged: **{e_flag}/{e_app}**.", "",
             "| mutator | clause | applied | caught under its clause | other clauses seen | raised on real data |",
             "|---|---|---|---|---|---|"]
    # by number (M1, M2, ... M24): the JSON sorts its keys as text
    for n, x in sorted(r["killing"].items(), key=lambda kv: (len(kv[0]), kv[0])):
        other = ", ".join(f"{c} {k}" for c, k in sorted(x["other"].items())) or "-"
        lines.append(f"| {n} | {x['clause']} | {x['applied']} | {x['caught']} | {other} | {x['raised']} |")
    lines += ["", "| equivalent mutator | applied | flagged | clauses | raised on real data |", "|---|---|---|---|---|"]
    for n, x in sorted(r["equivalent"].items()):
        cl = ", ".join(f"{c} {k}" for c, k in sorted(x["clauses"].items())) or "-"
        lines.append(f"| {n} | {x['applied']} | {x['flagged']} | {cl} | {x['raised']} |")
    none = [n for n, x in {**r["killing"], **r["equivalent"]}.items() if not x["applied"]]
    if none:
        lines += ["", f"No target in any base (the workloads do not exercise it): {', '.join(none)}."]
    if r["misses"]:
        per = {}
        for m in r["misses"]:
            per[m["mutator"]] = per.get(m["mutator"], 0) + 1
        lines += ["", "Why each mutator misses:"]
        lines += [f"- {n} ({k} misses): {MISS_REASON.get(n, 'not explained')}" for n, k in sorted(per.items())]
        lines += ["", f"Misses ({len(r['misses'])}; first 20, full list in mutation_real.json):"]
        lines += [f"- {m['mutator']} on {m['row']} seed {m['seed']} draw {m['draw']}: expected "
                  f"{m['clause'] or 'nothing'}, got {', '.join(m['got']) or 'nothing'}" for m in r["misses"][:20]]
    if r.get("exploratory_hits_on_bases"):
        lines += ["", "Real bases the exploratory clauses flag, so not mutated (findings, not mutants):"]
        lines += [f"- {x['row']} seed {x['seed']}: {', '.join(x['clauses'])}" for x in r["exploratory_hits_on_bases"]]
    if r["raised"]:
        lines += ["", f"Raised on real data ({len(r['raised'])}; first 10):"]
        lines += [f"- {x['mutator']} on {x['row']} seed {x['seed']}: {x['error']}" for x in r["raised"][:10]]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--per-arm", type=int, default=10)
    ap.add_argument("--draws", type=int, default=3)
    ap.add_argument("--rows", nargs="*", help="only these Stage 1 rows (e.g. '#2051'); default all")
    a = ap.parse_args(argv)
    r = run(ROOT, a.per_arm, a.draws, set(a.rows) if a.rows else None)
    if not r["bases"]:
        raise SystemExit("no clean Stage 1 F-arm history here")
    with open(OUT + ".json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(r, f, indent=1, sort_keys=True)
    with open(OUT + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write(markdown(r))
    print(markdown(r).split("\n\n")[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
