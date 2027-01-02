"""Targeted trigger workloads, one module per single-node candidate row (final_idea_v4 candidate_rows_single_node).

Each module has ROW, CLAUSE, P, F and build(rng, pm) -> faults: it appends legal ops to the PhaseModel `pm` and
returns the row's timed fault plan (a list of nemesis fault specs, see nemesis/faults.py).
"""

from __future__ import annotations

import importlib

ROWS = ("2058", "2051", "2980", "2447", "1987", "2726", "2821", "2979", "3073", "3140", "3052", "246", "2869", "1992", "2099", "1935", "2398", "2847", "2088", "2027", "walk", "walkf", "storehang", "2847b", "storehang2")  # 3052 onward: exploratory (prereg/exploratory.yaml)


def workload(row: str):
    row = row.lstrip("#")
    if row not in ROWS:
        raise KeyError(f"no workload for row {row}; known: {', '.join(ROWS)}")
    return importlib.import_module(f"driver.workloads.r{row}")
