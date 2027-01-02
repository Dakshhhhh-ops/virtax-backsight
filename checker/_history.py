"""Pure, read-only index over one recorded history (docs/history-schema.md).

Nothing here decides a violation; it only answers lookups the clause
functions share. Field interpretations the schema leaves open are listed in
checker/__init__.py under "Reading of the schema".
"""
from bisect import bisect_left, bisect_right
from collections import defaultdict
import math

NS = 1_000_000_000
REPORT_EVERY = 256  # the canary writer reports g every 256 writes (v4)

# Event state that ends each accepted asynchronous op. Ops not listed
# (capture, grow) are terminal when their own status is acked.
TERMINAL = {
    "create": {"running"}, "start_from_point": {"running"}, "fork": {"running"},
    "start": {"running"}, "wake": {"running"}, "resume": {"running"},
    "move": {"running"}, "back": {"running"}, "hibernate": {"hibernated"},
    "stop": {"stopped"}, "remove": {"removed"}, "pause": {"paused"},
}
# virtax's default stop grace: "ended when `grace` has passed: 10 seconds unless said" (sdk machine.stop).
STOP_GRACE_S = 10.0
# The states store/recorder.py's event_record gives (docs/history-schema.md): a virtax Phase, removed, failed.
FAIL_STATES = {"failed"}
LEAVE_STATES = {"paused", "hibernated", "stopped", "removed", "failed"}
ORIGIN_OPS = {"fork", "start_from_point"}
# Ops after which a paused or hibernated guest may run again, or that end it (checker/revised.py, deviation D4).
RELEASE_OPS = {"resume", "wake", "stop", "remove", "start", "move", "back"}
_ALL = object()  # g_before / g_after: every boot of the lineage (checker.check's reading)


def V(clause, recs, detail):
    return {"clause": clause, "record_ids": [r["id"] for r in recs], "detail": detail}


def ok(op):
    return op.get("status") == "ok"


class _Series:
    """(rt, value) pairs sorted by rt with prefix-max and suffix-min."""

    def __init__(self, pairs):
        pairs = sorted(pairs)
        self.t = [p[0] for p in pairs]
        self.pmax, m = [], -math.inf
        for _, v in pairs:
            m = max(m, v)
            self.pmax.append(m)
        self.smin, m = [0] * len(pairs), math.inf
        for i in range(len(pairs) - 1, -1, -1):
            m = min(m, pairs[i][1])
            self.smin[i] = m

    def max_before(self, t, default=0):
        i = bisect_left(self.t, t)  # strictly before t
        return self.pmax[i - 1] if i else default

    def min_after(self, t):
        i = bisect_right(self.t, t)  # strictly after t
        return self.smin[i] if i < len(self.t) else None


