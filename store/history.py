"""History files (docs/history-schema.md): results/raw/<row>/<arm>/<release>/<seed>.jsonl plus <seed>.env.json.

env.json carries the trial's environment stamp and the `lineage_parent` map {child: parent}.
"""

from __future__ import annotations

import json
import os

SRCS = ("driver", "event", "moving", "nemesis", "probe", "harness")


def trial_dir(root: str, row: str, arm: str, release: str) -> str:
    # a joint row such as '#2017/#2057' must stay one folder: 2017+2057
    return os.path.join(root, row.replace("#", "").replace("/", "+"), arm, release.lstrip("v"))


def history_path(root: str, row: str, arm: str, release: str, seed: int) -> str:
    return os.path.join(trial_dir(root, row, arm, release), f"{seed}.jsonl")


def env_path(history: str) -> str:
    return history[: -len(".jsonl")] + ".env.json"


def write_history(path: str, records: list[dict]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def read_history(path: str) -> list[dict]:
    """Every record in file order. A torn last line (a crash mid-write) is dropped; any other bad line raises."""
    out = []
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            if i == len(lines) - 1:  # no trailing newline: the writer died mid-line
                break
            raise
    return out


def write_env(history: str, env: dict) -> None:
    path = env_path(history)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(env, f, indent=2, sort_keys=True)
    os.replace(path + ".tmp", path)


def read_env(history: str) -> dict:
    with open(env_path(history), encoding="utf-8") as f:
        return json.load(f)


def finished(path: str) -> bool:
    """A trial is done once its history holds harness trial_end (used by the runner to resume after a crash)."""
    if not os.path.exists(path):
        return False
    return any(r.get("src") == "harness" and r.get("kind") == "trial_end" for r in read_history(path))


def fix_lineage(records: list[dict]) -> list[dict]:
    """Rewrite probe `lineage` from the driver's record of which lineage each machine id belongs to.

    A machine started from a point inherits its parent's guest env, so its probe reports the
    parent's BACKSIGHT_LINEAGE. The driver knows the truth (args.lineage on create / fork /
    start_from_point). Probe records for machines the driver never named keep their value and
    get `lineage_unverified: true`, so the checker can tell them apart. Pure: returns new dicts.
    """
    owner: dict[str, str] = {}
    for r in records:
        if r.get("src") == "driver" and r.get("machine") and (r.get("args") or {}).get("lineage"):
            owner[r["machine"]] = r["args"]["lineage"]
    out = []
    for r in records:
        if r.get("src") == "probe":
            r = dict(r)
            if r.get("machine") in owner:
                r["lineage"] = owner[r["machine"]]
            else:
                r["lineage_unverified"] = True
        out.append(r)
    return out
