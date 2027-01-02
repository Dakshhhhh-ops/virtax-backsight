"""History files (docs/history-schema.md): results/raw/<row>/<arm>/<release>/<seed>.jsonl plus <seed>.env.json.

The recorder writes `<seed>.jsonl` live, one flushed line per record. `finalize` turns it into `<seed>.jsonl.gz`:
the same records with the canary_g reports no clause can read folded into spans (see `compact`), gzip, written
atomically. Every reader here takes either path and reads whichever file exists, streamed.

env.json carries the trial's environment stamp and the `lineage_parent` map {child: parent}.

    python -m store.history finalize PATH...   compact + gzip plain histories (a directory: every history under it)
    python -m store.history verify PATH...     every history gives its committed <seed>.verdict.json again
    python -m store.history explore PATH...    the exploratory clauses (I6d-I6f) on each history, with
                                               prereg/exploratory.yaml; prints, writes nothing, counts nothing
"""

from __future__ import annotations

import gzip
import io
import json
import os
import sys
from bisect import bisect_left, bisect_right

SRCS = ("driver", "event", "moving", "nemesis", "probe", "harness")
PLAIN, GZ = ".jsonl", ".jsonl.gz"
TRIAL_SUFFIXES = (GZ, PLAIN, ".env.json", ".verdict.json")  # every file one trial can have


def trial_dir(root: str, row: str, arm: str, release: str) -> str:
    # a joint row such as '#2017/#2057' must stay one folder: 2017+2057
    return os.path.join(root, row.replace("#", "").replace("/", "+"), arm, release.lstrip("v"))


def history_path(root: str, row: str, arm: str, release: str, seed: int) -> str:
    return os.path.join(trial_dir(root, row, arm, release), f"{seed}.jsonl")


def stem(path: str) -> str:
    """The trial's path without its history suffix: `.../<seed>`."""
    for s in (GZ, PLAIN):
        if path.endswith(s):
            return path[: -len(s)]
    raise ValueError(f"not a history path: {path}")


def env_path(history: str) -> str:
    return stem(history) + ".env.json"


def verdict_path(history: str) -> str:
    return stem(history) + ".verdict.json"


def stored(path: str) -> str | None:
    """The file that holds the history `path` names (plain or finalized), or None. The plain file wins while both
    exist: finalize removes it only after the .gz is in place."""
    for p in (stem(path) + PLAIN, stem(path) + GZ):
        if os.path.exists(p):
            return p
    return None


def _open(path: str) -> io.TextIOBase:
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", newline="\n")
    return open(path, encoding="utf-8", newline="\n")


