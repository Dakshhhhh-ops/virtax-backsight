"""Reference model of DOCUMENTED virtax behaviour, used to generate legal histories.

It emits records in the docs/history-schema.md format. What it models, and
nothing more:
- guest monotonic clock advances only while a copy runs (stands still through
  pause, hibernate and the move hold, the 0.1.25+ policy);
- guest realtime stays within epsilon_rt/4 of the recorder clock;
- canary writer (page g mod M, tag (L, g), report every 256 writes), counter
  and pages inherited by forks and points;
- disk log with fsync; a point keeps every flushed record and may lose any
  unflushed one (the docs allow unpushed writes to be lost);
- move/back: source runs through COPYING_MEMORY, holds at SWITCHING_OVER,
  resumes on the destination worker;
- stop/hibernate: up to k_inflight heartbeats already in flight arrive after
  the op settles, all within 2*pi;
- Cluster/Events duplicated on stream resume, several events sharing one 'at';
- in-process PRNG state copied unchanged into children (not reseeded);
- nemesis kill of a vmm (machine exits, pid_map names it) and netem;
- an echo client per copy: one echo_req per copy token (fresh in every child),
  replies reach only the copy whose token they carry.
Latency assumption: a canary_g report reaches the recorder faster than a
capture is acked (<= 0.5 ms vs >= 4 ms), which the I2b window relies on.
"""
import os
import random
from collections import defaultdict

import yaml

NS = 1_000_000_000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKERS = ("w0", "w1")


def load_params():
    with open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def _last_write(i, g, M):
    if i == 0:
        return g - g % M if g >= M else 0
    return g - (g - i) % M if g >= i else 0


