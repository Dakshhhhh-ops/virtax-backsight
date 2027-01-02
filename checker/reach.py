"""Reachability: did a trial reach the situation its row's bug needs? EXPLORATORY and read-only: added 2027-01-02,
after Stage 1 and calibration; never in checker.CLAUSES or checker.check_exploratory, and no verdict reads it
(docs/reach-margins.md).

A clause that never fires says one of two things: the trial never reached the bug's precondition (a harness finding:
the workload does not make the situation), or it reached it and the clause stayed silent (the bug is not there, or the
clause does not see it). Each function below takes a checker._history.Index and returns how many times its
precondition held in the history (0 = not reached). The precondition is the row's `trigger` and `signature` in
prereg/ground_truth.yaml or prereg/exploratory.yaml, read as records; where the history cannot show what the bug
needs, the docstring says what is counted instead and which way that errs.

    ROWS     {row: (clause, predicate)} for every row with a workload (the rig rows need a second worker and have no
             history on one node; #2017/#2057 has no workload, so its predicate is never fed a history).
    JUDGED   {name: (clause, predicate)}: the instants a clause that judges only part of a history actually judges.

Pure: no I/O, no clock, no randomness. Every function reuses the clause modules' own helpers, so it counts what the
clause would judge, not a copy of it.
"""
import math
from collections import defaultdict
from itertools import combinations

from ._history import ok
from . import i1_clocks, i5_entropy, i6_settle, i6e_hibernated

LAYER_LIMIT = 64  # #1987: "A capture refused at 64 memory layers is tried again" (driver/workloads/r1987.py)
STORAGE_RESTART_S = 2.0  # virtax-storage's RestartSec: down this long after a SIGKILL (driver/workloads/r2821.py)
STORAGE = "virtax-storage"
_MAKES = ("create", "fork", "start_from_point")


def _live_points(ix, m, t):
    """Points of machine m alive at t: ok captures of m acked before t whose point no ok point remove asked before t
    removed."""
    gone = {o.get("point") for o in ix.ops if o["op"] == "remove" and o.get("machine") is None and ok(o)
            and o["t_req"] < t}
    return {o["point"] for o in ix.ops_on[m] if o["op"] == "capture" and ok(o) and o.get("point") is not None
            and o.get("t_ack") is not None and o["t_ack"] < t and o["point"] not in gone}


def r1987(ix):
    """#1987 (I3c) "capture of a running writer with capture retry, force stop, start from point": a capture refused
    at 64 memory layers and tried again. Counts disk_read records carrying m_s > 0 (the readback I3c judges, after the
    copy ran from memory) of a lineage whose capture k (ix.capture_of) was asked while its machine held at least
    LAYER_LIMIT - 1 live points, so k was the 64th layer and was refused before its retry. The refusal itself is not in
    the history (k is not waited for), so a capture that went through at once would be counted too."""
    n = 0
    for r in ix.probe["disk_read"]:
        k = ix.capture_of(r.get("lineage"))
        if (r.get("m_s") or 0) > 0 and k is not None and k["op"] == "capture" \
                and len(_live_points(ix, k.get("machine"), k["t_req"])) >= LAYER_LIMIT - 1:
            n += 1
    return n


def r2058(ix):
    """#2058 (I6a) "capture capture plug, then start from point": a device change made while a capture of the machine
    still waits. Counts (plug or unplug d, capture k) pairs of one machine, both ok, with t_req(k) < t_req(d) <
    ready_t(k) (checker._history.Index.ready_t: the capture's point not yet reported ready when the device changed),
    where a start_from_point of k's point was asked (any outcome)."""
    starts = {o.get("point") for o in ix.ops if o["op"] == "start_from_point"}
    n = 0
    for d in ix.ops:
        if d["op"] not in ("plug", "unplug") or not ok(d):
            continue
        for k in ix.ops_on[d.get("machine")]:
            if k["op"] == "capture" and ok(k) and k.get("t_ack") is not None and k.get("point") in starts \
                    and k["t_req"] < d["t_req"] < ix.ready_t(k):
                n += 1
    return n


