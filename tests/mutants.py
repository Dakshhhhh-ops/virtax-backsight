"""Mutators over recorded histories, for checking the checker.

Each mutator takes (history, env, params, rng) and returns (history', env')
or None when the history has no target for it. Histories are never changed in
place: touched records are copied. KILLING[name] = (mutator, clause that must
be reported); EQUIVALENT mutators describe legal behaviour and must not be
flagged at all.
"""
import copy

NS = 1_000_000_000

_TERM = {
    "create": {"running"}, "start_from_point": {"running"}, "fork": {"running"},
    "wake": {"running"}, "resume": {"running"}, "hibernate": {"hibernated"},
    "stop": {"stopped"}, "remove": {"removed"}, "pause": {"paused"},
}


def _replace(h, old, new):
    return [new if r is old else r for r in h]


def _kind(h, kind):
    return [r for r in h if r["src"] == "probe" and r.get("kind") == kind]


def _ops(h, *kinds):
    return sorted([r for r in h if r["src"] == "driver" and r["op"] in kinds and r["status"] == "ok"],
                  key=lambda o: o["t_req"])


def _next_op_t(h, o):
    later = [x["t_req"] for x in h if x["src"] == "driver" and x.get("machine") == o.get("machine")
             and x["t_req"] > o["t_req"]]
    return min(later, default=float("inf"))


def _fresh_id(h, tag):
    return f"mut-{tag}-{len(h)}"


def _settle(h, o, state):
    e = min((e for e in h if e["src"] == "event" and e["machine"] == o["machine"]
             and e["rt"] >= o["t_req"] and e["state"] == state), key=lambda e: e["rt"], default=None)
    return None if e is None else max(o["t_ack"], e["rt"])


def _roll_back_page(r, rng, M):
    """One written page of a read rolled back one sweep. Not the newest page: rolling that back is just the
    consistent cut at g - 1 (probe/src/lie.rs tear())."""
    top = max((p[2] for p in r["pages"]), default=0)
    idx = [k for k, p in enumerate(r["pages"]) if 0 < p[2] < top]
    if not idx:
        return None
    k = rng.choice(idx)
    new = dict(r, pages=copy.deepcopy(r["pages"]))
    i, lin, g = new["pages"][k]
    new["pages"][k] = [i, lin, g - M] if g > M else [i, None, 0]
    return new


def _read_after(h, o, kind, **match):
    t = o["t_ack"]
    cands = [r for r in _kind(h, kind) if r["machine"] == o["machine"] and r["rt"] > t
             and all(r.get(k) == v for k, v in match.items())]
    return min(cands, key=lambda r: r["rt"], default=None)


# ---- killing mutants ---------------------------------------------------------
def m1(h, env, p, rng):
    groups = {}
    for r in _kind(h, "clock"):
        groups.setdefault((r["machine"], r["lineage"]), []).append(r)
    groups = [sorted(g, key=lambda r: r["seq"]) for g in groups.values() if len(g) > 1]
    if not groups:
        return None
    g = rng.choice(groups)
    k = rng.randrange(1, len(g))
    return _replace(h, g[k], dict(g[k], mono=g[k - 1]["mono"] - 1)), env


def m2(h, env, p, rng):
    """A sibling's page leaks into a copy's read. The real probe tags a page with the sibling's own lineage only
    after the driver handed the sibling its lineage config, which is after the op that made it was acked
    (driver/driver.py _give_lineage); so the leaked page is put only in a read that arrives after that ack."""
    par = env["lineage_parent"]
    tagged_from = {o["args"]["lineage"]: o["t_ack"] for o in _ops(h, "create", "fork", "start_from_point")
                   if (o.get("args") or {}).get("lineage") and o["args"].get("lineage_config", "ok") == "ok"}

    def sibs(r):
        return [c for c in par if c != r["lineage"] and par[c] == par.get(r["lineage"])
                and c in tagged_from and tagged_from[c] < r["rt"]]

    reads = [r for r in _kind(h, "canary_read") if r["lineage"] in par and sibs(r)]
    if not reads:
        return None
    r = rng.choice(reads)
    sib = rng.choice(sibs(r))
    new = dict(r, pages=copy.deepcopy(r["pages"]))
    k = rng.choice([k for k, pg in enumerate(new["pages"]) if pg[2] > 0])
    new["pages"][k][1] = sib
    return _replace(h, r, new), env


def m3(h, env, p, rng):
    reads = [r for r in _kind(h, "canary_read") if r["before_first_write"] and r["lineage"] in env["lineage_parent"]]
    if not reads:
        return None
    r = rng.choice(reads)
    new = _roll_back_page(r, rng, int(p["M"]))
    return None if new is None else (_replace(h, r, new), env)


