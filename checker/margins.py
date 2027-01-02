"""Margins: how far each judged instant came from firing its clause. EXPLORATORY and read-only: added 2027-01-02,
after Stage 1, with the metric list chosen after the data was seen (docs/reach-margins.md); never in checker.CLAUSES or
checker.check_exploratory, and no verdict reads it.

Each metric takes a checker._history.Index and returns a list of instances (observed, allowed, scale): the quantity
the clause thresholds, the bound it fires above (the clause fires exactly when observed > allowed; None when the clause
has no bound on this quantity), and the size of the allowance (the "10% of the allowance" a near miss is measured
in; None when there is none). Every quantity comes from the clause module's own helper (i1b_margins, i1c_margins, ...),
which the clause itself uses to decide, so a margin cannot drift from the verdict.

    METRICS  {name: (clause, unit, metric)}

Pure: no I/O, no clock, no randomness.
"""
from ._history import NS
from . import i1_clocks, i3_disk, i5_entropy, i6_settle, i6d_frozen


def i1b(ix):
    """|real(r) - H(r)| of each settled clock sample vs epsilon_rt + rtt(r)/2 (s)."""
    return [(err, allowed, allowed) for err, allowed, _r in i1_clocks.i1b_margins(ix)]


def i1c(ix):
    """Guest clock advance across each suspension vs pi + epsilon_t + the host time from w(u) (s)."""
    return [(adv / NS, allowed / NS, allowed / NS) for adv, allowed, *_ in i1_clocks.i1c_margins(ix)]


def i1d(ix):
    """late - held of each timer vs epsilon_t (s). Only the lateness bound: a timer that fires early (late < 0), I1d's
    other half, is a violation with no margin and appears here as a negative excess. held is measured only for a timer
    late by more than epsilon_t (i1_clocks.i1d_margins), so below that the value is the raw lateness, an upper bound."""
    return [((late - held) / NS, eps / NS, eps / NS) for late, held, eps, _r in i1_clocks.i1d_margins(ix)]


def i3c(ix):
    """m_s - prefix_end of each readback carrying m_s: committed records the disk lost (records; fires above 0)."""
    return [(m_s - prefix, 0, None) for m_s, prefix, _r in i3_disk.i3c_margins(ix)]


def _draw_pairs(ix):
    """((m1, draws1), (m2, draws2)) for every pair of distinct machines carrying on from one point, each with its own
    draws since its origin in probe seq order (i5_entropy.by_origin over own_draws)."""
    per_point = {}
    for (m, _), (P, rs) in i5_entropy.by_origin(ix, i5_entropy.own_draws(ix)).items():
        per_point.setdefault(P, []).append((m, rs))
    return [(a, b) for lst in per_point.values() for i, a in enumerate(lst) for b in lst[i + 1:] if a[0] != b[0]]


def i5_shared(ix):
    """For each pair I5's draw half compares: how many leading own draws the two copies share, draw by draw (draws;
    I5 fires when the first is shared, i.e. above 0)."""
    out = []
    for (_, d1), (_, d2) in _draw_pairs(ix):
        k = 0
        while k < min(len(d1), len(d2)) and d1[k]["sample"] == d2[k]["sample"]:
            k += 1
        out.append((k, 0, None))
    return out


def i5_diverge(ix):
    """For each such pair: seconds from the later copy's first own draw to the first draw that differs in both copies
    (H = host_rt, or R), 0 when the first draws differ; a pair that never differs counts its whole run. No bound."""
    out = []
    H = lambda r: r.get("host_rt", r["rt"])  # noqa: E731
    for (_, d1), (_, d2) in _draw_pairs(ix):
        n = min(len(d1), len(d2))
        if not n:
            continue
        k = next((i for i in range(n) if d1[i]["sample"] != d2[i]["sample"]), n - 1)
        out.append((max(H(d1[k]), H(d2[k])) - max(H(d1[0]), H(d2[0])), None, None))
    return out


def i6a_ack(ix):
    """t_ack - t_req of each op vs its bound (s; inf: never acked)."""
    return [(seen - o["t_req"], allowed - o["t_req"], allowed - o["t_req"])
            for part, seen, allowed, o in i6_settle.i6a_margins(ix) if part == "ack"]


def i6a_event(ix):
    """R(terminal record) - t_req of each ok op I6a's event half judges vs end(W(o)) - t_req (s; inf: no terminal
    record in its window)."""
    return [(seen - o["t_req"], allowed - o["t_req"], allowed - o["t_req"])
            for part, seen, allowed, o in i6_settle.i6a_margins(ix) if part == "event"]


def i6d(ix):
    """Running, unheld silence between two heartbeats of one boot (or after the last) vs tau_frozen (s); needs
    tau_frozen in the params (prereg/exploratory.yaml)."""
    return [(s, tau, tau) for s, tau, *_ in i6d_frozen.i6d_margins(ix)]


METRICS = {
    "I1b clock error": ("I1b", "s", i1b),
    "I1c advance across a suspension": ("I1c", "s", i1c),
    "I1d late - held": ("I1d", "s", i1d),
    "I3c committed records lost": ("I3c", "records", i3c),
    "I5 leading draws shared": ("I5", "draws", i5_shared),
    "I5 time to divergence": ("I5", "s", i5_diverge),
    "I6a time to ack": ("I6a", "s", i6a_ack),
    "I6a time to terminal event": ("I6a", "s", i6a_event),
    "I6d running silence": ("I6d", "s", i6d),
}


def worst(instances):
    """The instance with the largest excess observed - allowed (observed alone when there is no bound), or None."""
    if not instances:
        return None
    return max(instances, key=lambda x: x[0] - (x[1] or 0))