class Index:
    def __init__(self, history, env, params):
        env = env or {}
        self.p = params
        self.B = float(params["B"])
        self.eps_ev = float(params["epsilon_ev"])
        self.pi = float(params["pi"])
        self.M = int(params.get("M", 256))
        self.env = env
        self.parent = dict(env.get("lineage_parent", {}))

        recs = sorted(history, key=lambda r: r["rt"])  # stable: ties keep file order
        self.t_end = recs[-1]["rt"] if recs else 0.0
        by = defaultdict(list)
        for r in recs:
            by[r["src"]].append(r)
        self.ops = sorted(by["driver"], key=lambda o: o["t_req"])
        seen, self.events = set(), []
        for e in by["event"]:  # dedupe on (at, event_id), keep first receipt
            k = (e.get("at"), e.get("event_id"))
            if k not in seen:
                seen.add(k)
                self.events.append(e)
        self.moving = by["moving"]
        self.faults = sorted(by["nemesis"], key=lambda f: f["t_send"])
        self.harness = by["harness"]
        self.probe = defaultdict(list)
        for r in by["probe"]:
            self.probe[r.get("kind")].append(r)

        self.ops_on = defaultdict(list)
        for o in self.ops:
            self.ops_on[o.get("machine")].append(o)
        self.events_on = defaultdict(list)
        for e in self.events:
            self.events_on[e.get("machine")].append(e)
        self.moving_on = defaultdict(list)
        for s in self.moving:
            self.moving_on[s.get("machine")].append(s)

        # next op on the same machine (the driver serialises ops per machine)
        self._next_t, self._next_ack = {}, {}
        for lst in self.ops_on.values():
            for a, b in zip(lst, lst[1:]):
                self._next_t[a["id"]] = b["t_req"]
                self._next_ack[a["id"]] = b.get("t_ack")

        # settled windows: a 'settled' marker, cancelled by any later op or fault
        marks = [(h["rt"], 0) for h in self.harness if h.get("kind") == "settled"]
        marks += [(o["t_req"], 1) for o in self.ops] + [(f["t_send"], 1) for f in self.faults]
        marks.sort()  # on a tie the unsettling mark sorts last and wins
        self._mark_t = [m[0] for m in marks]
        self._mark_f = [m[1] for m in marks]
        self._unsettle_t = sorted([o["t_req"] for o in self.ops] + [f["t_send"] for f in self.faults])

        self.g_rep = {L: _Series([(r["rt"], r["g"]) for r in rs])
                      for L, rs in _group(self.probe["canary_g"], "lineage").items()}
        self.flushed = {L: _Series([(r["rt"], r["s"]) for r in rs])
                        for L, rs in _group(self.probe["disk_flushed"], "lineage").items()}
        self._origin = {}
        for o in self.ops:
            if o["op"] in ORIGIN_OPS and ok(o) and (o.get("args") or {}).get("lineage") is not None:
                self._origin.setdefault(o["args"]["lineage"], o)
        self._capture_by_point = {}
        for o in self.ops:
            if o["op"] in ("capture", "fork") and ok(o) and o.get("point") is not None:
                self._capture_by_point.setdefault(o["point"], o)
        # When each point was first reported ready: its point_ready event, or the ack of an ok start from it (the
        # driver reads the point ready before it starts a machine from it).
        self._ready_t = {}
        for e in self.events:
            pt = (e.get("raw") or {}).get("point")
            if e.get("kind") == "point_ready" and pt is not None:
                self._ready_t[pt] = min(self._ready_t.get(pt, math.inf), e["rt"])
        for o in self.ops:
            if o["op"] == "start_from_point" and ok(o) and o.get("point") is not None and o.get("t_ack") is not None:
                self._ready_t[o["point"]] = min(self._ready_t.get(o["point"], math.inf), o["t_ack"])

    # --- time helpers -------------------------------------------------
    def settled(self, t):
        i = bisect_right(self._mark_t, t) - 1
        return i >= 0 and self._mark_f[i] == 0

    def last_unsettle_before(self, t):
        i = bisect_left(self._unsettle_t, t)
        return self._unsettle_t[i - 1] if i else None

    def next_op_t(self, op):
        return self._next_t.get(op["id"], math.inf)

    def bound(self, op):
        """How long `op` may take: B, plus the stop grace for a stop that is not forced (virtax gives a running
        machine `grace` to shut down before it ends it, default 10 s)."""
        a = op.get("args") or {}
        if op["op"] != "stop" or a.get("force"):
            return self.B
        return self.B + float(a.get("grace_s", STOP_GRACE_S))

    def window_end(self, op):
        """End of the op's own slot on its machine: min(t_req + B, t_req of the next op on it). I4b matches a
        move's switch-over inside it."""
        return min(op["t_req"] + self.B, self.next_op_t(op))

    def settle_end(self, op):
        """End of W(o), the window for the op's terminal event. A waited op's terminal event is the change its ack
        saw: it may reach the recorder up to epsilon_ev after the ack, even when the next op on the machine was
        already asked. An op not waited for (args.wait false) has until its bound, or until epsilon_ev after the next
        op on the machine was acked, since what happens to the machine from then on can be the next op's doing."""
        a = op.get("args") or {}
        if a.get("wait", True) is not False and op.get("t_ack") is not None:
            return op["t_ack"] + self.eps_ev
        nxt = self._next_ack.get(op["id"])
        if op["id"] in self._next_t and nxt is None:
            nxt = self._next_t[op["id"]]  # the next op never acked: its request is the last safe bound
        return min(op["t_req"] + self.bound(op), math.inf if nxt is None else nxt + self.eps_ev)

    def already_in(self, op):
        """The machine was already in the op's target state when it was asked: the latest phase event of the machine
        received before t_req names that state. virtax sends a machine_phase event only when the phase changes
        (control/bin/src/cluster.rs differences_since, `was.phase != machine.phase`), so such an op has no event of
        its own and is settled by its ack."""
        states = TERMINAL.get(op["op"], set())
        before = [e for e in self.events_on[op.get("machine")] if e["rt"] < op["t_req"] and e.get("state") is not None]
        return bool(before) and before[-1]["state"] in states

    def _claimed_later(self, op, e):
        """A later op on the machine, asked before e arrived, whose own change e can be: e is that op's, not op's."""
        st = e.get("state")
        return any(o2["t_req"] > op["t_req"] and o2["t_req"] <= e["rt"]
                   and (st in TERMINAL.get(o2["op"], ()) or st in FAIL_STATES)
                   for o2 in self.ops_on[op.get("machine")])

    def terminal_record(self, op):
        """The event (or Moving DONE/FAILED) that ends `op` inside W(o), or None. For a waited op an event that a
        later op on the machine, already asked when it arrived, could have caused is that op's, so a missing change is
        not covered by the next one's. An op not waited for may be ended by the op that overtakes it."""
        states = TERMINAL.get(op["op"])
        if states is None:
            return None
        lo, hi = op["t_req"], self.settle_end(op)
        m = op.get("machine")
        waited = (op.get("args") or {}).get("wait", True) is not False
        cands = [e for e in self.events_on[m]
                 if lo <= e["rt"] <= hi and e.get("state") in states | FAIL_STATES
                 and not (waited and self._claimed_later(op, e))]
        if op["op"] in ("move", "back"):
            cands += [s for s in self.moving_on[m]
                      if lo <= s["rt"] <= hi and s.get("step") in ("DONE", "FAILED")]
        return min(cands, key=lambda r: r["rt"]) if cands else None

    def leave_settle_t(self, e):
        """t_settle of a leave-running event: max(event rt, ack of the op that caused it)."""
        t = e["rt"]
        before = [o for o in self.ops_on[e.get("machine")] if o["t_req"] <= e["rt"]]
        if before and before[-1].get("t_ack") is not None:
            t = max(t, before[-1]["t_ack"])
        return t

    def held_windows(self, machine, hold_until_release=False):
        """[start, end] host-clock spans in which virtax may hold `machine`'s guest still by design (I1d, I6d): a
        capture from t_req to its point's readiness (at most B), a move, back, start from a point or fork from t_req
        to its ack (a new copy is held until it runs), a pause or hibernate from t_req to the ack of the next op on
        the machine, and the parent of a fork from t_req to the fork's ack. With hold_until_release (checker/revised.py
        D4 only) a pause or hibernate holds until the ack of the next op in RELEASE_OPS, not of the next op of any kind:
        a capture, grow or plug of a suspended machine leaves it suspended."""
        w = []
        for o in self.ops_on[machine]:
            t_ack = o.get("t_ack")
            if t_ack is None:
                continue
            if o["op"] == "capture":
                w.append((o["t_req"], min(self.ready_t(o) if ok(o) else t_ack, o["t_req"] + self.B)))
            elif o["op"] in ("move", "back", "start_from_point", "fork"):
                w.append((o["t_req"], t_ack))
            elif o["op"] in ("pause", "hibernate") and hold_until_release:
                later = self.ops_on[machine][self.ops_on[machine].index(o) + 1:]
                rel = next((q for q in later if q["op"] in RELEASE_OPS), None)
                w.append((o["t_req"], math.inf if rel is None else (rel.get("t_ack") or rel["t_req"])))
            elif o["op"] in ("pause", "hibernate"):
                nxt = self._next_ack.get(o["id"]) or self.next_op_t(o)
                w.append((o["t_req"], nxt))
        w += [(o["t_req"], o["t_ack"]) for o in self.ops
              if o["op"] == "fork" and (o.get("args") or {}).get("parent") == machine and o.get("t_ack") is not None]
        return w

    # --- lineage helpers ----------------------------------------------
    def ancestors(self, L):
        out, seen = [], {L}
        while L in self.parent and self.parent[L] not in seen:
            L = self.parent[L]
            seen.add(L)
            out.append(L)
        return out

    def capture_of(self, L):
        """The op whose cut lineage L started from, or None for a root lineage."""
        o = self._origin.get(L)
        if o is None:
            return None
        if o["op"] == "fork":
            return o
        return self._capture_by_point.get(o.get("point"))

    def ready_t(self, k):
        """When capture (or fork) k's point was reported ready, which is when its cut has been taken. A capture the
        driver waited for (and a fork, which waits) is ready at its ack. One not waited for (args.wait false) is
        acked at once and the point is cut later, so it is ready at the first report of readiness after the ack: the
        point_ready event of its point, or the ack of an ok start from it; +inf if neither reached the history."""
        if (k.get("args") or {}).get("wait", True) is not False or k["op"] == "fork":
            return k["t_ack"]
        return max(k["t_ack"], self._ready_t.get(k.get("point"), math.inf))

    def _g_series(self, L, boot):
        if boot is _ALL:
            return self.g_rep.get(L)
        if not hasattr(self, "_g_boot"):
            # per (lineage, boot): canary_g reports plus both ends of each canary_g_span (real reports finalize folded;
            # the span's inner ones are lost, which can only widen an I2b/I2c window, never narrow it)
            pairs = defaultdict(list)
            for r in self.probe["canary_g"]:
                pairs[(r.get("lineage"), r.get("boot"))].append((r["rt"], r["g"]))
            for r in self.probe["canary_g_span"]:
                pairs[(r.get("lineage"), r.get("boot"))] += [(r["rt_from"], r["g_from"]), (r["rt_to"], r["g_to"])]
            self._g_boot = {k: _Series(v) for k, v in pairs.items()}
        return self._g_boot.get((L, boot))

    def g_before(self, L, t, boot=_ALL):
        """Largest g lineage L reported with R < t (0 if none); with `boot`, of that boot only (checker/revised.py D2)."""
        s = self._g_series(L, boot)
        return s.max_before(t) if s else 0

    def g_after(self, L, t, boot=_ALL):
        s = self._g_series(L, boot)
        return s.min_after(t) if s else None

    def flushed_bound(self, L, t):
        """Largest seq whose flushed(s) reached the recorder before t, in L or
        (up to the capture) in L's ancestors, whose log L inherited."""
        s = self.flushed.get(L)
        best = s.max_before(t) if s else 0
        cap = self.capture_of(L)
        if cap is not None and L in self.parent:
            best = max(best, self.flushed_bound(self.parent[L], min(t, cap["t_req"])))
        return best

    def copies(self, kind):
        """Probe records of `kind` grouped per copy and boot (machine, lineage, boot), by probe seq: seq and the
        guest clocks start again when a machine boots again."""
        g = defaultdict(list)
        for r in self.probe[kind]:
            g[(r.get("machine"), r.get("lineage"), r.get("boot"))].append(r)
        for v in g.values():
            v.sort(key=lambda r: r["seq"])
        return g


def overlap(lo, hi, windows):
    """Length of [lo, hi] covered by the union of `windows`."""
    total, end = 0.0, lo
    for a, b in sorted(windows):
        a, b = max(a, end), min(b, hi)
        if b > a:
            total += b - a
            end = b
    return total


def _group(recs, key):
    g = defaultdict(list)
    for r in recs:
        g[r.get(key)].append(r)
    return g


def cut_interval(pages, M):
    """Set of counters g* consistent with the pages read, as (lo, hi), or None
    if no single g* explains them (a torn cut).  Page i holds the last write
    g' <= g* with g' = i (mod M); an unwritten page (g=0) is next written at
    g = i (g = M for page 0)."""
    lo, hi = 0, math.inf
    for i, _lin, g in pages:
        if g > 0 and g % M != i % M:
            return None
        lo = max(lo, g)
        nxt = g + M if g > 0 else (i if i > 0 else M)
        hi = min(hi, nxt - 1)
    return (lo, hi) if lo <= hi else None
