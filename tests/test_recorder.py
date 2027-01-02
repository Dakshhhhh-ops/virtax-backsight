"""store/recorder.py merge + dedupe on synthetic streams, the TCP sink, and store/history.py round trips."""

import dataclasses
import datetime
import json
import os
import socket
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from store import history  # noqa: E402
from store.recorder import Recorder, event_record, merge, moving_record  # noqa: E402


def ev(at, event_id, **kw):
    return {"src": "event", "at": at, "event_id": event_id, "kind": event_id.split(":")[0], "machine": "m",
            "state": None, "raw": {}, **kw}


def test_merge_orders_by_receive_time_and_dedupes():
    streams = {
        "event": [(1.0, ev(10, "machine_created:m")), (3.0, ev(11, "machine_phase:m:stopped>running")),
                  # a reconnect with after=10 sends 10 and 11 again
                  (5.0, ev(10, "machine_created:m")), (5.1, ev(11, "machine_phase:m:stopped>running")),
                  (6.0, ev(12, "point_ready:p"))],
        "driver": [(0.5, {"src": "driver", "op": "create", "op_id": "o0"}),
                   (4.0, {"src": "driver", "op": "capture", "op_id": "o1"})],
        "probe": [(2.0, {"src": "probe", "kind": "heartbeat", "seq": 1}),
                  (2.0, {"src": "probe", "kind": "heartbeat", "seq": 2})],
        "moving": [(3.5, {"src": "moving", "machine": "m", "step": "SWITCHING_OVER"})],
    }
    h = merge(streams)
    assert [r["rt"] for r in h] == sorted(r["rt"] for r in h)
    events = [(r["at"], r["event_id"]) for r in h if r["src"] == "event"]
    assert events == [(10, "machine_created:m"), (11, "machine_phase:m:stopped>running"), (12, "point_ready:p")]
    assert len(h) == 3 + 2 + 2 + 1
    assert len({r["id"] for r in h}) == len(h)
    assert [r["seq"] for r in h if r["src"] == "probe"] == [1, 2]  # equal rt keeps arrival order


def test_same_at_different_event_id_both_kept():
    h = merge({"event": [(1.0, ev(7, "point_captured:p1")), (1.1, ev(7, "point_captured:p2"))]})
    assert len(h) == 2


def test_merge_deterministic():
    streams = {"a": [(1.0, {"src": "probe", "seq": 1})], "b": [(1.0, {"src": "driver", "op": "x"})]}
    assert merge(streams) == merge(dict(reversed(list(streams.items()))))


def test_emit_refuses_unknown_src():
    with pytest.raises(ValueError):
        Recorder(clock=lambda: 0.0).emit({"src": "nope"})


def test_own_id_wins_and_theirs_kept():
    r = Recorder(clock=lambda: 1.0).emit({"src": "probe", "id": "x1"})
    assert r["id"] == "r0" and r["src_id"] == "x1" and r["rt"] == 1.0


def test_accept_line_validates():
    r = Recorder(clock=lambda: 0.0)
    assert r.accept_line(b'{"kind":"heartbeat","seq":1}')["src"] == "probe"
    for bad in (b"not json", b"[1,2]", b'{"src":"driver","op":"stop"}', b"x" * (1 << 21)):
        assert r.accept_line(bad) is None
    assert r.dropped == 4 and len(r.records) == 1


def test_tcp_sink_and_file(tmp_path):
    path = str(tmp_path / "h.jsonl")
    r = Recorder(path)
    port = r.serve("127.0.0.1", 0)
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.sendall(b'{"kind":"heartbeat","seq":1,"machine":"m"}\n{"kind":"heartbeat","seq":2,"machine":"m"}\nbad\n')
    deadline = time.time() + 5
    while len(r.records) < 2 and time.time() < deadline:
        time.sleep(0.02)
    r.emit({"src": "driver", "op": "create", "op_id": "o0"})
    r.close()
    got = history.read_history(path)
    assert [x.get("seq") for x in got] == [1, 2, None] and r.dropped == 1
    assert [x["rt"] for x in got] == sorted(x["rt"] for x in got)


