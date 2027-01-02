"""Liar modes end to end: the real probe binary, each --lie, a stand-in host service, store/recorder.py, checker.check.

Every lie (probe/src/lie.rs) must be flagged under its own clause and nothing else, and the honest probe under the
same schedules must give no violation at all. The probe runs on loopback with a file-backed O_DIRECT disk and its
hooks written by its own `hook` subcommand (as probe/tests/e2e_linux.rs does); its lines go through a stand-in for
hostsvc/src/main.rs (same tagging rules, WhoIs replaced by the test knowing which machine a connection is) into the
live Recorder, which stamps rt on its own clock. The ops, events and harness markers around the probe are this
test's stand-in for virtax: each one records what the test actually did to the probe at that moment (a hook is the
wake or the start from a point; nothing is suspended, which virtax 0.1.25+ makes invisible to the guest clock).

Thresholds: prereg/prereg.yaml, with epsilon_rt and epsilon_t loosened to 0.25 s and 0.05 s because this is a busy
CI box, not a calibrated virtax guest. Every lie is at least 4x its loosened threshold (lie.rs constants).

Clauses no probe lie can reach (docs/method.md section 8): I4c and I6b's heartbeat part need heartbeats after virtax
has settled a stop or hibernate, i.e. a guest that runs while virtax says it does not; held-back lines go out only
after a wake, which is the next op and closes the window. I6a, I6c and I2d read no probe record. I6a' reads virtax
events: `fake-exit` makes the probe exit at the hook (probe/tests/e2e_linux.rs), and only virtax can report that.

Needs Linux and the built probe: BACKSIGHT_PROBE_BIN, else probe/target/{debug,release}/backsight-probe. With
BACKSIGHT_LIAR_E2E=1 (the CI job) a missing binary is a failure, not a skip.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checker  # noqa: E402
from driver.echo_peer import EchoPeer  # noqa: E402
from store import history  # noqa: E402
from store.recorder import Recorder  # noqa: E402


def _probe_bin():
    if os.environ.get("BACKSIGHT_PROBE_BIN"):
        return os.environ["BACKSIGHT_PROBE_BIN"]
    for kind in ("debug", "release"):
        p = os.path.join(ROOT, "probe", "target", kind, "backsight-probe")
        if os.path.exists(p):
            return p
    return None


BIN = _probe_bin()
REQUIRED = os.environ.get("BACKSIGHT_LIAR_E2E") == "1"
if REQUIRED:
    assert sys.platform.startswith("linux") and BIN and os.path.exists(BIN), f"liar e2e required but no probe: {BIN}"
pytestmark = pytest.mark.skipif(not (sys.platform.startswith("linux") and BIN and os.path.exists(BIN)),
                                reason="needs Linux and a built probe (cargo build in probe/, or BACKSIGHT_PROBE_BIN)")

DISK_BLOCKS = 512
DISK_BYTES = DISK_BLOCKS * 4096
WORKER = "w0"
FORGED = "backsight-forged-worker"  # lie.rs FORGED_WORKER


def params():
    with open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8") as f:
        p = yaml.safe_load(f)
    p.update(epsilon_rt=0.25, epsilon_t=0.05)
    return p


class StandInHostService:
    """hostsvc/src/main.rs tag() and serve_probe() for one probe process: the probe cannot set machine, worker, rt,
    host_rt or id; worker_claim replaces the worker only under trust_worker_claim (liar self-test clusters, which
    this is); each line is acked with its seq once the recorder holds it. machine_at(accept time) stands in for
    WhoIs on the peer address."""

    def __init__(self, rec, machine_at):
        self.rec, self.machine_at, self.n = rec, machine_at, 0
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.addr = "127.0.0.1:%d" % self.srv.getsockname()[1]
        self.conns = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self._serve, args=(c, self.machine_at(time.time())), daemon=True).start()

    def _serve(self, c, machine):
        try:
            for line in c.makefile("rb"):
                try:
                    v = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(v, dict) or v.get("src") != "probe" or not isinstance(v.get("seq"), int):
                    continue
                for k in ("machine", "worker", "rt", "host_rt", "id"):
                    v.pop(k, None)
                claim = v.pop("worker_claim", None)
                self.n += 1
                v.update(machine=machine, worker=claim if isinstance(claim, str) else WORKER, host_rt=time.time(),
                         id=f"probe:{WORKER}:{self.n}")
                self.rec.accept_line(json.dumps(v).encode())
                c.sendall(b"%d\n" % v["seq"])
        except OSError:
            pass

    def close(self):
        self.srv.close()
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Trial:
    """One history: in-process records at explicit recorder times, probe lines through the stand-in."""

    def __init__(self, tmp):
        self.tmp, self.rec, self.procs, self.hosts, self.n = tmp, Recorder(clock=time.time), [], [], 0
        self.lineage_parent = {}

    def now(self):
        return time.time()

    def op(self, op, machine, t_req, t_ack, point=None, **args):
        self.n += 1
        self.rec.emit({"src": "driver", "op": op, "op_id": f"o{self.n}", "args": args, "t_req": t_req,
                       "t_ack": t_ack, "status": "ok", "machine": machine, "point": point}, rt=t_ack)

    def event(self, machine, state, rt):
        self.n += 1
        self.rec.emit({"src": "event", "at": self.n, "event_id": f"machine_phase:{machine}:{self.n}",
                       "kind": "machine_phase", "machine": machine, "state": state, "raw": {}}, rt=rt)

    def wait_flushed(self, s, timeout=20.0):
        """Block until the probe has reported flushed(s): on a slow runner the log can still be below what a disk lie
        needs (drop-flushed zeroes the last DROP_FLUSHED records, so s must be past it) when a fixed sleep ends."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if any(r.get("kind") == "disk_flushed" and r.get("s", 0) >= s for r in list(self.rec.records)):
                return
            time.sleep(0.05)
        raise AssertionError(f"the probe did not report flushed({s}) within {timeout:g} s")

    def wait_disk_reads(self, n, timeout=20.0):
        """Block until the probe has sent n disk_read records (one at start, one at each hook that reads back): the
        clauses that compare a claim with the readback at a hook see nothing if it lands after the trial ends."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if sum(r.get("kind") == "disk_read" for r in list(self.rec.records)) >= n:
                return
            time.sleep(0.05)
        raise AssertionError(f"the probe sent fewer than {n} disk_read records within {timeout:g} s")

    def wait_disk_open(self, timeout=20.0):
        """Block until the probe has read its disk back at start (its first disk_read): a cut before that is the
        walk's I3d class, a copy started from a point on a blank disk, which a slow runner reaches after a fixed 1 s."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if any(r.get("kind") == "disk_read" for r in list(self.rec.records)):
                return
            time.sleep(0.05)
        raise AssertionError(f"the probe did not read its disk back within {timeout:g} s")

    def wait_read(self, timeout=10.0):
        """Block until the next canary_read arrives. Reads come every --read-ms (200 ms), so right after one the
        probe has none in flight: ops recorded now precede, in receive time, every read the probe makes after them."""
        kind = lambda: sum(r.get("kind") == "canary_read" for r in list(self.rec.records))
        n, end = kind(), time.monotonic() + timeout
        while time.monotonic() < end:
            if kind() > n:
                return
            time.sleep(0.002)
        raise AssertionError(f"no canary_read within {timeout:g} s")

    def settled(self):
        self.rec.emit({"src": "harness", "kind": "settled", "row": "liars", "arm": "self-test", "release": "none",
                       "seed": 0, "schedule_hash": "liars"})

    def probe(self, name, machine_at, lies="", disk=True, echo=None, lineage="L0"):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        host = StandInHostService(self.rec, machine_at)
        self.hosts.append(host)
        argv = [BIN, "run", "--to", host.addr, "--state", os.path.join(d, "state"), "--read-ms", "200",
                "--clock-ms", "20", "--pi-ms", "10", "--size-ms", "200", "--batch-us", "20000"]
        if disk:
            img = os.path.join(d, "disk.img")
            with open(img, "wb") as f:
                f.truncate(DISK_BYTES)
            argv += ["--disk", img]
        if echo:
            argv += ["--echo", echo, "--echo-port", str(free_udp_port())]
        if lies:
            argv += ["--lie", lies]
        p = subprocess.Popen(argv, env={**os.environ, "BACKSIGHT_LINEAGE": lineage}, stderr=subprocess.PIPE)
        self.procs.append(p)
        return os.path.join(d, "state")

    def hook(self, state, moment):
        subprocess.run([BIN, "hook", moment, "--state", state], check=True)

    def finish(self):
        for p in self.procs:
            p.kill()
            p.wait()
        for h in self.hosts:
            h.close()
        path = os.path.join(self.tmp, "h.jsonl")
        history.write_history(path, self.rec.records)
        history.write_env(path, {"lineage_parent": self.lineage_parent, "pool_baseline": None})
        h = history.fix_lineage(history.read_history(path))
        return h, checker.check(h, history.read_env(path), params())


