"""#246 (EXPLORATORY promise row, prereg/exploratory.yaml, never counted in Stage 1; I6e, and I6f on the way): a
documented promise with no known bug behind it, so no P or F. boxd-sh/virtax PR #246 (merged 2026-12-01, before every
release Backsight runs) made a capture of a hibernated machine answer the hibernation's own point "without waking it",
and the docs say so: "Capturing a hibernated machine doesn't wake it" (docs.virtax.dev/concepts/points.md), "The point
is ready at once, and the machine stays hibernated" (docs.virtax.dev/build/hibernate.md). Run as arm A0 (no faults) on
any release.

One machine is hibernated and captured twice while it stays hibernated (the PR's "a second capture while still
hibernated answers the same point"); a machine is started from the first point between the two captures, while the
hibernated machine still holds its address ("A net device keeps its address ... through ... hibernation", networks.md),
so I6f judges the copy's new address against it. The machine is woken only HOLD_S after the last capture: a capture
that woke it would give HOLD_S of heartbeats from a machine virtax says is hibernated, which I6e flags.
The first capture waits CAPTURE_AFTER_S past the hibernation's ack: "Right after the hibernation, the capture can be
refused with 'a worker has not let the disk go yet' ... Ask again a moment later" (hibernate.md); a refused capture is
recorded as such and still judged by I6e."""

ROW, CLAUSE, P, F = "246", "I6e", None, None
CAPTURE_AFTER_S = (5, 10)
HOLD_S = 20  # the machine stays hibernated this long after its last capture


def build(rng, pm):
    pm.apply("create")
    pm.apply("hibernate", "m0", after_s=round(rng.uniform(2, 4), 3))
    pm.apply("capture", "m0", after_s=round(rng.uniform(*CAPTURE_AFTER_S), 3))
    pm.apply("start_from_point", point=sorted(pm.points)[-1], after_s=round(rng.uniform(1, 3), 3))
    pm.apply("capture", "m0", after_s=round(rng.uniform(2, 5), 3))
    pm.apply("wake", "m0", after_s=HOLD_S)
    return []
