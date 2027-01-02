"""Linearizability of virtax's control plane, per machine: a separate analysis, not a Stage 1 clause.

    analyse(history, env, params, budget=BUDGET) -> {"verdict", "components", "states"}

Pure: no I/O, no clock, no randomness. Same input as checker.check; never registered in checker.CLAUSES, so Stage 1
verdicts do not change. A Wing-Gong-Lowe search (as Knossos and Porcupine run it) for a sequential order of the
driver's ops and virtax's observations that agrees with real time and with the spec below.

Objects (P-compositionality). Every machine and every point is an object. An op that names two (a fork: its child,
its parent and its point; a capture or a start from a point: a machine and a point; a point remove) joins them, and
each connected group is checked on its own. Only machines some sent driver op names are judged: an event of any
other machine (made by an op whose answer never named it) constrains nothing.

Spec: driver/phase_model.py. A machine's phase is absent, running, paused, hibernated, stopped or removed.
  - create, start_from_point, fork make their (new) machine in two steps inside the op: absent -> stopped ->
    running (virtax's first phase event of every machine is stopped>running, raw.from_). A start needs its point
    made and not removed; a fork needs its parent running or paused and makes its point.
  - every other op: legal only from LEGAL_FROM, then AFTER, as phase_model.py has them, widened where virtax or the
    reference model is seen to accept more (widening can hide, never invent, a violation):
      stop is legal from stopped too (virtax acks a forced stop of a stopped machine, checker/i6_settle.py I6a);
      remove from running and paused too (tests/reference_model.py removes running machines; no history shows
      virtax refusing one).
    back needs a machine whose last move or back was a move; capture makes its point; a point remove needs it.
    grow, and unplug's need for a device, are not modelled (disks are not objects here).
  - Ops: ok and waited for: takes effect once, at a point in [t_req, t_ack]. ok and not waited for (args.wait
    false): accepted (precondition checked) in [t_req, t_ack]; its effect comes at any later time, or never (it can
    be overtaken). Any error status (timeout, called off, overtaken, a raised VirtaxError: the codes do not say
    whether virtax acted): may take effect once at any time after t_req, or never, as Knossos treats :info.
    not_sent: never asked, ignored.
  - Faults: a nemesis fault whose pid_map names m may, once, at any time after t_send, set m to any phase (the
    effect of a fault is not specified; I6a' lets a fault explain any leave state).
Observations, each a read at some instant before it reached the recorder (no lower bound: lateness never makes a
violation):
  - a phase event (deduplicated on (at, event_id) as checker._history.Index does: a resend has the same at) says
    the machine was in its `state` then. One machine's events were sent in virtax's order: `at` order when every
    `at` is a number, else receipt order; events that share an `at` are unordered. States other than the five
    phases (failed, a phase number the SDK does not know) are not read.
  - the k-th counted Moving DONE of m says at least k move/back ops of m had taken effect. A DONE counts when a
    Moving step other than DONE of m came after the last counted one (a new move's progress starts again at
    PREPARING), so a DONE sent twice counts once.
Real time: A before B when R(A) < t_req(B), R being t_ack for an op and the receive time for an observation.

Verdict per object group: "linearizable" with a witness order, "not linearizable" with a window (a 1-minimal set of
records that admits no order: removing any one of them makes it linearizable, found by shrink/ddmin.py), or
"undecided" when the search explored more than `budget` states (memoized on (set of placed steps, model state)).
Within the window, a machine whose making op was removed starts in an unknown phase.
"""
import math
from collections import defaultdict

from driver.phase_model import AFTER, LEGAL_FROM
from shrink.ddmin import ddmin

from ._history import Index

BUDGET = 100_000
PHASES = frozenset({"running", "paused", "hibernated", "stopped", "removed"})
ALL = PHASES | {"absent"}
LIVE = PHASES - {"removed"}
LEGAL = {op: frozenset(s) - {"stopping"} for op, s in LEGAL_FROM.items()}
LEGAL["stop"] |= {"stopped"}
LEGAL["remove"] |= {"running", "paused"}
MAKES = ("create", "start_from_point", "fork")
RESETS_MOVED = ("stop", "start", "hibernate", "wake", "remove")
BOTH = frozenset({True, False})
MADE0 = (frozenset({"absent"}), frozenset({False}), 0)  # (phase set, moved set, moves done or None if unknown)
UNKNOWN = (ALL, BOTH, None)
VERDICTS = ("linearizable", "undecided", "not linearizable")  # worst last