def r2051(ix):
    """#2051 (I6a) "unplug in-use disk, hibernate, wake": counts ok unplugs u of m whose next op on m is an ok
    hibernate h, itself followed next on m by a wake (any outcome). That the disk was still in use when it went is not
    recorded (the workload's exec_before holds a file open on it); an unplug of an idle disk is counted too."""
    n = 0
    for lst in ix.ops_on.values():
        for u, h, w in zip(lst, lst[1:], lst[2:]):
            n += u["op"] == "unplug" and ok(u) and h["op"] == "hibernate" and ok(h) and w["op"] == "wake"
    return n


def r2980(ix):
    """#2980 (I5) "two starts/wakes from one point": counts pairs of distinct machines carrying on from one point that
    each have a first own draw, i.e. the pairs I5's draw half compares (i5_entropy.by_origin over own_draws)."""
    per_point = defaultdict(set)
    for (m, _), (P, _rs) in i5_entropy.by_origin(ix, i5_entropy.own_draws(ix)).items():
        per_point[P].add(m)
    return sum(math.comb(len(ms), 2) for ms in per_point.values())


def r2447(ix):
    """#2447 (I1c) "pause and hibernate of one probe, compare monotonic advance": the bug is a clock that runs on
    through a pause. Counts the pairs of clock samples I1c judges (i1_clocks.i1c_margins) that straddle a pause."""
    return sum("pause" in kinds for *_, kinds in i1_clocks.i1c_margins(ix))


def r2726(ix):
    """#2726 (I6a) "fill NVMe/file pool to reserve, then Stop --force": counts forced stops asked (any outcome: the
    bug is that it hangs) once the driver had seen the machine's `waiting` say its disk waits for room in the pool
    (args.until_met true, driver/driver.py)."""
    return sum(1 for o in ix.ops if o["op"] == "stop" and (o.get("args") or {}).get("force")
               and (o.get("args") or {}).get("until_met") is True)


def r1992(ix):
    """#1992 (I6a, exploratory) the same precondition as #2726, whose trigger it shares (driver/workloads/r1992.py): a
    forced stop asked once the driver had seen the disk wait for room in the pool."""
    return r2726(ix)


def r1935(ix):
    """#1935 (I6a, exploratory) "capture, remove the point before it, again": counts captures asked as the 64th or
    later ok-or-not capture of one machine while at most one earlier point of it was still alive (the newest kept)."""
    n = 0
    for m, lst in ix.ops_on.items():
        caps = [o for o in lst if o["op"] == "capture"]
        for k in caps[63:]:
            n += len(_live_points(ix, m, k["t_req"])) <= 1
    return n


def r2398(ix):
    """#2398 (I6a, exploratory) "a line of machines, each started from a point of the one before": counts captures
    asked (any outcome: the bug is that it hangs) of a machine 63 or more generations down such a line, so the capture
    is the line's 64th. A generation is an ok start_from_point of a point an ok capture of the machine before made.
    Whether the older machines and points were removed is not checked, so a line kept whole is counted too."""
    made_by = {o["point"]: o.get("machine") for o in ix.ops if o["op"] == "capture" and ok(o) and o.get("point")}
    parent = {o["machine"]: made_by.get(o.get("point")) for o in ix.ops
              if o["op"] == "start_from_point" and ok(o) and o.get("machine")}

    def depth(m):
        d, seen = 0, set()
        while parent.get(m) is not None and m not in seen:
            seen.add(m)
            m, d = parent[m], d + 1
        return d
    return sum(depth(o.get("machine")) >= 63 for o in ix.ops if o["op"] == "capture")


def r2099(ix):
    """#2099 (I6a, exploratory) "pause, plug, hibernate": counts hibernates h asked (any outcome: the bug is that it
    hangs) whose two ops before on the machine are an ok pause and then an ok plug, so the plug was made while paused."""
    n = 0
    for lst in ix.ops_on.values():
        for p, g, h in zip(lst, lst[1:], lst[2:]):
            n += p["op"] == "pause" and ok(p) and g["op"] == "plug" and ok(g) and h["op"] == "hibernate"
    return n