def m4(h, env, p, rng):
    """I2c: the first read after a move, back or wake lost a write the copy had reported before the op (a page rolled
    back one sweep). Only pages written at or before that reported g: losing a later write is not visible to I2c."""
    M = int(p["M"])
    cands = []
    for o in _ops(h, "move", "back", "wake"):
        r = _read_after(h, o, "canary_read", before_first_write=False)
        if r is None:
            continue
        gb = max((g["g"] for g in _kind(h, "canary_g") if g["lineage"] == r["lineage"] and g["rt"] < o["t_req"]),
                 default=0)
        pages = [k for k, pg in enumerate(r["pages"]) if 0 < pg[2] <= gb]
        if pages:
            cands.append((r, pages))
    if not cands:
        return None
    r, pages = rng.choice(cands)
    new = dict(r, pages=copy.deepcopy(r["pages"]))
    k = rng.choice(pages)
    i, lin, g = new["pages"][k]
    new["pages"][k] = [i, lin, g - M] if g > M else [i, None, 0]
    return _replace(h, r, new), env


def m5(h, env, p, rng):
    cands = []
    for o in _ops(h, "move", "back"):
        r = _read_after(h, o, "disk_read")
        if r is None:
            continue
        fl = [f["s"] for f in _kind(h, "disk_flushed") if f["lineage"] == r["lineage"] and f["rt"] < o["t_req"]]
        if fl and max(fl) >= 1:
            cands.append((r, max(fl)))
    if not cands:
        return None
    r, s = rng.choice(cands)
    return _replace(h, r, dict(r, prefix_end=s - 1)), env


def m6(h, env, p, rng):
    reads = [r for r in _kind(h, "disk_read") if r["lineage"] in env["lineage_parent"] and (r.get("m_s") or 0) > 0]
    if not reads:
        return None
    r = rng.choice(reads)
    return _replace(h, r, dict(r, prefix_end=r["m_s"] - 1)), env


def m7(h, env, p, rng):
    reads = _kind(h, "disk_read")
    if not reads:
        return None
    r = rng.choice(reads)
    return _replace(h, r, dict(r, fresh_nonzero=[rng.randrange(1, 4096)])), env


def m8(h, env, p, rng):
    hbs = _kind(h, "heartbeat")
    if not hbs:
        return None
    hb = rng.choice(hbs)
    workers = sorted({r["worker"] for r in h if r["src"] == "probe"} - {hb["worker"]}) or ["w-forged"]
    dup = dict(hb, id=_fresh_id(h, "m8"), worker=rng.choice(workers), rt=hb["rt"] + 1e-4)
    return h + [dup], env


def _more_heartbeats(h, m, rts, tag):
    """Heartbeats of machine m at rts, shaped as m's last real heartbeat (boot, lineage, worker, src_id as the real
    ones; no host_rt), with seqs after every seq m's records hold; None if m sent no heartbeat. Real finalized
    histories hold probe records without seq (canary_g_span) and clock records without worker."""
    hbs = [r for r in _kind(h, "heartbeat") if r["machine"] == m]
    if not hbs:
        return None
    last = max(hbs, key=lambda r: r["seq"])
    top = max(r["seq"] for r in h if r["src"] == "probe" and r.get("machine") == m and "seq" in r)
    out = []
    for j, rt in enumerate(rts):
        r = dict(last, rt=rt, id=_fresh_id(h, f"{tag}{j}"), seq=top + 1 + j)
        r.pop("host_rt", None)
        out.append(r)
    return out


def m9(h, env, p, rng):
    pi = float(p["pi"])
    cands = []
    for o in _ops(h, "stop", "hibernate"):
        ts = _settle(h, o, "stopped" if o["op"] == "stop" else "hibernated")
        if ts is not None and ts + 3 * pi < _next_op_t(h, o):
            cands.append((o, ts))
    if not cands:
        return None
    o, ts = rng.choice(cands)
    hb = _more_heartbeats(h, o["machine"], [ts + 3 * pi], "m9")
    return None if hb is None else (h + hb, env)


def m10(h, env, p, rng):
    by_point = {}
    for o in _ops(h, "start_from_point", "fork"):
        by_point.setdefault(o["point"], []).append(o["machine"])
    pairs = [ms for ms in by_point.values() if len(ms) > 1]
    if not pairs:
        return None
    a, b = rng.sample(rng.choice(pairs), 2)
    ea = next(r for r in _kind(h, "entropy") if r["machine"] == a)
    eb = next(r for r in _kind(h, "entropy") if r["machine"] == b)
    return _replace(h, eb, dict(eb, sample=ea["sample"])), env


def _siblings(h):
    by_point = {}
    for o in _ops(h, "start_from_point", "fork"):
        by_point.setdefault(o["point"], []).append(o)
    return [os for os in by_point.values() if len(os) > 1]


