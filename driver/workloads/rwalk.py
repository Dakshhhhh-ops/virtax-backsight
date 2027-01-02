"""Blind random walk (EXPLORATORY, prereg/exploratory.yaml row "walk", never counted in Stage 1; plan and prediction in
docs/walk.md, committed before any trial). Not a bug row: no issue, no P or F, no clause of its own. Each seed gives
N_OPS ops drawn uniformly over the phase model's legal (op, machine) pairs (driver/generator.py `random_walk`, the
generator Stage 1 never ran on virtax), capped at MAX_LIVE machines. Run as arm A0 (no faults) on one release, and
every clause that fires, Stage 1 or exploratory, is reported and its history read (docs/walk.md)."""

ROW, CLAUSE, P, F = "walk", None, None, None
N_OPS = 40


def build(rng, pm):
    from driver.generator import random_walk  # here, not at the top: driver.generator imports driver.workloads
    return random_walk(rng, pm, N_OPS)
