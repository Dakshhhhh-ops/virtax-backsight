"""Step-keyed fault triggers. Each planned fault fires once, when its trigger matches a record or an in-process
signal seen by the recorder (Recorder.subscribe):

  {"on": "op_start", "op_id": X, "delay_s": d}       the driver is about to send op X (d=0: fired before it is sent)
  {"on": "moving", "step": "SWITCHING_OVER", "machine": id?}   a Machine.Moving step (src=moving)
  {"on": "capture_in_flight"}                          a capture answered, its point not ready yet (no point_ready)
  {"on": "wake_in_progress" | "hibernate_in_progress" | "grow_in_flight", "delay_s": d}   that op has been sent
  {"on": "uniform", "at_s": t}                         t seconds after arm() (the AU arm)
"""

from __future__ import annotations

import threading

IN_PROGRESS = {"wake_in_progress": "wake", "hibernate_in_progress": "hibernate", "grow_in_flight": "grow"}


class Triggers:
    def __init__(self, plan: list[dict], faults, recorder):
        self.pending = list(plan)
        self.faults = faults
        self.rec = recorder
        self.ready_points: set[str] = set()
        self._lock = threading.Lock()
        self._timers: list[threading.Timer] = []
        recorder.subscribe(self.see)

    def arm(self) -> None:
        for spec in self._take(lambda t, m: t["on"] == "uniform", None):
            self._later(spec, spec["trigger"]["at_s"], {"on": "uniform", "at_s": spec["trigger"]["at_s"]})

    def _take(self, pred, msg) -> list[dict]:
        with self._lock:
            hit = [s for s in self.pending if pred(s["trigger"], msg)]
            self.pending = [s for s in self.pending if s not in hit]
        return hit

    def _later(self, spec, delay, seen) -> None:
        if not delay:
            self.faults.fire(spec, {**spec["trigger"], "seen": seen})
            return
        t = threading.Timer(delay, self.faults.fire, (spec, {**spec["trigger"], "seen": seen}))
        t.daemon = True
        self._timers.append(t)
        t.start()

    @staticmethod
    def matches(t: dict, msg: dict, ready_points=frozenset()) -> bool:
        on = t["on"]
        if on == "op_start":
            return msg.get("signal") == "op_start" and msg.get("op_id") == t["op_id"]
        if on in IN_PROGRESS:
            return msg.get("signal") == "op_start" and msg.get("op") == IN_PROGRESS[on]
        if on == "moving":
            return (msg.get("src") == "moving" and msg.get("step") == t["step"]
                    and t.get("machine") in (None, msg.get("machine")))
        if on == "capture_in_flight":
            return (msg.get("src") == "driver" and msg.get("op") == "capture" and msg.get("status") == "ok"
                    and msg.get("point") not in ready_points)
        return False

    def see(self, msg: dict) -> None:
        if msg.get("src") == "event" and msg.get("kind") == "point_ready":
            self.ready_points.add((msg.get("raw") or {}).get("point"))
        for spec in self._take(lambda t, m: self.matches(t, m, self.ready_points), msg):
            seen = {k: msg.get(k) for k in ("id", "signal", "op_id", "op", "step", "machine", "point") if k in msg}
            self._later(spec, spec["trigger"].get("delay_s", 0), seen)

    def cancel(self) -> None:
        for t in self._timers:
            t.cancel()