def m20(h, env, p, rng):
    """I5 (#2980): two machines carried on from one point draw the same first random bytes: the kernel RNG state came
    with the point and nothing reseeded it before the probe's drawer ran. Their hook samples, taken later, differ."""
    sib = _siblings(h)
    if not sib:
        return None
    a, b = rng.sample(rng.choice(sib), 2)
    draws = sorted(_kind(h, "entropy_draw"), key=lambda r: r["seq"])
    da = next((r for r in draws if r["machine"] == a["machine"] and r["rt"] >= a["t_req"]), None)
    db = next((r for r in draws if r["machine"] == b["machine"] and r["rt"] >= b["t_req"]), None)
    if da is None or db is None:
        return None
    return _replace(h, db, dict(db, sample=da["sample"])), env


def m11(h, env, p, rng):
    B = float(p["B"])
    ops = _ops(h, *_TERM)
    if not ops:
        return None
    o = rng.choice(ops)
    hi = min(o["t_req"] + B, _next_op_t(h, o))
    keys = {(e["at"], e["event_id"]) for e in h if e["src"] == "event" and e["machine"] == o["machine"]
            and o["t_req"] <= e["rt"] <= hi and e["state"] in _TERM[o["op"]] | {"error", "failed"}}
    if not keys:
        return None
    return [r for r in h if not (r["src"] == "event" and (r["at"], r["event_id"]) in keys)], env


def m12(h, env, p, rng):
    """A `stopped` event inside the history for a machine no op touched in the B before it: one that is created later."""
    t0 = min(r["rt"] for r in h)
    first = {}
    for x in h:
        if x["src"] == "driver" and x.get("machine") is not None:
            first[x["machine"]] = min(first.get(x["machine"], x["t_req"]), x["t_req"])
    late = sorted(m for m, t in first.items() if t > t0)
    if not late:
        return None
    m = rng.choice(late)
    t = t0 + (first[m] - t0) * rng.uniform(0.2, 0.8)
    ev = {"src": "event", "rt": t, "id": _fresh_id(h, "m12"), "at": round(t, 6), "event_id": "mut-exit",
          "kind": "machine", "machine": m, "state": "stopped", "raw": {}}
    i = max((j + 1 for j, r in enumerate(h) if r["rt"] <= t), default=0)
    return h[:i] + [ev] + h[i:], env


def m13(h, env, p, rng):
    s = _kind(h, "size")
    if not s:
        return None
    r = rng.choice(s)
    return _replace(h, r, dict(r, disk_bytes=r["disk_bytes"] + 4096)), env


def m14(h, env, p, rng):
    """A reply to one copy's echo request received by another machine (#2979: the old flow reaches the address's new holder)."""
    echoes = _kind(h, "echo")
    ms = sorted({o["machine"] for o in _ops(h, "create", "fork", "start_from_point")})
    if not echoes or len(ms) < 2:
        return None
    r = rng.choice(echoes)
    return _replace(h, r, dict(r, machine=rng.choice([m for m in ms if m != r["machine"]]))), env


def m15(h, env, p, rng):
    recs = [r for r in h if r["src"] == "harness" and "pool_used" in r]
    if not recs:
        return None
    bad = env["pool_baseline"] + int(p["delta_pool"]) + 1
    out = h
    for r in recs:
        out = _replace(out, r, dict(r, pool_used=bad))
    return out, env


def m16(h, env, p, rng):
    """I1b: guest CLOCK_REALTIME not stepped on wake, so it lags by the time the machine sat hibernated."""
    cands = []
    for w in _ops(h, "wake"):
        hib = [o for o in _ops(h, "hibernate") if o["machine"] == w["machine"] and o["t_req"] < w["t_req"]]
        if hib:
            cands.append((w, w["t_req"] - hib[-1]["t_req"]))
    if not cands:
        return None
    w, lag = rng.choice(cands)
    out = h
    for r in _kind(h, "clock"):
        if r["machine"] == w["machine"] and r["rt"] > w["t_req"]:
            out = _replace(out, r, dict(r, real=r["real"] - int(lag * NS)))
    return out, env


def m17(h, env, p, rng):
    """I1c: guest monotonic clock runs on through a pause / hibernate (the pre-0.1.25 policy), from the suspension
    instant u (the settled paused / hibernated event, else the ack, else the request): on real virtax a hibernate is
    acked 12 to 14 s after its request and the guest runs until then, so only samples after u are shifted, by the
    time held from u to the next op on the machine."""
    cands = []
    for o in _ops(h, "pause", "hibernate"):
        u = _settle(h, o, "paused" if o["op"] == "pause" else "hibernated") or o["t_ack"] or o["t_req"]
        held = _next_op_t(h, o) - u
        if 0 < held < float("inf"):
            cands.append((o, u, held))
    if not cands:
        return None
    o, u, held = rng.choice(cands)
    out = h
    for r in _kind(h, "clock"):
        if r["machine"] == o["machine"] and r["rt"] > u:
            out = _replace(out, r, dict(r, mono=r["mono"] + int(held * NS)))
    return out, env