def sleep_until(t):
    time.sleep(max(0.0, t - time.time()))


def wake_trial(tmp, lies=""):
    """Machine A runs, hibernates, wakes (the after-wake hook arms the lies), pauses and resumes."""
    tr = Trial(str(tmp))
    peer = EchoPeer(host="127.0.0.1", every_s=0.1, linger_s=5.0).start()
    try:
        t0 = tr.now()
        tr.op("create", "mA", t0 - 0.05, t0, lineage="L0", disk_bytes=DISK_BYTES)
        tr.event("mA", "running", t0 - 0.01)
        tr.settled()
        state = tr.probe("a", lambda t: "mA", lies, echo=f"127.0.0.1:{peer.port}")
        time.sleep(1.0)
        tr.wait_flushed(3)  # past DROP_FLUSHED (probe/src/lie.rs), so drop-flushed always has records to drop
        # I2c judges the first read received after the wake settled, and torn-region tears the first read after the
        # hook: a read already in flight when the wake is recorded would come first and be clean (failed CI on
        # 2536127, c1d5631). So hibernate and wake are recorded right after a read arrives (the next is ~200 ms
        # off), before it, not between them: the probe runs on, and a heartbeat inside a long "hibernated" span is
        # an I4c violation (failed CI on dd06875)
        tr.wait_read()
        t1 = tr.now()
        tr.event("mA", "hibernated", t1 + 0.001)
        tr.op("hibernate", "mA", t1, t1 + 0.002, point="H1")
        sleep_until(t1 + 0.003)
        t2 = tr.now()  # the hook follows the wake's ack, as the guest sees it on virtax
        t3 = tr.now()
        tr.event("mA", "running", t3 + 0.001)
        tr.op("wake", "mA", t2, t3 + 0.002, point="H1")
        sleep_until(t3 + 0.003)
        tr.hook(state, "after-wake")
        time.sleep(0.1)
        tr.settled()
        sleep_until(t3 + 0.6)
        tp = tr.now()
        tr.event("mA", "paused", tp + 0.001)
        tr.op("pause", "mA", tp, tp + 0.002)
        sleep_until(tp + 0.003)
        tq = tr.now()
        tr.event("mA", "running", tq + 0.001)
        tr.op("resume", "mA", tq, tq + 0.002)
        sleep_until(tq + 0.05)
        tr.settled()
        sleep_until(t3 + 1.6)
        tr.wait_disk_reads(2)  # the after-wake hook's readback, which a slow runner sends after 1.6 s
        return tr.finish()
    finally:
        peer.close()


