"""Mutators over recorded histories, for checking the checker.

Each mutator takes (history, env, params, rng) and returns (history', env')
or None when the history has no target for it. Histories are never changed in
place: touched records are copied. KILLING[name] = (mutator, clause that must
be reported); EQUIVALENT mutators describe legal behaviour and must not be
flagged at all.
"""
import copy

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
    idx = [k for k, p in enumerate(r["pages"]) if p[2] > 0]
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
    par = env["lineage_parent"]
    reads = [r for r in _kind(h, "canary_read")
             if any(c != r["lineage"] and par.get(c) == par.get(r["lineage"]) for c in par)
             and r["lineage"] in par]
    if not reads:
        return None
    r = rng.choice(reads)
    sib = rng.choice([c for c in par if c != r["lineage"] and par[c] == par[r["lineage"]]])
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
    cands = [r for o in _ops(h, "move", "back", "wake")
             if (r := _read_after(h, o, "canary_read", before_first_write=False)) is not None]
    if not cands:
        return None
    r = rng.choice(cands)
    new = _roll_back_page(r, rng, int(p["M"]))
    return None if new is None else (_replace(h, r, new), env)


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
    mine = [r for r in h if r["src"] == "probe" and r["machine"] == o["machine"]]
    last = max(mine, key=lambda r: r["seq"])
    hb = {"src": "probe", "rt": ts + 3 * pi, "id": _fresh_id(h, "m9"), "machine": o["machine"],
          "worker": last["worker"], "lineage": last["lineage"], "seq": last["seq"] + 1, "kind": "heartbeat"}
    return h + [hb], env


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
    ms = sorted({o["machine"] for o in _ops(h, "create", "fork", "start_from_point")})
    t = max(r["rt"] for r in h) + float(p["B"]) + 1
    ev = {"src": "event", "rt": t, "id": _fresh_id(h, "m12"), "at": round(t, 6), "event_id": "mut-exit",
          "kind": "machine", "machine": rng.choice(ms), "state": "stopped", "raw": {}}
    return h + [ev], env


def m13(h, env, p, rng):
    s = _kind(h, "size")
    if not s:
        return None
    r = rng.choice(s)
    return _replace(h, r, dict(r, disk_bytes=r["disk_bytes"] + 4096)), env


def m14(h, env, p, rng):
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
        mine = [r for r in h if r["src"] == "probe" and r["machine"] == o["machine"]]
        last = max(mine, key=lambda r: r["seq"])
        add = [{"src": "probe", "rt": ts + rng.uniform(1e-4, 2 * pi), "id": _fresh_id(h, f"hb{j}"),
                "machine": o["machine"], "worker": last["worker"], "lineage": last["lineage"],
                "seq": last["seq"] + 1 + j, "kind": "heartbeat"} for j in range(k - len(late))]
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


KILLING = {
    "M1": (m1, "I1a"), "M2": (m2, "I2a"), "M3": (m3, "I2b"), "M4": (m4, "I2c"), "M5": (m5, "I3a"),
    "M6": (m6, "I3c"), "M7": (m7, "I3b"), "M8": (m8, "I4a"), "M9": (m9, "I4c"), "M10": (m10, "I5"),
    "M11": (m11, "I6a"), "M12": (m12, "I6a'"), "M13": (m13, "I6b"), "M14": (m14, "I6b"), "M15": (m15, "I6c"),
}
EQUIVALENT = {
    "drop_unflushed": e_drop_unflushed, "reorder_same_at": e_reorder_same_at,
    "duplicate_events": e_duplicate_events, "add_k_inflight_heartbeats": e_add_inflight,
    "delay_within_epsilon": e_delay_within_eps,
}