class _Step:
    __slots__ = ("rec", "tag", "inv", "resp", "must", "act", "syms")

    def __init__(self, rec, tag, inv, resp, must, act, syms):
        self.rec, self.tag, self.inv, self.resp, self.must, self.act, self.syms = rec, tag, inv, resp, must, act, syms


def _machine_op(op, val, check):
    ph, mv, n = val
    if check:
        ph = ph & LEGAL[op]
        if op == "back":
            mv = mv & {True}
    else:  # the effect of an op accepted earlier: only needs the machine still there
        ph = ph & LIVE
    if not ph or not mv:
        return None
    if op in AFTER:
        ph = frozenset({AFTER[op]})
    if op in ("move", "back"):
        mv, n = frozenset({op == "move"}), None if n is None else n + 1
    elif op in RESETS_MOVED:
        mv = frozenset({False})
    return ph, mv, n


def _apply(act, st, ix):
    """The state after one step, None if the step cannot happen in st. Returns st itself when nothing changes."""
    k = act[0]
    new = list(st)
    if k == "read":
        i = ix[act[1]]
        ph = st[i][0] & act[2]
        if not ph:
            return None
        if ph == st[i][0]:
            return st
        new[i] = (ph, st[i][1], st[i][2])
    elif k == "moves":
        n = st[ix[act[1]]][2]
        return st if n is None or n >= act[2] else None
    elif k == "accept":  # an op not waited for: its precondition now, its effect later ("effect")
        op, m = act[1], act[2]
        ph, mv, n = st[ix[m]]
        ph, mv = ph & LEGAL[op], (mv & {True} if op == "back" else mv)
        if not ph or not mv:
            return None
        new[ix[m]] = (ph, mv, n)
    elif k in ("op", "effect"):
        op, m, p = act[1], act[2], act[3]
        v = _machine_op(op, st[ix[m]], k == "op")
        if v is None:
            return None
        new[ix[m]] = v
        if op == "capture" and p is not None:
            new[ix[p]] = frozenset({True})
    elif k == "made":
        m, parent, make_p, need_p = act[1:]
        ph = st[ix[m]][0] & {"absent"}
        if not ph:
            return None
        if parent is not None:
            pv = st[ix[parent]]
            pph = pv[0] & LEGAL["fork"]
            if not pph:
                return None
            new[ix[parent]] = (pph, pv[1], pv[2])
        if need_p is not None:
            if True not in st[ix[need_p]]:
                return None
            new[ix[need_p]] = frozenset({True})
        if make_p is not None:
            new[ix[make_p]] = frozenset({True})
        new[ix[m]] = (frozenset({"stopped"}), frozenset({False}), 0)
    elif k == "started":
        v = st[ix[act[1]]]
        if "stopped" not in v[0]:
            return None
        new[ix[act[1]]] = (frozenset({"running"}), v[1], v[2])
    elif k == "premove":
        if True not in st[ix[act[1]]]:
            return None
        new[ix[act[1]]] = frozenset({False})
    elif k == "fault":
        v = st[ix[act[1]]]
        if not v[0] & LIVE:
            return None
        new[ix[act[1]]] = (PHASES, BOTH, None)
    else:
        raise ValueError(f"unknown step {k}")
    t = tuple(new)
    return st if t == st else t