def write_history(path: str, records) -> None:
    """Records (any iterable, consumed once) to `path`, gzip if it ends in .gz; atomic."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as raw:
        # gzip with no name and mtime 0 in its header: the same records always give the same bytes
        z = gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) if path.endswith(".gz") else None
        with io.TextIOWrapper(z or raw, encoding="utf-8", newline="\n") as f:
            for r in records:
                f.write(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def iter_history(path: str):
    """Every record in file order, streamed. A torn last line (the recorder died mid-write) is dropped; any other
    bad line raises."""
    p = stored(path)
    if p is None:
        raise FileNotFoundError(path)
    with _open(p) as f:
        for line in f:
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                if not line.endswith("\n") and p.endswith(PLAIN):  # no trailing newline: the writer died mid-line
                    return
                raise


def read_history(path: str) -> list[dict]:
    return list(iter_history(path))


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
    if stored(path) is None:
        return False
    return any(r.get("src") == "harness" and r.get("kind") == "trial_end" for r in iter_history(path))


def _owner(owner: dict, r: dict) -> None:
    if r.get("src") == "driver" and r.get("machine") and (r.get("args") or {}).get("lineage"):
        owner[r["machine"]] = r["args"]["lineage"]


def fix_lineage(records: list[dict]) -> list[dict]:
    """Rewrite probe `lineage` from the driver's record of which lineage each machine id belongs to.

    A machine started from a point inherits its parent's guest env, so its probe reports the
    parent's BACKSIGHT_LINEAGE. The driver knows the truth (args.lineage on create / fork /
    start_from_point). Probe records for machines the driver never named keep their value and
    get `lineage_unverified: true`, so the checker can tell them apart. Pure: returns new dicts.
    """
    owner: dict[str, str] = {}
    for r in records:
        _owner(owner, r)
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


# --- canary_g compaction ---------------------------------------------------------------------------------------
# The only reader of canary_g is checker/_history.py: per lineage (after fix_lineage) a series of (rt, g), asked
# g_before(L, t) = max g with rt < t and g_after(L, t) = min g with rt > t, and only at driver times t and at the rt
# of point_ready events (I2b at a capture's t_req and at its point's readiness, which is a driver t_ack or a
# point_ready event; I2c at a move/back/wake's t_req). Keeping, for every such time and every lineage, one record
# that attains each of the two answers keeps every answer exactly, so the verdict is the same
# (tests/test_history_store.py checks it on every model history, every mutant and the real probe's liar runs). The
# reports dropped between two kept ones of a copy become one `canary_g_span` record that says how many there were
# and which g, seq and rt they covered; no clause reads it.

def _plan(records):
    """Pass 1: (indices of canary_g records to drop, indices that end a run of dropped ones)."""
    owner: dict[str, str] = {}
    times, reps, names = set(), [], {}  # reps: (index, machine, lineage, boot, rt, g)
    for i, r in enumerate(records):
        src = r.get("src")
        if src == "driver":
            _owner(owner, r)
            times.update(t for t in (r.get("t_req"), r.get("t_ack")) if isinstance(t, (int, float)))
        elif src == "event" and r.get("kind") == "point_ready" and isinstance(r.get("rt"), (int, float)):
            times.add(r["rt"])  # I2b asks g_after at a point's readiness (checker/_history.py Index.ready_t)
        elif src == "probe" and r.get("kind") == "canary_g":
            rt, g = r.get("rt"), r.get("g")
            if isinstance(rt, (int, float)) and isinstance(g, (int, float)):  # anything else is kept as it is
                key = tuple(names.setdefault(v, v) for v in (r.get("machine"), r.get("lineage"), r.get("boot")))
                reps.append((i, *key, rt, g))
    series: dict = {}
    for rep in reps:
        series.setdefault(owner.get(rep[1], rep[2]), []).append(rep)  # fix_lineage's grouping
    qs = sorted(times)
    keep = set()
    for s in series.values():
        s.sort(key=lambda x: (x[4], x[5]))  # as checker/_history.py:_Series sorts its (rt, g) pairs
        ts = [x[4] for x in s]
        pmax, best = [], 0  # pmax[j]: position of a largest g in s[:j+1]; smin[j]: of a smallest g in s[j:]
        for j, x in enumerate(s):
            best = j if x[5] > s[best][5] else best
            pmax.append(best)
        smin, best = [0] * len(s), len(s) - 1
        for j in range(len(s) - 1, -1, -1):
            best = j if s[j][5] < s[best][5] else best
            smin[j] = best
        for t in qs:
            j = bisect_left(ts, t)  # strictly before t, as max_before
            if j:
                keep.add(s[pmax[j - 1]][0])
            j = bisect_right(ts, t)  # strictly after t, as min_after
            if j < len(s):
                keep.add(s[smin[j]][0])
    ends, last = set(), {}
    for rep in reps:  # file order: a copy's run ends at its last dropped record before a kept one, or at EOF
        if rep[0] in keep:
            if rep[1:4] in last:
                ends.add(last.pop(rep[1:4]))
        else:
            last[rep[1:4]] = rep[0]
    ends.update(last.values())
    return {rep[0] for rep in reps} - keep, ends


def _apply(records, plan):
    """Pass 2: the records, with each run of dropped canary_g reports folded into one canary_g_span record placed
    where the run's last report was."""
    dropped, ends = plan
    runs: dict = {}
    for i, r in enumerate(records):
        if i not in dropped:
            yield r
            continue
        key = (r.get("machine"), r.get("lineage"), r.get("boot"))
        sp = runs.get(key)
        if sp is None:
            sp = runs[key] = {k: r[k] for k in ("src", "machine", "lineage", "boot", "worker") if k in r}
            sp.update(kind="canary_g_span", n=0, g_from=r["g"], seq_from=r.get("seq"), rt_from=r["rt"],
                      id=r.get("id"))
        sp.update(n=sp["n"] + 1, g_to=r["g"], seq_to=r.get("seq"), rt_to=r["rt"], rt=r["rt"])
        if i in ends:
            del runs[key]
            sp["id"] = f"{sp['id']}..{r.get('id')}"
            yield sp


