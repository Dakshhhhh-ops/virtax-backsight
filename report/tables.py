"""Regenerate results/tables/*.md from results/raw, results/gate/gate.json and prereg/.

    python -m report.tables [--out results/tables]

Inputs (all optional except ground_truth.yaml; a missing input turns into an explicit reason, never a blank):
  prereg/ground_truth.yaml       every row
  prereg/s1.yaml                 {"rows": [...], "n": 50}: the S1 family committed after calibration
  results/gate/gate.json         matrix/gate.py output ("usable" / per-release "status")
  results/raw/<row>/<arm>/<release>/<seed>.verdict.json   one per checked trial:
      either {"violated": bool, "void": bool} or the runner's own {"harness_error": str|None, "violations": [...]}
      (matrix/runner.py). violated = the checker flagged the row's own clause; void = harness error (excluded).
      Arms: P, F (S1/S2), CAL (calibration, never counted in S1/S2).
  results/tables/mutation_score.json   tests/test_mutation.py output (checker self-test, not a campaign result)
Also fills README.md between <!-- results:begin --> and <!-- results:end -->.
Output is deterministic (no clocks), so CI can diff it against the committed tables.
"""
import argparse
import glob
import json
import os

import yaml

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


def counts(root, row, arm, release, clauses=()):
    """(violations, valid trials) for one row/arm/release; void trials are excluded."""
    x = n = 0
    for p in sorted(glob.glob(os.path.join(trial_dir(os.path.join(root, "results", "raw"), row, arm, release), "*.verdict.json"))):
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
        void, hit = verdict(v, set(clauses))
        if void:
            continue
        n += 1
        x += hit
    return x, n


def gate_reason(gate, r):
    if gate is None:
        return "not run (gate not yet run)"
    bad = [f"{rel} {gate.get(rel, 'missing')}" for rel in (r["P"], r["F"]) if gate.get(rel) != "usable"]
    return f"not runnable: gate {', '.join(bad)}" if bad else None


