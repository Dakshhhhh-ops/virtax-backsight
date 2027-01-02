"""The recorder: one merged history per trial, ordered by its own receive time `rt`.

Sources (docs/history-schema.md): a TCP JSONL sink for the host service (src=probe), the Cluster Events stream
(src=event), Machine.Moving streams (src=moving), and in-process driver / nemesis / harness records.

SDK calls used, from https://github.com/boxd-sh/virtax/tree/main/sdk/python/src/virtax/_async (the blocking
virtax.Client has the same names):
  client.cluster.events(after=, follow=) -> stream of Event dataclasses with `at` (Position) and `time`, class attr
      `wire` ("machine_phase", "point_ready", ...), and machine/point/disk/from_/to/doing/why per kind (_types/cluster.py)
  client.machine.moving(machine) -> stream of MoveProgress(machine, from_, to, step, round, remaining, held_still, why)
      with step in "preparing" | "copying-memory" | "switching-over" | "done" | "failed" (_types/machine.py)
Events carry no id of their own, so event_id is built from kind + subject (+ phase change); a reconnect resumes
with after=<last at> - 1 (events can share one `at`, virtax #2176), and the overlap is removed by the (at, event_id)
dedupe.

Event `state` (the checker's vocabulary, docs/history-schema.md): machine_phase -> its `to` phase (running, paused,
hibernated, stopped: the SDK's Phase; a phase this SDK does not know comes as its number in text);
machine_removed -> "removed"; machine_called_off -> "failed" (what was called off stays in raw.doing); any other
kind -> None.

Probe records: `rt` is always this recorder's receive time (the host service's own stamp arrives as `host_rt`). A
probe resends unacked lines after a reconnect marked `resent: true`; a resent record whose (machine, lineage, boot,
seq) was already received is dropped, so the first receipt is kept. `lineage` here is the probe's own value, before
store.history.fix_lineage rewrites it.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import socket
import socketserver
import threading
import time

from store.history import SRCS

STEPS = {"preparing": "PREPARING", "copying-memory": "COPYING_MEMORY", "switching-over": "SWITCHING_OVER",
         "done": "DONE", "failed": "FAILED"}
MAX_LINE = 1 << 20


def _plain(v):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    if isinstance(v, datetime.timedelta):
        return v.total_seconds()
    if dataclasses.is_dataclass(v):
        return {f.name: _plain(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)


def event_record(ev) -> dict:
    """An SDK Event as a src=event record."""
    kind = getattr(type(ev), "wire", type(ev).__name__)
    subject = next((getattr(ev, a) for a in ("machine", "point", "disk", "node") if getattr(ev, a, None)), None)
    state = {"machine_phase": None, "machine_removed": "removed", "machine_called_off": "failed"}.get(kind)
    if kind == "machine_phase":
        state = None if getattr(ev, "to", None) is None else str(ev.to)
    event_id = f"{kind}:{subject}" + (f":{getattr(ev, 'from_', '')}>{state}" if kind == "machine_phase" else "")
    machine = getattr(ev, "machine", None) or getattr(ev, "of", None)
    return {"src": "event", "at": int(ev.at), "event_id": event_id, "kind": kind, "machine": machine,
            "state": state, "raw": _plain(ev)}


def moving_record(progress) -> dict:
    step = str(progress.step)
    return {"src": "moving", "machine": str(progress.machine), "step": STEPS.get(step, step.upper().replace("-", "_")),
            "raw": _plain(progress)}


class Recorder:
    def __init__(self, path: str | None = None, clock=time.time):
        self.clock = clock
        self.records: list[dict] = []
        self.dropped = 0  # lines from the TCP sink that failed validation
        self._seen: set[tuple] = set()
        self._probe_seen: set[tuple] = set()  # (machine, lineage, boot, seq) of every probe record kept
        self._lock = threading.Lock()
        self._subs: list = []
        self._f = open(path, "a", encoding="utf-8") if path else None
        self._stop = threading.Event()
        self._streams: list = []
        self._threads: list[threading.Thread] = []
        self.last_at: int | None = None

    def now(self) -> float:
        return self.clock()

    def subscribe(self, fn) -> None:
        """fn(record) after every recorded record, and fn(signal) for in-process signals (see notify)."""
        self._subs.append(fn)

    def notify(self, signal: dict) -> None:
        """An in-process signal (e.g. {"signal": "op_start", ...}) for triggers; never written to the history."""
        for fn in list(self._subs):
            fn(signal)

    def emit(self, rec: dict, rt: float | None = None) -> dict | None:
        """Stamp rt (own clock) and a unique id, dedupe events by (at, event_id) and resent probe records by
        (machine, lineage, boot, seq), append. Returns the record, or None if it was a duplicate."""
        if rec.get("src") not in SRCS:
            raise ValueError(f"bad src {rec.get('src')!r}")
        with self._lock:
            if rec["src"] == "event":
                key = (rec["at"], rec["event_id"])
                if key in self._seen:
                    return None
                self._seen.add(key)
                self.last_at = rec["at"] if self.last_at is None else max(self.last_at, rec["at"])
            elif rec["src"] == "probe" and rec.get("seq") is not None:
                key = (rec.get("machine"), rec.get("lineage"), rec.get("boot"), rec["seq"])
                if rec.get("resent") and key in self._probe_seen:
                    return None
                self._probe_seen.add(key)
            out = dict(rec)
            if "id" in out:
                out["src_id"] = out.pop("id")
            out["rt"] = self.now() if rt is None else rt
            out["id"] = f"r{len(self.records)}"
            self.records.append(out)
            if self._f:
                self._f.write(json.dumps(out, sort_keys=True, separators=(",", ":")) + "\n")
                self._f.flush()
        for fn in list(self._subs):
            fn(out)
        return out

    # --- host-service TCP JSONL sink -------------------------------------------------------------------------------
    def accept_line(self, line: bytes) -> dict | None:
        """One line from the host service. Only probe records are taken from the network; anything else is dropped."""
        try:
            if len(line) > MAX_LINE:
                raise ValueError("line too long")
            rec = json.loads(line)
            if not isinstance(rec, dict):
                raise ValueError("not an object")
            rec.setdefault("src", "probe")
            if rec["src"] != "probe":
                raise ValueError("only src=probe over TCP")
        except ValueError:
            with self._lock:
                self.dropped += 1
            return None
        return self.emit(rec)

    def serve(self, host: str = "0.0.0.0", port: int = 0) -> int:
        """Starts the TCP sink in a thread; returns the bound port."""
        rec = self
        conns = self._conns = set()
        lock = self._conns_lock = threading.Lock()

        class Handler(socketserver.StreamRequestHandler):
            # Accepted connections are tracked so close() can cut them: a host service that kept a
            # connection to an old trial's recorder would otherwise send the next trial's records nowhere.
            def setup(self):
                super().setup()
                with lock:
                    conns.add(self.connection)

            def finish(self):
                with lock:
                    conns.discard(self.connection)
                super().finish()

            def handle(self):
                for line in self.rfile:
                    if line.strip():
                        rec.accept_line(line)

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._server = Server((host, port), Handler)
        t = threading.Thread(target=self._server.serve_forever, name="recorder-tcp", daemon=True)
        t.start()
        self._threads.append(t)
        return self._server.server_address[1]

    # --- virtax streams ------------------------------------------------------------------------------------------
    def _follow(self, name: str, open_stream, to_record, once: bool = False) -> None:
        def loop():
            while not self._stop.is_set():
                try:
                    stream = open_stream()
                    self._streams.append(stream)
                    for item in stream:
                        self.emit(to_record(item))
                        if self._stop.is_set():
                            break
                    if once:
                        return
                except Exception:  # control restarts are faults we inject: reconnect, dedupe removes the overlap
                    if self._stop.wait(0.5):
                        return

        t = threading.Thread(target=loop, name=name, daemon=True)
        t.start()
        self._threads.append(t)

    def resume_after(self):
        """Where a (re)opened event stream starts: one position before the last one received. Several events can
        share one `at` (virtax #2176, fixed in 0.1.22: after=<last at> could skip the rest of that position), so the
        whole last position is asked again and the (at, event_id) dedupe drops what was already held."""
        return None if self.last_at is None else self.last_at - 1

    def follow_events(self, client) -> None:
        self._follow("recorder-events", lambda: client.cluster.events(after=self.resume_after(), follow=True),
                     event_record)

    def follow_moving(self, client, machine_id: str) -> None:
        """Moving ends after done/failed, so this stream is not reopened once it has ended by itself."""
        self._follow(f"recorder-moving-{machine_id}", lambda: client.machine.moving(machine_id), moving_record,
                     once=True)

    def close(self) -> None:
        self._stop.set()
        for s in self._streams:
            try:
                s.close()
            except Exception:
                pass
        if getattr(self, "_server", None):
            self._server.shutdown()
            self._server.server_close()
            with self._conns_lock:
                live = list(self._conns)
            for c in live:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # peer already gone
                c.close()
        with self._lock:  # a handler thread may be mid-emit
            if self._f:
                self._f.close()
                self._f = None


def merge(streams: dict[str, list[tuple[float, dict]]]) -> list[dict]:
    """Offline merge of per-source (receive_time, record) lists into one history, as the live recorder builds it:
    ordered by receive time (ties keep source order, then arrival order), events deduped by (at, event_id), resent
    probe records by (machine, lineage, boot, seq)."""
    items = [(rt, si, i, rec) for si, (_, recs) in enumerate(sorted(streams.items()))
             for i, (rt, rec) in enumerate(recs)]
    r = Recorder(clock=None)
    for rt, _, _, rec in sorted(items, key=lambda x: x[:3]):
        r.emit(rec, rt=rt)
    return r.records
