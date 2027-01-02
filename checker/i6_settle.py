"""I6 settles and agrees.

Bound: bound(o) = B, plus the stop grace (args.grace_s, default 10 s) for a
stop that is not forced.
Windows: W(o) = [t_req(o), end(o)], end(o) = t_ack(o) + epsilon_ev for an op
the driver waited for; for one it did not wait for (args.wait false),
min(t_req(o) + bound(o), t_ack(next op on the same machine) + epsilon_ev).

I6a   Liveness. forall ops o: t_ack(o) <= t_req(o) + bound(o) (the driver
      gives up at that deadline and records error:timeout, so a hang fails
      here). And an ok op with a terminal state in checker._history.TERMINAL
      has a (deduplicated) event of o's machine in that state or failed, or
      for move/back a Moving DONE/FAILED, with R in W(o), unless the machine
      was already in that state when o was asked (its latest phase event
      before t_req(o) names it): virtax sends a phase event only when the
      phase changes, so such an op is settled by its ack. For a waited op,
      an event a later op on m could have caused (asked before the event
      arrived, with that state among its own) is the later op's.
I6a'  No exit without cause. forall events e of machine m with state in
      {paused, hibernated, stopped, removed, exited, error, failed}: there is an
      op on m with t_req in [R(e) - B, R(e)], or a fault f with t_send in
      [R(e) - B, R(e)] whose pid_map names m (its vmm, worker or host).
I6b   Record agrees with guest, over settled instants t:
      - a `size` record's disk_bytes equals the API size (args.disk_bytes of
        the latest ok create / fork / start_from_point / grow op on m);
      - no heartbeat of m arrives later than t_settle(e) + 2*pi, where e is
        m's latest event and its state is a leave-running state;
      - (at every instant, settled or not) an `echo` record carrying token T is
        received by a machine that issued T: issuers(T) = {machine of every
        `echo_req` with token T}; the echo's machine must be in issuers(T).
        A reply answers the request its token names, so after #2979's address
        re-use the new machine receiving the old machine's replies is caught
        even though it now holds the address. Echoes whose token no recorded
        echo_req names, and records the host service could not attribute
        (machine null), are not judged: they can hide a violation, not make one.
      Not checked here: "API says running but the probe is silent" (the exploratory I6d, checker/i6d_frozen.py,
      outside Stage 1).
      Weakened (docs/history-schema.md): the driver emits no args.disk_bytes
      (it gives the probe its disk but has not yet checked on a real run that
      the guest's size of it equals the API size, so it cannot yet say what the
      guest measures); that part judges nothing until it does. Heartbeat and
      echo agreement are fully checked.
I6c   Hygiene. If every created machine has an ok remove, with t_rm = the
      last remove ack: some harness record carrying pool_used with R in
      [t_rm, t_rm + B] has |pool_used - env.pool_baseline| <= delta_pool.
      (No pool_used record at all: nothing to judge.) The runner reads
      virtax Totals.pool_used at trial start (the baseline) and once a second
      after cleanup (harness kind `pool`).
"""
import math
from collections import defaultdict

from ._history import LEAVE_STATES, TERMINAL, V, ok

_HOLD_OPS = ("create", "fork", "start_from_point")


def i6a_margins(ix):
    """(part, observed, allowed, op) for each half of I6a an op is judged by; I6a fires when observed > allowed.
    part "ack": observed t_ack (inf when none), allowed t_req + bound. part "event" (only for an op whose ack is
    within its bound): observed R of its terminal record (inf when none in W(o)), allowed end(W(o))."""
    for o in ix.ops:
        allowed = o["t_req"] + ix.bound(o)
        acked = math.inf if o.get("t_ack") is None else o["t_ack"]
        yield "ack", acked, allowed, o
        if acked > allowed:
            continue
        if ok(o) and o["op"] in TERMINAL and o.get("machine") is not None:  # a point remove (null machine) is sync
            if not ix.already_in(o):
                term = ix.terminal_record(o)
                yield "event", math.inf if term is None else term["rt"], ix.settle_end(o), o


def _waits_for_device_change(ix, o):
    """checker/revised.py D5: o is a capture or fork of a machine that was paused when o was asked (its latest phase
    event before t_req), had an ok plug or unplug after that event, and had no resume asked within B of t_req: the
    points docs make such a capture wait until the machine leaves pause, and nothing let it leave."""
    if o["op"] not in ("capture", "fork"):
        return False
    m = o.get("machine") if o["op"] == "capture" else (o.get("args") or {}).get("parent")
    ph = [e for e in ix.events_on[m] if e["rt"] < o["t_req"] and e.get("state") is not None]
    if not ph or ph[-1]["state"] != "paused":
        return False
    since = ph[-1]["rt"]
    ops = ix.ops_on[m]
    if not any(q["op"] in ("plug", "unplug") and ok(q) and since < q["t_req"] < o["t_req"] for q in ops):
        return False
    return not any(q["op"] == "resume" and o["t_req"] < q["t_req"] <= o["t_req"] + ix.B for q in ops)


