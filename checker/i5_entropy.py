"""I5 fork entropy (kernel RNG).

For an `entropy` record r of machine m, origin(r) = the latest ok fork /
start_from_point / wake op on m with t_req <= R(r); only the first entropy
record per (m, origin) counts, and origins with no point are skipped.

I5   forall distinct machines m1 != m2 whose origins name the same point P:
         sample(m1) != sample(m2)
     (first 32 bytes of getrandom() in the after-start/after-wake hook;
     false-positive probability 2^-256 per pair). In-process PRNG state is
     out of scope: the docs say it is not reseeded.
"""
from collections import defaultdict
from ._history import V, ok

_ORIGINS = ("fork", "start_from_point", "wake")


def i5(ix):
    first = {}
    for r in ix.probe["entropy"]:
        m = r.get("machine")
        org = [o for o in ix.ops_on[m] if o["op"] in _ORIGINS and ok(o) and o["t_req"] <= r["rt"]]
        if org and org[-1].get("point") is not None:
            first.setdefault((m, org[-1]["id"]), (org[-1]["point"], r))
    by_point = defaultdict(list)
    for (m, _), (P, r) in first.items():
        by_point[P].append((m, r))
    out = []
    for P, lst in by_point.items():
        seen = {}
        for m, r in lst:
            prev = seen.get(r["sample"])
            if prev is not None and prev[0] != m:
                out.append(V("I5", [prev[1], r], f"machines {prev[0]} and {m} from point {P} share getrandom bytes"))
            seen.setdefault(r["sample"], (m, r))
    return out


CLAUSES = [i5]
