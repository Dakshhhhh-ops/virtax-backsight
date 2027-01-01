"""I3 disk.

Disk log of O_DIRECT records (L, seq, sha256(payload)); after fsync returns
for seq s the probe reports flushed(s). A child's log continues its parent's
seq space.

I3a  forall disk_read r of lineage L: let b = the latest op t_req or fault
     t_send before R(r); then
         valid(r)  and  prefix_end(r) >= F(L, b)
     where F(L, t) = max{s : flushed(s) by L with R < t}, joined with
     F(parent(L), min(t, t_req(capture of L))) for a lineage started from a
     point (flushes received before the capture must be in the point).
     Unflushed records may be missing.
I3b  forall disk_read r: fresh_nonzero(r) = {}  (every block of a new, grown
     or recycled extent reads zero or as a record of this lineage).
I3c  forall disk_read r carrying m_s (the last seq whose fsync had returned,
     as this copy's memory holds it at the readback): prefix_end(r) >= m_s(r)
     (memory may not be newer than its disk; 0 on a cold boot).
"""
from bisect import bisect_left
from ._history import V


def i3a(ix):
    out = []
    bounds = sorted([o["t_req"] for o in ix.ops] + [f["t_send"] for f in ix.faults])
    for r in ix.probe["disk_read"]:
        if not r.get("valid", False):
            out.append(V("I3a", [r], "log readback is not a valid prefix"))
            continue
        j = bisect_left(bounds, r["rt"])
        if not j:
            continue
        need = ix.flushed_bound(r.get("lineage"), bounds[j - 1])
        if r["prefix_end"] < need:
            out.append(V("I3a", [r], f"prefix ends at {r['prefix_end']} < flushed {need}"))
    return out


def i3b(ix):
    return [V("I3b", [r], f"fresh blocks not zero: {r['fresh_nonzero']}")
            for r in ix.probe["disk_read"] if r.get("fresh_nonzero")]


def i3c(ix):
    return [V("I3c", [r], f"disk prefix {r['prefix_end']} older than memory m_s {r['m_s']}")
            for r in ix.probe["disk_read"]
            if r.get("m_s") is not None and r["prefix_end"] < r["m_s"]]


CLAUSES = [i3a, i3b, i3c]