def select_s1(cal):
    """The pre-registered rule (prereg/s1_selection.yaml): top 4 by hits, ties by fixed order, 0/10 not eligible."""
    eligible = [c for c in CANDIDATES if cal.get(c, (0, 0))[0] > 0]
    return sorted(eligible, key=lambda c: (-cal[c][0], CANDIDATES.index(c)))[:4]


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
    cal = {c: counts(root, c, "CAL", gt[c]["P"], clauses_of(gt[c])) for c in CANDIDATES + ["#2017/#2057"]}
    lines = ["# Calibration (10 P-arm trials per candidate; never counted in S1 or S2)", "",
             "| row | clause | P | hits / trials | note |", "|---|---|---|---|---|"]
    for c, (x, n) in cal.items():
        r = gt[c]
        if n == 0:
            note = gate_reason(gate, r) or "not run (budget)"
        else:
            note = "release-level, own column" if c == "#2017/#2057" else ("not eligible (0 hits)" if x == 0 else "eligible")
        lines.append(f"| {c} | {r['clause']} | {r['P']} | {x}/{n} | {note} |")
    done = all(cal[c][1] > 0 for c in CANDIDATES)
    lines += ["", f"Rule applied to these counts: {', '.join(select_s1(cal)) or 'none eligible'}" if done
              else "Rule not applied yet: calibration incomplete."]
    if s1 is not None and done and select_s1(cal) != s1_rows:
        lines.append(f"WARNING: prereg/s1.yaml rows {s1_rows} differ from the rule's pick.")
    out["calibration.md"] = "\n".join(lines) + "\n"

    # S1 family: Holm over exactly the committed m rows; an unfinished row keeps its place with p = 1 (conservative)
    lines = ["# S1: P vs F, one-sided Fisher exact, Holm over the committed rows", ""]
    if s1 is None:
        lines.append("S1 rows not committed yet (prereg/s1.yaml absent): no S1 test has been run.")
    else:
        res, pv = {}, {}
        for row in s1_rows:
            r = gt[row]
            xp, np_ = counts(root, row, "P", r["P"], clauses_of(r))
            xf, nf = counts(root, row, "F", r["F"], clauses_of(r))
            res[row] = (xp, np_, xf, nf)
            pv[row] = fisher_greater(xp, n1, xf, n1) if (np_ >= n1 and nf >= n1) else 1.0
        h = holm(pv) if pv else {}
        lines += [f"m = {len(s1_rows)}, n = {n1} per arm, alpha = 0.05", "",
                  "| row | clause | P | F | x_P/n | x_F/n | p | Holm p | q (Wilson 95%) | result |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        k = f = f_trials = 0
        for row in s1_rows:
            r, (xp, np_, xf, nf) = gt[row], res[row]
            if np_ < n1 or nf < n1:
                reason = gate_reason(gate, r) or f"not run (budget): {np_}/{n1} P, {nf}/{n1} F done; no test"
                lines.append(f"| {row} | {r['clause']} | {r['P']} | {r['F']} | {xp}/{np_} | {xf}/{nf} | - | - | - | {reason} |")
                continue
            hit = h[row]["reject"]
            k += hit
            f += xf
            f_trials += n1
            lines.append(f"| {row} | {r['clause']} | {r['P']} | {r['F']} | {xp}/{n1} | {xf}/{n1} | {pv[row]:.4g} | "
                         f"{h[row]['p_holm']:.4g} | {fmt_ci(xp, n1)} | {'detected' if hit else f'inconclusive at n={n1}'} |")
        lines += ["", f"Headline: {k} of {len(s1_rows)} selected rows detected; {f} violations in {f_trials} F-arm trials of completed rows."]
    rl = gt["#2017/#2057"]
    xp, np_ = counts(root, rl["row"], "P", rl["P"], clauses_of(rl))
    xf, nf = counts(root, rl["row"], "F", rl["F"], clauses_of(rl))
    lines += ["", "## Release-level row (own column, never counted in k)", ""]
    if np_ >= n1 and nf >= n1:
        lines.append(f"{rl['row']} ({rl['P']} vs {rl['F']}): {xp}/{n1} vs {xf}/{n1}, unadjusted p = {fisher_greater(xp, n1, xf, n1):.4g}")
    else:
        lines.append(f"{rl['row']}: {gate_reason(gate, rl) or f'not run (budget): {np_}/{n1} P, {nf}/{n1} F done'}")
    out["s1.md"] = "\n".join(lines) + "\n"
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
            st = f"not selected for S1 (calibration {cal[row][0]}/{cal[row][1]}); S2 not run (budget)"
        else:
            st = gate_reason(gate, r) or "not run (budget)"
        lines.append(f"| {row} | {r['clause']} | {r['P']} | {r['F']} | {r['where']} | {st} |")
    out["rows.md"] = "\n".join(lines) + "\n"
    out[README] = results_block(root, out, trials, gate)
    return out


README = "README.md"
BEGIN, END = "<!-- results:begin -->", "<!-- results:end -->"


def _body(md):
    """A table file without its '# title' line, its headings pushed down two levels for the README."""
    lines = md.rstrip("\n").split("\n")[1:]
    return "\n".join("##" + l if l.startswith("#") else l for l in lines).strip("\n")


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
    out.append("Every ground-truth row and why it has or has not run: [`results/tables/rows.md`](results/tables/rows.md).")
    return "\n".join(out) + "\n"


def fill_readme(text, block):
    i, j = text.find(BEGIN), text.find(END)
    if i < 0 or j < i:
        raise SystemExit(f"README.md lacks {BEGIN} ... {END}")
    return text[:i + len(BEGIN)] + "\n" + block + text[j:]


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
        readme = fill_readme(f.read(), block)
    with open(a.readme_out or os.path.join(a.root, README), "w", encoding="utf-8", newline="\n") as f:
        f.write(readme)


if __name__ == "__main__":
    main()