def test_subscribers_see_records_and_signals():
    seen = []
    r = Recorder(clock=lambda: 0.0)
    r.subscribe(seen.append)
    r.notify({"signal": "op_start", "op_id": "o1"})
    r.emit(ev(1, "machine_created:m"))
    r.emit(ev(1, "machine_created:m"))  # duplicate: not recorded, not re-announced
    assert [s.get("signal") or s["src"] for s in seen] == ["op_start", "event"]
    assert len(r.records) == 1 and r.last_at == 1


# SDK-shaped stand-ins (field names from sdk/python/src/virtax/_types/cluster.py and machine.py)
@dataclasses.dataclass(frozen=True)
class MachinePhase:
    wire = "machine_phase"
    at: int
    time: datetime.datetime
    machine: str
    from_: str
    to: str


@dataclasses.dataclass(frozen=True)
class MoveProgress:
    machine: str
    from_: str
    to: str
    step: str
    round: int | None
    remaining: int | None
    held_still: datetime.timedelta | None
    why: str | None


def test_sdk_event_and_moving_conversion():
    t = datetime.datetime(2027, 1, 1, tzinfo=datetime.timezone.utc)
    e = event_record(MachinePhase(at=5, time=t, machine="mch_1", from_="running", to="hibernated"))
    assert (e["at"], e["kind"], e["machine"], e["state"]) == (5, "machine_phase", "mch_1", "hibernated")
    assert e["event_id"] == "machine_phase:mch_1:running>hibernated"
    json.dumps(e)
    m = moving_record(MoveProgress("mch_1", "w0", "w1", "switching-over", 3, 0, datetime.timedelta(milliseconds=4),
                                   None))
    assert m["step"] == "SWITCHING_OVER" and m["raw"]["held_still"] == 0.004
    json.dumps(m)


def test_history_round_trip_and_torn_tail(tmp_path):
    p = history.history_path(str(tmp_path), "#2058", "P", "v0.1.20", 7)
    assert p.endswith(os.path.join("2058", "P", "0.1.20", "7.jsonl"))
    recs = [{"src": "harness", "kind": "trial_start", "rt": 0.0, "id": "r0"},
            {"src": "harness", "kind": "trial_end", "rt": 1.0, "id": "r1"}]
    history.write_history(p, recs)
    assert history.read_history(p) == recs and history.finished(p)
    with open(p, "a") as f:
        f.write('{"src": "probe", "se')  # crash mid-line
    assert history.read_history(p) == recs
    history.write_env(p, {"lineage_parent": {"L1": "L0"}})
    assert history.read_env(p)["lineage_parent"] == {"L1": "L0"}


def test_close_cuts_live_connections_so_next_recorder_gets_records(tmp_path):
    """The runner starts one Recorder per trial on the same port; a host service connection left open to the
    previous trial's recorder sent every later record nowhere (trial run 53140491808)."""
    first = Recorder(str(tmp_path / "a.jsonl"))
    port = first.serve("127.0.0.1", 0)
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(b'{"kind":"heartbeat","seq":1,"machine":"m"}\n')
    deadline = time.time() + 5
    while not first.records and time.time() < deadline:
        time.sleep(0.02)
    first.close()
    s.settimeout(5)
    assert s.recv(1) == b""  # the peer sees the drop, so a real host service reconnects
    s.close()
    second = Recorder(str(tmp_path / "b.jsonl"))
    assert second.serve("127.0.0.1", port) == port
    with socket.create_connection(("127.0.0.1", port)) as s2:
        s2.sendall(b'{"kind":"heartbeat","seq":2,"machine":"m"}\n')
    deadline = time.time() + 5
    while not second.records and time.time() < deadline:
        time.sleep(0.02)
    second.close()
    assert [r["seq"] for r in first.records] == [1]
    assert [r["seq"] for r in second.records] == [2]


def test_a_reopened_event_stream_asks_the_last_position_again():
    """virtax #2176: two events at one `at`, the stream breaks after the first; after=<last at> would skip the second."""
    r = Recorder(clock=lambda: 0.0)
    assert r.resume_after() is None
    r.emit(ev(48, "disk_created:d1"))
    assert r.resume_after() == 47
    for e in (ev(48, "disk_created:d1"), ev(48, "point_captured:p1")):  # what after=47 sends again
        r.emit(e)
    assert [(x["at"], x["event_id"]) for x in r.records if x["src"] == "event"] == \
        [(48, "disk_created:d1"), (48, "point_captured:p1")]
