"""I6f  No two machines hold one address, and a machine from a point gets a new one. EXPLORATORY: added 2027-01-02,
after Stage 1; not preregistered, never part of checker.check and never counted in Stage 1 (prereg/exploratory.yaml,
docs/method.md).

What virtax documents (docs.virtax.dev, read 2027-01-02):
  concepts/networks.md  "Every net device gets an address that no other net device in the cluster has." ... "A net
                        device keeps its address for as long as the machine has it, through stops, pauses, hibernation
                        and moves. A machine started from a point (a snapshot with memory) gets new addresses unless
                        you give the old ones."
  concepts/points.md    "Each net device gets a new address unless you give one, because the point's machine may still
                        have the old one." ... "A fork gets new addresses and hardware addresses, and a new generation
                        id".
So a copy from a point must not get the address its point's machine still has, and no create, fork or start from a
point gets any address another machine still has.

The record: `args.addr` of an ok create, fork or start_from_point is the first net address virtax gave the new machine
(the API's answer, driver/driver.py; docs/history-schema.md). For such an op o of machine m:
  held(m) = [t_ack(o), end(m)), end(m) the earliest of the t_req of a remove op on m and the R of a `removed` event of
            m, or infinity. (A machine holds its address from before its ack; a remove may give it back from the
            request on. Both ends are taken so as never to invent an overlap.)
I6f  forall machines m != n with addr(m) = addr(n): held(m) and held(n) do not overlap.
A machine given an address (`args.address_of`, #2979) is judged too: virtax refuses an address another net device has.

Not judged: hardware (MAC) addresses and the generation id (the probe reports neither: docs/limits.md), addresses after
the first (the driver records one), an op that failed or timed out (its machine may never have held an address).
"""
from collections import defaultdict
from math import inf

from ._history import V, ok

_MAKES = ("create", "fork", "start_from_point")


def _held(ix):
    by = defaultdict(list)
    for o in ix.ops:
        m, addr = o.get("machine"), (o.get("args") or {}).get("addr")
        if o["op"] in _MAKES and ok(o) and m is not None and addr and o.get("t_ack") is not None:
            ends = [x["t_req"] for x in ix.ops_on[m] if x["op"] == "remove"]
            ends += [e["rt"] for e in ix.events_on[m] if e.get("state") == "removed"]
            by[str(addr)].append((o["t_ack"], min(ends, default=inf), o))
    return by


def _source(ix, o):
    """The machine o's point was captured of (fork: its parent), or None."""
    if o["op"] == "fork":
        return (o.get("args") or {}).get("parent")
    if o["op"] == "start_from_point":
        cap = ix._capture_by_point.get(o.get("point"))
        if cap is not None:
            return (cap.get("args") or {}).get("parent") if cap["op"] == "fork" else cap.get("machine")
    return None


def i6f(ix):
    out = []
    for addr, lives in sorted(_held(ix).items()):
        lives.sort(key=lambda x: x[0])
        for i, (s1, e1, o1) in enumerate(lives):
            for s2, e2, o2 in lives[i + 1:]:
                if o1["machine"] != o2["machine"] and max(s1, s2) < min(e1, e2):
                    whose = " (the machine its point was captured of)" if _source(ix, o2) == o1["machine"] else ""
                    out.append(V("I6f", [o1, o2], f"{o2['op']} gave {o2['machine']} address {addr}, which "
                                                  f"{o1['machine']}{whose} still has"))
    return out


CLAUSES = [i6f]