def _held(h):
    """Host-clock spans in which virtax may hold a machine's guest still (checker/i1_clocks.py I1d), per machine,
    taken wide: op request to the next op's ack on the machine for a capture, pause, hibernate, move or back; a
    fork's request to its ack on the parent and on the child; a start from a point's on the new machine."""
    ops = sorted((r for r in h if r["src"] == "driver"), key=lambda o: o["t_req"])
    w = {}
    for o in ops:
        if o["op"] in ("capture", "pause", "hibernate", "move", "back"):
            later = [x for x in ops if x.get("machine") == o["machine"] and x["t_req"] > o["t_req"]]
            w.setdefault(o["machine"], []).append((o["t_req"], later[0]["t_ack"] if later else float("inf")))
        if o["op"] == "fork":
            w.setdefault((o.get("args") or {}).get("parent"), []).append((o["t_req"], o["t_ack"]))
        if o["op"] in ("fork", "start_from_point"):  # the new copy, until it runs
            w.setdefault(o["machine"], []).append((o["t_req"], o["t_ack"]))
    return w


def m18(h, env, p, rng):
    """I1d: a timer of a running guest fires past its deadline + epsilon_t (vCPU descheduled, or the timer not
    re-armed on restore). Only timers whose wait, with the added lateness, lies outside every span in which virtax
    may hold the guest still: there I1d excuses lateness up to the hold (e_timer_through_hold)."""
    eps = int(float(p["epsilon_t"]) * NS)
    held = _held(h)
    timers = [r for r in _kind(h, "timer")
              if not any(a < r["rt"] and b > r["rt"] - (r["t1"] - r["t0"]) / NS - 2 * eps / NS
                         for a, b in held.get(r["machine"], ()))]
    if not timers:
        return None
    r = rng.choice(timers)
    return _replace(h, r, dict(r, t1=r["t0"] + r["d"] + eps + rng.randint(1, eps))), env


def m19(h, env, p, rng):
    """I4b: a move reported failed after it had switched over: the guest runs on the destination, the API says it stayed."""
    moves = _ops(h, "move", "back")
    if not moves:
        return None
    o = rng.choice(moves)
    hi = min(o["t_req"] + float(p["B"]), _next_op_t(h, o))
    done = [s for s in h if s["src"] == "moving" and s["machine"] == o["machine"] and s["step"] == "DONE"
            and o["t_req"] <= s["rt"] <= hi]
    out = _replace(h, o, dict(o, status="error:move_failed"))
    for s in done:
        out = _replace(out, s, dict(s, step="FAILED"))
    return out, env


def _freeze(h, t, D):
    """Every record's host-clock times after t moved D later, and guest realtime with them: the cluster stood still
    for D at t (the recorder and the guests' realtime go on; guest monotonic time, virtax's `at` and everything before
    t are kept). An op asked before t and acked after it is acked D later."""
    out = []
    for r in h:
        new = {k: v + D if k in ("rt", "t_req", "t_ack", "t_send", "host_rt") and isinstance(v, float) and v > t else v
               for k, v in r.items()}
        if r["src"] == "probe" and r.get("kind") == "clock" and r["rt"] > t:
            new["real"] = r["real"] + int(D * NS)
        out.append(new if new != r else r)
    return out


def _frozen_for(p):
    """tau_frozen + 1 s; callers that pass only prereg/prereg.yaml's thresholds get prereg/exploratory.yaml's."""
    if "tau_frozen" not in p:
        from store.history import exploratory_params
        p = exploratory_params()
    return float(p["tau_frozen"]) + 1.0


def m21(h, env, p, rng):
    """I6d (#3052): every guest stands still for tau_frozen + 1 s while virtax says running, at a quiet instant (a
    heartbeat of a running machine with no op in flight, before the first fault, whose window excuses silence)."""
    pi = float(p["pi"])
    ops = [r for r in h if r["src"] == "driver"]
    first_fault = min((f["t_send"] for f in h if f["src"] == "nemesis"), default=float("inf"))
    quiet = [r["rt"] for r in _kind(h, "heartbeat") if r["rt"] < first_fault
             and not any(o["t_req"] - pi <= r["rt"] <= o["t_ack"] + 3 * pi for o in ops)]
    if not quiet:
        return None
    return _freeze(h, rng.choice(quiet) + 1e-6, _frozen_for(p)), env


# ---- equivalent mutants (legal behaviour) ------------------------------------
def e_drop_unflushed(h, env, p, rng):
    """A point lost more of its unflushed tail: prefix end falls to m_s."""
    first = {}
    for r in sorted(_kind(h, "disk_read"), key=lambda r: r["rt"]):
        if r["lineage"] in env["lineage_parent"]:
            first.setdefault(r["lineage"], r)
    cands = [r for r in first.values() if r.get("m_s") is not None and r["prefix_end"] > r["m_s"]]
    if not cands:
        return None
    r = rng.choice(cands)
    return _replace(h, r, dict(r, prefix_end=r["m_s"])), env