def sfp_trial(tmp, lies="", echo_peer=False):
    """A runs, is captured into point P at the hook, and the same process carries on as B started from P (the
    after-start-from-point hook arms the lies). Connections made after the start are B's, as WhoIs on B's address
    would say. Both copies share one address here, so a lingering echo peer (echo_peer=True) is #2979's re-use;
    otherwise the echo requests go to a sink that never answers."""
    tr = Trial(str(tmp))
    tr.lineage_parent = {"L1": "L0"}
    peer = EchoPeer(host="127.0.0.1", every_s=0.1, linger_s=5.0).start() if echo_peer else None
    sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sink.bind(("127.0.0.1", 0))
    echo = f"127.0.0.1:{peer.port if peer else sink.getsockname()[1]}"
    t_start = [float("inf")]
    try:
        t0 = tr.now()
        tr.op("create", "mA", t0 - 0.05, t0, lineage="L0", disk_bytes=DISK_BYTES)
        tr.event("mA", "running", t0 - 0.01)
        tr.settled()
        state = tr.probe("ab", lambda t: "mB" if t >= t_start[0] else "mA", lies, echo=echo)
        time.sleep(1.0)
        tr.wait_disk_open()
        t1 = tr.now()
        sleep_until(t1 + 0.002)
        t_start[0] = t2 = tr.now()
        tr.hook(state, "after-start-from-point")
        t3 = tr.now()
        tr.op("capture", "mA", t1, t3, point="P1")  # the cut is the hook's moment
        tr.event("mB", "running", t3 + 0.0005)
        tr.op("start_from_point", "mB", t2, t3 + 0.001, point="P1", lineage="L1", disk_bytes=DISK_BYTES)
        time.sleep(0.1)
        tr.settled()
        sleep_until(t3 + 1.5)
        return tr.finish()
    finally:
        sink.close()
        if peer:
            peer.close()


