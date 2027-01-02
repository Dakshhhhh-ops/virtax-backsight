"""Regenerate results/tables/*.md from results/raw, results/gate/gate.json and prereg/.

    python -m report.tables [--out results/tables]

Inputs (all optional except ground_truth.yaml; a missing input turns into an explicit reason, never a blank):
  prereg/ground_truth.yaml       every row
  prereg/s1.yaml                 {"rows": [...], "n": 50}: the S1 family committed after calibration
  results/gate/gate.json         matrix/gate.py output ("usable" / per-release "status")
  results/raw/<row>/<arm>/<release>/<seed>.verdict.json   one per checked trial:
      either {"violated": bool, "void": bool} or the runner's own {"harness_error": str|None, "violations": [...]}
      (matrix/runner.py). violated = the checker flagged the row's own clause; void = harness error (not valid).
      Arms: P, F (S1/S2), CAL (calibration, never counted in S1/S2).
  results/raw/void/<row>-<arm>-<release>-b<block>-<time>/   trials of voided blocks: their seeds are used up
  prereg/seeds.txt, prereg/s1_selection.yaml   the seed order and the top-up rule (matrix/seeds.py:top_up): each arm
      counts the first n valid seeds in file order; a trial that is not valid is replaced by the next unused seed.
  results/tables/mutation_score.json   tests/test_mutation.py output (checker self-test, not a campaign result)
Also fills README.md between <!-- results:begin --> and <!-- results:end -->.
Output is deterministic (no clocks), so CI can diff it against the committed tables.
"""
import argparse
import glob
import json
import os
import re

import yaml

from matrix.seeds import read_seeds, top_up
from stats.fisher import fisher_greater
from stats.holm import holm
from stats.intervals import wilson
from store.history import trial_dir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDIDATES = ["#2058", "#2051", "#2980", "#2447", "#1987", "#2726", "#2821", "#2979", "#3073", "#3140"]