def _steps(ix, keep=None):
    """Every step of the history (restricted to records whose id is in `keep`, when given), with the extra orders
    (sub-steps of one op, one machine's events) as (a, b) index pairs."""
    inc = (lambda r: True) if keep is None else (lambda r: r["id"] in keep)
    steps, edges, judged = [], [], set()

    def add(rec, tag, inv, resp, must, act, syms):
        steps.append(_Step(rec, tag, inv, resp, must, act, syms))
        return len(steps) - 1

    for o in ix.ops:
        if not inc(o) or o.get("status") == "not_sent" or o.get("t_req") is None:
            continue
        a, op, m, p = o.get("args") or {}, o["op"], o.get("machine"), o.get("point")
        det = o.get("status") == "ok" and o.get("t_ack") is not None
        inv, resp = o["t_req"], (o["t_ack"] if det else math.inf)
        M, P = (None if m is None else "m:" + m), (None if p is None else "p:" + p)
        if op in MAKES:
            if M is None:
                continue  # no machine was named: nothing to judge
            par = "m:" + a["parent"] if op == "fork" and a.get("parent") is not None else None
            s1 = add(o, "made", inv, resp, det,
                     ("made", M, par, P if op == "fork" else None, P if op == "start_from_point" else None),
                     [x for x in (M, par, P) if x])
            s2 = add(o, "started", inv, resp, det, ("started", M), [M])
            edges.append((s1, s2))
            judged |= {M} | ({par} if par else set())
        elif op == "remove" and M is None:
            if P is not None:
                add(o, "", inv, resp, det, ("premove", P), [P])
        elif op in LEGAL and M is not None:
            syms = [M] + ([P] if op == "capture" and P else [])
            Pc = P if op == "capture" else None
            if det and a.get("wait", True) is False:
                s1 = add(o, "accepted", inv, resp, True, ("accept", op, M, None), [M])
                s2 = add(o, "took effect", inv, math.inf, False, ("effect", op, M, Pc), syms)
                edges.append((s1, s2))
            else:
                add(o, "" if det else "took effect", inv, resp, det, ("op", op, M, Pc), syms)
            judged.add(M)
    for f in ix.faults:
        if not inc(f):
            continue
        named = sorted({x for ms in (f.get("pid_map") or {}).values() for x in ms})
        for m in named:
            if "m:" + m in judged:
                add(f, f"may change {m}", f["t_send"], math.inf, False, ("fault", "m:" + m), ["m:" + m])
    for m, evs in ix.events_on.items():
        M = "m:" + str(m)
        if M not in judged:
            continue
        evs = [e for e in evs if inc(e) and e.get("state") in PHASES]
        if all(isinstance(e.get("at"), (int, float)) and not isinstance(e.get("at"), bool) for e in evs):
            evs = sorted(evs, key=lambda e: e["at"])  # stable: equal `at` keep receipt order, and stay unordered
            order = lambda a, b: a["at"] < b["at"]  # noqa: E731
        else:
            order = lambda a, b: True  # noqa: E731 - receipt order
        idx = []
        for e in evs:
            s = add(e, "", -math.inf, e["rt"], True, ("read", M, frozenset({e["state"]})), [M])
            edges += [(j, s) for j, ej in idx if order(ej, e)]
            idx.append((s, e))
    for m, mv in ix.moving_on.items():
        M = "m:" + str(m)
        if M not in judged:
            continue
        k, fresh = 0, True
        for s in mv:
            if not inc(s):
                continue
            if s.get("step") != "DONE":
                fresh = True
            elif fresh:
                k, fresh = k + 1, False
                add(s, f"{k} moves done", -math.inf, s["rt"], True, ("moves", M, k), [M])
    return steps, edges


def _groups(steps, edges):
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for s in steps:
        for y in s.syms[1:]:
            parent[find(s.syms[0])] = find(y)
    by = defaultdict(list)
    for i, s in enumerate(steps):
        by[find(s.syms[0])].append(i)
    return sorted(by.values(), key=lambda g: min(steps[i].inv if steps[i].inv > -math.inf else steps[i].resp
                                                  for i in g))