def e_reorder_same_at(h, env, p, rng):
    groups, seen = {}, set()
    for e in sorted((e for e in h if e["src"] == "event"), key=lambda e: e["rt"]):
        if (e["at"], e["event_id"]) not in seen:  # originals only; re-sent copies are another mutant
            seen.add((e["at"], e["event_id"]))
            groups.setdefault(e["at"], []).append(e)
    groups = [g for g in groups.values() if len(g) > 1]
    if not groups:
        return None
    g = rng.choice(groups)
    rts = [e["rt"] for e in g]
    rng.shuffle(rts)
    new = [dict(e, rt=t) for e, t in zip(g, rts)]
    ids = {e["id"] for e in g}
    out = [r for r in h if r["id"] not in ids]
    return new[::-1] + out, env  # also reorder the file


def e_duplicate_events(h, env, p, rng):
    evs = [e for e in h if e["src"] == "event"]
    dups = [dict(e, id=_fresh_id(h, f"dup{k}"), rt=e["rt"] + rng.uniform(0.01, 1.0))
            for k, e in enumerate(rng.sample(evs, min(3, len(evs))))]
    return h + dups, env


def e_add_inflight(h, env, p, rng):
    k, pi = int(p["k_inflight"]), float(p["pi"])
    for o in _ops(h, "stop", "hibernate"):
        ts = _settle(h, o, "stopped" if o["op"] == "stop" else "hibernated")
        if ts is None or ts + 2 * pi >= _next_op_t(h, o):
            continue
        late = [r for r in _kind(h, "heartbeat") if r["machine"] == o["machine"] and ts < r["rt"] <= ts + 2 * pi]
        if len(late) >= k:
            continue
        add = _more_heartbeats(h, o["machine"], [ts + rng.uniform(1e-4, 2 * pi) for _ in range(k - len(late))], "hb")
        if add is None:
            continue
        return h + add, env
    return None


def e_delay_within_eps(h, env, p, rng):
    clocks = _kind(h, "clock")
    if not clocks:
        return None
    eps = float(p["epsilon_rt"])
    out = h
    for r in rng.sample(clocks, min(5, len(clocks))):
        out = _replace(out, r, dict(r, rt=r["rt"] + rng.uniform(0, eps / 2)))
    return out, env


def _settled(h, t):
    marks = sorted([(r["rt"], 0) for r in h if r["src"] == "harness" and r.get("kind") == "settled"]
                   + [(r["t_req"], 1) for r in h if r["src"] == "driver"]
                   + [(r["t_send"], 1) for r in h if r["src"] == "nemesis"])
    last = [f for tm, f in marks if tm <= t]
    return bool(last) and last[-1] == 0


def e_realtime_within_rtt(h, env, p, rng):
    """A settled clock sample off by just under epsilon_rt + rtt/2, on a link whose round trip was measured."""
    clocks = [r for r in _kind(h, "clock") if _settled(h, r["rt"])]
    if not clocks:
        return None
    eps = float(p["epsilon_rt"])
    out = h
    for r in rng.sample(clocks, min(5, len(clocks))):
        rtt = rng.randint(1, 20) * 1_000_000
        off = 0.99 * (eps + rtt / NS / 2) * rng.choice((-1, 1))
        out = _replace(out, r, dict(r, rtt=rtt, real=int((r["rt"] + off) * NS)))
    return out, env


def e_suspend_slack(h, env, p, rng):
    """The guest clock ran a few ms into a pause / hibernate before it froze: advance stays under pi + epsilon_t."""
    cands = [o for o in _ops(h, "pause", "hibernate")]
    if not cands:
        return None
    o = rng.choice(cands)
    slack = rng.randint(1, int(float(p["epsilon_t"]) * NS) - 1)
    out = h
    for r in _kind(h, "clock"):
        if r["machine"] == o["machine"] and r["rt"] > o["t_req"]:
            out = _replace(out, r, dict(r, mono=r["mono"] + slack))
    return out, env


def e_timer_edges(h, env, p, rng):
    """Timers firing exactly on their deadline or exactly epsilon_t after it (both ends of the allowed band)."""
    timers = _kind(h, "timer")
    if not timers:
        return None
    eps = int(float(p["epsilon_t"]) * NS)
    out = h
    for r in rng.sample(timers, min(4, len(timers))):
        out = _replace(out, r, dict(r, t1=r["t0"] + r["d"] + rng.choice((0, eps))))
    return out, env