def r2847(ix):
    """#2847 (I6b size, exploratory) "grow the probe's disk while it is still made from its image": counts creates
    (any outcome) whose args.probe_grow (driver/driver.py _probe_grow_early) shows the grow answered ok while the disk
    was not yet ready (answer_ready false). A grow that came after the disk was made is not counted: it is kept on both
    arms, so it is not the bug's situation. Whether the made disk then had the image's size is what I6b sees or not."""
    return sum(1 for o in ix.ops if o["op"] == "create"
               and ((o.get("args") or {}).get("probe_grow") or {}).get("status") == "ok"
               and o["args"]["probe_grow"].get("answer_ready") is False)


def _storage_down(ix, lo, hi):
    return any(f.get("fault") == "kill" and f.get("target") == STORAGE and lo <= f["t_send"] <= hi for f in ix.faults)


def r2821(ix):
    """#2821 (I6b size) "Disk Grow with virtax-storage restart in flight": counts ok grows g (args.disk_bytes: the
    probe's disk) during which virtax-storage was down: a kill of it sent in [t_req(g) - STORAGE_RESTART_S,
    t_ack(g)] (the unit comes back STORAGE_RESTART_S after a SIGKILL)."""
    return sum(1 for o in ix.ops if o["op"] == "grow" and ok(o) and "disk_bytes" in (o.get("args") or {})
               and o.get("t_ack") is not None and _storage_down(ix, o["t_req"] - STORAGE_RESTART_S, o["t_ack"]))


def r2017(ix):
    """#2017/#2057 (I3a) "restart virtax-storage between capture request and point ready": counts ok captures k with a
    kill or restart of virtax-storage sent in [t_req(k), ready_t(k)). No workload makes it (docs/limits.md)."""
    return sum(1 for k in ix.ops if k["op"] == "capture" and ok(k) and k.get("t_ack") is not None
               and any(f.get("fault") in ("kill", "restart") and f.get("target") == STORAGE
                       and k["t_req"] <= f["t_send"] < ix.ready_t(k) for f in ix.faults))


def r2979_stages(ix):
    """#2979's stages, each counted on its own: (machines whose own echo flow got a reply, (old, new) address re-use
    pairs, of those the pairs whose new machine heartbeat, of those the pairs whose old machine's flow got a reply:
    r2979)."""
    issued = defaultdict(set)
    for q in ix.probe["echo_req"]:
        issued[q.get("machine")].add(q.get("token"))
    flowed = {r.get("machine") for r in ix.probe["echo"] if r.get("token") in issued.get(r.get("machine"), ())}
    beat = {h.get("machine") for h in ix.probe["heartbeat"]}
    made = [o for o in ix.ops if o["op"] in _MAKES and ok(o) and (o.get("args") or {}).get("addr")]
    reuse = listening = full = 0
    for om in made:
        rm = [o["t_req"] for o in ix.ops_on[om.get("machine")] if o["op"] == "remove"]
        for on in made:
            if on is not om and on["args"]["addr"] == om["args"]["addr"] and rm and on["t_req"] >= min(rm):
                reuse += 1
                listening += on.get("machine") in beat
                full += on.get("machine") in beat and om.get("machine") in flowed
    return len(flowed), reuse, listening, full


def r2979(ix):
    """#2979 (I6b echo) "outbound connection to echo peer, remove machine, new machine gets its address": counts
    (old m, new n) pairs where (1) m received an echo reply carrying a token m itself issued (its flow to the peer
    existed), (2) n was made by an ok create/fork/start_from_point with the same args.addr, asked at or after a remove
    of m was asked, and (3) n's probe reported at least one heartbeat (it ran, with its echo port open). What the bug
    further needs, a conntrack entry that sends m's flow to n, is what the clause then sees or not; on one node the
    peer is the runner's own address, so no masquerade entry forms (docs/limits.md section 5). r2979_stages gives the
    count at each stage."""
    return r2979_stages(ix)[3]


def _first_worker(ix):
    w = {}
    for h in ix.probe["heartbeat"]:
        w.setdefault(h.get("machine"), h.get("worker"))
    return w