def twins_trial(tmp, lies=""):
    """B and C both start from point P of A (A's own probe is not run); each is its own probe process and gets its
    after-start-from-point hook, with a real echo peer for both."""
    tr = Trial(str(tmp))
    tr.lineage_parent = {"L1": "L0", "L2": "L0"}
    peer = EchoPeer(host="127.0.0.1", every_s=0.1, linger_s=5.0).start()
    try:
        t0 = tr.now()
        tr.op("create", "mA", t0 - 0.2, t0 - 0.15, lineage="L0")
        tr.event("mA", "running", t0 - 0.16)
        tr.op("capture", "mA", t0 - 0.14, t0 - 0.12, point="P1")
        for k, (m, L) in enumerate((("mB", "L1"), ("mC", "L2"))):
            t = t0 - 0.1 + 0.03 * k
            tr.event(m, "running", t + 0.01)
            tr.op("start_from_point", m, t, t + 0.02, point="P1", lineage=L)
        tr.settled()
        states = [tr.probe(n, lambda t, m=m: m, lies, disk=False, echo=f"127.0.0.1:{peer.port}")
                  for n, m in (("b", "mB"), ("c", "mC"))]
        time.sleep(1.0)
        for s in states:
            tr.hook(s, "after-start-from-point")
        time.sleep(1.0)
        return tr.finish()
    finally:
        peer.close()


def kinds(h):
    return {r["kind"] for r in h if r["src"] == "probe"}


# lie -> (schedule, clauses it must be flagged under and no others). Two lies imply a second clause by construction:
# zeroing flushed records leaves the copy's memory ahead of its disk (I3c), and a second stream from another worker
# is also a worker change with no move (I4b).
LIES = {
    "clock-back": (wake_trial, {"I1a"}),
    "real-skew": (wake_trial, {"I1b"}),
    "clock-fast": (wake_trial, {"I1c"}),
    "late-timer": (wake_trial, {"I1d"}),
    "foreign-tag": (wake_trial, {"I2a"}),
    "torn-cut": (sfp_trial, {"I2b"}),
    "torn-region": (wake_trial, {"I2c"}),
    "drop-flushed": (wake_trial, {"I3a", "I3c"}),
    "dirty-fresh": (wake_trial, {"I3b"}),
    "memory-ahead": (wake_trial, {"I3c"}),
    "dup-heartbeat": (wake_trial, {"I4a", "I4b"}),
    "claim-worker": (wake_trial, {"I4b"}),
    "fixed-entropy": (twins_trial, {"I5"}),
    "fake-size": (wake_trial, {"I6b"}),
    "echo-stale": (sfp_trial, {"I6b"}),
}


def test_every_probe_lie_is_listed():
    src = open(os.path.join(ROOT, "probe", "src", "lie.rs"), encoding="utf-8").read()
    names = set(__import__("re").findall(r'\("([a-z-]+)", Lie::', src))
    assert names == set(LIES) | {"fake-exit"}, names ^ (set(LIES) | {"fake-exit"})


@pytest.mark.parametrize("trial", [wake_trial, sfp_trial, twins_trial], ids=lambda f: f.__name__)
def test_honest_probe_gives_no_violation(tmp_path, trial):
    h, v = trial(tmp_path)
    assert v == [], v
    want = {"heartbeat", "clock", "timer", "canary_g", "canary_read", "entropy", "entropy_draw", "size", "echo_req"}
    want |= {"disk_format", "disk_flushed", "disk_read"} if trial is not twins_trial else set()
    want |= {"echo"} if trial is not sfp_trial else set()
    assert want <= kinds(h), want - kinds(h)
    if trial is wake_trial:  # the probe really was judged: settled clocks, a read after the wake, echoes of its own
        assert any(r["kind"] == "canary_read" and not r["before_first_write"] for r in h if r["src"] == "probe")


@pytest.mark.parametrize("lie", sorted(LIES))
def test_lie_is_flagged_under_its_clause_only(tmp_path, lie):
    trial, want = LIES[lie]
    h, v = trial(tmp_path, lie)
    got = {x["clause"] for x in v}
    assert got == want, (lie, v[:5])
    ids = {r["id"]: r for r in h}
    assert all(i in ids for x in v for i in x["record_ids"])


def test_shared_address_stale_flow_is_flagged(tmp_path):
    """#2979 in miniature: A and B share one address here, the peer keeps answering A's flow after B takes over,
    and the honest probe in B reports those replies. Only I6b's echo part may fire."""
    h, v = sfp_trial(tmp_path, echo_peer=True)
    assert {x["clause"] for x in v} == {"I6b"}, v
    ids = {r["id"]: r for r in h}
    for x in v:
        echo, *reqs = [ids[i] for i in x["record_ids"]]
        assert echo["kind"] == "echo" and echo["machine"] == "mB"
        assert [r["machine"] for r in reqs] == ["mA"] and reqs[0]["token"] == echo["token"]
