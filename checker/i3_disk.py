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
     The probe judges only blocks the log itself zeroed (below its header's
     zeroed_to) and extents virtax added by a grow; what `disk create` put on
     the disk before the log's header (ext4) is never read.
I3c  forall disk_read r carrying m_s (the last seq whose fsync had returned,
     as this copy's memory holds it at the readback): prefix_end(r) >= m_s(r)
     (memory may not be newer than its disk; 0 on a cold boot).
I3d  a disk the log was written on stays the log's. Over the disk_format
     records (one per copy: the probe's first open in a boot, and each new copy
     after a start from a point or a wake):
       - no result is header_lost (a damaged header, or log records with no
         header: the probe stopped rather than format over them);
       - per machine, only its first disk_format may be fresh (a later fresh
         is a cold restart that found its disk blank: its log was lost);
       - a machine whose lineage was started from a point has a first
         disk_format that is existing, with a disk_id its parent lineage's
         disk_format records carry (the point's disk, not a blank one).
"""
from bisect import bisect_left
from collections import defaultdict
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


def i3c_margins(ix):
    """(m_s, prefix_end, readback) for every disk_read carrying m_s; I3c fires when prefix_end < m_s (m_s - prefix_end
    committed records the disk lost)."""
    for r in ix.probe["disk_read"]:
        if r.get("m_s") is not None:
            yield r["m_s"], r["prefix_end"], r


def i3c(ix):
    return [V("I3c", [r], f"disk prefix {prefix} older than memory m_s {m_s}")
            for m_s, prefix, r in i3c_margins(ix) if prefix < m_s]


def _early_cut(ix, rs):
    """checker/revised.py D3: rs[0] is fresh, carries a boot some ancestor lineage's probe records carry (the parent's
    probe, restored from a cut taken before its first disk open finished), and rs[1] is existing on the same disk."""
    first = rs[0]
    if first.get("boot") is None or len(rs) < 2:
        return False
    nxt = rs[1]
    if nxt.get("result") != "existing" or not first.get("disk_id") or nxt.get("disk_id") != first["disk_id"]:
        return False
    anc = set(ix.ancestors(first.get("lineage")))
    return any(r.get("lineage") in anc and r.get("boot") == first["boot"] for rs_ in ix.probe.values() for r in rs_)


def i3d(ix, excuse_early_cut=False):
    """excuse_early_cut: checker/revised.py D3 only (see _early_cut)."""
    out = []
    fmts = ix.probe["disk_format"]
    ids_of = defaultdict(set)  # lineage -> disk ids its copies carried
    for r in fmts:
        if r.get("disk_id"):
            ids_of[r.get("lineage")].add(r["disk_id"])
    by_machine = defaultdict(list)
    for r in fmts:
        if r.get("result") == "header_lost":
            out.append(V("I3d", [r], "the log's header is damaged or gone from a disk the log was written on"))
        by_machine[r.get("machine")].append(r)
    for m, rs in by_machine.items():
        for r in rs[1:]:
            if r.get("result") == "fresh":
                out.append(V("I3d", [rs[0], r], f"machine {m}: disk formatted again (its log was lost)"))
        first = rs[0]
        L = first.get("lineage")
        parent = ix.parent.get(L)
        if L not in ix._origin or parent is None:
            continue
        if first.get("result") == "fresh":
            if excuse_early_cut and _early_cut(ix, rs):
                continue
            out.append(V("I3d", [first], f"copy {L} of {parent} started from a point on a blank disk"))
        elif first.get("result") == "existing" and ids_of.get(parent) and first.get("disk_id") not in ids_of[parent]:
            out.append(V("I3d", [first], f"copy {L} carries disk {first.get('disk_id')}, not one of {parent}'s"))
    return out


CLAUSES = [i3a, i3b, i3c, i3d]
