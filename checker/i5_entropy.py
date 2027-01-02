"""I5 fork entropy (kernel RNG).

For a probe record r of machine m, origin(r) = the latest ok fork /
start_from_point / wake op on m with t_req <= R(r); origins with no point are
skipped. Two samples are read per (m, origin):

  hook(m)  the first `entropy` record: 32 bytes of getrandom() in the
           after-start / after-wake hook;
  draw(m)  the first of m's own `entropy_draw` records by probe seq: the
           probe's drawer takes 32 bytes of getrandom() every pi, so a copy's
           first own draw comes within pi of it running again, before its hook
           and before anything in the guest reseeds. A record of m whose
           (boot, seq, mono) another machine also holds is one draw sent twice
           (a copy resends its parent's unacked lines) and is not m's own.

I5   forall distinct machines m1 != m2 whose origins name the same point P:
         hook(m1) != hook(m2)  and  draw(m1) != draw(m2)
     (false-positive probability 2^-256 per pair and sample). In-process PRNG
     state is out of scope: the docs say it is not reseeded.
"""
from collections import defaultdict
from ._history import V, ok

_ORIGINS = ("fork", "start_from_point", "wake")


def _origin(ix, m, t):
    org = [o for o in ix.ops_on[m] if o["op"] in _ORIGINS and ok(o) and o["t_req"] <= t]
    return org[-1] if org and org[-1].get("point") is not None else None


def by_origin(ix, recs):
    """{(m, origin op id): (point, [m's records of recs since that origin, in recs' order])}, skipping records with
    no origin that names a point."""
    runs = {}
    for r in recs:
        m = r.get("machine")
        o = _origin(ix, m, r["rt"])
        if o is not None:
            runs.setdefault((m, o["id"]), (o["point"], []))[1].append(r)
    return runs


def _firsts(ix, recs):
    return {k: (P, rs[0]) for k, (P, rs) in by_origin(ix, recs).items()}


def own_draws(ix):
    holders = defaultdict(set)
    for r in ix.probe["entropy_draw"]:
        holders[(r.get("boot"), r.get("seq"), r.get("mono"))].add(r.get("machine"))
    own = [r for r in ix.probe["entropy_draw"] if len(holders[(r.get("boot"), r.get("seq"), r.get("mono"))]) == 1]
    return sorted(own, key=lambda r: (r.get("machine") or "", r.get("seq", 0)))


def _collisions(first, what):
    by_point = defaultdict(list)
    for (m, _), (P, r) in first.items():
        by_point[P].append((m, r))
    out = []
    for P, lst in by_point.items():
        seen = {}
        for m, r in lst:
            prev = seen.get(r["sample"])
            if prev is not None and prev[0] != m:
                out.append(V("I5", [prev[1], r], f"machines {prev[0]} and {m} from point {P} share {what}"))
            seen.setdefault(r["sample"], (m, r))
    return out


def i5(ix):
    return (_collisions(_firsts(ix, ix.probe["entropy"]), "getrandom bytes in their hook")
            + _collisions(_firsts(ix, own_draws(ix)), "their first getrandom draw"))


CLAUSES = [i5]
