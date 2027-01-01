"""I1 clocks.

Let C be the set of copies c = (machine, lineage) and S_c the `clock` probe
samples of c ordered by probe seq.

I1a  forall c, forall consecutive s_i, s_{i+1} in S_c: mono(s_{i+1}) >= mono(s_i).
I1b  forall clock samples r with settled(R(r)):
         |real(r)/1e9 - R(r)| <= epsilon_rt + rtt(r)/2      (rtt(r) = 0 if not recorded)
I1c  forall c, forall consecutive s_i, s_{i+1} in S_c that straddle a suspension
     instant u of c's machine (t_req of a pause / hibernate / move / back op, or
     the R of a Moving SWITCHING_OVER step), i.e. R(s_i) <= u <= R(s_{i+1}):
         mono(s_{i+1}) - mono(s_i) <= pi + epsilon_t
     (the 0.1.25+ policy: the guest clock stands still while suspended).
I1d  forall `timer` records: 0 <= t1 - (t0 + d) <= epsilon_t.

settled(t): a harness 'settled' marker precedes t with no op t_req or fault
t_send in between.  All params are seconds; guest values are ns.
"""
from bisect import bisect_left
from ._history import NS, SUSPEND_OPS, V


def i1a(ix):
    out = []
    for key, s in ix.copies("clock").items():
        for a, b in zip(s, s[1:]):
            if b["mono"] < a["mono"]:
                out.append(V("I1a", [a, b], f"copy {key}: mono went back {a['mono'] - b['mono']} ns"))
    return out


def i1b(ix):
    eps = float(ix.p["epsilon_rt"])
    out = []
    for r in ix.probe["clock"]:
        if not ix.settled(r["rt"]):
            continue
        err = abs(r["real"] / NS - r["rt"])
        if err > eps + float(r.get("rtt", 0.0)) / 2:
            out.append(V("I1b", [r], f"realtime off by {err:.6f} s"))
    return out


def _suspension_instants(ix, machine):
    u = [o["t_req"] for o in ix.ops_on[machine] if o["op"] in SUSPEND_OPS]
    u += [s["rt"] for s in ix.moving_on[machine] if s.get("step") == "SWITCHING_OVER"]
    return sorted(u)


def i1c(ix):
    limit = (ix.pi + float(ix.p["epsilon_t"])) * NS
    out = []
    for (m, _L), s in ix.copies("clock").items():
        u = _suspension_instants(ix, m)
        if not u:
            continue
        for a, b in zip(s, s[1:]):
            j = bisect_left(u, a["rt"])
            if j < len(u) and u[j] <= b["rt"] and b["mono"] - a["mono"] > limit:
                out.append(V("I1c", [a, b], f"guest clock ran {(b['mono'] - a['mono']) / NS:.6f} s across a suspension"))
    return out


def i1d(ix):
    eps = float(ix.p["epsilon_t"]) * NS
    out = []
    for r in ix.probe["timer"]:
        late = r["t1"] - (r["t0"] + r["d"])
        if late < 0 or late > eps:
            out.append(V("I1d", [r], f"timer fired {late} ns from its deadline"))
    return out


CLAUSES = [i1a, i1b, i1c, i1d]