def _yaml(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_gate(root):
    p = os.path.join(root, "results", "gate", "gate.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        g = json.load(f)
    return {r["release"]: r["status"] for r in g.get("releases", [])}


def verdict(v, clauses):
    """(void, violated) from either verdict form; clauses = the row's own clause ids."""
    if "violated" in v:
        return bool(v.get("void")), bool(v["violated"])
    return bool(v.get("harness_error")), any(x.get("clause") in clauses for x in v.get("violations") or [])


def clauses_of(r):
    return {c.strip() for c in str(r["clause"]).split(",")}


TRIAL_FILES = (".jsonl.gz", ".jsonl", ".env.json", ".verdict.json")


def _stems(d):
    """{seed: path of its verdict or None} for every trial with any file in d (a history without a verdict is a trial
    that never finished: not valid)."""
    out = {}
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        stem = next((f[:-len(x)] for x in TRIAL_FILES if f.endswith(x)), None)
        if stem is not None and stem.isdigit():
            out.setdefault(int(stem), None)
            if f.endswith(".verdict.json"):
                out[int(stem)] = os.path.join(d, f)
    return out


def outcomes(root, row, arm, release, clauses=()):
    """({seed: valid}, {seed: hit}) for one row/arm/release: the trial dir, plus the trials of its voided blocks (not
    valid; a seed that ran again in the trial dir keeps that later outcome)."""
    raw = os.path.join(root, "results", "raw")
    valid, hits = {}, {}
    prefix = f"{row.lstrip('#')}-{arm}-{release.lstrip('v')}-b"
    for d in sorted(glob.glob(os.path.join(raw, "void", "*"))):
        if os.path.basename(d).startswith(prefix):
            for seed in _stems(d):
                valid[seed] = False
    for seed, p in _stems(trial_dir(raw, row, arm, release)).items():
        if p is None:
            valid[seed] = False
            continue
        with open(p, encoding="utf-8") as f:
            void, hit = verdict(json.load(f), set(clauses))
        valid[seed], hits[seed] = not void, hit and not void
    return valid, hits


def counts(root, row, arm, release, clauses=(), n=None, step="S1"):
    """The arm under the top-up rule: {"x": hits among the counted trials, "n": counted valid trials, "complete",
    "exhausted", "reason", "used", "need"}. n defaults to the step's preregistered trials per arm."""
    sel = _yaml(os.path.join(root, "prereg", "s1_selection.yaml")) or {}
    if n is None:
        n = sel["calibration"]["trials_per_row"] if step == "CAL" else sel["S1"]["n_per_arm"]
    extra = int(sel["top_up"]["extra_seeds_max"][step])
    valid, hits = outcomes(root, row, arm, release, clauses)
    try:
        t = top_up(read_seeds(os.path.join(root, "prereg", "seeds.txt")), int(n), extra, valid)
    except ValueError as e:
        raise SystemExit(f"{trial_dir(os.path.join(root, 'results', 'raw'), row, arm, release)}: {e}") from None
    return {"x": sum(hits[s] for s in t["counted"]), "n": t["valid"], "need": int(n), "complete": t["complete"],
            "exhausted": t["exhausted"], "reason": t["reason"], "used": t["used"]}


def gate_reason(gate, r):
    if gate is None:
        return "not run (gate not yet run)"
    bad = [f"{rel} {gate.get(rel, 'missing')}" for rel in (r["P"], r["F"]) if gate.get(rel) != "usable"]
    return f"not runnable: gate {', '.join(bad)}" if bad else None


def select_s1(cal):
    """The pre-registered rule (prereg/s1_selection.yaml): top 4 by hits, ties by fixed order, 0/10 not eligible."""
    eligible = [c for c in CANDIDATES if cal.get(c, (0, 0))[0] > 0]
    return sorted(eligible, key=lambda c: (-cal[c][0], CANDIDATES.index(c)))[:4]


def tie_note(cal) -> str:
    """Why a tied candidate was left out: the rule breaks ties at the cut by the fixed candidate order."""
    pick = select_s1(cal)
    if len(pick) < 4:
        return ""
    cut = cal[pick[-1]][0]
    tied = [c for c in CANDIDATES if cal.get(c, (0, 0))[0] == cut]
    out = [c for c in tied if c not in pick]
    if not out:
        return ""
    return (f" (top 4 by hits; {len(tied)} tied at {cut}/{cal[pick[-1]][1]}, and the fixed candidate order in prereg/s1_selection.yaml "
            f"left out {', '.join(out)})")


def calibration_arms(root, gt):
    """Each candidate's CAL arm counts, and whether calibration is finished for the rule (every candidate complete or
    exhausted; an exhausted one counts with the hits it has)."""
    arms = {c: counts(root, c, "CAL", gt[c]["P"], clauses_of(gt[c]), step="CAL") for c in CANDIDATES + ["#2017/#2057"]}
    return arms, all(arms[c]["complete"] or arms[c]["exhausted"] for c in CANDIDATES)


def fmt_ci(x, n):
    lo, hi = wilson(x, n)
    return f"{x / n:.3f} [{lo:.3f}, {hi:.3f}]"


def build(root):
    gt = {r["row"]: r for r in _yaml(os.path.join(root, "prereg", "ground_truth.yaml"))["rows"]}
    s1 = _yaml(os.path.join(root, "prereg", "s1.yaml"))
    gate = load_gate(root)
    n1 = (s1 or {}).get("n", 50)
    s1_rows = (s1 or {}).get("rows", [])
    out = {}

    # calibration
    arms, done = calibration_arms(root, gt)
    cal = {c: (a["x"], a["n"]) for c, a in arms.items()}
    lines = ["# Calibration (10 valid P-arm trials per candidate; never counted in S1 or S2)", "",
             "| row | clause | P | hits / trials | note |", "|---|---|---|---|---|"]
    for c, a in arms.items():
        r, (x, n) = gt[c], cal[c]
        if a["used"] == 0 and c == "#2017/#2057":
            note = "not run: release-level row, no workload built (docs/limits.md); never counted"
        elif a["used"] == 0:
            note = gate_reason(gate, r) or "not run yet (calibration pending)"
        elif a["exhausted"]:
            note = a["reason"]
        elif not a["complete"]:
            note = f"in progress: {n} valid of {a['need']}"
        else:
            note = "release-level, own column" if c == "#2017/#2057" else ("not eligible (0 hits)" if x == 0 else "eligible")
        lines.append(f"| {c} | {r['clause']} | {r['P']} | {x}/{n} | {note} |")
    lines += ["", f"Rule applied to these counts: {', '.join(select_s1(cal)) or 'none eligible'}{tie_note(cal)}" if done
              else "Rule not applied yet: calibration incomplete."]
    if s1 is not None and done and select_s1(cal) != s1_rows:
        lines.append(f"WARNING: prereg/s1.yaml rows {s1_rows} differ from the rule's pick.")
    out["calibration.md"] = "\n".join(lines) + "\n"

    # S1 family: Holm over exactly the committed m rows; an unfinished row keeps its place with p = 1 (conservative)
    lines = ["# S1: P vs F, one-sided Fisher exact, Holm over the committed rows", ""]
    if s1 is None:
        lines.append("S1 rows not committed yet (prereg/s1.yaml absent): no S1 test has been run.")
    else:
        res, pv, why, fin = {}, {}, {}, {}
        for row in s1_rows:
            r = gt[row]
            P = counts(root, row, "P", r["P"], clauses_of(r), n=n1)
            F = counts(root, row, "F", r["F"], clauses_of(r), n=n1)
            res[row] = (P["x"], P["n"], F["x"], F["n"])
            fin[row] = all(t["complete"] or t["exhausted"] for t in (P, F))  # an exhausted arm is finished, p = 1
            why[row] = "; ".join(f"{a} {t['reason']}" for a, t in (("P", P), ("F", F)) if t["exhausted"]) or None
            pv[row] = fisher_greater(P["x"], n1, F["x"], n1) if (P["complete"] and F["complete"]) else 1.0
        h = holm(pv) if pv else {}
        lines += [f"m = {len(s1_rows)}, n = {n1} per arm, alpha = 0.05", "",
                  "| row | clause | P | F | x_P/n | x_F/n | p | Holm p | q (Wilson 95%) | result |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        k = f = f_trials = 0
        f_by = {}
        for row in s1_rows:
            r, (xp, np_, xf, nf) = gt[row], res[row]
            if np_ < n1 or nf < n1:
                reason = ((why[row] and f"{why[row]}; no test, p = 1 in Holm") or gate_reason(gate, r)
                          or f"running: {np_}/{n1} P, {nf}/{n1} F valid; no test yet")
                lines.append(f"| {row} | {r['clause']} | {r['P']} | {r['F']} | {xp}/{np_} | {xf}/{nf} | - | - | - | {reason} |")
                continue
            hit = h[row]["reject"]
            k += hit
            f += xf
            f_trials += n1
            f_by[row] = xf
            lines.append(f"| {row} | {r['clause']} | {r['P']} | {r['F']} | {xp}/{n1} | {xf}/{n1} | {pv[row]:.4g} | "
                         f"{h[row]['p_holm']:.4g} | {fmt_ci(xp, n1)} | {'detected' if hit else f'inconclusive at n={n1}'} |")
        done_rows = sum(fin[r] for r in s1_rows)
        lines += ["", (f"Headline: {k} of {len(s1_rows)} selected rows detected; {f} of {f_trials} F-arm trials of completed rows "
                   "flagged their row's clause" + (": " + ", ".join(f"{x} on {r}" for r, x in f_by.items() if x)
                                                  + f", 0 on the other {sum(1 for x in f_by.values() if not x)} rows." if f else "."))
                  if done_rows == len(s1_rows) else
                  f"Stage 1 running: {done_rows} of {len(s1_rows)} rows complete; no verdict until every row has {n1} valid trials per arm."]
    rl = gt["#2017/#2057"]
    P = counts(root, rl["row"], "P", rl["P"], clauses_of(rl), n=n1)
    F = counts(root, rl["row"], "F", rl["F"], clauses_of(rl), n=n1)
    xp, np_, xf, nf = P["x"], P["n"], F["x"], F["n"]
    lines += ["", "## Release-level row (own column, never counted in k)", ""]
    if P["complete"] and F["complete"]:
        lines.append(f"{rl['row']} ({rl['P']} vs {rl['F']}): {xp}/{n1} vs {xf}/{n1}, unadjusted p = {fisher_greater(xp, n1, xf, n1):.4g}")
    else:
        rl_why = "; ".join(f"{a} {t['reason']}" for a, t in (("P", P), ("F", F)) if t["exhausted"])
        none = "not run: no workload built (docs/limits.md)" if P["used"] == 0 and F["used"] == 0 else f"running: {np_}/{n1} P, {nf}/{n1} F valid"
        lines.append(f"{rl['row']}: {rl_why or gate_reason(gate, rl) or none}")
    out["s1.md"] = "\n".join(lines) + "\n"
    out["headline.md"] = headline(gt, s1, s1_rows, n1, res if s1 is not None else {}, h if s1 is not None else {}, cal, api_erred())
    trials = sum(n for _, n in cal.values()) + sum(v[1] + v[3] for v in (res.values() if s1 is not None else [])) + np_ + nf

    # every ground-truth row with its status
    lines = ["# Ground-truth rows and their status", "",
             "| row | clause | P | F | where | status |", "|---|---|---|---|---|---|"]
    for row, r in gt.items():
        if r["where"] == "rig":
            st = "not run: needs 2-worker rig"
        elif gate_reason(gate, r):
            st = gate_reason(gate, r)
        elif row in s1_rows:
            st = "S1 (see s1.md)"
        elif row == "#2017/#2057":
            st = "release-level (see s1.md)"
        elif s1 is not None:
            st = f"not selected for S1 (calibration {cal[row][0]}/{cal[row][1]}); S2 not run"
        else:
            st = gate_reason(gate, r) or "not run yet (calibration pending)"
        lines.append(f"| {row} | {r['clause']} | {r['P']} | {r['F']} | {r['where']} | {st} |")
    out["rows.md"] = "\n".join(lines) + "\n"
    out[README] = results_block(root, out, trials, gate)
    return out


README = "README.md"
HEAD_BEGIN, HEAD_END = "<!-- headline:begin -->", "<!-- headline:end -->"


def api_erred(path=None):
    """{(row, arm): trials whose API answered something other than ok} from the committed results/tables/baseline.md,
    which report.baseline writes from the full histories (the recheck workflow); {} when it is not there."""
    path = path or os.path.join(ROOT, "results", "tables", "baseline.md")
    if not os.path.exists(path):
        return {}
    out = {}
    for line in open(path, encoding="utf-8"):
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) == 8 and c[0].startswith("#") and c[5].isdigit():
            out[(c[0], c[2])] = int(c[5])
    return out


def headline(gt, s1, s1_rows, n1, res, h, cal, api=None):
    """The README's first table: each S1 row's bug, how often it was flagged on the release that has it and on the
    release that fixed it, and the preregistered test's verdict; then calibration in one line."""
    lines = ["# What Backsight found", ""]
    if s1 is None:
        lines.append("Stage 1 rows are not committed yet (`prereg/s1.yaml`): no P-vs-F test has run.")
    else:
        lines += [f"Stage 1: each row is a real virtax bug, run {n1} times on the release that has it (P) and {n1} times on "
                  "the release that fixed it (F), fresh runner per block of 10. The bug's own clause must fire "
                  "significantly more often on P (one-sided Fisher exact, Holm over the rows, alpha 0.05, all fixed in "
                  "`prereg/` before the first trial).", "",
                  "| virtax bug | clause | flagged on P | flagged on F | Holm p | verdict | API already erred on P |",
                  "|---|---|---|---|---|---|---|"]
        for row in s1_rows:
            r, (xp, np_, xf, nf) = gt[row], res[row]
            bug = f"[{row}]({r['url']}) {r['title']}"
            if np_ < n1 or nf < n1:
                lines.append(f"| {bug} | {r['clause']} | {xp}/{np_} | {xf}/{nf} | - | running | - |")
            else:
                v = "**detected**" if h[row]["reject"] else ("fires on the fixed release too" if xf else "not detected")
                e = (api or {}).get((row, "P"))
                lines.append(f"| {bug} | {r['clause']} {r['P']} vs {r['F']} | {xp}/{n1} | {xf}/{n1} | {h[row]['p_holm']:.2g} | {v} "
                             f"| {'-' if e is None else f'{e}/{np_}'} |")
    if api:
        lines += ["", "Last column: P trials in which some virtax answer was already an error or a timeout, so a client "
                  "checking only the API would have seen trouble; in the others only Backsight saw the bug "
                  "([API baseline](baseline.md))."]
    caught = [c for c in CANDIDATES if cal.get(c, (0, 0))[0] > 0]
    lines += ["", f"Calibration (10 trials per bug on its P release): {len(caught)} of {len(CANDIDATES)} candidate bugs "
              f"flagged at least once ([table](calibration.md))."]  # relative to results/tables/; rebase() for the README
    return "\n".join(lines) + "\n"

BEGIN, END = "<!-- results:begin -->", "<!-- results:end -->"


def _body(md):
    """A table file without its '# title' line, its headings pushed down two levels for the README."""
    lines = md.rstrip("\n").split("\n")[1:]
    return "\n".join("##" + l if re.match(r"#+ ", l) else l for l in lines).strip("\n")


def results_block(root, tables, trials, gate):
    """The README's Results section body, made only from the generated tables and committed result files."""
    out = ["_Generated by `python -m report.tables` from `results/`; do not edit by hand._", ""]
    if gate is None:
        out.append("Release gate: `results/gate/gate.json` is not committed yet.")
    else:
        use = sorted(r for r, st in gate.items() if st == "usable")
        out.append(f"Release gate (`results/gate/gate.json`): {len(use)} of {len(gate)} releases usable"
                   + (f"; not usable: {', '.join(sorted(r for r in gate if r not in use))}." if len(use) < len(gate) else "."))
    out.append("")
    if trials == 0:
        out += ["**No campaign results yet.** No calibration, S1 or release-level trial has been recorded under "
                "`results/raw/`, so no detection claim is made.", ""]
    else:
        out += [f"Campaign trials recorded (valid, all arms): {trials}.", "", "### S1", "", _body(tables["s1.md"]), "",
                "### Calibration", "", _body(tables["calibration.md"]), ""]
    ms = os.path.join(root, "results", "tables", "mutation_score.json")
    if os.path.exists(ms):
        with open(ms, encoding="utf-8") as f:
            m = json.load(f)
        k, e = m["killing"], m["equivalent"]
        out.append(f"Checker self-test, not a campaign result: {k['caught_right_clause']}/{k['applied']} "
                   f"killing-mutant histories flagged under the mutant's own clause ({len(k['per_mutant'])} classes), "
                   f"{e['flagged']}/{e['applied']} equivalent-mutant histories flagged ({len(e['per_mutant'])} classes). "
                   f"Source: {m['source']}. See `results/tables/mutation_score.json`.")
        out.append("")
    mr = os.path.join(root, "results", "tables", "mutation_real.json")
    if os.path.exists(mr):  # written by the recheck workflow from the full histories (report/mutation_real.py)
        with open(mr, encoding="utf-8") as f:
            m = json.load(f)
        kill, eq = m["killing"].values(), m["equivalent"].values()
        out.append(f"The same mutators on {m['source']}: "
                   f"{sum(x['caught'] for x in kill)}/{sum(x['applied'] for x in kill)} killing-mutant histories caught "
                   f"under their own clause, {sum(x['flagged'] for x in eq)}/{sum(x['applied'] for x in eq)} equivalent "
                   "ones flagged. See [`results/tables/mutation_real.md`](results/tables/mutation_real.md).")
        out.append("")
    out.append("Every ground-truth row and why it has or has not run: [`results/tables/rows.md`](results/tables/rows.md).")
    return "\n".join(out) + "\n"


def rebase(md, prefix="results/tables/"):
    """A results/tables/ file's relative links, made relative to the repository root (for the README)."""
    return re.sub(r"\]\((?![a-z]+:|[/#])([^)]+)\)", lambda m: f"]({prefix}{m.group(1)})", md)


def fill_readme(text, block, head=None):
    for b, e, body in ((BEGIN, END, block), (HEAD_BEGIN, HEAD_END, head)):
        if body is None:
            continue
        i, j = text.find(b), text.find(e)
        if i < 0 or j < i:
            raise SystemExit(f"README.md lacks {b} ... {e}")
        text = text[:i + len(b)] + "\n" + body + text[j:]
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--out", default=None)
    ap.add_argument("--readme-out", default=None, help="where the filled README goes (default: README.md in place)")
    a = ap.parse_args()
    dest = a.out or os.path.join(a.root, "results", "tables")
    os.makedirs(dest, exist_ok=True)
    tables = build(a.root)
    block = tables.pop(README)
    for name, text in tables.items():
        with open(os.path.join(dest, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    with open(os.path.join(a.root, README), encoding="utf-8") as f:
        readme = fill_readme(f.read(), block, rebase("\n".join(tables["headline.md"].split("\n")[2:])))  # without its title
    with open(a.readme_out or os.path.join(a.root, README), "w", encoding="utf-8", newline="\n") as f:
        f.write(readme)


if __name__ == "__main__":
    main()