def e_timer_through_hold(h, env, p, rng):
    """A timer whose wait spans a pause or hibernate fires late by the time the machine sat held: a guest clock that
    runs on through a suspension (virtax before 0.1.25 for a pause) makes it so, and I1d excuses the hold."""
    ops = sorted((r for r in h if r["src"] == "driver"), key=lambda o: o["t_req"])
    cands = []
    for o in ops:
        if o["op"] in ("pause", "hibernate") and o["status"] == "ok":
            later = [x for x in ops if x.get("machine") == o["machine"] and x["t_req"] > o["t_req"]]
            if later and later[0]["t_ack"] is not None:
                cands.append((o, later[0]))
    mine = {o["machine"]: r for r in _kind(h, "timer") for o, _ in cands if r["machine"] == o["machine"]}
    cands = [(o, n) for o, n in cands if o["machine"] in mine]
    if not cands:
        return None
    o, nxt = rng.choice(cands)
    like = mine[o["machine"]]
    rt = nxt["t_ack"] + 0.002
    d = like["d"]
    late = int((rt - o["t_req"]) * NS) - d + rng.randint(0, int(float(p["epsilon_t"]) * NS))  # the whole hold
    t0 = like["t1"] + 1
    rec = dict(like, id=_fresh_id(h, "timer-held"), rt=rt, seq=max(r["seq"] for r in _kind(h, "timer")) + 10**6,
               t0=t0, t1=t0 + d + late)
    rec.pop("host_rt", None)
    return sorted(h + [rec], key=lambda r: r["rt"]), env


def e_resent_parent_draws(h, env, p, rng):
    """After a start from a point each copy resends the draws its parent had queued and not yet had acked, under its
    own machine: the same record (boot, seq, mono, sample) twice or more, which is not a shared random number."""
    sib = _siblings(h)
    if not sib:
        return None
    kids = rng.choice(sib)
    parent = next((o for o in _ops(h, "capture", "fork") if o["point"] == kids[0]["point"]), None)
    src_m = parent["machine"] if parent and parent["op"] == "capture" else (kids[0].get("args") or {}).get("parent")
    before = [r for r in _kind(h, "entropy_draw") if r["machine"] == src_m and r["rt"] < kids[0]["t_req"]]
    if not before:
        return None
    last = max(before, key=lambda r: r["seq"])
    lineage = {o["machine"]: (o.get("args") or {}).get("lineage") for o in kids}
    out = list(h)
    for k, o in enumerate(kids):
        out.append(dict(last, id=_fresh_id(out, f"resent{k}"), rt=o["t_ack"] + 0.0001 * (k + 1), machine=o["machine"],
                        lineage=lineage[o["machine"]], resent=True))
    return sorted(out, key=lambda r: r["rt"]), env


def e_failed_move_stays(h, env, p, rng):
    """A move virtax rolled back before switch-over (Moving FAILED, op errors): the stream stays on its worker."""
    cands = []
    for o in _ops(h, "move", "back"):
        m = o["machine"]
        before = [r["rt"] for r in h if r["src"] in ("event", "moving", "driver") and r.get("machine") == m
                  and r["rt"] < o["t_req"]] + [x["t_ack"] for x in h if x["src"] == "driver"
                                              and x.get("machine") == m and x["t_req"] < o["t_req"]]
        lo = max(before, default=None)
        if lo is not None and o["t_req"] - lo > 0.01:
            cands.append((o, lo))
    if not cands:
        return None
    o, lo = rng.choice(cands)
    t = rng.uniform(lo + 0.001, o["t_req"] - 0.005)
    m = o["machine"]
    add = [{"src": "moving", "rt": t + 0.001, "id": _fresh_id(h, "fm0"), "machine": m, "step": "PREPARING", "raw": {}},
           {"src": "moving", "rt": t + 0.002, "id": _fresh_id(h, "fm1"), "machine": m, "step": "FAILED", "raw": {}},
           {"src": "driver", "rt": t + 0.003, "id": _fresh_id(h, "fm2"), "op": "move", "op_id": "mut-fm",
            "args": {"to": "elsewhere"}, "t_req": t, "t_ack": t + 0.003, "status": "error:move_failed",
            "machine": m, "point": None}]
    return h + add, env


def e_echo_replies_later(h, env, p, rng):
    """The peer keeps answering a flow: more replies to a copy's own token, some arriving unsettled, after later ops."""
    echoes = _kind(h, "echo")
    if not echoes:
        return None
    t_end = max(r["rt"] for r in h)
    add = [dict(r, id=_fresh_id(h, f"echo{k}"), rt=rng.uniform(r["rt"], t_end))
           for k, r in enumerate(rng.sample(echoes, min(3, len(echoes))))]
    return h + add, env



def e_frozen_in_hold(h, env, p, rng):
    """A capture or fork of a machine, asked while it is the only one, holds it still for tau_frozen + 1 s (at most B)
    before it is acked: a hold by design (a capture's freeze), in which I6d excuses the silence."""
    ops = sorted((r for r in h if r["src"] == "driver"), key=lambda o: o["t_req"])
    made = set()
    for o in ops:
        if o["op"] in ("capture", "fork") and o["status"] == "ok" and len(made) == 1 and o["t_ack"] > o["t_req"]:
            D = _frozen_for(p)
            if D >= float(p["B"]):
                return None
            return _freeze(h, rng.uniform(o["t_req"], min(o["t_ack"], o["t_req"] + 0.001)), D), env
        if o["op"] in ("create", "fork", "start_from_point") and o["status"] == "ok":
            made.add(o["machine"])
    return None