def i6a(ix, excuse_paused_device_wait=False):
    """excuse_paused_device_wait: checker/revised.py D5 only (see _waits_for_device_change); the ack half only."""
    out = []
    for part, seen, allowed, o in i6a_margins(ix):
        if seen <= allowed:
            continue
        if part == "ack" and excuse_paused_device_wait and _waits_for_device_change(ix, o):
            continue
        if part == "ack":
            out.append(V("I6a", [o], f"{o['op']} not acked within its bound ({ix.bound(o):g} s)"))
        else:
            out.append(V("I6a", [o], f"{o['op']} on {o.get('machine')} reached no terminal event in its window"))
    return out


def i6a_prime(ix):
    out = []
    for e in ix.events:
        if e.get("state") not in LEAVE_STATES:
            continue
        m, lo, hi = e.get("machine"), e["rt"] - ix.B, e["rt"]
        if any(lo <= o["t_req"] <= hi for o in ix.ops_on[m]):
            continue
        if any(lo <= f["t_send"] <= hi and any(m in ms for ms in (f.get("pid_map") or {}).values())
               for f in ix.faults):
            continue
        out.append(V("I6a'", [e], f"{m} went {e.get('state')} with no op or fault on it"))
    return out


def i6b_sizes(ix):
    """(size record, API op) for every size record I6b's size part judges: at a settled instant, with an API size (the
    latest ok op on the machine carrying args.disk_bytes, asked before it)."""
    for r in ix.probe["size"]:
        if not ix.settled(r["rt"]):
            continue
        api = [o for o in ix.ops_on[r.get("machine")]
               if ok(o) and o["t_req"] <= r["rt"] and "disk_bytes" in (o.get("args") or {})]
        if api:
            yield r, api[-1]


def i6b_beats(ix):
    """(heartbeat, event) for every heartbeat I6b's heartbeat part judges: at a settled instant, the machine's latest
    event before it in a leave-running state."""
    for h in ix.probe["heartbeat"]:
        if not ix.settled(h["rt"]):
            continue
        ev = [e for e in ix.events_on[h.get("machine")] if e["rt"] <= h["rt"]]
        if ev and ev[-1].get("state") in LEAVE_STATES:
            yield h, ev[-1]


def i6b(ix):
    out = []
    for r, api in i6b_sizes(ix):
        if api["args"]["disk_bytes"] != r["disk_bytes"]:
            out.append(V("I6b", [r, api], f"guest disk {r['disk_bytes']} != API {api['args']['disk_bytes']}"))

    for h, e in i6b_beats(ix):
        if h["rt"] > ix.leave_settle_t(e) + 2 * ix.pi:
            out.append(V("I6b", [e, h], f"API says {e.get('state')} but the guest heartbeats"))

    issuers, first_req = defaultdict(set), {}
    for q in ix.probe["echo_req"]:
        if q.get("machine") is not None:
            issuers[q.get("token")].add(q["machine"])
            first_req.setdefault((q.get("token"), q["machine"]), q)
    for r in ix.probe["echo"]:
        who, m = issuers.get(r.get("token")), r.get("machine")
        if who and m is not None and m not in who:
            reqs = [first_req[(r["token"], w)] for w in sorted(who)]
            out.append(V("I6b", [r, *reqs], f"{m} received the reply to {sorted(who)}'s echo request {r['token']}"))
    return out


def i6c(ix):
    base = ix.env.get("pool_baseline")
    made = {o.get("machine") for o in ix.ops if ok(o) and o["op"] in _HOLD_OPS}
    rm = {}
    for o in ix.ops:
        if ok(o) and o["op"] == "remove":
            rm[o.get("machine")] = o.get("t_ack") or o["t_req"]
    if base is None or not made or not made <= rm.keys():
        return []
    t_rm = max(rm[m] for m in made)
    recs = [h for h in ix.harness if "pool_used" in h and h["rt"] >= t_rm]
    if not recs:
        return []
    d = float(ix.p["delta_pool"])
    if any(h["rt"] <= t_rm + ix.B and abs(h["pool_used"] - base) <= d for h in recs):
        return []
    return [V("I6c", recs, f"pool usage {recs[-1]['pool_used']} not within {d} of baseline {base} by B")]


CLAUSES = [i6a, i6a_prime, i6b, i6c]
