#!/usr/bin/env python3
"""Preflight of the probe path on a live cluster, before any trial: guest probe -> host service -> recorder.

    python3 scripts/probe-check.py --image REF [--port 9000] [--out results/trial/probe-check]

Needs a cluster wired with scripts/services.toml (matrix/install.sh CLUSTER_EXTRA), vx on PATH and VIRTAX_API /
VIRTAX_API_KEY (source .virtax/env). With the vx CLI (as matrix/smoke.py, docs.virtax.dev/setup/services.md
"Give a machine guest services" and build/fork.md), it

  1. makes machine A from the probe image with a net device, the guest service `backsight` (config lineage LA)
     and BACKSIGHT_LINEAGE=LA, and waits until the recorder holds A's heartbeat, clock, canary_g, canary_read and
     size records, each tagged by the host service with A's id (Hosted/WhoIs) and the worker's name;
  2. captures A (hook before-capture), copies the point's boot disk and starts B from the point, and waits until
     the recorder holds an entropy record and a canary_read with before_first_write=true tagged with B's id
     (hook after-start-from-point, then the probe's reconnect as a new copy);
  3. removes everything it made;
  4. runs the checker (checker.check, prereg/prereg.yaml params) on what the recorder took, so a field the probe,
     the host service and the checker name differently fails here, on real guest records. There are no driver
     records in this history, so the checker's verdict is reported, not judged.

Writes OUT.jsonl (every record the recorder took) and OUT.json (what was seen, per step). Exit 0 only if every step
passed. This checks the wiring only; it judges nothing of virtax (that is the checker's job on trial histories).
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from store import history  # noqa: E402
from store.recorder import Recorder  # noqa: E402

TAG = f"bs-check-{os.getpid()}"
FIRST_KINDS = ("heartbeat", "clock", "canary_g", "canary_read", "size")


class Failed(Exception):
    pass


def vx(*args, timeout=180):
    p = subprocess.run(["vx", *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise Failed(f"vx {' '.join(args)} exited {p.returncode}: {p.stderr.strip()[-800:]}")
    return json.loads(p.stdout) if "--json" in args else p.stdout


def kinds_of(rec: Recorder, machine: str) -> collections.Counter:
    return collections.Counter(r.get("kind") for r in list(rec.records)
                               if r.get("src") == "probe" and r.get("machine") == machine)


def wait_for(what: str, ok, limit_s: float) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit_s:
        if ok():
            return round(time.monotonic() - t0, 3)
        time.sleep(0.5)
    raise Failed(f"no {what} within {limit_s:.0f} s")


def logs(machine: str) -> str:
    try:
        return vx("machine", "logs", machine, "--tail", "40", timeout=30)
    except Exception as e:  # noqa: BLE001 - only for the report
        return f"(no logs: {e})"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--out", default=os.path.join(ROOT, "results", "trial", "probe-check"))
    ap.add_argument("--limit-s", type=float, default=90)
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    if os.path.exists(a.out + ".jsonl"):
        os.remove(a.out + ".jsonl")
    rec = Recorder(a.out + ".jsonl")
    rec.serve(port=a.port)
    made: dict[str, str] = {}
    report = {"image": a.image, "ok": False, "steps": {}, "error": None}

    def first():
        made["net"] = vx("network", "create", "--name", f"{TAG}-net", "--json")["id"]
        made["boot"] = vx("disk", "from-image", a.image, "--name", f"{TAG}-boot", "--json")["id"]
        vx("disk", "wait", made["boot"], timeout=300)
        # the probe's disk log disk: an unmounted block named backsight (image/Dockerfile BACKSIGHT_DISK)
        made["log"] = vx("disk", "create", "256M", "--name", f"{TAG}-log", "--json")["id"]
        vx("disk", "wait", made["log"], timeout=300)
        made["a"] = vx("machine", "create", made["boot"], "--name", f"{TAG}-a", "--net", f"eth0={made['net']}",
                       "--block", f"backsight={made['log']}",
                       "--memory", "512M", "--service", "backsight", "--config", 'backsight={"lineage":"LA"}',
                       "--env", "BACKSIGHT_LINEAGE=LA", "--wait", "--json", timeout=300)["id"]
        a_id = made["a"]
        try:
            took = wait_for(f"probe records of {a_id}", lambda: all(kinds_of(rec, a_id)[k] for k in FIRST_KINDS),
                            a.limit_s)
        finally:
            report["steps"]["first"] = {"machine": a_id, "kinds": dict(kinds_of(rec, a_id)), "logs": logs(a_id)}
        report["steps"]["first"]["seconds"] = took

    def fork():
        made["point"] = vx("machine", "capture", made["a"], "--name", f"{TAG}-p", "--json")["id"]
        vx("point", "wait", made["point"], timeout=300)
        disks = {d["name"]: d["disk"] for d in vx("point", "get", made["point"], "--json")["disks"]}
        for name in ("boot", "backsight"):  # a fork matches its devices to the point's by name (build/fork.md)
            made[f"copy-{name}"] = vx("disk", "copy", disks[name], "--name", f"{TAG}-{name}-copy", "--json")["id"]
            vx("disk", "wait", made[f"copy-{name}"], timeout=300)
        made["b"] = vx("machine", "create", made["copy-boot"], "--point", made["point"], "--name", f"{TAG}-b",
                       "--net", f"eth0={made['net']}", "--block", f"backsight={made['copy-backsight']}", "--json",
                       timeout=300)["id"]
        vx("machine", "wait", made["b"], "running", timeout=300)
        b_id = made["b"]

        def seen():
            recs = [r for r in list(rec.records) if r.get("src") == "probe" and r.get("machine") == b_id]
            return (any(r.get("kind") == "entropy" for r in recs)
                    and any(r.get("kind") == "canary_read" and r.get("before_first_write") for r in recs))
        try:
            took = wait_for(f"entropy and first canary_read of {b_id}", seen, a.limit_s)
        finally:
            report["steps"]["fork"] = {"machine": b_id, "kinds": dict(kinds_of(rec, b_id)), "logs": logs(b_id)}
        report["steps"]["fork"]["seconds"] = took

    try:
        for name, fn in (("first", first), ("fork", fork)):
            try:
                fn()
            except Exception as e:
                report["error"] = f"{name}: {type(e).__name__}: {e}"
                raise
        report["ok"] = True
    except Exception:  # noqa: BLE001 - recorded in the report; the exit code says it failed
        pass
    finally:
        for m in ("b", "a"):
            if m in made:
                for args in (("stop", made[m], "--force", "--wait"), ("remove", made[m], "--disks", "all")):
                    try:
                        vx("machine", *args, timeout=120)
                    except Exception as e:  # noqa: BLE001
                        report.setdefault("cleanup_errors", []).append(str(e))
        if "point" in made:
            try:
                vx("point", "remove", made["point"])
            except Exception as e:  # noqa: BLE001
                report.setdefault("cleanup_errors", []).append(str(e))
        for d in ("log", "copy-backsight"):  # not removed with a machine whose disks were all removed first
            if d in made:
                try:
                    vx("disk", "remove", made[d])
                except Exception:  # noqa: BLE001 - already gone with its machine (--disks all)
                    pass
        rec.close()
    probe = [r for r in rec.records if r.get("src") == "probe"]
    report["records"] = len(rec.records)
    report["probe_records"] = len(probe)
    report["untagged_probe_records"] = sum(1 for r in probe if not r.get("machine"))
    report["dropped_lines"] = rec.dropped
    # informational: what the disk log saw (a disk from `vx disk create` starts as ext4, not zeros)
    report["disk_reads"] = [{k: r.get(k) for k in ("machine", "prefix_end", "valid", "m_s")}
                            | {"fresh_nonzero": len(r.get("fresh_nonzero") or [])}
                            for r in probe if r.get("kind") == "disk_read"]
    report["disk_flushed"] = sum(1 for r in probe if r.get("kind") == "disk_flushed")
    try:
        import checker
        import yaml

        with open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8") as f:
            params = yaml.safe_load(f)
        found = checker.check(history.fix_lineage(history.read_history(a.out + ".jsonl")), {"lineage_parent": {}}, params)
        report["checker"] = dict(collections.Counter(v["clause"] for v in found))
    except Exception as e:  # noqa: BLE001 - the checker must take real records; a crash fails the check
        report["checker"] = f"crashed: {type(e).__name__}: {e}"
        report["ok"] = False
    with open(a.out + ".json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps({k: v for k, v in report.items() if k not in ("steps", "disk_reads")}))
    print(f"disk_read records: {report['disk_reads']}")
    for name, step in report["steps"].items():
        print(f"{name}: machine {step['machine']} kinds {step['kinds']}")
    if not report["ok"] and os.environ.get("GITHUB_ACTIONS") == "true":
        why = report["error"] or f"checker {report.get('checker')}"
        print(f"::error title=Probe path check failed::{why} (results/trial/probe-check.json has each step's records "
              "and the machine's logs)")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
