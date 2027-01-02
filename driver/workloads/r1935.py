"""#1935 (EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1; P 0.1.19 / F 0.1.20, I6a): a machine
captured again and again while its newest point is kept can be captured only 63 times. Each capture adds a layer to
the machine's memory, a region may have 64 (worker/bin/src/work.rs MOST_LAYERS), and on 0.1.19 `mergeable` leaves out
every layer any point names; the newest point names every layer under it, so no run of two can be merged and the 64th
capture is tried again every 5 s for good ("its memory on this worker has 64 layers, as many as a region may have, and
cannot be frozen once more"). 0.1.20 lets a machine's own points hold its layers back only up to 32 (`own_points_hold`):
past that they are merged, and the loop goes on.
Trigger from the issue: capture a running machine, wait until the point is ready, remove the point before it, again.
The capture is waited for, so on P the 64th is a hang the driver gives up at B, and I6a fires. N_CAPTURES keeps two past
the 64th for an off-by-one in where the count starts (a region's first layer); a capture after the hung one may go
through once the point before it is removed (nothing then holds the layers back), which is not judged as the signature.
The short gap before each capture leaves F's background merge (keep_short, once per worker pass) time to run, as a
periodic checkpoint would; the reporter's loop waited for each point too."""

ROW, CLAUSE, P, F = "1935", "I6a", "0.1.19", "0.1.20"
N_CAPTURES = 66  # the 64th hangs on P; two more for where the count starts
GAP_S = (0.5, 1.5)


def build(rng, pm):
    pm.apply("create", cpus=1, memory=256 << 20)
    before = None
    for _ in range(N_CAPTURES):
        p = pm.apply("capture", "m0", after_s=round(rng.uniform(*GAP_S), 3))["point"]
        if before is not None:
            pm.apply("remove", point=before)
        before = p
    return []
