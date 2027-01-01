#!/usr/bin/env python3
"""Lifecycle smoke for one virtax release: create oci machine -> capture -> start from point -> hibernate -> wake -> remove.

Drives the vx CLI, not the Python SDK: the SDK wheel is not in every release (0.1.11's SHA256SUMS has no .whl,
0.1.30's has virtax-0.1.30-py3-none-any.whl), while vx-linux-x86_64.tar.gz is in all of 0.1.11..0.1.30.
Commands follow maziazi-labs/virtax-restore-drill scripts/smoke.sh + lib.sh and docs.virtax.dev/reference/vx
("Commands that change a machine's phase take --wait"; hibernate/wake from docs.virtax.dev/build/hibernate).

Needs vx on PATH and VIRTAX_API / VIRTAX_API_KEY (source .virtax/env). Prints one JSON object and writes it to
results/matrix/<release>/smoke.json. Exit 0 only if every step passed.
"""
import json
import os
import subprocess
import sys
import time

IMAGE = os.environ.get("IMAGE", "docker.io/library/busybox:1.37")
TAG = f"bs-smoke-{os.getpid()}"


class StepFailed(Exception):
    pass


def vx(*args, timeout=120):
    """Run vx; return parsed JSON when --json was asked, else stdout."""
    p = subprocess.run(["vx", *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise StepFailed(f"vx {' '.join(args)} exited {p.returncode}: {p.stderr.strip()[-500:]}")
    return json.loads(p.stdout) if "--json" in args else p.stdout


def run(release):
    timings, state = {}, {}
    result = {"release": release, "ok": False, "failed_step": None, "error": None, "timings_s": timings}

    def step(name, fn):
        t0 = time.monotonic()
        try:
            fn()
        except Exception as e:
            result["failed_step"], result["error"] = name, f"{type(e).__name__}: {e}"
            raise
        finally:
            timings[name] = round(time.monotonic() - t0, 3)

    def create():
        state["net"] = vx("network", "create", "--name", f"{TAG}-net", "--json")["id"]
        state["boot"] = vx("disk", "from-image", IMAGE, "--name", f"{TAG}-boot", "--json")["id"]
        vx("disk", "wait", state["boot"])
        state["m"] = vx("machine", "create", state["boot"], "--name", TAG, "--net", f"eth0={state['net']}",
                        "--memory", "512M", "--wait", "--json", "--", "sleep", "999999")["id"]

    def capture():
        state["point"] = vx("machine", "capture", state["m"], "--name", f"{TAG}-point", "--json")["id"]
        vx("point", "wait", state["point"])

    def start_from_point():
        # lib.sh copy_boot_of: the point's boot disk is copied, then the copy is started with --point.
        disks = vx("point", "get", state["point"], "--json")["disks"]
        src = next(d["disk"] for d in disks if d["name"] == "boot")
        state["copy"] = vx("disk", "copy", src, "--name", f"{TAG}-fork", "--json")["id"]
        vx("disk", "wait", state["copy"])
        state["fork"] = vx("machine", "create", state["copy"], "--point", state["point"], "--name", f"{TAG}-fork",
                           "--net", f"eth0={state['net']}", "--json")["id"]
        vx("machine", "wait", state["fork"], "running", timeout=60)

    def hibernate():
        vx("machine", "hibernate", state["fork"], "--wait", timeout=180)

    def wake():
        vx("machine", "wake", state["fork"], "--wait", timeout=180)

    def remove():
        for m in (state["fork"], state["m"]):
            vx("machine", "stop", m, "--force", "--wait", timeout=60)
            vx("machine", "remove", m, "--disks", "all", timeout=60)
        vx("point", "remove", state["point"])

    try:
        for name, fn in [("create", create), ("capture", capture), ("start_from_point", start_from_point),
                         ("hibernate", hibernate), ("wake", wake), ("remove", remove)]:
            step(name, fn)
        result["ok"] = True
    except Exception:
        pass  # step() already recorded failed_step and error
    return result


def main():
    release = (os.environ.get("VIRTAX_VERSION") or (sys.argv[1] if len(sys.argv) > 1 else "")).lstrip("v")
    if not release:
        sys.exit("usage: smoke.py RELEASE (or VIRTAX_VERSION)")
    result = run(release)
    out = os.path.join("results", "matrix", release)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "smoke.json"), "w") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