def e_capture_hibernated(h, env, p, rng):
    """A hibernated machine is captured, twice, and stays hibernated: no heartbeat, no running event (I6e)."""
    cands = _hibernations(h, p)
    if not cands:
        return None
    o, t0, nxt = rng.choice(cands)
    t1 = rng.uniform(t0, (t0 + nxt) / 2 - 0.003)
    t2 = rng.uniform((t0 + nxt) / 2, nxt - 0.003)
    return h + [_capture_of(h, o, t1, "ech1"), _capture_of(h, o, t2, "ech2")], env


def e_address_after_remove(h, env, p, rng):
    """A machine created once another is removed gets the removed machine's address: no net device has it any more
    ("Every net device gets an address that no other net device in the cluster has", networks.md; #2979's reuse)."""
    addr = {o["machine"]: o["args"]["addr"] for o in _ops(h, "create", "fork", "start_from_point")
            if (o.get("args") or {}).get("addr")}
    gone = [o for o in _ops(h, "remove") if o.get("machine") in addr]
    if not gone:
        return None
    rm = rng.choice(gone)
    t, m, lin = rm["t_ack"] + 0.0005, _fresh_id(h, "ear-m"), _fresh_id(h, "ear-L")
    new = [{"src": "driver", "rt": t + 0.004, "id": _fresh_id(h, "ear-op"), "op": "create", "op_id": "mut-ear",
            "args": {"lineage": lin, "addr": addr[rm["machine"]]}, "t_req": t, "t_ack": t + 0.004, "status": "ok",
            "machine": m, "point": None},
           {"src": "event", "rt": t + 0.003, "id": _fresh_id(h, "ear-ev"), "at": round(t + 0.003, 6),
            "event_id": "mut-ear-ev", "kind": "machine", "machine": m, "state": "running", "raw": {}}]
    return h + new, env


def _hibernations(h, p):
    """(hibernate op, t0, next op t) for each ok hibernate with room for a capture: t0 its settle (checker/
    i6e_hibernated.py), the next op on its machine at least 3*pi after it."""
    pi = float(p["pi"])
    out = []
    for o in _ops(h, "hibernate"):
        t0 = _settle(h, o, "hibernated")
        if t0 is not None and t0 + 3 * pi < _next_op_t(h, o) < float("inf"):
            out.append((o, t0, _next_op_t(h, o)))
    return out


def _capture_of(h, o, t, tag):
    return {"src": "driver", "rt": t + 0.002, "id": _fresh_id(h, tag), "op": "capture", "op_id": f"mut-{tag}",
            "args": {}, "t_req": t, "t_ack": t + 0.002, "status": "ok", "machine": o["machine"],
            "point": f"mut-{tag}-point"}


def m22(h, env, p, rng):
    """I6e: a capture of a hibernated machine wakes it. The capture is asked mid-hibernation and the guest heartbeats
    from then on until the next op on it; the capture ends the settled time, so I6b does not see these heartbeats."""
    pi = float(p["pi"])
    cands = _hibernations(h, p)
    if not cands:
        return None
    o, t0, nxt = rng.choice(cands)
    t = rng.uniform(t0 + 2 * pi, nxt - pi)
    rts = [t + 0.003 + k * pi for k in range(1 + int((nxt - t - 0.004) / pi))]
    hb = _more_heartbeats(h, o["machine"], rts, "m22")
    return None if not hb else (h + [_capture_of(h, o, t, "m22c")] + hb, env)


def m23(h, env, p, rng):
    """I6f: a copy from a point is given the address its point's machine still has."""
    addr = {o["machine"]: o["args"]["addr"] for o in _ops(h, "create", "fork", "start_from_point")
            if (o.get("args") or {}).get("addr")}
    point_of = {o["point"]: (o["args"].get("parent") if o["op"] == "fork" else o["machine"])
                for o in _ops(h, "capture", "fork") if o.get("point")}
    removed_at = {o["machine"]: o["t_req"] for o in reversed(_ops(h, "remove")) if o.get("machine")}
    cands = []
    for o in _ops(h, "fork", "start_from_point"):
        src = o["args"].get("parent") if o["op"] == "fork" else point_of.get(o.get("point"))
        if src in addr and removed_at.get(src, float("inf")) > o["t_ack"] and o["args"].get("addr"):
            cands.append((o, addr[src]))
    if not cands:
        return None
    o, a = rng.choice(cands)
    return _replace(h, o, dict(o, args=dict(o["args"], addr=a))), env


