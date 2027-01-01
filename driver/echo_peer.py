"""UDP echo peer outside the cluster, for I6b's echo check (row #2979).

The probe's echo client (probe/src/echo.rs) sends a token from a fixed port to this peer about once a second. The
peer answers each flow (source address and port, token) with the token, and keeps answering it every `every_s`
until `linger_s` after the flow's last request, as a peer with an open flow does. That is what reaches a machine
given a removed machine's address when the host keeps the old flow (#2979). The peer never sends to an address
that has not asked, holds at most `max_flows` flows (the oldest is dropped), and sends only well-formed tokens.
"""

from __future__ import annotations

import re
import socket
import threading
import time

TOKEN = re.compile(rb"[0-9a-fA-F.:\-]{1,96}")


def reachable_ip(probe_to: str = "192.0.2.1") -> str:
    """The address this host sends from on its default route (no packet is sent): what a guest whose egress goes
    through the host's default route reaches this host at. A run file can override it with `echo_at`."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((probe_to, 9))
        return s.getsockname()[0]


class EchoPeer:
    def __init__(self, host: str = "0.0.0.0", port: int = 0, every_s: float = 0.2, linger_s: float = 30.0,
                 max_flows: int = 256, clock=time.monotonic):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(every_s / 2)
        self.port = self.sock.getsockname()[1]
        self.every, self.linger, self.max_flows, self.clock = every_s, linger_s, max_flows, clock
        self.flows: dict[tuple, float] = {}  # (source, token) -> time of the last request
        self.rejected = 0
        self._stop = threading.Event()
        self._t: threading.Thread | None = None

    def start(self) -> "EchoPeer":
        self._t = threading.Thread(target=self._loop, name="echo-peer", daemon=True)
        self._t.start()
        return self

    def _loop(self) -> None:
        next_send = self.clock()
        while not self._stop.is_set():
            try:
                data, src = self.sock.recvfrom(512)
            except socket.timeout:
                pass
            except OSError:
                if self._stop.is_set():
                    return
                raise
            else:
                if TOKEN.fullmatch(data):
                    self.flows.pop((src, data), None)
                    self.flows[(src, data)] = self.clock()
                    while len(self.flows) > self.max_flows:
                        self.flows.pop(next(iter(self.flows)))
                    self._send(data, src)
                else:
                    self.rejected += 1
            now = self.clock()
            if now >= next_send:
                next_send = now + self.every
                for (src, data), last in list(self.flows.items()):
                    if now - last > self.linger:
                        self.flows.pop((src, data), None)
                    else:
                        self._send(data, src)

    def _send(self, data: bytes, src) -> None:
        try:
            self.sock.sendto(data, src)
        except OSError:  # an unreachable guest is not the peer's failure
            pass

    def close(self) -> None:
        self._stop.set()
        self.sock.close()
        if self._t is not None:
            self._t.join(timeout=2)
