"""I2 memory lineage and snapshot consistency.

Canary region of M pages (M = 256, v4). Each copy's writer runs a counter
g = 1, 2, ... (inherited through captures, since it lives in guest memory)
and writes page g mod M with tag (L, g); it reports g every 256 writes.
For a read, G(read) = {g* : every page i read holds the last g' <= g* with
g' = i (mod M)}; G is an interval [lo, hi] or empty (checker._history.cut_interval).

I2a  forall canary_read r of lineage L, forall pages (i, l, g) in r:
         l in {L} u ancestors(L)   (unwritten pages: l = None and g = 0).
I2b  forall canary_read r with before_first_write, of a lineage C whose origin
     is a capture/fork op k of parent P:
         G(r) != {}  and  G(r) n [g_before(P, t_req(k)), g_after(P, t_ready(k)) + 256] != {}
     where g_before = largest g reported by P with R < t_req (0 if none),
     g_after = first g reported by P with R > t_ready (+inf if none), and
     t_ready(k) = when the point was reported ready, the instant by which its cut
     was taken: t_ack(k) for a capture the driver waited for and for a fork; for
     a capture not waited for (args.wait false, acked before the cut is taken),
     max(t_ack(k), the earliest of R(point_ready event of k's point) and t_ack of
     an ok start_from_point of it), +inf if neither is recorded
     (checker._history.Index.ready_t).
I2c  forall ok move / back / wake op o on machine m, with r = the first
     canary_read of m received after o settled and before the next op on m:
         G(r) != {}  and  max G(r) >= g_before(lineage(r), t_req(o)).
I2d  (a)-(c) for every node of a fork tree of depth >= 3. This is not a
     separate predicate: I2a-I2c quantify over every lineage in the history,
     so any tree node is already covered. i2d therefore returns nothing.
"""
import math
from ._history import REPORT_EVERY, V, cut_interval, ok


def i2a(ix):
    out = []
    for r in ix.probe["canary_read"]:
        L = r.get("lineage")
        allowed = {L, *ix.ancestors(L)}
        for i, lin, g in r["pages"]:
            if (lin is None and g != 0) or (lin is not None and lin not in allowed):
                out.append(V("I2a", [r], f"page {i} tag ({lin},{g}) is not lineage {L} or an ancestor"))
    return out


def i2b(ix):
    out = []
    for r in ix.probe["canary_read"]:
        if not r.get("before_first_write"):
            continue
        C = r.get("lineage")
        cap = ix.capture_of(C)
        if cap is None or C not in ix.parent:
            continue
        P = ix.parent[C]
        G = cut_interval(r["pages"], ix.M)
        if G is None:
            out.append(V("I2b", [r, cap], "torn cut: no single g* explains the pages"))
            continue
        lo_w = ix.g_before(P, cap["t_req"])
        ga = ix.g_after(P, ix.ready_t(cap))
        hi_w = ga + REPORT_EVERY if ga is not None else math.inf
        if max(G[0], lo_w) > min(G[1], hi_w):
            out.append(V("I2b", [r, cap], f"cut g* in {G} outside window [{lo_w}, {hi_w}]"))
    return out


def i2c(ix):
    out = []
    reads_on = {}
    for r in ix.probe["canary_read"]:
        if not r.get("before_first_write"):
            reads_on.setdefault(r.get("machine"), []).append(r)
    for o in ix.ops:
        if o["op"] not in ("move", "back", "wake") or not ok(o):
            continue
        term = ix.terminal_record(o)
        t_done = max(o.get("t_ack") or o["t_req"], term["rt"] if term else -math.inf)
        nxt = ix.next_op_t(o)
        r = next((r for r in reads_on.get(o.get("machine"), []) if t_done < r["rt"] < nxt), None)
        if r is None:
            continue
        G = cut_interval(r["pages"], ix.M)
        gb = ix.g_before(r.get("lineage"), o["t_req"])
        if G is None:
            out.append(V("I2c", [o, r], f"torn region after {o['op']}: a page lost a write"))
        elif G[1] < gb:
            out.append(V("I2c", [o, r], f"region after {o['op']} is older ({G[1]}) than reported g {gb}"))
    return out


def i2d(ix):
    return []  # covered by I2a-I2c over every lineage; see module docstring


CLAUSES = [i2a, i2b, i2c, i2d]
