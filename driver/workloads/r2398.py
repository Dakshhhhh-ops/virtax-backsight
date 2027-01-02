"""#2398 (EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1; P 0.1.22 / F 0.1.23, I6a): a line of
machines, each started from a point of the one before, sticks at the 63rd copy: its capture never goes through ("its
memory on this worker has 64 layers, as many as a region may have, and cannot be frozen once more"). The fix for #1935
(0.1.20) merges past 32 layers the layers only the machine's OWN points name; the point a copy was started from is
another machine's, so on 0.1.22 it still holds back every layer it names (worker/bin/src/work.rs `mergeable`:
`own_points_hold || point.of != *id`), one more each generation. 0.1.23 merges past 32 the layers only points name,
whoever's points they are (`points_hold`), and "a line of machines ... no longer sticks at 64 layers".
Trigger from the issue's script: capture the current machine (waited), start the next one from that point, stop and
remove the old machine, remove every point but the one the current machine was started from. The reporter hit it 4 of
4 at the same depth, each worker on its own, so one node is enough. On P the 64th capture (of copy 63) is a hang the
driver gives up at B, and I6a fires; every op after it names a machine or point that was never made and is recorded as
not sent, so P's trial ends soon after the hang. DEPTH keeps one capture past the 64th for where the count starts.
The old machine is removed, not only stopped: a machine's regions name its layers too (`mergeable` counts every other
machine's), so a kept one would hold the line back on F as well."""

ROW, CLAUSE, P, F = "2398", "I6a", "0.1.22", "0.1.23"
DEPTH = 65  # captures; the 64th (of copy 63) hangs on P


def build(rng, pm):
    m = pm.apply("create", cpus=1, memory=256 << 20)["machine"]
    parent = None  # the point the current machine was started from
    for _ in range(DEPTH):
        p = pm.apply("capture", m)["point"]
        nxt = pm.apply("start_from_point", point=p)["machine"]
        pm.apply("stop", m, force=True)
        pm.apply("remove", m)
        if parent is not None:
            pm.apply("remove", point=parent)
        parent, m = p, nxt
    return []
