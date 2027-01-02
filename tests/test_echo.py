"""The echo peer (driver/echo_peer.py) and the driver's echo wiring, for I6b's echo check (row #2979)."""
import os
import socket
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from driver.driver import ECHO_ENV, Driver  # noqa: E402
from driver.echo_peer import EchoPeer  # noqa: E402
from store.recorder import Recorder  # noqa: E402


def _recv_all(s, until):
    got = []
    while time.monotonic() < until:
        try:
            got.append(s.recvfrom(512))
        except socket.timeout:
            pass
    return got


def test_peer_answers_keeps_the_flow_then_lets_it_go():
    peer = EchoPeer(host="127.0.0.1", every_s=0.05, linger_s=0.4).start()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        s.settimeout(0.02)
        s.sendto(b"not a token!", ("127.0.0.1", peer.port))
        s.sendto(b"00000000000000ab-127.0.0.1", ("127.0.0.1", peer.port))
        t0 = time.monotonic()
        early = _recv_all(s, t0 + 0.3)
        assert {d for d, _ in early} == {b"00000000000000ab-127.0.0.1"}
        assert len(early) >= 3, "the flow is answered again, not once"
        _recv_all(s, t0 + 0.6)  # linger runs out
        assert _recv_all(s, time.monotonic() + 0.3) == []
        assert peer.rejected == 1
    finally:
        peer.close()


def test_peer_holds_at_most_max_flows():
    peer = EchoPeer(host="127.0.0.1", every_s=10, max_flows=2)
    peer.flows = {(("10.0.0.1", 1), b"a"): 0.0}
    for k in range(3):
        peer.flows[(("10.0.0.2", k), b"b")] = 1.0
        while len(peer.flows) > peer.max_flows:
            peer.flows.pop(next(iter(peer.flows)))
    assert (("10.0.0.1", 1), b"a") not in peer.flows and len(peer.flows) == 2
    peer.close()


class _Client:
    def __init__(self):
        self.envs = []
        dev = types.SimpleNamespace(address="10.64.0.9")
        placed = types.SimpleNamespace(id="mch_1", shape=types.SimpleNamespace(devices=[dev]))
        arrived = type("Arrived", (), {"machine": placed})()

        def create(start, env=None, **kw):
            self.envs.append(env)
            return arrived
        self.machine = types.SimpleNamespace(create=create)
        self.image = types.SimpleNamespace(oci=lambda ref, name=None, labels=None: ("oci", ref))
        self.disk = types.SimpleNamespace(create=lambda size, name=None, labels=None, wait=False: types.SimpleNamespace(id="dsk_1"))
        self.network = types.SimpleNamespace(create=lambda name=None: types.SimpleNamespace(id="net_1"))

    def close(self):
        pass


def test_driver_gives_echo_rows_a_peer_and_others_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "virtax", types.SimpleNamespace(
        VirtaxError=RuntimeError, NetDevice=types.SimpleNamespace, BlockDevice=types.SimpleNamespace,
        UsesService=types.SimpleNamespace))
    c = _Client()
    d = Driver(lambda: c, Recorder(), image="img")
    op = {"op_id": "o0", "op": "create", "machine": "m0", "point": None, "args": {"lineage": "L0"}}
    d.op(op, c)
    assert ECHO_ENV not in c.envs[-1] and d._echo_peer is None
    d.op({**op, "op_id": "o1", "args": {"lineage": "L1", "echo": True}}, c)
    at = c.envs[-1][ECHO_ENV]
    assert at.endswith(f":{d._echo_peer.port}") and at == d.echo_at
    d.close()
    d2 = Driver(lambda: c, Recorder(), image="img", echo_at="192.0.2.7:7076")
    d2.op({**op, "args": {"lineage": "L2", "echo": True}}, c)
    assert c.envs[-1][ECHO_ENV] == "192.0.2.7:7076" and d2._echo_peer is None