class Sim:
    def __init__(self, seed, params):
        self.r = random.Random(seed)
        self.p = params
        self.pi = float(params["pi"])
        self.pi_ns = int(self.pi * NS)
        self.M = int(params["M"])
        self.t = 1.0
        self.recs = []
        self.parent = {}
        self.copies = {}
        self.snaps = {}
        self.cnt = defaultdict(int)
        self.baseline = 8 << 30
        self.emit("harness", self.t, kind="trial_start", row="ref", arm="model", release="model",
                  seed=seed, schedule_hash="ref")

    # --- plumbing -----------------------------------------------------
    def new(self, prefix):
        self.cnt[prefix] += 1
        return f"{prefix}{self.cnt[prefix]}"

    def emit(self, src, rt, **kw):
        rec = {"src": src, "rt": rt, "id": self.new("r"), **kw}
        self.recs.append(rec)
        return rec

    def d(self):
        return self.r.uniform(0.00001, 0.0005)

    def probe(self, c, kind, rt, **kw):
        c["seq"] += 1
        return self.emit("probe", rt, machine=c["m"], worker=c["w"], lineage=c["L"], seq=c["seq"], kind=kind, **kw)

    def event(self, m, state, rt, at=None, kind="machine"):
        return self.emit("event", rt, at=round(rt, 6) if at is None else at, event_id=self.new("ev"),
                         kind=kind, machine=m, state=state, raw={})

    def driver(self, kind, m, t_req, t_ack, args=None, point=None):
        return self.emit("driver", t_ack, op=kind, op_id=self.new("op"), args=args or {}, t_req=t_req,
                         t_ack=t_ack, status="ok", machine=m, point=point)

    def running(self):
        return [c for _, c in sorted(self.copies.items()) if c["status"] == "running"]

    # --- guest activity -----------------------------------------------
    def step(self, c):
        r, t = self.r, self.t
        c["mono"] += self.pi_ns
        jitter = r.uniform(-1, 1) * float(self.p["epsilon_rt"]) / 4
        self.probe(c, "clock", t + self.d(), mono=c["mono"], mono_raw=c["mono"] + 11,
                   real=int((t + jitter) * NS), tsc=c["mono"] * 3)
        self.probe(c, "heartbeat", t + self.d())
        # the probe's entropy drawer: every pi, with the guest mono at the draw (ns apart between copies)
        self.probe(c, "entropy_draw", t + self.d(), sample=r.getrandbits(256).to_bytes(32, "big").hex(),
                   mono=c["mono"] + r.randint(1, 999_999))
        old = c["g"]
        c["g"] += r.randint(1, 255)  # < 256 writes per period: at most one report
        if c["g"] // 256 > old // 256:
            self.probe(c, "canary_g", t + self.d(), g=(c["g"] // 256) * 256)
        c["written"] += r.randint(0, 3)
        if c["written"] > c["flushed"] and r.random() < 0.4:
            self.flush(c)
        if r.random() < 0.2:
            t0, dd = c["mono"] - self.pi_ns, self.pi_ns // 2
            late = r.randint(0, int(float(self.p["epsilon_t"]) * NS))
            self.probe(c, "timer", t + self.d(), t0=t0, d=dd, t1=t0 + dd + late)

    def flush(self, c):
        c["written"] = max(c["written"], c["flushed"] + 1)
        c["flushed"] = c["written"]
        c["ms"] = c["flushed"]  # canary header written after fsync returns
        self.probe(c, "disk_flushed", self.t + self.d(), s=c["flushed"])

    def advance(self, n):
        for _ in range(n):
            self.t += self.pi
            for c in self.running():
                self.step(c)

    def pages(self, c):
        out = []
        for i in range(self.M):
            g = _last_write(i, c["g"], self.M)
            owner = None
            if g:
                for start, L in c["segs"]:
                    if start < g:
                        owner = L
            out.append([i, owner, g])
        return out

    def finish(self, extra=()):
        """Op settled: marker, then a few settled-time records."""
        self.t += 0.005
        self.emit("harness", self.t, kind="settled")
        for c in self.running():
            if c in extra or self.r.random() < 0.3:
                self.probe(c, "size", self.t + 0.0001, mem_bytes=1 << 30, disk_bytes=c["disk"])
            if self.r.random() < 0.3:  # echo client: announce the copy's token once, then replies to it
                if not c["req"]:
                    self.probe(c, "echo_req", self.t + 0.00015, token=c["tok"])
                    c["req"] = True
                self.probe(c, "echo", self.t + 0.0002, token=c["tok"])
        self.t += 0.001

    def readback(self, c, first):
        rt = self.t + 0.0003
        self.probe(c, "canary_read", rt, pages=self.pages(c), before_first_write=first)
        self.probe(c, "disk_read", rt + 0.0001, prefix_end=c["written"], valid=True, fresh_nonzero=[], m_s=c["ms"])

    # --- lifecycle ops --------------------------------------------------
    def _copy(self, m, L, w, addr, src):
        return dict(m=m, L=L, w=w, prev_w=w, status="running", mono=src["mono"], seq=src["seq"], g=src["g"],
                    segs=src["segs"] + [(src["g"], L)], written=self.r.randint(src["flushed"], src["written"]),
                    flushed=0, ms=src["ms"], disk=src["disk"], addr=addr, prng=src["prng"],
                    tok=self.new("tok") + "-" + addr, req=False)

    def create(self):
        self.t += 0.001
        m, L, addr = self.new("m"), self.new("L"), self.new("10.0.0.")
        t0 = self.t
        self.driver("create", m, t0, t0 + 0.004, args={"lineage": L, "addr": addr, "disk_bytes": 1 << 30})
        self.event(m, "running", t0 + 0.003)
        w = self.r.choice(WORKERS)
        self.copies[m] = dict(m=m, L=L, w=w, prev_w=w, status="running", mono=self.r.randint(1, 10**6) * 1000,
                              seq=0, g=0, segs=[(0, L)], written=0, flushed=0, ms=0, disk=1 << 30, addr=addr,
                              prng=self.r.getrandbits(64), tok=self.new("tok") + "-" + addr, req=False)
        self.finish()
        return self.copies[m]

    def _start_child(self, kind, src, parent_m, point, lat_t0):
        m, L, addr = self.new("m"), self.new("L"), self.new("10.0.0.")
        self.parent[L] = src["L"]
        args = {"lineage": L, "addr": addr, "disk_bytes": src["disk"]}
        if kind == "fork":
            args["parent"] = parent_m
        t0 = lat_t0
        self.driver(kind, m, t0, t0 + 0.004, args=args, point=point)
        ch = self._copy(m, L, self.r.choice(WORKERS), addr, src)
        ch["flushed"] = ch["written"]
        at = round(t0 + 0.003, 6)
        evs = [(m, "running")] + ([(parent_m, "running")] if kind == "fork" else [])
        self.r.shuffle(evs)
        for k, (mm, st) in enumerate(evs):  # events sharing one 'at'
            self.event(mm, st, t0 + 0.003 + k * 0.0001, at=at)
        self.copies[m] = ch
        self.t = t0 + 0.0045
        self.probe(ch, "canary_read", self.t, pages=self.pages(ch), before_first_write=True)
        self.probe(ch, "entropy", self.t + 0.0001, sample=self.r.getrandbits(256).to_bytes(32, "big").hex(),
                   prng=format(ch["prng"], "x"))  # PRNG copied, not reseeded: equal across siblings
        self.probe(ch, "disk_read", self.t + 0.0002, prefix_end=ch["written"], valid=True, fresh_nonzero=[],
                   m_s=ch["ms"])
        self.finish()
        return ch

    def fork(self, c):
        self.t += 0.001
        return self._start_child("fork", c, c["m"], self.new("P"), self.t)

    def capture(self, c):
        self.t += 0.001
        P = self.new("P")
        self.driver("capture", c["m"], self.t, self.t + 0.004, point=P)
        self.snaps[P] = {k: (list(v) if isinstance(v, list) else v) for k, v in c.items()}
        self.finish()
        return P

    def start_from_point(self, P):
        self.t += 0.001
        return self._start_child("start_from_point", self.snaps[P], None, P, self.t)

    def move(self, c, kind="move"):
        self.t += 0.001
        t0 = self.t
        dest = c["prev_w"] if kind == "back" else next(w for w in WORKERS if w != c["w"])
        m = c["m"]
        self.emit("moving", t0 + 0.001, machine=m, step="PREPARING", raw={})
        self.emit("moving", t0 + 0.002, machine=m, step="COPYING_MEMORY", raw={})
        self.advance(self.r.randint(1, 3))  # source keeps running during pre-copy
        so = self.t + 0.001
        self.emit("moving", so, machine=m, step="SWITCHING_OVER", raw={})
        c["prev_w"], c["w"] = c["w"], dest
        self.emit("moving", so + 0.002, machine=m, step="DONE", raw={})
        self.event(m, "running", so + 0.0025)
        self.driver(kind, m, t0, so + 0.003, args={"to": dest})
        self.t = so + 0.003
        self.finish()
        self.readback(c, first=False)
        self.t += 0.001

    def pause_resume(self, c):
        self.t += 0.001
        self.driver("pause", c["m"], self.t, self.t + 0.004)
        self.event(c["m"], "paused", self.t + 0.003)
        c["status"] = "paused"
        self.finish()
        self.advance(self.r.randint(3, 5))  # held > epsilon_t plus the guest's lag after the resume (I1c, M17)
        self.t += 0.001
        self.driver("resume", c["m"], self.t, self.t + 0.004)
        self.event(c["m"], "running", self.t + 0.003)
        c["status"] = "running"
        self.finish()

    def _late_heartbeats(self, c, t_settle, n):
        for _ in range(n):
            self.probe(c, "heartbeat", t_settle + self.r.uniform(0.0001, 2 * self.pi - 0.0001))

    def hibernate_wake(self, c):
        self.t += 0.001
        P = self.new("H")
        t0 = self.t
        self.driver("hibernate", c["m"], t0, t0 + 0.004, point=P)
        self.event(c["m"], "hibernated", t0 + 0.003)
        c["status"] = "hibernated"
        self._late_heartbeats(c, t0 + 0.004, self.r.randint(0, int(self.p["k_inflight"])))
        self.finish()
        self.advance(self.r.randint(3, 5))  # > 2*pi before the wake
        self.t += 0.001
        self.driver("wake", c["m"], self.t, self.t + 0.004, point=P)
        self.event(c["m"], "running", self.t + 0.003)
        c["status"] = "running"
        self.t += 0.0045
        self.probe(c, "entropy", self.t, sample=self.r.getrandbits(256).to_bytes(32, "big").hex(),
                   prng=format(c["prng"], "x"))
        self.finish()
        self.readback(c, first=False)
        self.t += 0.001

    def stop(self, c, late=None):
        self.t += 0.001
        t0 = self.t
        self.driver("stop", c["m"], t0, t0 + 0.004)
        self.event(c["m"], "stopped", t0 + 0.003)
        c["status"] = "stopped"
        k = int(self.p["k_inflight"])
        self._late_heartbeats(c, t0 + 0.004, self.r.randint(0, k) if late is None else late)
        self.finish()

    def grow(self, c):
        self.t += 0.001
        c["disk"] *= 2
        self.driver("grow", c["m"], self.t, self.t + 0.004, args={"disk_bytes": c["disk"]})
        self.finish(extra=(c,))

    def kill(self, c):
        self.t += 0.001
        self.emit("nemesis", self.t, fault="kill", target=f"vmm:{c['m']}", t_send=self.t,
                  pid_map={str(4000 + self.cnt['pid']): [c["m"]]}, trigger="model")
        self.cnt["pid"] += 1
        self.event(c["m"], "stopped", self.t + 0.01)
        c["status"] = "dead"
        self.t += 0.011
        self.finish()

    def netem(self):
        self.t += 0.001
        self.emit("nemesis", self.t, fault="netem", target=self.r.choice(WORKERS), t_send=self.t, pid_map={},
                  trigger="model")
        self.finish()

    def dup_events(self):
        evs = [e for e in self.recs if e["src"] == "event"]
        for e in self.r.sample(evs, min(len(evs), self.r.randint(1, 3))):
            self.emit("event", self.t + self.d(), **{k: v for k, v in e.items() if k not in ("src", "rt", "id")})

    def remove_all(self):
        for c in list(self.copies.values()):
            if c["status"] == "removed":
                continue
            self.t += 0.001
            self.driver("remove", c["m"], self.t, self.t + 0.004)
            self.event(c["m"], "removed", self.t + 0.003)
            c["status"] = "removed"
            self.finish()
        self.t += 0.01
        self.emit("harness", self.t, kind="settled",
                  pool_used=self.baseline + self.r.randint(0, int(self.p["delta_pool"])))
        self.emit("harness", self.t + 0.001, kind="trial_end")

    def result(self):
        return self.recs, {"lineage_parent": dict(self.parent), "pool_baseline": self.baseline}


def random_history(seed, params, max_copies=6):
    s = Sim(seed, params)
    r = s.r
    s.create()
    s.advance(r.randint(1, 4))
    points = []
    for _ in range(r.randint(3, 10)):
        live = s.running()
        acts = ["netem", "dup"]
        if len(s.copies) < max_copies:
            acts.append("create")
            if live:
                acts += ["fork", "capture"]
            if points:
                acts.append("sfp")
        if live:
            acts += ["move", "back", "pause", "hibernate", "stop", "grow", "kill"]
        a = r.choice(acts)
        c = r.choice(live) if live else None
        if a == "create":
            s.create()
        elif a == "fork":
            s.fork(c)
        elif a == "capture":
            points.append(s.capture(c))
        elif a == "sfp":
            s.start_from_point(r.choice(points))
        elif a in ("move", "back"):
            s.move(c, a)
        elif a == "pause":
            s.pause_resume(c)
        elif a == "hibernate":
            s.hibernate_wake(c)
        elif a == "stop":
            s.stop(c)
            s.advance(3)
        elif a == "grow":
            s.grow(c)
        elif a == "kill":
            s.kill(c)
        elif a == "netem":
            s.netem()
        else:
            s.dup_events()
        s.advance(r.randint(1, 3))
    s.remove_all()
    return s.result()


def full_history(seed, params):
    """Every feature once: fork chain of depth 3, two machines from one point,
    move+back, pause, hibernate/wake, grow, stop, kill, netem, duplicate events."""
    s = Sim(seed, params)
    A = s.create()
    s.advance(3)
    s.flush(A)
    B = s.fork(A)
    s.advance(2)
    C = s.fork(B)
    s.advance(2)
    s.flush(C)
    D = s.fork(C)
    s.advance(2)
    s.flush(A)
    P = s.capture(A)
    s.advance(2)
    E = s.start_from_point(P)
    F = s.start_from_point(P)
    s.advance(2)
    s.flush(A)
    s.move(A, "move")
    s.advance(2)
    s.move(A, "back")
    s.advance(2)
    s.pause_resume(B)
    s.advance(2)
    s.hibernate_wake(C)
    s.advance(2)
    s.grow(D)
    s.advance(2)
    s.stop(E, late=s.r.randint(0, int(params["k_inflight"]) - 1))
    s.advance(6)  # > 3*pi of quiet after the stop
    s.kill(F)
    s.netem()
    s.dup_events()
    s.advance(2)
    s.remove_all()
    return s.result()