def _shrunk_machine(h, p, tag, read_memory):
    """After the history's last record, a machine made with 1,280 MiB and no `most` whose guest holds 1,213 MiB of
    MemTotal (#2869's figures) is asked to shrink to 256 MiB; the driver reads the record B + 1 s after the answer,
    as `read_memory`, and the guest's size records before and after that read keep 1,213 MiB."""
    MiB, B = 1 << 20, float(p["B"])
    t = max(r["rt"] for r in h) + 0.01
    m, lin = _fresh_id(h, f"{tag}-m"), _fresh_id(h, f"{tag}-L")
    t_read = t + 0.012 + B + 1.0
    size = {"src": "probe", "kind": "size", "machine": m, "worker": "w0", "lineage": lin, "boot": f"{tag}-boot",
            "mem_bytes": 1213 * MiB, "disk_bytes": 0}
    return [{"src": "driver", "rt": t + 0.004, "id": _fresh_id(h, f"{tag}-op0"), "op": "create", "op_id": f"mut-{tag}0",
             "args": {"lineage": lin, "cpus": 1, "memory": 1280 * MiB}, "t_req": t, "t_ack": t + 0.004,
             "status": "ok", "machine": m, "point": None},
            {"src": "event", "rt": t + 0.003, "id": _fresh_id(h, f"{tag}-ev"), "at": round(t + 0.003, 6),
             "event_id": f"mut-{tag}-ev", "kind": "machine", "machine": m, "state": "running", "raw": {}},
            {**size, "rt": t + 0.011, "id": _fresh_id(h, f"{tag}-s0"), "seq": 1},
            {"src": "driver", "rt": t_read + 0.001, "id": _fresh_id(h, f"{tag}-op1"), "op": "resize",
             "op_id": f"mut-{tag}1", "args": {"memory": 256 * MiB, "read_after_s": B + 1.0,
                                              "answered_memory": 256 * MiB, "read_memory": read_memory,
                                              "t_read": t_read},
             "t_req": t + 0.01, "t_ack": t + 0.012, "status": "ok", "machine": m, "point": None},
            {**size, "rt": t + 0.5, "id": _fresh_id(h, f"{tag}-s1"), "seq": 2},  # unsettled: before the read
            {**size, "rt": t_read + 0.5, "id": _fresh_id(h, f"{tag}-s2"), "seq": 3}]


def m24(h, env, p, rng):
    """I6g (#2869 on 0.1.25): the record read B + 1 s after the shrink says the size asked, 256 MiB, while the guest
    keeps all of its memory."""
    return h + _shrunk_machine(h, p, "m24", 256 << 20), env


def e_shrink_recorded_kept(h, env, p, rng):
    """A shrink the machine could not make is recorded at what the machine keeps, 1,280 MiB, above the guest's
    MemTotal (0.1.26); the reading before the settled read is above the size asked and not judged (I6g)."""
    return h + _shrunk_machine(h, p, "esk", 1280 << 20), env


KILLING = {
    "M1": (m1, "I1a"), "M2": (m2, "I2a"), "M3": (m3, "I2b"), "M4": (m4, "I2c"), "M5": (m5, "I3a"),
    "M6": (m6, "I3c"), "M7": (m7, "I3b"), "M8": (m8, "I4a"), "M9": (m9, "I4c"), "M10": (m10, "I5"),
    "M11": (m11, "I6a"), "M12": (m12, "I6a'"), "M13": (m13, "I6b"), "M14": (m14, "I6b"), "M15": (m15, "I6c"),
    "M16": (m16, "I1b"), "M17": (m17, "I1c"), "M18": (m18, "I1d"), "M19": (m19, "I4b"), "M20": (m20, "I5"),
    "M21": (m21, "I6d"),  # exploratory clauses (checker.check_exploratory) from here on
    "M22": (m22, "I6e"), "M23": (m23, "I6f"), "M24": (m24, "I6g"),
}
EQUIVALENT = {
    "drop_unflushed": e_drop_unflushed, "reorder_same_at": e_reorder_same_at,
    "duplicate_events": e_duplicate_events, "add_k_inflight_heartbeats": e_add_inflight,
    "delay_within_epsilon": e_delay_within_eps,
    "realtime_within_rtt": e_realtime_within_rtt, "suspend_slack": e_suspend_slack,
    "timer_edges": e_timer_edges, "timer_through_hold": e_timer_through_hold,
    "failed_move_stays": e_failed_move_stays, "resent_parent_draws": e_resent_parent_draws,
    "echo_replies_later": e_echo_replies_later,
    "frozen_in_hold": e_frozen_in_hold,  # judged by I6d too
    "capture_hibernated": e_capture_hibernated, "address_after_remove": e_address_after_remove,  # I6e, I6f
    "shrink_recorded_kept": e_shrink_recorded_kept,  # I6g
}
# Mutants aimed at the exploratory clauses: a history is judged by checker.check plus checker.check_exploratory
# (prereg/exploratory.yaml) for these, as tests/test_mutation.py does; checker.check alone cannot catch M21 to M24.
EXPLORATORY_MUTANTS = ("M21", "M22", "M23", "M24", "frozen_in_hold", "capture_hibernated", "address_after_remove",
                       "shrink_recorded_kept")