def compact(records: list[dict]) -> list[dict]:
    """The records with every canary_g report the checker cannot read folded into spans (in memory)."""
    return list(_apply(records, _plan(records)))


def finalize(path: str) -> str:
    """Compact and gzip the plain history `path` (streamed, two passes) and remove the plain file; return the
    .jsonl.gz path. A history already finalized is returned as it is."""
    src, gz = stored(path), stem(path) + GZ
    if src is None:
        raise FileNotFoundError(path)
    if src != gz:
        write_history(gz, _apply(iter_history(src), _plan(iter_history(src))))
        os.remove(src)
    return gz


def histories(paths) -> list[str]:
    """One stored file per trial named by `paths`: files as given, directories walked for histories."""
    found = []
    for p in paths:
        if os.path.isdir(p):
            for d, _, fs in os.walk(p):
                found += [os.path.join(d, f) for f in fs if f.endswith((PLAIN, GZ))]
        else:
            found.append(p)
    return sorted({stored(p) or p for p in found})


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPLORATORY_KEYS = ("tau_frozen",)  # what checker.check_exploratory reads from prereg/exploratory.yaml


def exploratory_params(path: str = os.path.join(ROOT, "prereg", "exploratory.yaml")) -> dict:
    """The exploratory clauses' thresholds (never a Stage 1 one); a missing or non-numeric key is refused."""
    import yaml

    with open(path, encoding="utf-8") as f:
        x = yaml.safe_load(f) or {}
    bad = [k for k in EXPLORATORY_KEYS if not isinstance(x.get(k), (int, float)) or isinstance(x.get(k), bool)]
    if bad:
        raise SystemExit(f"{path}: missing or non-numeric thresholds {bad}")
    return {k: x[k] for k in EXPLORATORY_KEYS}


def verify(path: str, params: dict | None = None) -> str | None:
    """None if the history gives its committed verdict's violations again, else what differs. The thresholds are
    the env stamp's `params` (what the runner checked with), else `params`. A verdict with an `exploratory` field
    (trials run after Stage 1) must give that field's violations again too, with the thresholds it records; a verdict
    without one (every Stage 1 trial) is judged by checker.check alone, as it was checked."""
    import checker  # only this command needs the checker

    if not os.path.exists(verdict_path(path)):
        return "no verdict (the trial never finished)"
    with open(verdict_path(path), encoding="utf-8") as f:
        verdict = json.load(f)
    want = verdict.get("violations")
    env = read_env(path)
    h = fix_lineage(read_history(path))
    got = checker.check(h, env, env.get("params") or params)
    if got != want:
        return f"{len(got)} violations now, {len(want or [])} in the verdict"
    x = verdict.get("exploratory")
    if x is not None:
        got_x = checker.check_exploratory(h, env, env.get("params") or params, x["params"])
        if got_x != x["violations"]:
            return f"{len(got_x)} exploratory violations now, {len(x['violations'])} in the verdict"
    return None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] not in ("finalize", "verify", "explore"):
        print(__doc__, file=sys.stderr)
        return 2
    params = None
    if argv[0] in ("verify", "explore"):
        import yaml

        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prereg", "prereg.yaml"),
                  encoding="utf-8") as f:
            params = yaml.safe_load(f)
    xparams = exploratory_params() if argv[0] == "explore" else None
    bad = 0
    for p in histories(argv[1:]):
        if argv[0] == "finalize":
            print(finalize(p))
            continue
        if argv[0] == "explore":
            import checker

            env = read_env(p)
            vs = checker.check_exploratory(fix_lineage(read_history(p)), env, env.get("params") or params, xparams)
            print(f"{p}: {len(vs)} exploratory violations" + "".join(f"\n  {v['clause']} {v['detail']}" for v in vs))
            continue
        err = verify(p, params)
        bad += err is not None
        print(f"{p}: {err or 'verdict reproduced'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