def _search(steps, edges, budget):
    """('linearizable', order) | ('not linearizable', None) | ('undecided', None), and the states explored."""
    n = len(steps)
    syms = sorted({y for s in steps for y in s.syms})
    ix = {y: i for i, y in enumerate(syms)}
    made = {s.act[1] for s in steps if s.act[0] == "made"}
    made_p = {s.act[3] for s in steps if s.act[0] == "made" and s.act[3]} | \
             {s.act[3] for s in steps if s.act[0] in ("op", "effect") and s.act[1] == "capture" and s.act[3]}
    init = tuple((MADE0 if y in made else UNKNOWN) if y.startswith("m:") else
                 (frozenset({False}) if y in made_p else BOTH) for y in syms)
    pred = [0] * n
    for i, b in enumerate(steps):
        for j, a in enumerate(steps):
            if a.resp < b.inv:
                pred[i] |= 1 << j
    for a, b in edges:  # indices into steps
        pred[b] |= 1 << a
    must = sum(1 << i for i, s in enumerate(steps) if s.must)
    order = sorted(range(n), key=lambda i: (not steps[i].must, steps[i].inv, steps[i].resp))
    seen = {(0, init): None}
    stack = [(0, init)]
    explored = 0
    while stack:
        key = stack.pop()
        mask, st = key
        if mask & must == must:
            out = []
            while seen[key] is not None:
                key, i = seen[key]
                out.append(steps[i])
            return "linearizable", out[::-1], explored
        explored += 1
        if explored > budget:
            return "undecided", None, explored
        succ = []
        for i in order:
            if mask >> i & 1 or pred[i] & ~mask:
                continue
            st2 = _apply(steps[i].act, st, ix)
            if st2 is None:
                continue
            if st2 is st and steps[i].act[0] in ("read", "moves"):
                # an observation that holds now goes now: moving it earlier keeps every other step's order and state
                succ = [(i, st2)]
                break
            succ.append((i, st2))
        for i, st2 in reversed(succ):
            k2 = (mask | 1 << i, st2)
            if k2 not in seen:
                seen[k2] = (key, i)
                stack.append(k2)
    return "not linearizable", None, explored


def _describe(r, t0):
    if r["src"] == "driver":
        what = f"{r.get('op_id')} {r['op']} {r.get('machine') or r.get('point')} {r.get('status')}"
        return f"{what} [{r['t_req'] - t0:.3f}, {(r.get('t_ack') or r['t_req']) - t0:.3f}]"
    if r["src"] == "event":
        return f"event {r.get('machine')} {r.get('state')} at R {r['rt'] - t0:.3f}"
    if r["src"] == "moving":
        return f"moving {r.get('machine')} {r.get('step')} at R {r['rt'] - t0:.3f}"
    return f"fault {r.get('fault')} {r.get('target')} at {r['t_send'] - t0:.3f}"


def analyse(history, env, params, budget=BUDGET):
    ix = Index(history, env, params)
    t0 = min((r["rt"] for r in history), default=0.0)
    steps, edges = _steps(ix)
    comps, total = [], 0
    for g in _groups(steps, edges):
        gs = [steps[i] for i in g]
        gi = {i: k for k, i in enumerate(g)}
        ge = [(gi[a], gi[b]) for a, b in edges if a in gi and b in gi]
        verdict, order, n = _search(gs, ge, budget)
        total += n
        machines = sorted({y[2:] for s in gs for y in s.syms if y.startswith("m:")})
        c = {"machines": machines, "verdict": verdict, "states": n}
        if order is not None:
            c["witness"] = [s.rec["id"] + (f":{s.tag}" if s.tag else "") for s in order]
        if verdict == "not linearizable":
            c["window"] = _window(ix, gs, budget, t0)
        comps.append(c)
    worst = max((VERDICTS.index(c["verdict"]) for c in comps), default=0)
    return {"verdict": VERDICTS[worst], "components": comps, "states": total}


def _window(ix, gs, budget, t0):
    recs = sorted({id(s.rec): s.rec for s in gs}.values(), key=lambda r: (r.get("t_req", r["rt"]), r["id"]))

    def fails(sub):
        st, ed = _steps(ix, keep={r["id"] for r in sub})
        return _search(st, ed, budget)[0] == "not linearizable"

    core = ddmin(recs, fails)
    return {"records": [r["id"] for r in core], "detail": [_describe(r, t0) for r in core]}
