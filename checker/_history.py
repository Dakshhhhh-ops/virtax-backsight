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
# The states store/recorder.py's event_record gives (docs/history-schema.md): a virtax Phase, removed, failed.
FAIL_STATES = {"failed"}
LEAVE_STATES = {"paused", "hibernated", "stopped", "removed", "failed"}
SUSPEND_OPS = {"pause", "hibernate", "move", "back"}
ORIGIN_OPS = {"fork", "start_from_point"}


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
        self.pi = float(params["pi"])
        self.M = int(params.get("M", 256))
        self.env = env
        self.parent = dict(env.get("lineage_parent", {}))

        recs = sorted(history, key=lambda r: r["rt"])  # stable: ties keep file order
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
        self._next_t = {}
        for lst in self.ops_on.values():
            for a, b in zip(lst, lst[1:]):
                self._next_t[a["id"]] = b["t_req"]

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

    # --- time helpers -------------------------------------------------
    def settled(self, t):
        i = bisect_right(self._mark_t, t) - 1
        return i >= 0 and self._mark_f[i] == 0

    def last_unsettle_before(self, t):
        i = bisect_left(self._unsettle_t, t)
        return self._unsettle_t[i - 1] if i else None

    def next_op_t(self, op):
        return self._next_t.get(op["id"], math.inf)

    def window_end(self, op):
        return min(op["t_req"] + self.B, self.next_op_t(op))

    def terminal_record(self, op):
        """First event (or Moving DONE/FAILED) that ends `op`, inside its window."""
        states = TERMINAL.get(op["op"])
        if states is None:
            return None
        lo, hi = op["t_req"], self.window_end(op)
        m = op.get("machine")
        cands = [e for e in self.events_on[m]
                 if lo <= e["rt"] <= hi and e.get("state") in states | FAIL_STATES]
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

    def g_before(self, L, t):
        s = self.g_rep.get(L)
        return s.max_before(t) if s else 0

    def g_after(self, L, t):
        s = self.g_rep.get(L)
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
