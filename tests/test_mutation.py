"""Mutation tests of the checker: every killing mutant is caught under its own
clause, no equivalent mutant is flagged. Writes results/tables/mutation_score.json."""
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from checker import check  # noqa: E402
from mutants import EQUIVALENT, KILLING  # noqa: E402
from reference_model import full_history, load_params  # noqa: E402

PARAMS = load_params()
N_BASE = 60  # x 20 mutators = 1,200 mutated histories


def test_mutation_score():
    kill = {n: {"expected_clause": c, "applied": 0, "caught_right_clause": 0, "other_clauses_seen": {}}
            for n, (_, c) in KILLING.items()}
    equiv = {n: {"applied": 0, "flagged": 0, "clauses": {}} for n in EQUIVALENT}
    misses = []
    for seed in range(N_BASE):
        h, env = full_history(seed, PARAMS)
        assert check(h, env, PARAMS) == [], f"base history {seed} flagged"
        rng = random.Random(seed * 7919 + 1)
        for name, (fn, want) in KILLING.items():
            m = fn(h, env, PARAMS, rng)
            if m is None:
                continue
            got = {v["clause"] for v in check(m[0], m[1], PARAMS)}
            row = kill[name]
            row["applied"] += 1
            if want in got:
                row["caught_right_clause"] += 1
            else:
                misses.append((name, seed, sorted(got)))
            for c in got - {want}:
                row["other_clauses_seen"][c] = row["other_clauses_seen"].get(c, 0) + 1
        for name, fn in EQUIVALENT.items():
            m = fn(h, env, PARAMS, rng)
            if m is None:
                continue
            got = [v["clause"] for v in check(m[0], m[1], PARAMS)]
            row = equiv[name]
            row["applied"] += 1
            if got:
                row["flagged"] += 1
                for c in got:
                    row["clauses"][c] = row["clauses"].get(c, 0) + 1
    k_app = sum(r["applied"] for r in kill.values())
    k_hit = sum(r["caught_right_clause"] for r in kill.values())
    e_app = sum(r["applied"] for r in equiv.values())
    e_flag = sum(r["flagged"] for r in equiv.values())
    score = {
        "source": "histories from tests/reference_model.py full_history (not real 0.1.30 recordings)",
        "base_histories": N_BASE,
        "mutated_histories": k_app + e_app,
        "killing": {"applied": k_app, "caught_right_clause": k_hit,
                    "score": k_hit / k_app if k_app else None, "per_mutant": kill},
        "equivalent": {"applied": e_app, "flagged": e_flag, "per_mutant": equiv},
    }
    out = os.path.join(ROOT, "results", "tables", "mutation_score.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(score, f, indent=2, sort_keys=True)
    print(json.dumps({"mutated": k_app + e_app, "killed": f"{k_hit}/{k_app}", "equiv_flagged": f"{e_flag}/{e_app}"}))
    assert k_app + e_app >= 1000
    assert all(r["applied"] > 0 for r in kill.values()), {n: r["applied"] for n, r in kill.items()}
    assert all(r["applied"] > 0 for r in equiv.values()), {n: r["applied"] for n, r in equiv.items()}
    assert not misses, misses[:10]
    assert e_flag == 0, {n: r for n, r in equiv.items() if r["flagged"]}