def r3073(ix):
    """#3073 (I6a') "concurrent starts from points on one worker": counts pairs of ok start_from_point ops whose
    [t_req, t_ack] overlap and whose machines first heartbeat from one worker. The bug needs more than that: the two
    vmms must read one nanosecond of the wall clock, and no spare vmm be ready; neither is in the history, so this
    counts an upper bound on the trials that reached it."""
    w = _first_worker(ix)
    sfp = [o for o in ix.ops if o["op"] == "start_from_point" and ok(o) and o.get("t_ack") is not None
           and w.get(o.get("machine")) is not None]
    return sum(1 for a, b in combinations(sfp, 2)
               if a["machine"] != b["machine"] and w[a["machine"]] == w[b["machine"]]
               and max(a["t_req"], b["t_req"]) <= min(a["t_ack"], b["t_ack"]))


def r3140(ix):
    """#3140 (I4c) "stop/hibernate under load with heartbeat watch": a second machine placed beside one that is
    stopping but still runs. Counts (stop or hibernate s of m, create c of n) pairs with c ok, t_req(s) < t_req(c),
    and heartbeats of both m and n from one worker received in (t_ack(c), end), end the R of m's first stopped or
    hibernated event after t_req(s) (or the history's end). On F the create is refused, so F does not reach it; I4c
    counts heartbeats only after that event, which is why it cannot see this (ground_truth.yaml known_limit)."""
    beats = defaultdict(list)
    for h in ix.probe["heartbeat"]:
        beats[h.get("machine")].append(h)
    n = 0
    for s in ix.ops:
        if s["op"] not in ("stop", "hibernate") or s.get("machine") is None:
            continue
        m = s["machine"]
        end = next((e["rt"] for e in ix.events_on[m] if e["rt"] > s["t_req"]
                    and e.get("state") in ("stopped", "hibernated")), ix.t_end)
        for c in ix.ops:
            if c["op"] != "create" or not ok(c) or c.get("t_ack") is None or c["t_req"] <= s["t_req"] \
                    or c.get("machine") in (None, m) or c["t_ack"] >= end:
                continue
            wm = {h.get("worker") for h in beats[m] if c["t_ack"] < h["rt"] < end}
            wn = {h.get("worker") for h in beats[c["machine"]] if c["t_ack"] < h["rt"] < end}
            n += bool(wm & wn)
    return n


def r3052(ix):
    """#3052 (I6d, exploratory) "capture while the disk waits for room": counts captures asked (any outcome) once the
    driver had seen the machine's `waiting` say its disk waits for room in the pool (args.until_met true)."""
    return sum(1 for o in ix.ops if o["op"] == "capture" and (o.get("args") or {}).get("until_met") is True)


def r246(ix):
    """#246 (I6e, exploratory promise) "hibernate, capture, ...": counts captures of a machine asked while it was
    hibernated: t_req in [t0(h), next(h)) of an ok hibernate h, with t0 and next as I6e defines them
    (i6e_hibernated._span)."""
    n = 0
    for h in ix.ops:
        if h["op"] != "hibernate" or not ok(h) or h.get("machine") is None or h.get("t_ack") is None:
            continue
        span = i6e_hibernated._span(ix, h)
        if span is not None:
            t0, _nxt, caps = span
            n += sum(1 for c in caps if c["t_req"] >= t0)
    return n


def r2869(ix):
    """#2869 (I6g, exploratory) "resize to 256 MiB; read the record 35 s after the answer": a shrink the guest cannot
    give back, read settled. Counts ok resizes r with a record read at least B after the answer (the read I6g judges)
    followed, before the next op on m, by a size record of m whose mem_bytes exceeds the memory asked (the guest kept
    more than the shrink asked, on either release)."""
    return sum(_kept_shrink(ix, r) for r in ix.ops)


def _kept_shrink(ix, r):
    """r is an ok resize read at least B after its answer, and a size record of its machine after that read and
    before the next op shows the guest kept more memory than r asked."""
    a = r.get("args") or {}
    if r["op"] != "resize" or not ok(r) or a.get("t_read") is None or a.get("read_memory") is None \
            or a.get("memory") is None or a["t_read"] - r["t_ack"] < ix.B:
        return False
    hi = ix.next_op_t(r)
    return any(s.get("machine") == r["machine"] and a["t_read"] <= s.get("host_rt", s["rt"]) < hi
               and (s.get("mem_bytes") or 0) > a["memory"] for s in ix.probe["size"])


