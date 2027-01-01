#!/usr/bin/env python3
"""Aggregate per-release install.json + smoke.json into results/gate/gate.json.

    python matrix/gate.py --releases 0.1.11,...,0.1.30 [--root results/matrix] [--out results/gate/gate.json]
    python matrix/gate.py --self-test

A release is `usable` only if it installed and every smoke step passed. A release named in --releases that left no
files (its job died before writing) is reported as `missing`, never silently dropped.
"""
import argparse
import json
import os
import sys
import tempfile


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        return {"unreadable": str(e)}


def aggregate(root, releases):
    rows = []
    for rel in releases:
        rel = rel.strip().lstrip("v")
        install = _load(os.path.join(root, rel, "install.json"))
        smoke = _load(os.path.join(root, rel, "smoke.json"))
        if install is None and smoke is None:
            status = "missing"
        elif install is None or "unreadable" in install:
            status = "install_failed"
        elif not smoke or not smoke.get("ok"):
            status = "smoke_failed"
        else:
            status = "usable"
        rows.append({
            "release": rel,
            "status": status,
            "kernel": (install or {}).get("kernel"),
            "module_version": (install or {}).get("module_version"),
            "install_s": (install or {}).get("install_s"),
            "failed_step": (smoke or {}).get("failed_step"),
            "error": (smoke or {}).get("error"),
            "timings_s": (smoke or {}).get("timings_s", {}),
        })
    return {
        "releases": rows,
        "usable": [r["release"] for r in rows if r["status"] == "usable"],
        "not_usable": [r["release"] for r in rows if r["status"] != "usable"],
    }


def self_test():
    with tempfile.TemporaryDirectory() as d:
        def put(rel, name, obj):
            os.makedirs(os.path.join(d, rel), exist_ok=True)
            with open(os.path.join(d, rel, name), "w") as f:
                json.dump(obj, f)
        put("0.1.20", "install.json", {"kernel": "6.17.0", "module_version": "0.1.20", "install_s": 90})
        put("0.1.20", "smoke.json", {"ok": True, "timings_s": {"create": 3.0}})
        put("0.1.21", "install.json", {"kernel": "6.17.0"})
        put("0.1.21", "smoke.json", {"ok": False, "failed_step": "hibernate", "error": "x"})
        put("0.1.22", "smoke.json", {"ok": False, "failed_step": "create"})
        g = aggregate(d, ["v0.1.20", "0.1.21", "0.1.22", "0.1.23"])
        st = {r["release"]: r["status"] for r in g["releases"]}
        assert st == {"0.1.20": "usable", "0.1.21": "smoke_failed", "0.1.22": "install_failed",
                      "0.1.23": "missing"}, st
        assert g["usable"] == ["0.1.20"], g
    print("gate.py self-test ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--releases", help="comma-separated releases expected in the matrix")
    ap.add_argument("--root", default=os.path.join("results", "matrix"))
    ap.add_argument("--out", default=os.path.join("results", "gate", "gate.json"))
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.releases:
        sys.exit("--releases is required")
    gate = aggregate(a.root, [r for r in a.releases.split(",") if r.strip()])
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(gate, f, indent=2)
    print(json.dumps({"usable": gate["usable"], "not_usable": gate["not_usable"]}))


if __name__ == "__main__":
    main()
