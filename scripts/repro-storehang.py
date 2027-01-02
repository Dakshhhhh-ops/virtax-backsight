"""Standalone reproduction of the storage hang (docs/storehang.md, docs/virtax-notes.md note 20), for a one-host virtax
install, run on the host as root or a user with passwordless sudo (it restarts virtax-storage with systemctl):

    python3 scripts/repro-storehang.py --image REF [--rounds N]

No Backsight code is used: only the virtax SDK and systemctl. Each round makes two machines from the OCI image REF,
pauses one (PAUSED), leaves the other running (RUNNING), restarts virtax-storage, waits 1 s and asks both to hibernate.
An op counts as hung if it has no answer within 30 s (the SDK's calls take no timeout, so each runs in a thread with
its own deadline). Both machines are then stopped by force and removed. It prints one line a round and a summary, and
exits 1 if a paused machine hung in any round.

On 0.1.29 Backsight saw the PAUSED hibernate hang in 60 of 60 tries across two rows, RUNNING in 4 of 60.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time

BOUND_S = 30.0


def bounded(fn, *args, **kw):
    """(answered, result or exception) of fn(*args, **kw) within BOUND_S; a call still running is left behind."""
    out = {}

    def run():
        try:
            out["r"] = fn(*args, **kw)
        except Exception as e:  # noqa: BLE001 - reported, not raised: a refused op is an answer
            out["r"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(BOUND_S)
    return ("r" in out), out.get("r")


def round_(vx, client, image: str, net: str, k: int) -> dict:
    ms = {}
    for role in ("paused", "running"):
        start = client.image.oci(image, name=f"repro-{k}-{role}-boot")
        arr = client.machine.create(start, cpus=1, memory=512 << 20, name=f"repro-{k}-{role}",
                                    devices=[vx.NetDevice(network=net, name="eth0")], wait=True)
        if type(arr).__name__ != "Arrived":
            raise SystemExit(f"create of the {role} machine was not answered Arrived: {arr!r}")
        ms[role] = arr.machine.id
    time.sleep(5)  # let both boot and settle
    client.machine.pause(ms["paused"], wait=True)
    time.sleep(2)
    sudo = [] if os.geteuid() == 0 else ["sudo", "-n"]
    subprocess.run([*sudo, "systemctl", "restart", "virtax-storage.service"], check=True)
    time.sleep(1)
    res = {}
    threads = {}
    for role, m in ms.items():  # asked together, each with its own deadline
        threads[role] = threading.Thread(target=lambda r=role, m=m: res.__setitem__(r, bounded(client.machine.hibernate, m, wait=True)))
        threads[role].start()
    for t in threads.values():
        t.join()
    for m in ms.values():  # a stop ends a stuck machine (docs/storehang.md)
        bounded(client.machine.stop, m, force=True, wait=True)
        bounded(client.machine.remove, m, disks="all")
    return {role: ("answered" if ok else "hung") for role, (ok, _) in res.items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--image", required=True, help="an OCI image reference that boots")
    ap.add_argument("--rounds", type=int, default=5)
    a = ap.parse_args()
    import virtax as vx

    client = vx.Client()
    net = client.network.create(name="repro-storehang").id
    hung = {"paused": 0, "running": 0}
    for k in range(a.rounds):
        r = round_(vx, client, a.image, net, k)
        for role, v in r.items():
            hung[role] += v == "hung"
        print(f"round {k}: paused {r['paused']}, running {r['running']}", flush=True)
    bounded(client.network.remove, net)
    print(f"hung: paused {hung['paused']}/{a.rounds}, running {hung['running']}/{a.rounds}")
    return 1 if hung["paused"] else 0


if __name__ == "__main__":
    sys.exit(main())