def r2027(ix):
    """#2027 (I6g, exploratory) "grow a machine made with `most`, fill /dev/shm, shrink it; read the record 35 s after
    the answer": r2869's count (a settled shrink the guest could not give back, on either release) restricted to
    machines whose ok create gave `most` (args.most_memory, driver/driver.py _create), the machines #2027 is about;
    a machine made without `most` is #2869's situation, not this one."""
    most = {o["machine"] for o in ix.ops if o["op"] == "create" and ok(o) and "most_memory" in (o.get("args") or {})}
    return sum(r.get("machine") in most and _kept_shrink(ix, r) for r in ix.ops)


def r2088(ix):
    """#2088 (I3c, exploratory) "start from the later of two points with the probe's block copied from the earlier":
    counts disk_read records carrying m_s > 0 (the readback I3c judges, after the copy ran from memory) of the lineage
    of an ok start_from_point whose args.probe_disk_from names a point an ok capture made before the capture of the
    start's own point was asked, so the disk given holds an older log than the memory. Only the order of the two
    captures is checked, not that the probe flushed between them, so a gap with no flush would be counted too."""
    cap = {}
    for o in ix.ops:
        if o["op"] in ("capture", "fork") and ok(o) and o.get("point") is not None:
            cap.setdefault(o["point"], o)
    older = set()
    for o in ix.ops:
        a = o.get("args") or {}
        early, late = cap.get(a.get("probe_disk_from")), cap.get(o.get("point"))
        if o["op"] == "start_from_point" and ok(o) and a.get("lineage") is not None and early is not None \
                and late is not None and early["t_ack"] < late["t_req"]:
            older.add(a["lineage"])
    return sum(1 for r in ix.probe["disk_read"] if (r.get("m_s") or 0) > 0 and r.get("lineage") in older)


def settled_clock(ix):
    """I1b: clock samples inside a settled window (what I1b judges, i1_clocks.i1b_margins)."""
    return sum(1 for _ in i1_clocks.i1b_margins(ix))


def settled_size(ix):
    """I6b size: size records inside a settled window with an API size to compare (i6_settle.i6b_sizes)."""
    return sum(1 for _ in i6_settle.i6b_sizes(ix))


def settled_grown_size(ix):
    """I6b size after a grow (#2821's part): settled size records whose API size is an ok grow's args.disk_bytes."""
    return sum(1 for _r, api in i6_settle.i6b_sizes(ix) if api["op"] == "grow")


def settled_beat(ix):
    """I6b heartbeat: heartbeats inside a settled window after a leave-running event (i6_settle.i6b_beats)."""
    return sum(1 for _ in i6_settle.i6b_beats(ix))


ROWS = {
    "#1987": ("I3c", r1987), "#2058": ("I6a", r2058), "#2051": ("I6a", r2051), "#2980": ("I5", r2980),
    "#2447": ("I1c", r2447), "#2726": ("I6a", r2726), "#2821": ("I6b", r2821), "#2979": ("I6b", r2979),
    "#3073": ("I6a'", r3073), "#3140": ("I4c", r3140), "#2017/#2057": ("I3a", r2017),
    "#3052": ("I6d", r3052), "#246": ("I6e", r246), "#2869": ("I6g", r2869),
    "#1992": ("I6a", r1992), "#2099": ("I6a", r2099), "#1935": ("I6a", r1935), "#2398": ("I6a", r2398),
    "#2847": ("I6b", r2847), "#2847b": ("I6b", r2847), "#2088": ("I3c", r2088), "#2027": ("I6g", r2027),
}
STAGES = {"#2979": (("a machine's own echo flow got a reply", "address re-used after a remove",
                      "re-used and the new machine heartbeat", "all three"), r2979_stages)}
JUDGED = {
    "I1b settled clock sample": ("I1b", settled_clock),
    "I6b settled size": ("I6b", settled_size),
    "I6b settled size after a grow": ("I6b", settled_grown_size),
    "I6b settled heartbeat after a leave state": ("I6b", settled_beat),
}
