"""I6g  After a settled resize, the guest has no more memory than the API records. EXPLORATORY: added 2027-01-02,
after Stage 1; not preregistered, never part of checker.check and never counted in Stage 1 (prereg/exploratory.yaml,
docs/method.md). I6b's idea (the API's size agrees with the guest's, at settled instants) for memory.

What virtax says: "A shrink a machine did not wholly make is recorded at what the machine keeps, each time it is
asked, with or without `most`" (0.1.26 release notes, #2849, #2869). On 0.1.25 a machine made without `most`, asked
to shrink, is recorded at the size asked while its guest keeps all of its memory (#2869: record 256 MiB, guest
MemTotal 1,213 MiB, 87 s after the ask).

The records: an ok `resize` op r of m (driver/driver.py) with `args.read_memory`, the record's memory (bytes) as
machine.get gave it at `args.t_read`, read `args.read_after_s` after r's answer (the answer itself is the record before
the worker amends it, so it is not judged); a probe `size` record's `mem_bytes`, the guest's MemTotal
(probe/src/sys.rs: /proc/meminfo, the RAM the guest kernel manages, never more than the RAM it was given). H(s) is
host_rt(s), or R(s) without it (as in I6d). For such an r with t_read(r) - t_ack(r) >= B (the read is settled: B is
the liveness bound for any op to reach its terminal state):
  judged(r) = [t_read(r), next(r)), next(r) the t_req of the next op on m after r, or the history's end;
I6g  forall size records s of m with H(s) in judged(r), mem_bytes(s) > 0 and H(s) outside [t_send, t_send + B] of
     every nemesis fault: mem_bytes(s) <= read_memory(r).
No threshold of its own: the bound is exact (MemTotal is below the RAM given by what the kernel keeps for itself, so it
is never above it), and the settle is B from prereg/prereg.yaml.

Only the one direction: a guest with less MemTotal than the record is what every guest is. Not judged: a resize whose
record was read less than B after its answer, or not read (args.read_status: the get failed); size records before the
read; a guest whose probe reports no MemTotal (mem_bytes 0).
"""
from ._history import V, ok

MiB = 1 << 20


def i6g(ix):
    faults = [(f["t_send"], f["t_send"] + ix.B) for f in ix.faults]
    sizes = [s for s in ix.probe["size"] if s.get("machine") is not None and (s.get("mem_bytes") or 0) > 0]
    out = []
    for r in ix.ops:
        a = r.get("args") or {}
        if r["op"] != "resize" or not ok(r) or a.get("read_memory") is None or a.get("t_read") is None:
            continue
        if a["t_read"] - r["t_ack"] < ix.B:
            continue
        lo, hi = a["t_read"], ix._next_t.get(r["id"], float("inf"))
        over = [s for s in sizes if s["machine"] == r["machine"] and lo <= s.get("host_rt", s["rt"]) < hi
                and s["mem_bytes"] > a["read_memory"]
                and not any(f0 <= s.get("host_rt", s["rt"]) <= f1 for f0, f1 in faults)]
        if over:
            s = over[0]
            out.append(V("I6g", [r, s],
                         f"{r['machine']} recorded at {a['read_memory'] // MiB} MiB {a['t_read'] - r['t_ack']:.1f} s "
                         f"after a resize asked {(a.get('memory') or 0) // MiB} MiB, while its guest has MemTotal "
                         f"{s['mem_bytes'] // MiB} MiB ({len(over)} size records over the record)"))
    return out


CLAUSES = [i6g]
